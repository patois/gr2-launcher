"""ADC transactions preserve register state across successive app sessions."""
import ctypes
import unittest
from unittest.mock import patch
from gr2launcher import hardware


class ADCTests(unittest.TestCase):
    def run_bus(self, fail_register=None, short=False):
        registers = {0x10: 0x11, 3: 6, 2: 0x10, 0x12: 0x1f}
        original = dict(registers)
        transactions = []
        def ioctl(fd, request, argument):
            if request == 0x703:
                return 0
            self.assertEqual(request, 0x707)
            self.assertEqual(argument.count, 2)
            command, response = argument.messages[0], argument.messages[1]
            self.assertEqual((command.address, command.flags, command.length), (16, 0, 2))
            self.assertEqual((response.address, response.flags, response.length), (16, 1, 1))
            opcode, register = ctypes.string_at(command.buffer, 2)
            self.assertEqual(opcode, 16)
            transactions.append(register)
            if register == fail_register:
                raise OSError('register bus failure')
            ctypes.memmove(response.buffer, bytes([registers[register]]), 1)
            return 1 if short else 2
        def write(fd, data):
            opcode, register, value = data
            if opcode == 8: registers[register] = value
            elif opcode == 32: registers[register] &= ~value
            else: self.fail('unexpected register write')
            return len(data)
        return registers, original, transactions, ioctl, write

    def test_repeated_sessions_restore_snapshot_and_decode_conversion(self):
        registers, original, transactions, ioctl, write = self.run_bus()
        with patch.object(hardware.os, 'open', return_value=42), \
             patch.object(hardware.os, 'close') as close, \
             patch.object(hardware.fcntl, 'ioctl', side_effect=ioctl), \
             patch.object(hardware.os, 'write', side_effect=write), \
             patch.object(hardware.os, 'read', return_value=b'\x12\x34\x30') as read, \
             patch.object(hardware.time, 'sleep'):
            for _ in range(3):
                adc = hardware.PanelADC()
                self.assertEqual(adc.saved, original)
                read.assert_not_called()  # register reads must not use a separate syscall
                self.assertEqual(adc.read(), (3, 65535 - 0x1234))
                read.reset_mock()
                adc.close()
                self.assertEqual(registers, original)
            self.assertEqual(close.call_count, 3)
        self.assertEqual(transactions, [16, 3, 2, 18] * 3)

    def test_failed_or_short_snapshot_closes_without_altering_registers(self):
        for options in ({'fail_register': 2}, {'short': True}):
            registers, original, _, ioctl, write = self.run_bus(**options)
            with self.subTest(options=options), \
                 patch.object(hardware.os, 'open', return_value=42), \
                 patch.object(hardware.os, 'close') as close, \
                 patch.object(hardware.fcntl, 'ioctl', side_effect=ioctl), \
                 patch.object(hardware.os, 'write', side_effect=write) as writes:
                with self.assertRaises(OSError): hardware.PanelADC()
                self.assertEqual(registers, original)
                writes.assert_not_called()
                close.assert_called_once_with(42)
