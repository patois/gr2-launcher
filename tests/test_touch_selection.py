"""Explicit touchscreen selection must not silently open another device."""
from pathlib import Path
import unittest
from unittest.mock import patch
from gr2launcher.touch import Touch

class TouchSelectionTests(unittest.TestCase):
 def test_disabled_touch_never_scans_inputs(self):
  with patch.object(Path,'glob',side_effect=AssertionError('unexpected input scan')):
   touch=Touch(device='off');self.assertEqual(touch.poll(),[]);touch.close()
 def test_explicit_missing_touch_fails_instead_of_selecting_another(self):
  with patch.object(Path,'glob',return_value=iter([])):
   with self.assertRaisesRegex(RuntimeError,'Selected touchscreen is unavailable'):Touch(device='/dev/input/event3')

if __name__=='__main__':unittest.main()
