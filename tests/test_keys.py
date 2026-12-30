"""The Keys tab: the drawn keyboard, choosing what a key does, and the layout that is saved."""

import json
import unittest

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import support
from support import AppTestCase, hover, idle, keys, mouse, pump, unhover


def forget_layout():
    support._isolated_settings().remove(keys.SETTINGS_KEY)


class SavedLayoutTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(forget_layout)

    def store(self, text):
        support._isolated_settings().setValue(keys.SETTINGS_KEY, text)

    def test_a_layout_comes_back_as_it_was_saved(self):
        mine = {**keys.DEFAULT_BINDINGS, "G": "mirror"}
        keys.save(mine)
        self.assertEqual(keys.load(), mine)

    def test_an_unreadable_layout_gives_the_defaults(self):
        for text in ("", "{not json", "[1, 2]"):
            with self.subTest(text):
                self.store(text)
                self.assertEqual(keys.load(), keys.DEFAULT_BINDINGS)

    def test_actions_that_no_longer_exist_are_dropped(self):
        self.store(json.dumps({"G": "an_old_action", "H": "mirror"}))
        got = keys.load()
        self.assertNotIn("G", got)
        self.assertEqual(got["H"], "mirror")

    def test_a_newer_action_takes_its_key_only_when_it_is_free(self):
        self.store(json.dumps({"O": "mirror"}))           # saved before "border" (O) and "original" (T) existed
        got = keys.load()
        self.assertEqual(got["O"], "mirror", "an update took a key you had bound")
        self.assertNotIn("border", got.values())
        self.assertEqual(got["T"], "original")
        self.assertNotIn("X", got, "an old action you had taken off its key came back")

    def test_every_default_key_has_an_action(self):
        self.assertLessEqual(set(keys.DEFAULT_BINDINGS.values()), set(keys.ACTION_BY_ID))

    def test_key_names(self):
        self.assertEqual(keys.key_name(Qt.Key_Q), "Q")
        self.assertEqual(keys.key_name(Qt.Key_Enter), "Return", "the keypad's Enter is not Return")
        for k in (Qt.Key_Shift, Qt.Key_Escape, Qt.Key_Tab, 0):
            self.assertIsNone(keys.key_name(k))


class KeysPageTest(unittest.TestCase):
    def setUp(self):
        self.page = keys.BindingsPage(dict(keys.DEFAULT_BINDINGS))
        self.addCleanup(self.page.deleteLater)
        self.page.resize(1100, 650)
        self.page.show()
        self.page.grab()                                  # the caps are placed when the keyboard is painted
        self.changes = []
        self.page.changed.connect(self.changes.append)

    def cap(self, name) -> QPointF:
        return next(r.center() for r, n, _ in self.page.keyboard._caps if n == name)

    def action(self, aid):
        items = [self.page.actions.item(i) for i in range(self.page.actions.count())]
        return next(i for i in items if i.data(Qt.UserRole) == aid)

    def test_a_click_on_a_cap_then_an_action_binds_it(self):
        mouse(self.page.keyboard, "press", self.cap("G"))
        self.assertEqual(self.page.key_title.text(), "G  →  nothing")
        self.page.actions.itemClicked.emit(self.action("mirror"))
        self.assertEqual(self.changes[-1]["G"], "mirror")
        self.assertIn(keys.ACTION_BY_ID["mirror"].short, self.page.key_title.text())
        self.page.actions.itemClicked.emit(self.action(""))         # "Nothing"
        self.assertNotIn("G", self.changes[-1])

    def test_the_selected_key_shows_what_it_does(self):
        self.page.select("X")
        self.assertEqual(self.page.actions.currentItem().data(Qt.UserRole), "crop")

    def test_up_and_down_share_a_cap_but_are_two_keys(self):
        for name in ("Up", "Down"):
            mouse(self.page.keyboard, "press", self.cap(name))
            self.assertEqual(self.page.keyboard.selected, name)

    def test_pressing_a_key_selects_it_even_off_the_drawing(self):
        QTest.keyClick(self.page, Qt.Key_PageUp)
        self.assertEqual(self.page.keyboard.selected, "PgUp")
        QTest.keyClick(self.page, Qt.Key_Shift)
        self.assertEqual(self.page.keyboard.selected, "PgUp", "a modifier was taken for a key")

    def test_an_action_needs_a_key_first(self):
        self.page.actions.itemClicked.emit(self.action("mirror"))
        self.assertEqual(self.page.key_title.text(), "Choose a key first")
        self.assertEqual(self.changes, [])

    def test_a_heading_binds_nothing(self):
        self.page.select("G")
        heading = next(self.page.actions.item(i) for i in range(self.page.actions.count())
                       if self.page.actions.item(i).flags() == Qt.NoItemFlags)
        self.page.actions.itemClicked.emit(heading)
        self.assertEqual(self.changes, [])

    def test_reset_brings_the_defaults_back(self):
        self.page.select("X")
        self.page.actions.itemClicked.emit(self.action("mirror"))
        self.page.reset_defaults()
        self.assertEqual(self.changes[-1], keys.DEFAULT_BINDINGS)
        self.assertEqual(self.page.actions.currentItem().data(Qt.UserRole), "crop", "the list kept the old action")

    def test_hovering_a_cap_names_its_action(self):
        kb = self.page.keyboard
        hover(kb, self.cap("X"))
        self.assertEqual(kb.toolTip(), f"X: {keys.ACTION_BY_ID['crop'].label}")
        hover(kb, self.cap("G"))
        self.assertEqual(kb.toolTip(), "G")
        esc = next(r.center() for r, n, label in kb._caps if label == "esc")
        hover(kb, esc)                                    # cannot be bound
        self.assertEqual(kb.toolTip(), "")
        mouse(kb, "press", esc)
        self.assertIsNone(kb.selected)
        hover(kb, self.cap("X"))
        unhover(kb)
        self.assertIsNone(kb._hover)

    def test_keys_off_the_drawing_are_listed(self):
        self.assertIn("Home", self.page.extra.text())
        self.page.select("Home")
        self.page.actions.itemClicked.emit(self.action(""))
        self.page.select("End")
        self.page.actions.itemClicked.emit(self.action(""))
        self.assertEqual(self.page.extra.text(), "")


class KeysInWindowTest(AppTestCase):
    def setUp(self):
        self.addCleanup(forget_layout)

    def press(self, key, mods=Qt.NoModifier):
        QTest.keyClick(self.win.preview, key, mods)
        pump(0.05)

    def test_a_rebound_key_works_at_once_and_its_tooltips_follow(self):
        win = self.open_frame()
        layout = {k: v for k, v in win.bindings.items() if v != "mirror"} | {"G": "mirror"}
        win.bindings_page.changed.emit(layout)
        self.assertEqual(keys.load()["G"], "mirror", "the new layout was not saved")
        self.assertEqual(win.key_for("mirror"), "G")
        win.set_tab(0)
        self.press(Qt.Key_M)
        self.assertFalse(win.current.settings.mirror, "the old key still works")
        self.press(Qt.Key_G)
        self.assertTrue(win.current.settings.mirror)
        layout.pop("U")                                   # an action with no key: no key in its tooltip
        win.bindings_page.changed.emit(layout)
        self.assertEqual(win.key_for("heal"), "")
        self.assertNotIn("(U)", win.heal_btn.toolTip())
        idle(win)

    def test_every_action_a_key_can_do_exists_in_the_window(self):
        win = self.open_frame()
        fns = win._action_functions()
        self.assertEqual({a.id for a in keys.ACTIONS if not a.hold} - set(fns), set())

    def test_tilting_by_key_steps_and_stops_at_the_end(self):
        win = self.open_frame()
        self.press(Qt.Key_Comma)
        self.assertAlmostEqual(win.current.settings.fine_rotation, 0.1)
        self.press(Qt.Key_Period)
        self.assertAlmostEqual(win.current.settings.fine_rotation, 0.0)
        win.nudge_straighten(-99)
        self.assertAlmostEqual(win.current.settings.fine_rotation, -15.0)
        idle(win)

    def test_a_held_key_and_the_arrows_adjust(self):
        win = self.open_frame()
        pv = win.preview
        pv.setFocus()
        QTest.keyPress(pv, Qt.Key_Q)
        self.assertEqual(win._adjusting, "density")
        self.assertTrue(win.steppers["density"].track.active)
        QTest.keyClick(pv, Qt.Key_Up)
        QTest.keyClick(pv, Qt.Key_Up, Qt.ShiftModifier)
        self.assertEqual(win.steppers["density"].steps(), 5)
        QApplication.sendEvent(QApplication.instance(), QEvent(QEvent.ApplicationDeactivate))
        self.assertIsNone(win._adjusting, "switching to another app left the key held")
        QTest.keyRelease(pv, Qt.Key_Q)
        idle(win)

    def test_the_before_key_shows_the_plain_conversion_while_held(self):
        win = self.open_frame()
        win.nudge("density", 6)
        idle(win)
        edited = support.shown_picture(win).astype(int)
        QTest.keyPress(win.preview, Qt.Key_B)
        self.assertTrue(win._show_before)
        repeat = QKeyEvent(QEvent.KeyPress, Qt.Key_B, Qt.NoModifier, "b", True)      # held down: the key repeats
        QApplication.sendEvent(win.preview, repeat)
        self.assertTrue(win._show_before)
        idle(win)
        before = support.shown_picture(win).astype(int)
        self.assertGreater(abs(before.mean() - edited.mean()), 3)
        QTest.keyRelease(win.preview, Qt.Key_B)
        idle(win)
        self.assertFalse(win._show_before)
        self.assertLess(abs(support.shown_picture(win).astype(int).mean() - edited.mean()), 1)


if __name__ == "__main__":
    unittest.main()
