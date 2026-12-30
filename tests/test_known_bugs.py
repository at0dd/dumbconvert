"""Bugs found while writing tests and not fixed yet. Each test says what should happen and is expected to
fail; once its bug is fixed it counts as an "unexpected success" and the run fails: take the
@unittest.expectedFailure off then, and move the test to its feature's file."""

import unittest

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from support import AppTestCase, engine, exif_panel, qapp


class KnownBugTest(AppTestCase):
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
