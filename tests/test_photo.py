"""Working on the photo itself with the mouse: zoom, crop, straighten, heal, clean an area, the pickers."""

import time
import unittest
from unittest import mock

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt

from support import AppTestCase, app, drag, engine, idle, mouse, painted, pinch, pump, unhover, wheel


class PhotoTestCase(AppTestCase):
    def at(self, x, y) -> QPointF:
        """A point of the picture (0..1) on the preview."""
        r = self.win.preview.view_rect()
        return QPointF(r.x() + x * r.width(), r.y() + y * r.height())

    def select(self, *rows):
        self.win.grid.setCurrentRow(rows[0])
        for r in rows[1:]:
            self.win.grid.item(r).setSelected(True)
        idle(self.win)

    def sharp(self):
        """Wait for the full-resolution render too (idle() does not)."""
        end = time.time() + 120
        while (self.win._hires_busy or self.win.zoom_pool.activeThreadCount()) and time.time() < end:
            pump(0.02)
        idle(self.win)

    def message(self):
        return self.win.statusBar().currentMessage()


class ZoomTest(PhotoTestCase):
    def under(self, pos):
        """The picture point drawn at `pos` now."""
        r = self.win.preview.view_rect()
        return (pos.x() - r.x()) / r.width(), (pos.y() - r.y()) / r.height()

    def test_every_way_to_zoom_keeps_the_point_under_the_mouse(self):
        win = self.open_frame()
        pv = win.preview
        pos = self.at(0.4, 0.6)
        for name, go in (("cmd + scroll", lambda: wheel(pv, 400, pos, Qt.ControlModifier)),
                         ("click", lambda: drag(pv, pos))):
            with self.subTest(name):
                go()
                self.assertGreater(pv.zoom, 1.3)
                x, y = self.under(pos)
                self.assertAlmostEqual(x, 0.4, delta=0.01)
                self.assertAlmostEqual(y, 0.6, delta=0.01)
                drag(pv, pos)                                     # a click goes back
                self.assertEqual(pv.zoom, 1.0)
        idle(win)

    def test_scrolling_pans_a_zoomed_photo_only(self):
        win = self.open_frame()
        pv = win.preview
        wheel(pv, 120)
        self.assertEqual((pv.zoom, pv.center), (1.0, QPointF(0.5, 0.5)))
        pv.zoom_at(2.0)
        before = pv.view_rect().y()
        wheel(pv, 60)
        self.assertGreater(pv.view_rect().y(), before)
        idle(win)

    def test_the_whole_window_moves_a_zoomed_photo(self):
        win = self.open_frame()
        pv, back = win.preview, win.backdrop
        corner = QPointF(5, back.height() / 2)
        plain = painted(back)
        drag(back, corner)
        wheel(back, 200, corner, Qt.ControlModifier)
        pinch(back, 0.5, corner)
        self.assertEqual(pv.zoom, 1.0, "at fit the background is only a background")
        pv.zoom_at(2.0)
        self.assertGreater(abs(painted(back) - plain).max(), 60, "the zoomed photo does not fill the window")
        before = pv.view_rect().x()
        drag(back, corner, corner + QPointF(40, 0), corner + QPointF(60, 0))
        self.assertAlmostEqual(pv.view_rect().x(), before + 60, delta=1.5)
        wheel(back, 60, corner)
        pinch(back, 0.1, corner)
        self.assertAlmostEqual(pv.zoom, 2.2, places=3)
        wheel(back, -100, corner, Qt.ControlModifier)
        self.assertLess(pv.zoom, 2.2)
        drag(back, corner)
        self.assertEqual(pv.zoom, 1.0, "a click on the background did not go back to the whole photo")
        idle(win)

    def test_z_and_100_percent(self):
        win = self.open_frame()
        pv = win.preview
        win.toggle_zoom_key()
        self.sharp()
        shown = pv.view_rect().width() * pv.devicePixelRatioF()
        self.assertIsNotNone(pv.hires, "no full-resolution picture at 100%")
        self.assertAlmostEqual(shown, pv.hires.width(), delta=3)
        win.toggle_zoom_key()
        self.assertEqual(pv.zoom, 1.0)
        idle(win)

    def test_an_edit_while_the_full_picture_renders_renders_it_again(self):
        win = self.open_frame()
        win.preview.zoom_at(3.0)
        win.steppers["density"].set_steps(6)
        idle(win)
        self.sharp()
        self.assertEqual(win._hires_key, win._settings_key(win.current))
        self.assertFalse(win.preview.loading)

    def test_the_colour_mask_follows_a_zoomed_photo(self):
        self.pref("pro", True)
        win = self.open_frame()
        pv = win.preview
        win._set_pro_shown(True)
        win.toggle_pro_tool("mask")
        pv.zoom_at(3.0)
        self.sharp()
        self.assertIsNot(pv.shown(pv.hires), pv.hires, "the photo shows without its mask")
        end = time.time() + 30
        while (pv.hires.cacheKey(), pv.mask_band) not in pv._view_pix and time.time() < end:
            pump(0.02)
        self.assertEqual(pv.shown(pv.hires).size(), pv.hires.size(), "still the preview's mask, not the full one")

    def test_the_frame_under_the_mouse_lights_up(self):
        for view in ("strip", "grid"):
            with self.subTest(view):
                win = self.open_roll(2)
                win.set_view(view)
                idle(win)
                lst = win.grid if view == "strip" else win.gallery
                look = lst.itemDelegate()
                spot = QPointF(lst.visualRect(lst.model().index(1, 0)).center())
                pump(0.5)
                rest = painted(lst.viewport())
                mouse(lst.viewport(), "move", spot, held=False)
                pump(0.5)
                self.assertEqual(look._hot[1], 1.0)
                self.assertGreater(abs(painted(lst.viewport()) - rest).max(), 15)
                unhover(lst.viewport())
                pump(0.5)
                self.assertEqual(look._hot[1], 0.0)

    def test_full_screen_and_back(self):
        win = self.open_frame()
        win.set_view("grid")
        win.toggle_fullscreen()
        self.assertTrue(win._fullscreen and win.backdrop.black)
        self.assertEqual(win.view_mode, "strip")
        self.assertFalse(win.right_stack.isVisible() or win.toolbar.isVisible() or win.grid.isVisible())
        painted(win.backdrop)
        idle(win)
        win.preview.zoom_at(win.preview.max_zoom())
        self.sharp()
        self.assertIsNotNone(win.preview.hires)
        win.preview.reset_zoom()
        self.sharp()
        self.assertIsNotNone(win.preview.fit_hires, "back at fit, full screen shows the small preview")
        win.escape()
        self.assertFalse(win._fullscreen or win.backdrop.black)
        self.assertTrue(win.right_stack.isVisible() and win.grid.isVisible())
        win.toggle_fullscreen()
        win.set_view("grid")
        self.assertFalse(win._fullscreen, "the grid opened behind the full-screen photo")
        idle(win)


class PinchTest(PhotoTestCase):
    def test_a_pinch_on_the_photo_zooms_once(self):
        """Not a second time by the window's background, around another point."""
        win = self.open_frame()
        pos = win.preview.view_rect().center() - QPointF(100, 0)
        pinch(win.preview, 0.5, pos)
        self.assertAlmostEqual(win.preview.zoom, 1.5)
        pinch(win.preview, 0.2, pos)              # zoomed already
        self.assertAlmostEqual(win.preview.zoom, 1.8)
        idle(win)


class CropWithTheMouseTest(PhotoTestCase):
    def crop(self, *box):
        win = self.win
        if not win.preview.crop_mode:
            win.toggle_crop()
            idle(win)
        win.set_crop_format("Free")
        win.preview.crop = QRectF(QPointF(*box[:2]), QPointF(*box[2:]))
        return win.preview

    def assertCrop(self, *box):
        for got, want in zip(self.win.preview.crop.getCoords(), box):
            self.assertAlmostEqual(got, want, delta=0.01, msg=f"{self.win.preview.crop} is not {box}")

    def test_moving_the_frame_stays_in_the_picture(self):
        self.open_frame()
        pv = self.crop(0.2, 0.2, 0.6, 0.6)
        mouse(pv, "press", self.at(0.4, 0.4))
        self.assertEqual(pv.cursor().shape(), Qt.ClosedHandCursor)
        mouse(pv, "move", self.at(0.5, 0.45))
        self.assertCrop(0.3, 0.25, 0.7, 0.65)
        mouse(pv, "move", QPointF(5000, 5000))
        self.assertCrop(0.6, 0.6, 1.0, 1.0)
        mouse(pv, "release", self.at(1, 1))
        self.assertEqual(pv.cursor().shape(), Qt.OpenHandCursor)

    def test_corners_and_edges(self):
        self.open_frame()
        for start, end, want in (((0.2, 0.2), (0.1, 0.3), (0.1, 0.3, 0.6, 0.6)), ((0.6, 0.6), (0.8, 0.9), (0.2, 0.2, 0.8, 0.9)),
                                 ((0.6, 0.2), (0.7, 0.1), (0.2, 0.1, 0.7, 0.6)), ((0.2, 0.4), (0.3, 0.9), (0.3, 0.2, 0.6, 0.6)),
                                 ((0.4, 0.6), (0.9, 0.7), (0.2, 0.2, 0.6, 0.7)), ((0.9, 0.9), (0.95, 0.95), (0.2, 0.2, 0.6, 0.6))):
            with self.subTest(start):
                pv = self.crop(0.2, 0.2, 0.6, 0.6)
                drag(pv, self.at(*start), self.at(*end))
                self.assertCrop(*want)

    def test_a_format_keeps_its_shape_whichever_side_is_pulled(self):
        self.open_frame()
        self.crop(0.2, 0.2, 0.8, 0.8)
        for name in ("tl", "br", "t", "b", "l", "r"):
            with self.subTest(name):
                self.win.set_crop_format("1:1")
                pv = self.win.preview
                pv.crop = QRectF(0.5 - 0.3 / pv._aspect, 0.2, 0.6 / pv._aspect, 0.6)
                c = pv.crop
                x = c.left() if "l" in name else c.right() if "r" in name else c.center().x()
                y = c.top() if "t" in name else c.bottom() if "b" in name else c.center().y()
                inwards = (0.05 if "l" in name else -0.05 if "r" in name else 0, 0.05 if "t" in name else -0.05 if "b" in name else 0)
                drag(pv, self.at(x, y), self.at(x + inwards[0], y + inwards[1]))
                self.assertLess(pv.crop.width(), c.width() - 0.01)
                self.assertAlmostEqual(pv.crop.width() * pv._aspect / pv.crop.height(), 1.0, places=3)

    def test_the_cursor_shows_what_a_press_would_do(self):
        self.open_frame()
        pv = self.crop(0.2, 0.2, 0.6, 0.6)
        for spot, shape in (((0.2, 0.2), Qt.SizeFDiagCursor), ((0.6, 0.2), Qt.SizeBDiagCursor), ((0.4, 0.2), Qt.SizeVerCursor),
                            ((0.2, 0.4), Qt.SizeHorCursor), ((0.4, 0.4), Qt.OpenHandCursor), ((0.9, 0.9), Qt.ArrowCursor)):
            with self.subTest(spot):
                mouse(pv, "move", self.at(*spot), held=False)
                self.assertEqual(pv.cursor().shape(), shape)

    def test_turning_the_frame(self):
        win = self.open_frame()
        win.crop_turn()                                           # not cropping: nothing to turn
        pv = self.crop(0.2, 0.3, 0.8, 0.5)
        self.assertFalse(pv.crop_is_portrait())
        win.crop_turn()
        self.assertTrue(pv.crop_is_portrait())
        self.assertTrue(QRectF(0, 0, 1, 1).adjusted(-1e-6, -1e-6, 1e-6, 1e-6).contains(pv.crop))
        win.set_crop_format("3:2")
        self.assertTrue(pv.crop_is_portrait(), "a format turned an upright frame")
        win.crop_turn()
        self.assertFalse(pv.crop_is_portrait())
        self.assertAlmostEqual(pv.crop.width() * pv._aspect / pv.crop.height(), 1.5, places=3)

    def test_return_applies_and_escape_does_not(self):
        win = self.open_frame()
        self.crop(0.2, 0.2, 0.6, 0.6)
        win.escape()
        self.assertEqual((win.preview.crop_mode, win.current.settings.crop), (False, None))
        self.crop(0.2, 0.2, 0.6, 0.6)
        win.accept_frame()
        self.assertFalse(win.preview.crop_mode)
        for got, want in zip(win.current.settings.crop, (0.2, 0.2, 0.6, 0.6)):
            self.assertAlmostEqual(got, want, places=3)
        self.crop(0.1, 0.1, 0.9, 0.9)
        win.crop_restore()
        self.assertEqual((win.preview.crop_mode, win.current.settings.crop, self.message()), (False, None, "Crop reset."))
        idle(win)

    def test_restoring_finds_the_auto_crop_again_when_new_frames_get_it(self):
        win = self.open_frame()
        self.crop(0.3, 0.3, 0.6, 0.6)
        win.toggle_crop()
        self.pref("auto_crop_new", True)
        win.crop_restore()
        idle(win)
        self.assertTrue(win.current.settings.auto_crop and win.current.settings.auto_rect)


class AutoOrientTest(PhotoTestCase):
    def turns(self, n):
        self.patch(engine, "upright_turns", lambda *_a: n)

    def shape(self, img):
        return "upright" if img.shape[0] > img.shape[1] else "wide"

    def test_a_new_frame_stands_upright_and_that_is_no_edit(self):
        self.turns(1)
        win = self.open_roll(2)
        for row, p in enumerate(win.photos):
            self.assertEqual(p.settings.rotation, 1)
            self.assertEqual((self.shape(p.thumb), self.shape(p.neg)), ("upright", "upright"))
            self.assertFalse(win._frame_edited(row))
        shown = win.preview.source
        self.assertGreater(shown.height(), shown.width())
        win.undo()
        self.assertEqual(win.current.settings.rotation, 1, "undo turned it back on its side")

    def test_the_filmstrip_shows_what_a_render_would(self):
        win = self.open_roll(2)
        p = win.photos[1]
        first = engine.thumbnail(p.path, p.settings, app.GRID_RENDER)
        for turns in (1, 2, 3):
            with self.subTest(turns):
                p.settings.rotation, p.orient = 0, True
                p.history = [p.settings.copy()]
                win.on_thumb(p, (first, turns))
                want = engine.thumbnail(p.path, p.settings, app.GRID_RENDER)
                self.assertEqual(p.thumb.shape, want.shape)
                self.assertLess(np.abs(p.thumb.astype(int) - want).mean(), 3)

    def test_reset_keeps_the_way_up(self):
        self.turns(2)
        win = self.open_frame()
        win.rotate(1)
        idle(win)
        self.assertEqual(win.current.settings.rotation, 3)
        win.reset_current()
        idle(win)
        self.assertEqual(win.current.settings.rotation, 2)
        self.assertFalse(win._frame_edited(0))

    def test_a_restored_session_keeps_it_and_does_not_look_again(self):
        self.turns(2)
        win = self.open_frame()
        win.rotate(1)
        data = win._session()
        win.remove_group(win.group)
        self.patch(engine, "upright_turns", lambda *_a: self.fail("looked again"))
        win.restore_session(data)
        idle(win)
        p = win.current
        self.assertEqual((p.settings.rotation, p.upright, p.history[0].rotation), (3, 2, 2))

    def test_a_frame_not_looked_at_yet_is_looked_at_after_a_restart(self):
        self.pref("auto_orient_new", False)
        win = self.open_frame()
        win.current.orient = True                 # quit before its first conversion was done
        data = win._session()
        win.remove_group(win.group)
        self.turns(1)
        win.restore_session(data)
        idle(win)
        self.assertEqual((win.current.settings.rotation, win.current.orient), (1, False))

    def test_it_never_overrules_you(self):
        win = self.open_roll(2)
        p = win.photos[1]
        for change in ({"rotation": 3}, {"mirror": True}, {"crop": (0.1, 0.1, 0.9, 0.9)}):
            with self.subTest(change):
                p.settings, p.orient = engine.Settings(**change), True
                self.assertFalse(win._stand_upright(p, 1))
                self.assertEqual(p.settings.rotation, change.get("rotation", 0))

    def test_the_auto_crop_found_meanwhile_turns_with_the_frame(self):
        win = self.open_roll(2)
        p = win.photos[1]
        p.orient, p.settings.auto_rect = True, (0.1, 0.2, 0.7, 0.9)
        self.assertTrue(win._stand_upright(p, 2))
        np.testing.assert_allclose(p.settings.auto_rect, (0.3, 0.1, 0.9, 0.8))

    def test_switched_off_in_settings(self):
        self.pref("auto_orient_new", False)
        self.patch(engine, "upright_turns", lambda *_a: self.fail("looked anyway"))
        self.assertEqual(self.open_frame().current.settings.rotation, 0)


class StraightenInWindowTest(PhotoTestCase):
    def test_the_keys_tilt_a_little(self):
        win = self.open_frame()
        win.nudge_straighten(0.5)
        self.assertEqual((win.current.settings.fine_rotation, win.straighten.value()), (0.5, 0.5))
        win.nudge_straighten(-90)
        self.assertEqual(win.current.settings.fine_rotation, -15.0)
        idle(win)

    def test_the_button_measures_the_frame(self):
        win = self.open_frame()
        for angle, want, says in ((1.26, 1.3, "Straightened by +1.3°"), (None, 1.3, "No straight frame edge"),
                                  ("ERROR: x", 1.3, "No straight frame edge")):
            with self.subTest(angle), mock.patch.object(engine, "auto_straighten", lambda *_a, angle=angle: angle):
                win.auto_straighten()
                self.assertFalse(win.auto_straighten_btn.isEnabled())
                idle(win)
                self.assertTrue(win.auto_straighten_btn.isEnabled())
                self.assertAlmostEqual(win.current.settings.fine_rotation, want)
                self.assertIn(says, self.message())

    def test_a_result_for_a_frame_you_left_is_kept_for_it(self):
        win = self.open_roll(2)
        first, second = win.photos
        self.select(1)
        win.on_straightened(first, 2.0)
        self.assertEqual((first.settings.fine_rotation, second.settings.fine_rotation), (2.0, 0.0))
        self.assertEqual(first.history[first.hindex].fine_rotation, 2.0, "undo does not know it")

    def test_auto_crop_levels_every_selected_frame_and_turning_it_off_takes_that_back(self):
        with mock.patch.object(engine, "auto_level", lambda *a, **k: 1.5):
            win = self.open_roll(2)
            self.select(0, 1)
            win.on_autocrop(True)
            idle(win)
            self.assertEqual([(p.settings.auto_crop, p.settings.fine_rotation) for p in win.photos], [(True, 1.5)] * 2)
            win.on_autocrop(False)
            idle(win)
            self.assertEqual([(p.settings.auto_crop, p.settings.fine_rotation) for p in win.photos], [(False, 0.0)] * 2)
            self.assertEqual(win.straighten.value(), 0.0)

    def test_levelling_never_overrules_you(self):
        win = self.open_roll(2)
        p = win.photos[1]
        for case, change in (("no edge", {}), ("auto crop off", {}), ("straightened by hand", {"auto_crop": True, "fine_rotation": 3.0}),
                             ("cropped by hand", {"auto_crop": True, "crop": (0.1, 0.1, 0.9, 0.9)})):
            with self.subTest(case):
                p.settings = engine.Settings(**change)
                win.on_levelled(p, None if case == "no edge" else 1.5, False)
                self.assertEqual(p.settings.fine_rotation, change.get("fine_rotation", 0.0))
        p.settings = engine.Settings(auto_crop=True)
        win.photos.remove(p)
        win.on_levelled(p, 1.5, False)
        self.assertEqual(p.settings.fine_rotation, 0.0, "a frame no longer listed was changed")

    def test_levelling_a_new_frame_is_not_an_edit(self):
        win = self.open_roll(2)
        p = win.photos[1]
        p.settings.auto_crop = p.history[0].auto_crop = True
        win.on_levelled(p, 1.5, True)
        idle(win)
        self.assertEqual(p.settings.fine_rotation, 1.5)
        self.assertFalse(win._frame_edited(1))

    def test_a_crop_found_for_another_framing_is_looked_for_again(self):
        win = self.open_frame()
        p = win.current
        p.settings.auto_crop = True
        with mock.patch.object(win, "_ensure_auto_crop") as again:
            win.on_auto_crop_found(p, "x", ((0.1, 0.1, 0.9, 0.9), "an older framing"))
            again.assert_called_once_with(p)
        self.assertIsNone(p.settings.auto_rect)

    def test_no_border_found_shows_the_frame_as_it_is(self):
        with mock.patch.object(engine, "find_auto_crop", lambda *a: None):
            win = self.open_frame()
            win.on_autocrop(True)
            idle(win)
        self.assertIsNone(win.current.settings.auto_rect)
        self.assertIsNone(win._await_frame[0], "still waiting for a crop that will not come")

    def test_a_crop_found_late_reaches_the_open_crop_tool(self):
        win = self.open_frame()
        st = win.current.settings
        st.auto_crop = True
        win.toggle_crop()
        idle(win)
        st.auto_rect = None
        win._crop_seed = win.preview.crop = QRectF(0, 0, 1, 1)
        win.on_auto_crop_found(win.current, "x", ((0.1, 0.2, 0.8, 0.9), engine.auto_crop_key(st)))
        self.assertEqual([round(v, 3) for v in win.preview.crop.getCoords()], [0.1, 0.2, 0.8, 0.9])

    def test_straightening_a_frame_you_left_refreshes_its_thumbnail(self):
        """The measuring takes a moment, and you may have moved on."""
        win = self.open_roll(2)
        first = win.photos[0]
        before = first.thumb.copy()
        win.grid.setCurrentRow(1)
        idle(win)
        win.on_straightened(first, 8.0)
        idle(win)
        pump(0.5)
        idle(win)
        self.assertFalse(first.thumb.shape == before.shape and np.array_equal(first.thumb, before))


class CleanAreaTest(PhotoTestCase):
    BOX = ((0.3, 0.3), (0.5, 0.3), (0.5, 0.5), (0.3, 0.5))

    def draw(self, *points):
        drag(self.win.preview, *(self.at(*q) for q in points))

    def test_draw_undo_and_take_away(self):
        win = self.open_frame()
        pv = win.preview
        win.toggle_heal_area()
        idle(win)
        self.assertEqual((win.area_btn.text(), pv.cursor().shape()), ("Done Cleaning", Qt.CrossCursor))
        self.assertFalse(win.left.isEnabled(), "the rest of the window still takes clicks")
        mouse(pv, "press", self.at(*self.BOX[0]))
        for q in self.BOX[1:]:
            mouse(pv, "move", self.at(*q))
        painted(pv)                                               # the line while it is drawn
        mouse(pv, "release", self.at(*self.BOX[-1]))
        idle(win)
        self.assertEqual(len(win.current.settings.heal_areas), 1)
        self.assertIn("1 area cleaned", self.message())
        for got, want in zip(pv.area_marks[0], self.BOX):         # there and back through the scan's own places
            self.assertAlmostEqual(got.x(), want[0], delta=0.01)
            self.assertAlmostEqual(got.y(), want[1], delta=0.01)
        painted(pv)
        self.draw((0.6, 0.6), (0.8, 0.6), (0.8, 0.8))
        self.assertEqual(len(win.current.settings.heal_areas), 2)
        win.undo()
        self.assertEqual(len(win.current.settings.heal_areas), 1, "each area is its own undo step")
        win._refresh_area_marks()
        mouse(pv, "press", self.at(0.9, 0.1), Qt.RightButton)     # beside it
        self.assertEqual(len(win.current.settings.heal_areas), 1)
        mouse(pv, "press", self.at(0.4, 0.4), Qt.RightButton)
        self.assertEqual((len(win.current.settings.heal_areas), pv.area_marks), (0, []))
        win.escape()
        self.assertFalse(pv.area_mode)
        self.assertTrue(win.left.isEnabled())
        self.assertEqual(win.area_btn.text(), "Clean", "the button goes back to its own name")
        idle(win)

    def test_a_click_or_a_scribble_is_not_an_area(self):
        win = self.open_frame()
        win.toggle_heal_area()
        idle(win)
        self.draw((0.3, 0.3))
        c = self.at(0.3, 0.3)
        drag(win.preview, c, c + QPointF(4, 0), c + QPointF(4, 4), c + QPointF(0, 4))
        self.assertEqual(win.current.settings.heal_areas, ())

    def test_a_long_line_is_thinned_out(self):
        win = self.open_frame()
        win.toggle_heal_area()
        idle(win)
        self.draw((0.2, 0.2), *((0.2 + i / 1000, 0.2) for i in range(1, 600, 5)), (0.8, 0.8))
        idle(win)
        self.assertLessEqual(len(win.current.settings.heal_areas[0]), win.AREA_POINTS)

    def test_an_area_drawn_before_the_map_is_there_waits_for_it(self):
        win = self.open_frame()
        win.toggle_heal_area()
        win._uv = None
        self.draw(*self.BOX)
        self.assertEqual(win.current.settings.heal_areas, ())
        idle(win)
        self.assertEqual(len(win.current.settings.heal_areas), 1)

    def test_the_tools_take_turns(self):
        win = self.open_frame()
        pv = win.preview
        tools = {"crop": (win.toggle_crop, lambda: pv.crop_mode), "heal": (win.toggle_heal, lambda: pv.heal_mode),
                 "area": (win.toggle_heal_area, lambda: pv.area_mode), "pick": (win.toggle_pick_wb, lambda: pv.picking)}
        for a in tools:
            for b in tools:
                if a == b or (a, b) == ("heal", "pick"):          # healing locks the pickers away
                    continue
                with self.subTest(f"{a}, then {b}"):
                    tools[a][0]()
                    self.assertTrue(tools[a][1]())
                    tools[b][0]()
                    self.assertTrue(tools[b][1]())
                    self.assertFalse(tools[a][1](), f"{a} is still on")
                    win.escape()
                    self.assertEqual([k for k, (_, on) in tools.items() if on()], [])
                    self.assertTrue(win.left.isEnabled())
        for name, (go, on) in tools.items():
            if name == "pick":
                continue
            with self.subTest(f"{name} from the grid, and the grid from {name}"):
                win.set_view("grid")
                go()
                self.assertTrue(on() and win.view_mode == "strip")
                win.set_view("grid")
                self.assertFalse(on())
        idle(win)


class HealBrushTest(PhotoTestCase):
    def test_alt_and_scroll_size_the_brush(self):
        win = self.open_frame()
        win.toggle_heal()
        idle(win)
        size, drawn = win.heal_size, win.preview.brush_px
        wheel(win.preview, 120, mods=Qt.AltModifier)
        self.assertGreater(win.heal_size, size)
        self.assertGreater(win.preview.brush_px, drawn)
        for _ in range(60):
            wheel(win.preview, -120, mods=Qt.AltModifier)
        self.assertEqual(win.heal_size, 6.0)
        for _ in range(60):
            wheel(win.preview, 120, mods=Qt.AltModifier)
        self.assertEqual(win.heal_size, 160.0)
        mouse(win.preview, "move", self.at(0.5, 0.5), held=False)
        ring = painted(win.preview)
        unhover(win.preview)
        self.assertGreater(abs(painted(win.preview) - ring).max(), 40, "the brush is not drawn")

    def test_a_map_that_fails_is_told(self):
        win = self.open_frame()
        with mock.patch.object(engine, "uv_grid", side_effect=ValueError("no map")), mock.patch("traceback.print_exc"):
            win._uv = None
            win._ensure_uv()
            idle(win)
        self.assertIn("no map", self.message())

    def test_a_map_of_the_frame_before_is_measured_again(self):
        win = self.open_roll(2)
        first = win.current
        self.select(1)
        win.toggle_heal()
        idle(win)
        win.on_uv(first, win._geom_key(first.settings), win._uv[2])
        idle(win)
        self.assertIs(win._uv[0], win.current)


class PickerTest(PhotoTestCase):
    def test_the_grey_picker(self):
        win = self.open_frame()
        asked = []

        def balance(_path, _st, point=None):
            asked.append(point)
            return 1.1, 0.9, 1.05
        self.patch(engine, "auto_wb", balance)
        win.toggle_pick_wb()
        mouse(win.preview, "press", self.at(0.3, 0.7))
        idle(win)
        self.assertAlmostEqual(asked[0][0], 0.3, delta=0.01)
        self.assertAlmostEqual(asked[0][1], 0.7, delta=0.01)
        st = win.current.settings
        self.assertEqual((st.cyan, st.magenta, st.yellow, win.preview.picking), (1.1, 0.9, 1.05, False))
        win.toggle_pick_wb()
        win.toggle_pick_wb()
        self.assertFalse(win.preview.picking, "the lit picker did not turn off")

    def test_a_balance_that_fails_changes_nothing(self):
        win = self.open_frame()
        with mock.patch.object(engine, "auto_wb", side_effect=ValueError("cannot read")), mock.patch("traceback.print_exc"):
            win.auto_wb()
            idle(win)
        self.assertIn("cannot read", self.message())
        self.assertEqual(win.current.settings.cyan, 1.0)
        self.assertTrue(win.autowb_btn.isEnabled())

    def test_the_mixer_says_when_a_spot_is_grey(self):
        win = self.open_frame()
        self.patch(win, "_colour_at", lambda pos: (120.0, 120.0, 120.0))
        win.toggle_pick("mixer")
        win.on_picked(QPointF(0.5, 0.5))
        self.assertIn("grey", self.message())
        self.patch(win, "_colour_at", lambda pos: None)
        before = win.current.settings.copy()
        for target in ("mixer", "temp"):
            win.toggle_pick(target)
            win.on_picked(QPointF(0.5, 0.5))
        self.assertEqual(win.current.settings, before)


class PickerAndCropTest(PhotoTestCase):
    def test_opening_the_crop_stops_a_picker(self):
        """The first press on the crop frame moves it, and picks no colour."""
        win = self.open_frame()
        for target in ("wb", "temp", "mixer"):
            with self.subTest(target):
                win.toggle_pick(target)
                win.toggle_crop()
                idle(win)
                self.assertFalse(win.preview.picking)
                self.assertFalse(win._pick_button(target).property("on"), "the picker's button is still lit")
                self.assertIn("Crop", self.message())
                before, edits = QRectF(win.preview.crop), win.current.settings.copy()
                c = win.preview._crop_px().topLeft()
                drag(win.preview, c + QPointF(3, 3), c + QPointF(60, 60))
                self.assertNotEqual(win.preview.crop, before)
                win.toggle_crop(apply=False)
                idle(win)
                self.assertEqual(win.current.settings, edits)


class CopyPasteTest(PhotoTestCase):
    def test_paste_without_a_copy_or_a_choice(self):
        win = self.open_frame()
        win.paste_settings()
        self.assertIn("Copy settings from a frame first", self.message())
        win.copy_settings()
        self.pref("copy", "[]")
        win.paste_settings()
        self.assertIn("Nothing to paste", self.message())
        self.pref("sync", "[]")
        win.sync_roll()
        self.assertIn("Nothing to sync", self.message())

    def test_a_broken_choice_is_the_default(self):
        self.pref("copy", "{not json")
        self.assertEqual(app.MainWindow._group_keys("copy"), list(app.SYNC_DEFAULT))

    def test_pasting_the_framing_looks_for_each_frames_own_crop(self):
        win = self.open_roll(2)
        win.on_autocrop(True)
        idle(win)
        self.pref("copy", '["framing"]')
        win.copy_settings()
        other = win.photos[1]
        other.settings.crop = (0.1, 0.1, 0.5, 0.5)
        self.select(1)
        win.steppers["density"].set_steps(4)                      # an edit still in progress counts as its own step
        win.paste_settings()
        idle(win)
        self.assertTrue(other.settings.auto_crop)
        self.assertIsNone(other.settings.crop)
        self.assertIsNotNone(other.settings.auto_rect)
        win.undo()
        self.assertEqual(other.settings.crop, (0.1, 0.1, 0.5, 0.5))
        idle(win)

    def test_before_is_shown_while_held(self):
        win = self.open_frame()
        win.steppers["density"].set_steps(8)
        idle(win)
        from support import shown_picture
        edited = shown_picture(win).mean()
        win._set_before(True)
        idle(win)
        self.assertGreater(abs(shown_picture(win).mean() - edited), 3)
        win._set_before(False)
        idle(win)
        self.assertAlmostEqual(shown_picture(win).mean(), edited, delta=0.5)
        pump(0.02)


if __name__ == "__main__":
    unittest.main()
