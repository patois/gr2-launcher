"""Shared gain routing, ownership and cleanup without real ALSA hardware."""
import ctypes
import errno
import os
import shutil
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from gr2launcher import volume

class FakeALSA:
    def __init__(self, exists=False, user=True):
        self.exists, self.user = exists, user
        self.level, self.pending = 187, 187
        self.tlv = exists
        self.calls = []
        self.allocations = 10

    def __getattr__(self, name):
        def call(*args):
            self.calls.append(name)
            if name.endswith('_malloc') or name == 'snd_ctl_open':
                self.allocations += 1
                args[0]._obj.value = self.allocations
            elif name == 'snd_ctl_elem_info': return 0 if self.exists else -errno.ENOENT
            elif name == 'snd_ctl_elem_add_integer': self.exists = True
            elif name == 'snd_ctl_elem_tlv_write': self.tlv = True
            elif name == 'snd_ctl_elem_tlv_read':
                for index, value in enumerate((1, 8, ctypes.c_uint(-8000).value, 8000//255)):
                    args[2][index] = value
            elif name == 'snd_ctl_elem_info_is_user': return int(self.user)
            elif name == 'snd_ctl_elem_info_get_type': return 2
            elif name == 'snd_ctl_elem_info_get_count': return 1
            elif name == 'snd_ctl_elem_info_get_max': return 255
            elif name == 'snd_ctl_elem_info_get_min': return 0
            elif name == 'snd_ctl_elem_info_is_tlv_readable': return int(self.tlv)
            elif name == 'snd_ctl_elem_value_get_integer': return self.level
            elif name == 'snd_ctl_elem_value_set_integer': self.pending = args[2]
            elif name == 'snd_ctl_elem_write': self.level = self.pending
            elif name == 'snd_ctl_elem_remove': self.exists = False
            return 0
        return call


class VolumeTests(unittest.TestCase):
    def test_master_curve_mute_endpoints_and_monotonicity(self):
        self.assertEqual(volume.master_level(0), 0)
        self.assertEqual(volume.master_level(65535), 255)
        self.assertEqual(volume.master_level(-1), 0)
        self.assertEqual(volume.master_level(99999), 255)
        values = [volume.master_level(raw) for raw in range(0, 65536, 256)]
        self.assertEqual(values, sorted(values))
        # Half travel: cubic gain 1/8, about -18 dB on the -80..0 dB scale.
        self.assertAlmostEqual(volume.master_level(32768), 197, delta=1)

    def test_local_alsa_config_does_not_change_parent_environment(self):
        with tempfile.TemporaryDirectory() as temporary:
            env = {'ALSA_CARD': 'audioinjectorpi', 'EXISTING': 'keep'}
            child = volume.alsa_environment(temporary, env)
            self.assertNotIn('ALSA_CONFIG_PATH', env)
            config = Path(child['ALSA_CONFIG_PATH']).read_text()
            self.assertIn('type softvol', config)
            self.assertIn('!@hooks []', config)
            self.assertIn('count 1', config)
            self.assertIn('min_dB -80.0', config)
            self.assertEqual(child['EXISTING'], 'keep')

    @unittest.skipUnless(sys.platform.startswith('linux') and shutil.which('aplay'), 'Linux ALSA null PCM integration')
    def test_private_default_survives_deferred_system_override(self):
        # No hardware: replace our gain slave with null, and simulate a system
        # hook trying to replace default with a deliberately invalid plugin.
        with tempfile.TemporaryDirectory() as name:
            root=Path(name)
            override=root/'system.conf'
            override.write_text('pcm.!default { type gr2_nonexistent_plugin }\n')
            base=root/'base.conf'
            base.write_text('</usr/share/alsa/alsa.conf>\n!@hooks [{func load files ["'+str(override)+'"] errors false}]\n')
            env=volume.alsa_environment(root,os.environ)
            config=Path(env['ALSA_CONFIG_PATH'])
            text=config.read_text().replace('</usr/share/alsa/alsa.conf>','<'+str(base)+'>')
            config.write_text(text+'\npcm.!gr2_launcher_gain {type null}\n')
            result=subprocess.run(['aplay','-q','-Ddefault','-t','raw','-f','S16_LE','-c','2','-r','48000'],
                                  input=b'\0'*1920,env=env,capture_output=True,timeout=5)
            self.assertEqual(result.returncode,0,result.stderr.decode())
            # Removing the guard must reproduce the real failure, proving that
            # this test exercises deferred loading rather than a string check.
            config.write_text(config.read_text().replace('!@hooks []',''))
            failed=subprocess.run(['aplay','-q','-Ddefault','-t','raw','-f','S16_LE','-c','2','-r','48000'],
                                  input=b'\0'*1920,env=env,capture_output=True,timeout=5)
            self.assertNotEqual(failed.returncode,0)
            self.assertIn(b'gr2_nonexistent_plugin',failed.stderr)

    def test_created_control_is_muted_before_playback_and_removed_on_close(self):
        alsa = FakeALSA()
        with patch.object(volume.ctypes, 'CDLL', return_value=alsa):
            control = volume.SoftMaster()
            self.assertEqual(alsa.level, 0)
            self.assertTrue(alsa.tlv)
            control.set(120)
            self.assertEqual(alsa.level, 120)
            control.close(); control.close()
        self.assertFalse(alsa.exists)
        self.assertEqual(alsa.calls.count('snd_ctl_elem_remove'), 1)
        self.assertEqual(alsa.calls.count('snd_ctl_close'), 1)

    def test_existing_control_is_restored_and_hardware_collision_refused(self):
        alsa = FakeALSA(exists=True)
        with patch.object(volume.ctypes, 'CDLL', return_value=alsa):
            control = volume.SoftMaster()
            control.set(20); control.close()
        self.assertEqual(alsa.level, 187)
        self.assertTrue(alsa.exists)
        alsa = FakeALSA(exists=True, user=False)
        with patch.object(volume.ctypes, 'CDLL', return_value=alsa):
            with self.assertRaisesRegex(RuntimeError, 'Conflicting'):
                volume.SoftMaster()
        self.assertEqual(alsa.level, 187)
        self.assertNotIn('snd_ctl_elem_remove', alsa.calls)

    def test_failed_control_initialization_removes_only_created_control(self):
        alsa = FakeALSA()
        original = alsa.__getattr__
        def get(name):
            if name == 'snd_ctl_elem_tlv_write': return lambda *args: -errno.EIO
            return original(name)
        class Broken:
            def __getattr__(self, name): return get(name)
        with patch.object(volume.ctypes, 'CDLL', return_value=Broken()):
            with self.assertRaises(OSError): volume.SoftMaster()
        self.assertFalse(alsa.exists)
        self.assertEqual(alsa.calls.count('snd_ctl_close'), 1)


class FakeMaster:
    last=None
    def set(self,value):self.last=value
    def close(self):self.closed=True

class FakePhones:
    last=target=None
    def update(self,value):self.last=self.target=value
    def tick(self,now):pass
    def close(self):self.closed=True

class ADC:
    def __init__(self):self.index=0
    def read(self):
        self.index+=1
        return (3,30000) if self.index%2 else (4,32768)


class SessionTests(unittest.TestCase):
    @patch.object(volume,'PhonesMixer',FakePhones)
    @patch.object(volume,'SoftMaster',FakeMaster)
    def test_alsa_stage_is_primed_and_environment_is_local(self):
        with tempfile.TemporaryDirectory() as run_dir:
            session=volume.SessionVolume('alsa',ADC(),run_dir)
            master,phones=session.master,session.phones
            self.assertEqual(master.last,volume.master_level(32768))
            env=session.environment({'EXISTING':'keep'})
            directory=Path(session.directory.name)
            self.assertIn('GR2 Launcher Master',Path(env['ALSA_CONFIG_PATH']).read_text())
            self.assertEqual(env['SDL_AUDIO_ALSA_DEFAULT_DEVICE'],'default')
            session.sample((2,0));self.assertEqual(master.last,volume.master_level(32768))
            session.sample((4,32800));self.assertEqual(session.master_raw,32768)
            session.sample((3,10000));self.assertEqual(phones.last,10000)
            session.sample((4,0));self.assertEqual(master.last,0)
            session.close();session.close()
            self.assertTrue(master.closed);self.assertTrue(phones.closed)
            self.assertFalse(directory.exists())

    @patch.object(volume,'PhonesMixer',FakePhones)
    @patch.object(volume,'SoftMaster')
    def test_native_master_is_not_attenuated_twice(self,master):
        with tempfile.TemporaryDirectory() as run_dir:
            session=volume.SessionVolume('native',ADC(),run_dir)
            master.assert_not_called()
            env=session.environment({'EXISTING':'keep'})
            self.assertNotIn('ALSA_CONFIG_PATH',env)
            self.assertEqual(env['GR2_LAUNCHER_PHONES_OWNER'],'supervisor')
            session.close()

    @patch.object(volume,'PhonesMixer',FakePhones)
    @patch.object(volume,'SoftMaster',FakeMaster)
    def test_failed_prime_restores_every_resource(self):
        class Empty:
            def read(self):return None
        with tempfile.TemporaryDirectory() as run_dir:
            with patch.object(volume.time,'monotonic',side_effect=(0,2)):
                with self.assertRaises(RuntimeError):volume.SessionVolume('alsa',Empty(),run_dir)
            self.assertFalse(list(Path(run_dir).iterdir()))
