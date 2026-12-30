"""Bugs found while writing tests and not fixed yet. Each test says what should happen and is expected to
fail; once its bug is fixed it counts as an "unexpected success" and the run fails: take the
@unittest.expectedFailure off then, and move the test to its feature's file."""

import unittest

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from support import AppTestCase, drag, engine, exif_panel, idle, pinch, pump, qapp


class KnownBugTest(AppTestCase):
    @unittest.expectedFailure
    def test_a_pinch_on_the_photo_zooms_once(self):
        """PreviewLabel.event does not accept the gesture, so Qt hands it on to the window's background,
        which zooms the photo a second time around another point."""
        win = self.open_frame()
        pinch(win.preview, 0.5, win.preview.view_rect().center() - QPointF(100, 0))
        zoom = win.preview.zoom
        idle(win)
        self.assertAlmostEqual(zoom, 1.5)

    @unittest.expectedFailure
    def test_opening_the_crop_stops_a_picker(self):
        """toggle_crop leaves the picker on: the first press on the crop frame picks a colour."""
        win = self.open_frame()
        win.toggle_pick_wb()
        win.toggle_crop()
        idle(win)
        picked = []
        win.preview.picked.disconnect()
        win.preview.picked.connect(picked.append)
        c = win.preview._crop_px().topLeft()
        drag(win.preview, c + QPointF(3, 3), c + QPointF(60, 60))
        self.assertEqual(picked, [])

    @unittest.expectedFailure
    def test_straightening_a_frame_you_left_refreshes_its_thumbnail(self):
        """on_straightened renders no new thumbnail for a frame that is not on screen (on_levelled does)."""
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

    @unittest.expectedFailure
    def test_leaving_the_place_field_keeps_the_place_you_picked(self):
        """parse_gps reads any two numbers as coordinates, so an address with two numbers in it
        replaces the place picked from the list when the field is left."""
        self.patch(exif_panel, "flash", lambda *_a, **_k: None)   # its timer outlives the window
        win = self.open_roll(2)
        label = "Route 66, 10 Main Street"
        win.on_roll_place(label, 34.5, -117.2)
        win.place_edit.setText(label)
        win.place_edit.editingFinished.emit()
        self.assertEqual((win.group.location, win.group.location_label), ("34.500000, -117.200000", label))

    @unittest.expectedFailure
    def test_degrees_minutes_and_seconds_are_not_misread(self):
        """Read as 35, 0: the minutes are taken for the longitude."""
        got = engine.parse_gps("35°00'42.0\"N 135°46'05.2\"E")
        if got is not None:                                       # not understood would be fine too
            self.assertAlmostEqual(got[0], 35.01167, places=3)
            self.assertAlmostEqual(got[1], 135.76811, places=3)

    @unittest.expectedFailure
    def test_delete_clears_a_date(self):
        """The field's tooltip promises it, but the key only empties the day: a section always has the cursor."""
        field = exif_panel.DateField()
        self.addCleanup(field.deleteLater)
        field.set_iso("2024-05-06")
        field.show()
        field.setFocus()
        qapp.processEvents()
        QTest.keyClick(field, Qt.Key_Delete)
        self.assertEqual(field.iso(), "")


if __name__ == "__main__":
    unittest.main()
