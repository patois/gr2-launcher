import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from gr2launcher.discovery import App
from gr2launcher.favourites import Favourites
from gr2launcher.ui import Menu


class FavouritesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/'favourites.json'

    def test_persistence_removal_and_source_independence(self):
        preferences = Favourites(self.path)
        self.assertTrue(preferences.toggle('demo'))
        self.assertEqual(Favourites(self.path).ids, {'demo'})
        self.assertEqual(preferences.catalog([]), [])
        for source in ('USB', 'Internal'):
            app = App('demo', 'Demo', '', source, self.path.parent,
                      ['/bin/true'], {}, self.path.parent)
            self.assertTrue(preferences.catalog([app])[0]['favourite'])
        self.assertTrue(preferences.toggle('demo'))
        self.assertEqual(Favourites(self.path).ids, set())

    def test_failed_save_keeps_previous_preferences_and_cleans_temporary(self):
        preferences = Favourites(self.path)
        preferences.toggle('first')
        with patch('gr2launcher.favourites.os.replace', side_effect=OSError('read only')):
            self.assertFalse(preferences.toggle('second'))
        self.assertEqual(preferences.ids, {'first'})
        self.assertEqual(Favourites(self.path).ids, {'first'})
        self.assertIn('SAVE', preferences.error)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_bad_preferences_do_not_prevent_menu_start(self):
        for content in ('{', '{}', '[1]', '["stock"]', '["../bad"]', ' '*65537):
            with self.subTest(content=content[:20]):
                self.path.write_text(content)
                preferences = Favourites(self.path)
                self.assertEqual(preferences.ids, set())
                self.assertIn('READ', preferences.error)
        self.path.write_text(json.dumps(['demo', 'demo']))
        self.assertEqual(Favourites(self.path).ids, {'demo'})


    def test_draft_changes_are_saved_only_when_explicitly_confirmed(self):
        preferences=Favourites(self.path);preferences.toggle('first')
        original=self.path.read_bytes();draft=preferences.draft()
        draft.toggle('second');draft.order=['second','first']
        self.assertEqual(self.path.read_bytes(),original)
        self.assertEqual(preferences.ids,{'first'});self.assertEqual(preferences.order,[])
        self.assertTrue(preferences.save(draft.ids,draft.order))
        self.assertEqual(Favourites(self.path).ids,{'first','second'})
        self.assertEqual(Favourites(self.path).order,['second','first'])

    def test_confirm_failure_leaves_the_saved_preferences_unchanged(self):
        preferences=Favourites(self.path);preferences.toggle('first')
        original=self.path.read_bytes();draft=preferences.draft();draft.toggle('second')
        with patch('gr2launcher.favourites.os.replace',side_effect=OSError('read only')):
            self.assertFalse(preferences.save(draft.ids,draft.order))
        self.assertEqual(self.path.read_bytes(),original)
        self.assertEqual(draft.ids,{'first','second'})


class FavouriteMenuTests(unittest.TestCase):
    def apps(self):
        return [dict(id=str(i),name='App '+str(i),source='Test') for i in range(10)]

    def test_favourites_first_preserving_group_order_selection_and_pagination(self):
        apps = self.apps()
        menu = Menu(apps)
        menu.selected = '8'
        apps[8]['favourite'] = apps[3]['favourite'] = True
        menu.update(apps)
        self.assertEqual(menu.ids(), ['stock','3','8','0','1','2','4','5','6','7','9','tools'])
        self.assertEqual(menu.selected, '8')
        self.assertEqual([app['id'] for app,_ in menu.cards()], ['3','8','0','1'])
        apps[8]['favourite'] = False
        menu.update(apps)
        self.assertEqual(menu.selected, '8')
        self.assertEqual([app['id'] for app,_ in menu.cards()], ['8','9'])

    def test_checkbox_cancels_countdown_without_launching_or_selecting(self):
        menu = Menu(self.apps(),8)
        self.assertEqual(menu.tap(470,250), {'type':'favourite','id':'0'})
        self.assertIsNone(menu.deadline)
        self.assertEqual(menu.selected, 'stock')
        menu.selected = '0'
        self.assertEqual(menu.tap(470,250), {'type':'favourite','id':'0'})
        self.assertEqual(menu.tap(80,260), '0')
        self.assertEqual(menu.tap(900,540), '0')

    def test_keyboard_action_ignores_synth_and_tools_and_rotation_matches_cards(self):
        menu = Menu(self.apps())
        self.assertIsNone(menu.favourite())
        menu.selected = 'tools'
        self.assertIsNone(menu.favourite())
        menu.selected = '0'
        self.assertEqual(menu.favourite(), {'type':'favourite','id':'0'})
        menu.rotation = 180
        self.assertEqual(menu.tap(1023-470,599-250), {'type':'favourite','id':'0'})


    def test_unstarring_selected_app_keeps_the_current_page(self):
        apps=self.apps()
        for app in apps:app['favourite']=True
        menu=Menu(apps);menu.selected='0'
        self.assertEqual(menu.favourite(),dict(type='favourite',id='0'))
        apps[0]['favourite']=False;menu.update(apps)
        self.assertEqual(menu.page(),0)
        self.assertEqual([app['id'] for app,_ in menu.cards()],['1','2','3','4'])
        self.assertEqual(menu.selected,'1')
        menu.move(1);self.assertEqual(menu.selected,'2')

    def test_starring_on_later_page_keeps_page_and_tracks_down_identity(self):
        apps=self.apps();menu=Menu(apps);menu.selected='4'
        menu.contact('down',470,250)
        # A catalog reorder between press and release must not toggle another app.
        menu.update(apps[1:]+apps[:1])
        self.assertEqual(menu.contact('up',470,250),dict(type='favourite',id='4'))
        apps[4]['favourite']=True;menu.update(apps)
        self.assertEqual(menu.page(),1)
        self.assertEqual([app['id'] for app,_ in menu.cards()],['3','5','6','7'])


if __name__ == '__main__':
    unittest.main()
