import json
from pathlib import Path
import tempfile
import unittest
from gr2launcher.touch import MultiContacts
from gr2launcher.discovery import read_manifest


class MultitouchTests(unittest.TestCase):
    def mapper(self): return MultiContacts(True, [(0, 1023), (0, 599)], 0)

    def contact(self, mapper, slot, identity, x=100, y=500):
        for code, value in [(47, slot), (57, identity), (53, x), (54, y)]:
            mapper.feed(3, code, value)

    def test_chord_move_and_release_are_independent(self):
        m = self.mapper(); self.contact(m, 0, 11); self.contact(m, 1, 22, 400)
        self.assertEqual(m.feed(0,0,0), [('down',11,100,500), ('down',22,400,500)])
        m.feed(3,47,0); m.feed(3,53,150)
        self.assertEqual(m.feed(0,0,0), [('move',11,150,500)])
        m.feed(3,57,-1)
        self.assertEqual(m.feed(0,0,0), [('up',11,150,500)])
        m.feed(3,47,1); m.feed(3,53,450)
        self.assertEqual(m.feed(0,0,0), [('move',22,450,500)])

    def test_slot_reuse_ends_old_tracking_identity(self):
        m = self.mapper(); self.contact(m,0,11); m.feed(0,0,0)
        self.contact(m,0,33,500)
        self.assertEqual(m.feed(0,0,0), [('up',11,100,500), ('down',33,500,500)])

    def test_overflow_cancels_all_contacts_and_blocks_until_release(self):
        m = self.mapper(); self.contact(m,0,11); self.contact(m,1,22,400); m.feed(0,0,0)
        self.assertEqual(m.feed(0,3,0), [('cancel',11,100,500), ('cancel',22,400,500)])
        m.feed(0,0,0); self.contact(m,0,33)
        self.assertEqual(m.feed(0,0,0), [])
        m.feed(3,57,-1); m.feed(0,0,0); self.contact(m,0,44)
        self.assertEqual(m.feed(0,0,0), [('down',44,100,500)])

    def test_opt_in_is_boolean_and_requires_the_event_feed(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name); path=root/'gr2-app.json'
            data=dict(id='piano',name='Piano',command=['/bin/sh'],boot_compatible=True)
            path.write_text(json.dumps(data)); self.assertFalse(read_manifest(root,'Test').input_multitouch)
            data['input_multitouch']=True; path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):read_manifest(root,'Test')
            data['input_events']=True; path.write_text(json.dumps(data))
            self.assertTrue(read_manifest(root,'Test').input_multitouch)
            data['input_multitouch']=1; path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):read_manifest(root,'Test')

if __name__ == '__main__':unittest.main()
