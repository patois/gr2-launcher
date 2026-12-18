"""GR-2 panel transport, adapted from the local ScummVM hardware reference.

Source: scummvm-gr2/hardware/gr2_hardware.py (PanelSPI, bit maps, quadrature).
No runtime dependency on that project. No ADC, mixer or power-button map in the input decoder.
"""
import ctypes
import fcntl
import mmap
import math
import os
import struct
from pathlib import Path
import time

# Vendor 1.8.4 panel output: logical LED word is complemented and sent big endian.
LED_BITS={'WIN':8,'FIL':9,'MIX':10,'ENV':11,'MOD':12,'EFX':13,'PEQ':14,'MAC':15,
          'SHIFT':3,'REC':4,'PLAY':5,'PRESET':6,'SETTINGS':7,'OP_PUSH':1}

class PanelLEDs:
    """Merge named partial updates; one group cannot clear another group."""
    def __init__(self):self.word=0;self.fade=None
    def update(self,values):
        if not isinstance(values,dict):return
        self.fade=None
        for name,value in values.items():
            if name in LED_BITS and type(value) is bool:
                mask=1<<LED_BITS[name]
                self.word=(self.word|mask) if value else (self.word&~mask)
    def set_levels(self,values):
        if not isinstance(values,dict) or any(name not in LED_BITS or type(level) not in (int,float) or not math.isfinite(level) or not 0<=level<=1 for name,level in values.items()):
            raise ValueError('Invalid LED fade levels')
        # Publish one snapshot. Only the sampling thread advances the density
        # accumulators; replacing an envelope must retain fractional travel.
        previous=self.fade
        self.fade=(dict(values),previous[1] if previous is not None else {})
    def set_envelope(self,envelope):
        # Internal launcher envelope, evaluated by the sole SPI sampling owner.
        # It must be bounded and non-blocking; never supplied by application IPC.
        self.fade=(envelope,{})
    def wire(self):
        state=self.fade;word=self.word
        if state is not None:
            levels,errors=state;word=0
            if callable(levels):levels=levels(time.monotonic())
            # Independent pulse-density modulation at the panel sample rate.
            # The shared hardware brightness remains at its configured value.
            for name,level in levels.items():
                value=errors.get(name,0.)+level
                if value>=1:word|=1<<LED_BITS[name];value-=1
                errors[name]=value
        return ((~word)&((1<<64)-1)).to_bytes(8,'big')
    def clear(self):self.word=0;self.fade=None

class PanelSPI:
    def __init__(self):
        self.fd = self.mem = self.regs = None
        self.saved = []
        self.old_mode = self.old_level = None
        self.leds=PanelLEDs()
        try:
            self.fd = os.open("/dev/spidev0.1", os.O_RDWR | os.O_CLOEXEC)
            for read_req, write_req, value in ((0x80046b05, 0x40046b05, struct.pack("=I", 0)),
                                               (0x80016b03, 0x40016b03, b"\x08"),
                                               (0x80046b04, 0x40046b04, struct.pack("=I", 8000000))):
                previous = bytearray(len(value))
                fcntl.ioctl(self.fd, read_req, previous, True)
                self.saved.append((write_req, bytes(previous)))
                fcntl.ioctl(self.fd, write_req, value)
            fd = os.open("/dev/gpiomem", os.O_RDWR | os.O_SYNC | os.O_CLOEXEC)
            try: self.mem = mmap.mmap(fd, 4096, flags=mmap.MAP_SHARED, prot=mmap.PROT_READ | mmap.PROT_WRITE)
            finally: os.close(fd)
            self.regs = (ctypes.c_uint32 * 1024).from_buffer(self.mem)
            self.old_mode = (self.regs[0] >> 24) & 7
            self.old_level = bool(self.regs[13] & (1 << 8))
            # Only GPIO8's function changes. Other pins retain their settings.
            self.regs[7] = 1 << 8
            self.regs[0] = (self.regs[0] & ~(7 << 24)) | (1 << 24)
            self.tx = ctypes.create_string_buffer(b"\xff" * 8, 8)
            self.rx = ctypes.create_string_buffer(8)
            self.transfer = bytearray(struct.pack("=QQIIHBBBBBB", ctypes.addressof(self.tx),
                                        ctypes.addressof(self.rx), 8, 8000000,
                                        0, 8, 0, 0, 0, 0, 0))
        except BaseException:
            self.close()
            raise

    def read(self):
        self.tx.raw=self.leds.wire()
        self.regs[10] = 1 << 8
        time.sleep(0.000001)
        self.regs[7] = 1 << 8
        count = fcntl.ioctl(self.fd, 0x40206b00, self.transfer)
        if count != 8: raise OSError(f"Short panel SPI transfer: {count}")
        return int.from_bytes(self.rx.raw, "little")

    def close(self):
        try:
            if self.regs is not None and self.old_mode is not None:
                self.regs[7 if self.old_level else 10] = 1 << 8
                self.regs[0] = (self.regs[0] & ~(7 << 24)) | (self.old_mode << 24)
        finally:
            self.regs = None
            if self.mem is not None:
                self.mem.close()
                self.mem = None
            if self.fd is not None:
                try:
                    for request, value in reversed(self.saved): fcntl.ioctl(self.fd, request, value)
                finally:
                    os.close(self.fd)
                    self.fd = None


BUTTON_BITS = {"SETTINGS": 0, "PRESET": 1, "PLAY": 2, "REC": 3,
               "SHIFT": 4, "OP_PUSH": 7, "PEQ": 24, "MAC": 25,
               "EFX": 32, "MOD": 39, "MIX": 40, "ENV": 41,
               "WIN": 46, "FIL": 47}

ENCODER_BITS = {"TOP1": (45, 44), "TOP2": (43, 42), "TOP3": (37, 36),
                "TOP4": (35, 34), "TOP5": (27, 26), "OP": (5, 6),
                "RIGHT1": (23, 22), "RIGHT3": (21, 20), "RIGHT5": (15, 14),
                "RIGHT7": (13, 12), "RIGHT2": (17, 16), "RIGHT4": (19, 18),
                "RIGHT6": (9, 8), "RIGHT8": (11, 10)}

class Quadrature:
    # Positive is 00 -> 01 -> 11 -> 10 -> 00 in the complemented panel word.
    DELTAS = {(0, 1): 1, (1, 3): 1, (3, 2): 1, (2, 0): 1,
              (1, 0): -1, (3, 1): -1, (2, 3): -1, (0, 2): -1}

    def __init__(self, state, transitions):
        self.previous = state
        self.accumulated = 0
        self.transitions = transitions

    def update(self, state):
        if state == self.previous:
            return 0
        delta = self.DELTAS.get((self.previous, state))
        self.previous = state
        if delta is None:
            self.accumulated = 0
            return 0
        self.accumulated += delta
        if abs(self.accumulated) >= self.transitions:
            step = 1 if self.accumulated > 0 else -1
            self.accumulated -= step * self.transitions
            return step
        return 0


def vendor_running():
    for path in Path('/proc').glob('[0-9]*/comm'):
        try:
            if path.read_text().strip()=='ursengine':return True
        except OSError:pass
    return False


class Reader:
    def __init__(self, platform):
        self.lock=self.panel=None
        self.platform=platform
        self.last_wire=(1<<64)-1
        try:
            if vendor_running():raise RuntimeError('Stock engine still owns the hardware')
            self.lock=open('/run/lock/gr2-panel.lock','a')
            fcntl.flock(self.lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if platform=='hardware':
                paths=[Path('/proc/device-tree/model'),Path('/sys/firmware/devicetree/base/model')]
                model=next((p.read_text().rstrip('\0\n') for p in paths if p.exists()),'')
                if 'Compute Module 4' not in model and 'Raspberry Pi 4 Model B' not in model:
                    raise RuntimeError('Unrecognized CM4/Pi4 hardware; refusing panel access')
                targets={'/dev/spidev0.1','/dev/gpiomem'}
                for process in Path('/proc').glob('[0-9]*'):
                    if process.name==str(os.getpid()):continue
                    for fd in (process/'fd').glob('*'):
                        try:
                            if os.readlink(fd) in targets:
                                raise RuntimeError('Panel already open by process '+process.name)
                        except OSError:pass
                self.panel=PanelSPI()
            else:raise ValueError('Unknown platform')
        except BaseException:
            self.close()
            raise

    def set_leds(self,values):
        if self.panel:self.panel.leds.update(values)
    def set_led_levels(self,values):
        if self.panel:self.panel.leds.set_levels(values)
    def set_led_envelope(self,envelope):
        if self.panel:self.panel.leds.set_envelope(envelope)
    def clear_leds(self):
        if self.panel:self.panel.leds.clear()
    def read(self):
        if self.panel is None:raise RuntimeError("Panel reader is closed")
        return self.panel.read()

    def close(self):
        try:
            if self.panel:
                self.panel.leds.clear()
                try:self.panel.read()
                except OSError:pass
                self.panel.close();self.panel=None
        finally:
            if self.lock:self.lock.close();self.lock=None


class Decoder:
    def __init__(self, wire, now, recovery_seconds=3):
        word=~wire & ((1<<64)-1)
        self.raw={n:bool(word&(1<<b)) for n,b in BUTTON_BITS.items()}
        self.stable=dict(self.raw)
        self.changed={n:now for n in self.raw}
        self.armed={n:not down for n,down in self.raw.items()}
        self.encoders={n:Quadrature(self.phase(word,bits),4) for n,bits in ENCODER_BITS.items()}
        self.recovery_since=None
        self.recovery_seconds=recovery_seconds
        self.recovered=False
        self.combo_used=False
        self.recovery_target=None

    @staticmethod
    def phase(word,bits):return ((word>>bits[0])&1)*2+((word>>bits[1])&1)

    def poll(self,wire,now):
        word=~wire & ((1<<64)-1)
        events=[]
        for name,bit in BUTTON_BITS.items():
            down=bool(word&(1<<bit))
            if down!=self.raw[name]:self.raw[name]=down;self.changed[name]=now
            if down!=self.stable[name] and now-self.changed[name]>=.015:
                self.stable[name]=down
                if not down:
                    was_armed=self.armed[name]
                    self.armed[name]=True
                    if was_armed and not (self.combo_used and name in ('PLAY','PRESET')):
                        events.append(('button',name,False))
                elif self.armed[name]:events.append(('button',name,True))
        combo=all(self.stable[n] and self.armed[n] for n in ('PLAY','PRESET'))
        if combo:
            self.combo_used=True
            target='stock' if self.stable['SHIFT'] and self.armed['SHIFT'] else 'launcher'
            if target!=self.recovery_target:
                self.recovery_target=target;self.recovery_since=now
            if self.recovery_since is None:self.recovery_since=now
            if not self.recovered and now-self.recovery_since>=self.recovery_seconds:
                self.recovered=True;events.append(('recovery',self.recovery_target,None))
        else:self.recovery_since=None;self.recovery_target=None
        if not any(self.stable[n] for n in ('PLAY','PRESET')):
            self.combo_used=False
            self.recovered=False
        for name,decoder in self.encoders.items():
            delta=decoder.update(self.phase(word,ENCODER_BITS[name]))
            if delta:events.append(('turn',name,delta))
        return events


class _I2CMessage(ctypes.Structure):
    _fields_ = [('address', ctypes.c_uint16), ('flags', ctypes.c_uint16),
                ('length', ctypes.c_uint16), ('buffer', ctypes.c_void_p)]


class _I2CTransfer(ctypes.Structure):
    _fields_ = [('messages', ctypes.POINTER(_I2CMessage)),
                ('count', ctypes.c_uint32)]


class PanelADC:
    """TLA2528 at 0x10: vendor-format 16-bit averages plus channel tag.

    Snapshot only the registers we change. No reset or ADC GPIO writes.
    The vendor engine must be stopped before opening this interface.
    """
    def __init__(self):
        self.fd = os.open("/dev/i2c-1", os.O_RDWR | os.O_CLOEXEC)
        self.saved = {}
        try:
            fcntl.ioctl(self.fd, 0x703, 0x10)  # I2C_SLAVE (no force)
            for reg in (0x10, 0x03, 0x02, 0x12):
                self.saved[reg] = self.read_register(reg)
            self.write(bytes((0x20, 0x10, 0x11)))  # stop sequencer
            for reg, value in ((3, 6), (2, (self.saved[2] & ~0x30) | 0x10),
                               (0x12, 0x1f), (0x10, 0x11)):
                self.write(bytes((0x08, reg, value)))
            time.sleep(0.002)
        except BaseException:
            self.close()
            raise

    def read_register(self, register):
        # Keep opcode/address and response in one I2C_RDWR transaction. Separate
        # write/read syscalls intermittently return conversion data on the GR-2,
        # corrupting the snapshot that close() would restore. A repeated START
        # avoids that gap; see TLA2528 datasheet section 7.5.1.1.
        command = ctypes.create_string_buffer(bytes((0x10, register)))
        response = ctypes.create_string_buffer(1)
        messages = (_I2CMessage * 2)(
            _I2CMessage(0x10, 0, 2, ctypes.addressof(command)),
            _I2CMessage(0x10, 1, 1, ctypes.addressof(response)))
        transfer = _I2CTransfer(messages, 2)
        if fcntl.ioctl(self.fd, 0x707, transfer) != 2:
            raise OSError("Short ADC register transaction")
        return response.raw[0]

    def write(self, data):
        if os.write(self.fd, data) != len(data): raise OSError("Short ADC write")

    def read(self):
        data = os.read(self.fd, 3)
        if len(data) != 3: raise OSError("Short ADC sample")
        channel = data[2] >> 4
        if channel <= 4:
            return channel, 65535 - int.from_bytes(data[:2], "big")
        return None

    def close(self):
        if self.fd is not None:
            try:
                if len(self.saved) == 4:
                    self.write(bytes((0x20, 0x10, 0x11)))
                    for reg in (3, 2, 0x12, 0x10):
                        self.write(bytes((0x08, reg, self.saved[reg])))
            finally:
                os.close(self.fd)
                self.fd = None
