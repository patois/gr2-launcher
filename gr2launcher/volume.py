"""Shared app-session volume. Adapted from the local ScummVM GR-2 sources.

One supervisor owns ADC and Phones. ALSA-default apps get a private softvol
stage; native DSP apps receive raw Master data without a second gain stage.
No runtime imports from ScummVM or GrainBrick.
"""
import ctypes
import errno
import json
import math
import os
from pathlib import Path
import tempfile
import time

def knob_gain(raw):
    return (max(0, min(65535, raw)) / 65535.0) ** 3

def phones_level(raw):
    gain = knob_gain(raw)
    return max(0, min(127, 127 + int(20 * math.log10(gain)))) if gain > 0 else 0

class PhonesMixer:
    """Use the same ALSA simple element and raw dB conversion as ursengine."""
    def __init__(self):
        self.lib = ctypes.CDLL("libasound.so.2")
        self.handle = ctypes.c_void_p()
        self.elem = None
        self.saved = []
        self.last = None
        self.target = None
        self.last_raw = None
        self.next_step = 0.0
        def function(name, result, *args):
            fn = getattr(self.lib, name)
            fn.restype = result
            fn.argtypes = args
            return fn
        ptr, integer, string = ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p
        self.close_handle = function("snd_mixer_close", integer, ptr)
        self.get = function("snd_mixer_selem_get_playback_volume", integer, ptr, integer, ctypes.POINTER(ctypes.c_long))
        self.set_all = function("snd_mixer_selem_set_playback_volume_all", integer, ptr, ctypes.c_long)
        self.set = function("snd_mixer_selem_set_playback_volume", integer, ptr, integer, ctypes.c_long)
        def checked(code):
            if code < 0: raise OSError(f"GR-2 headphone mixer error: {code}")
        self.checked = checked
        try:
            checked(function("snd_mixer_open", integer, ctypes.POINTER(ptr), integer)(ctypes.byref(self.handle), 0))
            checked(function("snd_mixer_attach", integer, ptr, string)(self.handle, b"hw:audioinjectorpi"))
            checked(function("snd_mixer_selem_register", integer, ptr, ptr, ptr)(self.handle, None, None))
            checked(function("snd_mixer_load", integer, ptr)(self.handle))
            first = function("snd_mixer_first_elem", ptr, ptr)
            next_elem = function("snd_mixer_elem_next", ptr, ptr)
            name = function("snd_mixer_selem_get_name", string, ptr)
            elem = first(self.handle)
            while elem:
                if name(elem) == b"Master":
                    self.elem = elem
                    break
                elem = next_elem(elem)
            if not self.elem: raise OSError("GR-2 headphone Master mixer element is absent")
            for channel in (0, 1):
                value = ctypes.c_long()
                checked(self.get(self.elem, channel, ctypes.byref(value)))
                self.saved.append(value.value)
        except BaseException:
            self.close()
            raise

    def update(self, raw, immediate=False):
        # Schmitt deadband against the last accepted ADC value prevents noise
        # around a 1 dB boundary from repeatedly toggling the amplifier.
        if self.last_raw is None or abs(raw - self.last_raw) >= 128 or raw in (0, 65535):
            self.last_raw = raw
            self.target = phones_level(raw)
        if immediate or self.last is None:
            self.checked(self.set_all(self.elem, self.target))
            self.last = self.target

    def tick(self, now=None):
        now = time.monotonic() if now is None else now
        if self.target is None or self.last == self.target or now < self.next_step:
            return
        value = self.last + (1 if self.target > self.last else -1)
        # One stereo mixer operation, rather than separate left/right writes.
        self.checked(self.set_all(self.elem, value))
        self.last = value
        self.next_step = now + .002

    def close(self):
        if self.handle:
            try:
                if len(self.saved) == 2:
                    for channel, value in enumerate(self.saved):
                        self.checked(self.set(self.elem, channel, value))
            finally:
                self.close_handle(self.handle)
                self.handle = None


CONTROL = b'GR2 Launcher Master Playback Volume'
MIN_DB = -80


def master_level(raw):
    gain = knob_gain(raw)
    if gain <= 10**(MIN_DB/20): return 0
    # ALSA softvol index zero is silence; other indices use this dB table.
    return max(1, min(255, round((20*math.log10(gain)-MIN_DB)*255/-MIN_DB)))


def alsa_environment(directory, environment):
    """Only the child uses this config; system and user ALSA files are untouched."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory/'alsa.conf'
    path.write_text('''</usr/share/alsa/alsa.conf>
# Prevent deferred /etc/asound.conf or ~/.asoundrc hooks from overriding
# this child-only default after it has been parsed. Direct hw PCMs remain.
!@hooks []
pcm.gr2_launcher_gain {
    type softvol
    slave.pcm "hw:audioinjectorpi"
    control {
        name "GR2 Launcher Master Playback Volume"
        card "audioinjectorpi"
        count 1
    }
    min_dB -80.0
    max_dB 0.0
    resolution 256
}
pcm.!default {
    type plug
    slave.pcm "gr2_launcher_gain"
}
''')
    return dict(environment, ALSA_CONFIG_PATH=str(path), SDL_AUDIO_ALSA_DEFAULT_DEVICE='default')


class SoftMaster:
    """Create a private user control before playback, preventing a full-gain start.

    If an identical user control exists, snapshot and restore it. Never reuse or
    remove a hardware control or a control with a different schema.
    """
    def __init__(self):
        self.lib = ctypes.CDLL('libasound.so.2')
        self.handle = ctypes.c_void_p()
        self.identity = ctypes.c_void_p()
        self.info = ctypes.c_void_p()
        self.value = ctypes.c_void_p()
        self.created = False
        self.saved = None
        self.last = None
        ptr, integer, uint, long = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_long
        string = ctypes.c_char_p
        def bind(name, result, *args):
            fn = getattr(self.lib, name); fn.restype = result; fn.argtypes = args
            return fn
        self.ctl_close = bind('snd_ctl_close', integer, ptr)
        self.remove = bind('snd_ctl_elem_remove', integer, ptr, ptr)
        self.read = bind('snd_ctl_elem_read', integer, ptr, ptr)
        self.write = bind('snd_ctl_elem_write', integer, ptr, ptr)
        self.get_integer = bind('snd_ctl_elem_value_get_integer', long, ptr, uint)
        self.set_integer = bind('snd_ctl_elem_value_set_integer', None, ptr, uint, long)
        self.get_info = bind('snd_ctl_elem_info', integer, ptr, ptr)
        self.frees = []
        try:
            self.checked(bind('snd_ctl_open', integer, ctypes.POINTER(ptr), string, integer)(
                ctypes.byref(self.handle), b'hw:audioinjectorpi', 0))
            for kind, storage in (('id', self.identity), ('info', self.info), ('value', self.value)):
                self.checked(bind(f'snd_ctl_elem_{kind}_malloc', integer, ctypes.POINTER(ptr))(ctypes.byref(storage)))
                self.frees.append((bind(f'snd_ctl_elem_{kind}_free', None, ptr), storage))
            bind('snd_ctl_elem_id_set_interface', None, ptr, integer)(self.identity, 2)  # MIXER
            bind('snd_ctl_elem_id_set_name', None, ptr, string)(self.identity, CONTROL)
            bind('snd_ctl_elem_info_set_id', None, ptr, ptr)(self.info, self.identity)
            result = self.get_info(self.handle, self.info)
            if result == -errno.ENOENT:
                self.checked(bind('snd_ctl_elem_add_integer', integer, ptr, ptr, uint, long, long, long)(
                    self.handle, self.identity, 1, 0, 255, 0))
                self.created = True
                # Matching TLV metadata prevents softvol replacing our initialized
                # control with its own default at full gain when playback opens.
                tlv = (uint*4)(1, 8, ctypes.c_uint(MIN_DB*100).value, 8000//255)
                self.checked(bind('snd_ctl_elem_tlv_write', integer, ptr, ptr, ctypes.POINTER(uint))(
                    self.handle, self.identity, tlv))
                self.checked(self.get_info(self.handle, self.info))
            else:
                self.checked(result)
            properties = (
                bind('snd_ctl_elem_info_is_user', integer, ptr)(self.info) == 1,
                bind('snd_ctl_elem_info_get_type', integer, ptr)(self.info) == 2,
                bind('snd_ctl_elem_info_get_count', uint, ptr)(self.info) == 1,
                bind('snd_ctl_elem_info_get_min', long, ptr)(self.info) == 0,
                bind('snd_ctl_elem_info_get_max', long, ptr)(self.info) == 255,
                bind('snd_ctl_elem_info_is_tlv_readable', integer, ptr)(self.info) == 1)
            if not all(properties): raise RuntimeError('Conflicting launcher volume control; refusing to alter it')
            tlv = (uint*4)()
            self.checked(bind('snd_ctl_elem_tlv_read', integer, ptr, ptr, ctypes.POINTER(uint), uint)(
                self.handle, self.identity, tlv, ctypes.sizeof(tlv)))
            if list(tlv) != [1, 8, ctypes.c_uint(MIN_DB*100).value, 8000//255]:
                raise RuntimeError('Conflicting launcher volume scale; refusing to alter it')
            bind('snd_ctl_elem_value_set_id', None, ptr, ptr)(self.value, self.identity)
            self.checked(self.read(self.handle, self.value))
            if not self.created: self.saved = self.get_integer(self.value, 0)
            self.set(0)
        except BaseException:
            self.close()
            raise

    @staticmethod
    def checked(result):
        if result < 0: raise OSError(-result, f'ALSA software volume error {result}')

    def set(self, value):
        if value == self.last: return
        self.set_integer(self.value, 0, value)
        self.checked(self.write(self.handle, self.value))
        self.last = value

    def close(self):
        try:
            if self.handle:
                if self.created: self.checked(self.remove(self.handle, self.identity))
                elif self.saved is not None: self.set(self.saved)
        finally:
            if self.handle:
                self.ctl_close(self.handle)
                self.handle = ctypes.c_void_p()
            for free, storage in reversed(self.frees): free(storage)
            self.frees.clear()


class SessionVolume:
    """One app session's hardware Phones and optional ALSA-default Master."""
    def __init__(self, profile, adc, run_dir='/run'):
        if profile not in ('alsa', 'native'):
            raise ValueError('Unsupported shared volume profile')
        self.profile, self.adc = profile, adc
        self.master = self.phones = self.directory = None
        self.raw = {}; self.master_raw = None
        self.next_status = 0; self.last_status = None
        try:
            self.directory = tempfile.TemporaryDirectory(prefix='gr2-launcher-volume-', dir=run_dir)
            if profile == 'alsa': self.master = SoftMaster()
            self.phones = PhonesMixer()
            self.prime()
            print('gr2-launcher: shared volume ready: '+json.dumps(self.status()), flush=True)
        except BaseException:
            self.close()
            raise

    def sample(self, sample):
        if sample is None: return
        channel, raw = sample
        if channel == 3:
            self.raw['phones'] = raw
            self.phones.update(raw)
        elif channel == 4:
            self.raw['master'] = raw
            if self.master and (self.master_raw is None or abs(raw-self.master_raw) >= 128 or raw in (0,65535)):
                self.master_raw = raw
                self.master.set(master_level(raw))

    def prime(self):
        deadline = time.monotonic()+1
        while len(self.raw) < 2:
            if time.monotonic() > deadline:
                raise RuntimeError('No initial volume-knob samples; refusing playback')
            self.sample(self.adc.read())
            time.sleep(.001)
        self.tick(time.monotonic())

    def environment(self, env):
        if self.master:
            return alsa_environment(self.directory.name, env)
        return dict(env, GR2_LAUNCHER_PHONES_OWNER='supervisor')

    def status(self):
        return dict(profile=self.profile, raw=dict(self.raw),
                    master_level=self.master.last if self.master else None,
                    phones_level=self.phones.last, phones_target=self.phones.target)

    def tick(self, now):
        self.phones.tick(now)
        if now < self.next_status: return
        state = self.status()
        if state != self.last_status:
            path = Path(self.directory.name)/'state.json'
            temporary = path.with_suffix('.tmp')
            temporary.write_text(json.dumps(state)+'\n')
            os.replace(temporary,path)
            self.last_status = state
        self.next_status = now+.25

    def close(self):
        try:
            if self.phones:
                phones,self.phones=self.phones,None
                phones.close()
        finally:
            try:
                if self.master:
                    master,self.master=self.master,None
                    master.close()
            finally:
                if self.directory:
                    directory,self.directory=self.directory,None
                    directory.cleanup()
