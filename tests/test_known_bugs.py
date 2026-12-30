"""Bugs found while writing tests and not fixed yet. Each test says what should happen and is expected to
fail; once its bug is fixed it counts as an "unexpected success" and the run fails: take the
@unittest.expectedFailure off then, and move the test to its feature's file."""

import unittest

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from support import AppTestCase, exif_panel, qapp


class KnownBugTest(AppTestCase):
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
