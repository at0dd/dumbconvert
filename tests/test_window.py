"""The window around the photo: opening and removing rolls, exporting, contact sheets, sessions, starting up."""

import io
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QCloseEvent, QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent

from support import TMP, AppTestCase, app, close, engine, exif_panel, idle, painted, pump, qapp, test_file, test_roll, window


class WindowTestCase(AppTestCase):
    def open_empty(self):
        self.win = window()
        return self.win

    def select(self, *rows):
        self.win.grid.setCurrentRow(rows[0])
        for r in rows[1:]:
            self.win.grid.item(r).setSelected(True)
        idle(self.win)

    def written(self):
        """Wait for the exports and contact sheets (idle() does not)."""
        win = self.win
        end = time.time() + 120
        while (win._export_left > 0 or win._sheets or win.export_pool.activeThreadCount()) and time.time() < end:
            pump(0.02)
        idle(win)

    def message(self):
        return self.win.statusBar().currentMessage()

    def files(self, answer):
        """The system's file windows answer with this path (or list)."""
        dialog = mock.Mock()
        dialog.getExistingDirectory.return_value = answer
        dialog.getOpenFileName.return_value = (answer, "")
        dialog.getOpenFileNames.return_value = (answer or [], "")
        return self.patch(app, "QFileDialog", dialog)


class OpeningTest(WindowTestCase):
    def drop(self, x, *paths):
        win = self.win
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
        at = QPoint(x, 300)
        win.dragEnterEvent(QDragEnterEvent(at, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
        self.assertTrue(win.overlay.isVisible())
        win.dragMoveEvent(QDragMoveEvent(at, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
        side = win.overlay.side
        win.dropEvent(QDropEvent(QPointF(at), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
        self.assertFalse(win.overlay.isVisible())
        idle(win)
        return side

    def test_dropping_left_is_a_roll_and_right_single_frames(self):
        win = self.open_empty()
        self.assertEqual(self.drop(100, test_roll(2)), "roll")
        self.assertEqual(self.drop(win.width() - 100, *sorted(test_roll(2).glob("*.tif"))[:1]), "frames")
        self.assertEqual([(g.kind, len(g.photos)) for g in win.groups], [("roll", 2), ("frames", 1)])

    def test_dragging_across_and_away(self):
        win = self.open_empty()
        mime = QMimeData()
        mime.setText("not a file")
        win.dragEnterEvent(QDragEnterEvent(QPoint(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
        self.assertFalse(win.overlay.isVisible(), "text dragged over the window opened the drop view")
        mime.setUrls([QUrl.fromLocalFile(str(TMP))])
        win.dragEnterEvent(QDragEnterEvent(QPoint(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
        self.assertEqual(win.overlay.side, "roll")
        win.dragMoveEvent(QDragMoveEvent(QPoint(win.width() - 5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
        self.assertEqual(win.overlay.side, "frames")
        win.dragLeaveEvent(QDragLeaveEvent())
        self.assertFalse(win.overlay.isVisible())

    def test_loose_files_dropped_as_a_roll_are_one(self):
        win = self.open_empty()
        self.drop(100, *sorted(test_roll(2).glob("*.tif")))
        self.assertEqual([(g.kind, g.name, len(g.photos)) for g in win.groups], [("roll", "Test roll", 2)])

    def test_nothing_to_open_is_said(self):
        empty = TMP / "empty"
        empty.mkdir(exist_ok=True)
        (empty / "notes.txt").write_text("x")
        (empty / ".hidden.tif").write_text("x")
        win = self.open_empty()
        for add in (win.add_rolls, win.add_frames):
            win.statusBar().clearMessage()
            add([empty])
            self.assertIn("No images found", self.message())
        self.assertEqual(win.groups, [])

    def test_the_dialogs(self):
        win = self.open_empty()
        self.files("")
        win.open_roll()
        win.open_frames()
        self.assertEqual(win.groups, [], "a cancelled dialog opened something")
        self.files(str(test_roll(2)))
        win.open_roll()
        f = str(test_file())
        self.files([f])
        win.open_frames()
        win.open_frames()                                         # the same file again: once in the list
        idle(win)
        self.assertEqual([len(g.photos) for g in win.groups], [2, 1])

    def test_the_menus(self):
        win = self.open_empty()
        slots = {name: mock.Mock() for name in ("open_roll", "open_frames", "open_export", "open_contact_sheet")}
        for name, slot in slots.items():
            setattr(win, name, slot)
        for entry, menu, slot in (("Add Roll…", win._add_menu, win.open_roll), ("Add Frames…", win._add_menu, win.open_frames),
                                  ("Export…", win._export_menu, win.open_export)):
            with self.subTest(entry):
                self.choose(entry)
                menu()
                slot.assert_called_once()
        shown = self.choose()
        win._export_menu()
        self.assertIn(("Contact Sheet of This Roll…", False), shown[0], "no roll, yet a contact sheet is offered")
        self.add_roll(2)
        self.choose("Contact Sheet of This Roll…")
        win._export_menu()
        win.open_contact_sheet.assert_called_once()


class RemovingTest(WindowTestCase):
    def test_removing_selected_frames_leaves_the_files(self):
        win = self.open_roll(4)
        files = [p.path for p in win.photos]
        self.select(1, 2)
        shown = self.choose("Remove 2 Frames from List")
        win._frame_menu(win.grid.visualItemRect(win.grid.item(1)).center())
        self.assertEqual(shown[0][0], ("Export Selected…", True))
        idle(win)
        self.assertEqual([p.path for p in win.photos], [files[0], files[3]])
        self.assertTrue(all(f.exists() for f in files))
        self.assertIs(win.current, win.photos[1])
        self.assertTrue(win.group.analyzed, "the roll was not measured again without them")
        shown.clear()
        win._frame_menu(QPoint(5000, 5000))
        self.assertEqual(shown, [], "a menu beside the frames")

    def test_removing_every_frame_removes_the_roll(self):
        win = self.open_roll(2)
        win.toggle_crop()
        win.group.photos[0].settings.heal_spots = ()
        win.grid.selectAll()
        win.remove_selected_frames()
        idle(win)
        self.assertEqual((win.groups, win.current, win.stack.currentIndex()), ([], None, 0))
        self.assertFalse(win.right_stack.isVisible() or win.grid.isVisible())
        win.remove_selected_frames()                              # nothing open: nothing happens

    def test_undo_brings_removed_frames_back(self):
        win = self.open_roll(4)
        photos = list(win.photos)
        self.select(1, 2)
        win.nudge("density", 2)                                   # still in progress when they go
        density = photos[1].settings.density
        win.remove_selected_frames()
        self.assertTrue(win.undo_btn.isEnabled())
        win.undo()
        idle(win)
        self.assertEqual(win.photos, photos)
        self.assertIs(win.current, photos[1])
        self.assertEqual([p.settings.density for p in photos[1:3]], [density] * 2)
        self.assertTrue(win.group.analyzed)
        win.redo()
        idle(win)
        self.assertEqual(win.photos, [photos[0], photos[3]])
        win.undo()
        win.undo()                                                # and on to the edit before it
        idle(win)
        self.assertNotEqual(photos[2].settings.density, density)

    def test_undo_brings_a_removed_roll_back(self):
        win = self.open_roll(2)
        win.add_frames([test_file()])
        idle(win)
        roll, frames = win.groups
        win.remove_group(roll)
        win.remove_group(frames)
        idle(win)
        self.assertEqual(win.groups, [])
        win.undo()
        self.assertEqual(win.groups, [frames])
        win.undo()
        idle(win)
        self.assertEqual(win.groups, [roll, frames])
        self.assertEqual([win.cards_lay.indexOf(g.card) for g in win.groups], [0, 1])
        self.assertIs(win.group, roll)
        self.assertTrue(win.grid.isVisible() and win.right_stack.isVisible() and win.left.isVisible())
        self.assertEqual(len(win.photos), 2)
        win.redo()
        self.assertEqual(win.groups, [frames])
        idle(win)

    def test_removing_while_cropping_leaves_the_crop(self):
        win = self.open_roll(2)
        win.toggle_crop()
        win.remove_selected_frames()
        idle(win)
        self.assertFalse(win.preview.crop_mode)
        self.assertEqual(len(win.photos), 1)
        self.assertIsNone(win.current.settings.crop)

    def test_the_roll_menu_asks_first(self):
        win = self.open_roll(2)
        g = win.group
        shown = self.choose("Remove Roll from List…")
        asked = self.answer("Cancel")
        win._group_menu(g, QPoint(0, 0))
        self.assertEqual([t for t, _ in shown[0]], ["Contact Sheet…", "Remove Roll from List…"])
        self.assertIn(g.name, asked[0][0])
        self.assertEqual(win.groups, [g])
        self.answer("Remove")
        win._group_menu(g, QPoint(0, 0))
        idle(win)
        self.assertEqual(win.groups, [])
        win.confirm_remove_group(g)                               # gone already
        win.remove_group(g)

    def test_removing_the_open_roll_shows_its_neighbour(self):
        win = self.open_roll(2)
        win.add_rolls([test_roll(2)])
        win.add_frames([test_file()])
        idle(win)
        roll, second, frames = win.groups
        shown = self.choose()
        win._group_menu(frames, QPoint(0, 0))
        self.assertEqual([t for t, _ in shown[0]], ["Remove All Single Frames from List…"])
        win.show_group(second)
        win.remove_group(second)
        self.assertIs(win.group, frames)
        win.remove_group(roll)
        idle(win)
        self.assertEqual((win.group, win.groups), (frames, [frames]))


class MovingAroundTest(WindowTestCase):
    def test_space_goes_on_to_the_next_roll(self):
        win = self.open_roll(2)
        win.add_rolls([test_roll(2)])
        win.show_group(win.groups[0])
        idle(win)
        win.accept_frame()
        self.assertEqual(win.grid.currentRow(), 1)
        win.accept_frame()
        self.assertIs(win.group, win.groups[1])
        self.assertIn("Next roll", self.message())
        win.go_to_frame(1)
        win.accept_frame()                                        # the last frame of the last roll
        self.assertEqual((win.group, win.grid.currentRow()), (win.groups[1], 1))
        win.step_group(+1)
        win.step_group(-1)
        self.assertIs(win.group, win.groups[0])
        win.go_to_frame(7)
        self.assertEqual(win.grid.currentRow(), 0)
        idle(win)

    def test_return_in_a_text_field_only_finishes_typing(self):
        win = self.open_roll(2)
        win._toggle_details(win.group, True)
        pump(0.1)
        win.camera_edit.setFocus()
        self.assertTrue(win._typing())
        for step in (win.step_image, win.step_group):
            step(+1)
        win.go_to_frame(1)
        win.nudge("density", 1)
        win.accept_frame()
        self.assertEqual((win.grid.currentRow(), win.current.settings.density), (0, engine.Settings().density))
        self.assertFalse(win._typing())


class SettingsPageTest(WindowTestCase):
    def test_the_border_width(self):
        win = self.open_frame()
        self.pref("border_px", 80)
        win.border_width.setValue(200)
        self.assertEqual(app.pref("border_px"), 200)
        self.assertGreater(win.preview.border, 0)

    def test_a_flat_field_is_chosen_remembered_and_cleared(self):
        self.pref("flat_field", "")
        win = self.open_roll(2)
        flat = str(test_file("panel", size=(300, 450), border=False, dust=False))
        self.files("")
        win.choose_flat()
        self.assertFalse(win.flat_field)
        self.files(flat)
        win.choose_flat()
        idle(win)
        self.assertEqual({p.settings.flat_field for p in win.photos}, {flat})
        self.assertIn("panel", win.flat_label.text())
        other = window()
        self.assertEqual(other.flat_field, flat, "forgotten at the next start")
        win.clear_flat()
        idle(win)
        self.assertEqual({p.settings.flat_field for p in win.photos}, {None})
        self.assertEqual(app.pref("flat_field"), "")

    def test_the_camera_presets_can_be_edited(self):
        win = self.open_empty()
        store = exif_panel.presets()
        before = list(store.presets["cameras"])
        self.addCleanup(store.set, "cameras", before)
        self.patch(exif_panel.PresetDialog, "names", lambda self: ["Leica M6"])
        edit = [b for b in win.findChildren(app.QPushButton) if b.text() == "Edit…"][0]
        self.patch(exif_panel.PresetDialog, "exec", lambda self: 0)
        edit.click()
        self.assertEqual(store.presets["cameras"], before)
        self.patch(exif_panel.PresetDialog, "exec", lambda self: 1)
        edit.click()
        self.assertEqual(store.presets["cameras"], ["Leica M6"])


class ExportTest(WindowTestCase):
    def setUp(self):
        self.revealed = []
        self.patch(app, "show_in_file_manager", self.revealed.append)
        self.pref("export", "")
        self.out = TMP / "exports" / self.id().rsplit(".", 1)[-1]

    def dialog(self, accept=1, **fields):
        """The export window answers with these fields; returns the scopes it opened with."""
        opened = []

        def run(dlg):
            opened.append(dlg.scope.currentData())
            dlg.dest.setText(str(fields.get("dest", self.out)))
            dlg.size.setCurrentIndex(dlg.size.findData("long_edge"))
            dlg.long_edge.setValue(400)
            dlg.trash.setChecked(fields.get("trash", False))
            dlg.reveal.setChecked(fields.get("reveal", True))
            if "scope" in fields:
                dlg.scope.setCurrentIndex(dlg.scope.findData(fields["scope"]))
            return accept
        self.patch(app.ExportDialog, "exec", run)
        return opened

    def test_a_roll_exports_into_its_own_folder(self):
        win = self.open_roll(2)
        self.dialog(scope="all")
        win.open_export()
        self.written()
        self.assertEqual(len(list((self.out / "Test roll").glob("*.jpg"))), 2)
        self.assertEqual((self.revealed, self.message()), ([str(self.out)], "Exported 2 image(s)."))
        self.assertEqual(json.loads(app.pref("export"))["opts"]["long_edge"], 400, "the choices are not remembered")

    def test_what_stops_an_export(self):
        win = self.open_empty()
        opened = self.dialog()
        win.open_export()
        self.assertIn("Nothing to export", self.message())
        self.assertEqual(opened, [])
        self.add_roll(2)
        self.dialog(accept=0)
        win.open_export()
        self.dialog(dest=" ")
        win.open_export()
        self.assertIn("Choose a folder", self.message())
        self.dialog(trash=True, scope="all")
        asked = self.answer("Cancel")
        win.open_export()
        self.assertIn("2 original scans", asked[0][0])
        win._export([])
        self.assertEqual(self.message(), "Nothing to export.")
        self.assertFalse(self.out.exists())

    def test_the_scans_move_to_the_trash_only_when_confirmed(self):
        win = self.open_roll(2)
        trashed = []
        self.patch(app, "move_to_trash", lambda p: trashed.append(p) or True)
        self.dialog(trash=True, scope="group")
        self.answer(f"Export and Move to {app.TRASH_NAME}")
        win.open_export()
        self.written()
        self.assertEqual((len(trashed), win.groups), (2, []))

    def test_scans_that_cannot_be_moved_stay_in_the_list(self):
        win = self.open_roll(4)
        bad = win.photos[2].path
        self.patch(app, "move_to_trash", lambda p: p != bad)
        asked = self.answer("OK")
        win.toggle_crop()
        win._trash_originals(list(win.photos[1:]))
        self.assertIn("1 could not be moved", self.message())
        idle(win)
        self.assertEqual([p.path.name for p in win.photos], ["frame01.tif", bad.name])
        self.assertIn(bad.name, asked[0][1])

    def test_failed_files_are_named_and_a_second_export_joins(self):
        win = self.open_roll(2)
        asked = self.answer("OK")
        real = engine.export

        def export(path, *a, **k):
            if path.name == "frame01.tif":
                raise OSError("disk full")
            return real(path, *a, **k)
        self.patch(engine, "export", export)
        self.dialog(scope="all", reveal=False)
        with mock.patch("traceback.print_exc"):
            win.open_export()
            win._export(win.photos)
            self.assertEqual(win._export_total, 4)
            self.written()
        self.assertIn("2 file(s) could not be exported", asked[0][0])
        self.assertIn("frame01.tif: disk full", asked[0][1])
        self.assertEqual((self.revealed, self.message()), ([], "Exported 2 image(s) (2 failed)."))

    def test_choosing_the_folder(self):
        win = self.open_roll(2)
        dlg = app.ExportDialog(win, engine.ExportOptions(), {"scope": "all", "dest": "/a"}, selected=0, has_roll=True)
        self.files("")
        dlg._choose_dest()
        self.assertEqual(dlg.dest.text(), "/a")
        self.files("/b")
        dlg._choose_dest()
        self.assertEqual(dlg.options()[1]["dest"], "/b")
        dlg.deleteLater()


class ContactSheetInWindowTest(WindowTestCase):
    def setUp(self):
        self.revealed = []
        self.patch(app, "show_in_file_manager", self.revealed.append)
        self.pref("sheet", "")
        self.out = TMP / "sheets-out" / self.id().rsplit(".", 1)[-1]

    def dialog(self, accept=1, dest=None):
        seen = []

        def run(dlg):
            seen.append(dlg.options())
            dlg.dest.setText(str(self.out if dest is None else dest))
            dlg.paper.setCurrentIndex(dlg.paper.findData("letter"))
            dlg.dpi.setCurrentIndex(0)
            return accept
        self.patch(app.ContactSheetDialog, "exec", run)
        return seen

    def test_a_roll_on_one_sheet(self):
        win = self.open_roll(2)
        seen = self.dialog()
        win.open_contact_sheet()
        win.open_contact_sheet()
        self.assertIn("already being made", self.message())
        self.written()
        sheets = list(self.out.glob("*.jpg"))
        self.assertEqual(self.revealed, [str(s) for s in sheets])
        self.assertEqual(len(sheets), 1)
        with Image.open(sheets[0]) as im:
            self.assertGreater(min(im.size), 500)
        self.assertEqual(self.message(), "Contact sheet: 1 sheet saved.")
        win.open_contact_sheet()
        self.written()
        self.assertEqual(seen[-1][0].paper, "letter", "the last sheet's paper is not remembered")

    def test_what_stops_a_sheet(self):
        win = self.open_empty()
        self.dialog(accept=0)
        win.open_contact_sheet()
        self.assertIn("made from a roll", self.message())
        self.add_roll(2)
        self.pref("sheet", "{broken")
        win.open_contact_sheet()
        self.dialog(dest="")
        win.open_contact_sheet()
        self.assertIn("Choose a folder", self.message())
        for p in win.photos:
            p.failed = True
        win.open_contact_sheet()
        self.assertIn("no frames that can be printed", self.message())
        self.assertEqual((win._sheets, self.revealed), ({}, []))

    def test_a_sheet_that_fails_says_why(self):
        win = self.open_roll(2)
        self.dialog()
        asked = self.answer("OK")
        with mock.patch.object(engine, "contact_sheet", side_effect=OSError("disk full")), mock.patch("traceback.print_exc"):
            win.open_contact_sheet()
            self.written()
        self.assertEqual(asked[0][1], "disk full")
        self.assertEqual((win._sheets, self.revealed), ({}, []))

    def test_the_dialogs_folder(self):
        dlg = app.ContactSheetDialog(None, "Roma", 1, engine.SheetOptions(), "/a", True)
        self.files("")
        dlg._choose_dest()
        self.assertEqual(dlg.options()[1], "/a")
        self.files("/b")
        dlg._choose_dest()
        self.assertEqual(dlg.options()[1:], ("/b", True))
        self.assertEqual(dlg.options()[0], engine.SheetOptions(), "opening the window changes its options")
        dlg.deleteLater()


class SessionTest(WindowTestCase):
    def setUp(self):
        self.session = app.MainWindow._data_dir() / "session.json"
        self.unreadable = self.session.with_name("session.unreadable.json")
        self.forget()
        self.addCleanup(self.forget)

    def forget(self):
        for f in (self.session, self.unreadable):
            f.unlink(missing_ok=True)

    def quit(self):
        e = QCloseEvent()
        self.win.closeEvent(e)
        return e.isAccepted()

    def test_the_window_opens_as_it_was_left(self):
        self.addCleanup(app.settings().remove, "window")
        win = self.open_empty()
        win.setGeometry(40, 50, 700, 560)
        pump(0.1)
        left = win.height()              # the test screen is narrower than the window: only its height is free
        self.assertTrue(self.quit())
        again = app.MainWindow()
        self.addCleanup(close, again)
        again.show()
        pump(0.1)
        self.assertEqual(again.height(), left)

    def test_quitting_from_the_full_screen_photo_keeps_the_window_size(self):
        self.addCleanup(app.settings().remove, "window")
        win = self.open_roll(1)
        win.setGeometry(40, 50, 700, 560)
        pump(0.1)
        left = win.height()
        win.toggle_fullscreen()
        pump(0.2)
        self.assertTrue(self.quit())
        again = app.MainWindow()
        self.addCleanup(close, again)
        again.show()
        pump(0.1)
        self.assertFalse(again.isFullScreen())
        self.assertEqual(again.height(), left)

    def test_the_session_file_follows_the_work(self):
        win = self.open_roll(2)
        win.autosave()
        first = self.session.read_text()
        stamp = self.session.stat().st_mtime_ns
        win.autosave()
        self.assertEqual(self.session.stat().st_mtime_ns, stamp, "written again though nothing changed")
        win.current.settings.density = 1.4
        win.autosave()
        self.assertNotEqual(self.session.read_text(), first)
        win.remove_group(win.group)
        win.autosave()
        self.assertFalse(self.session.exists())

    @unittest.skipIf(sys.platform == "win32", "file locks")
    def test_a_second_window_leaves_the_session_alone(self):
        win = self.open_roll(2)
        win.open_session()
        win.autosave()
        text = self.session.read_text()
        asked = self.answer("Quit Anyway")
        second = window()
        second.open_session()
        self.assertIn("already open", asked[0][0])
        self.assertEqual(second.groups, [])
        second.add_frames([test_file()])
        idle(second)
        second.autosave()
        self.win = second
        self.assertTrue(self.quit())
        self.assertIn("not saved", asked[1][1])
        self.assertEqual(self.session.read_text(), text, "wrote over the first window's work")
        self.win = win
        self.assertTrue(self.quit())
        third = window()                                          # the first one has let go of it
        third.open_session()
        idle(third)
        self.assertTrue(third._autosave_on)
        self.assertEqual(len(third.photos), 2)

    def test_scans_on_a_disk_that_is_away_keep_their_adjustments(self):
        import shutil
        folder, away = TMP / "disk" / "Holiday", TMP / "disk-away"
        self.addCleanup(shutil.rmtree, TMP / "disk", ignore_errors=True)
        shutil.copytree(test_roll(2), folder)
        win = self.win = window()
        win.add_rolls([folder])
        self.add_roll(2)
        win.groups[0].photos[1].settings.density = 1.4
        self.assertTrue(self.quit())

        folder.parent.rename(away)
        asked = self.answer("Keep")
        without = window()
        without.open_session()
        idle(without)
        self.assertIn("Holiday", asked[0][0])
        self.assertEqual([len(g.photos) for g in without.groups], [2])
        self.assertTrue(without.autosave())
        self.assertEqual([g["name"] for g in json.loads(self.session.read_text())["groups"]], ["Holiday", "Test roll"])

        away.rename(folder.parent)                                # connected again, and its folder dropped
        without.add_rolls([folder])
        idle(without)
        self.assertEqual([g.name for g in without.groups], ["Test roll", "Holiday"])
        self.assertEqual(without.photos[1].settings.density, 1.4)
        self.win = without
        self.assertTrue(self.quit())

        (folder / "frame01.tif").rename(folder / "elsewhere.tif")      # one frame of it only
        one = window()
        one.open_session()
        idle(one)
        self.assertEqual([len(g.photos) for g in one.groups], [2, 1])
        one.autosave()
        self.assertEqual([Path(p["path"]).name for p in json.loads(self.session.read_text())["groups"][1]["photos"]],
                         ["frame01.tif", "frame02.tif"])

    def test_missing_scans_can_be_forgotten(self):
        self.session.write_text(json.dumps({"groups": [{"kind": "roll", "name": "Gone", "photos": [{"path": "/gone/scan.tif"}]}]}))
        self.answer("Forget")
        win = self.open_empty()
        win.open_session()
        self.assertFalse(self.session.exists())

    def test_a_session_that_does_not_open_is_kept_aside(self):
        entry = {"kind": "roll", "name": "Odd", "photos": [{"path": str(test_file()), "samplers": 5}]}
        for text in ("{half a fi", "[]", json.dumps({"groups": [entry]})):
            with self.subTest(text[:10]):
                self.forget()
                self.session.write_text(text)
                self.answer("OK")
                win = window()
                with mock.patch("traceback.print_exc"):
                    win.open_session()
                idle(win)
                self.assertEqual(self.unreadable.read_text(), text)
                win._session_lock.close()

    def test_a_session_from_another_version_still_opens(self):
        win = self.open_roll(2)
        data = json.loads(json.dumps(win._session()))
        group = data["groups"][0]
        group["photos"][0]["settings"]["a_setting_of_tomorrow"] = 1
        group["photos"][1]["path"] = "/gone/scan.tif"
        data["groups"].append({"kind": "roll", "name": "Gone", "photos": [{"path": "/gone/scan.tif"}]})
        win.remove_group(win.group)
        win.restore_session(data)
        idle(win)
        self.assertEqual([len(g.photos) for g in win.groups], [1])

    def test_a_disk_that_cannot_be_written(self):
        win = self.open_roll(2)
        with mock.patch.object(Path, "write_text", side_effect=OSError("disk full")):
            self.assertFalse(win.autosave())
            self.assertIn("disk full", self.message())
            asked = self.answer("Go Back")
            self.assertFalse(self.quit(), "quit although the changes could not be saved")
            self.assertIn("disk full", asked[0][1])
        self.assertFalse(self.session.exists())
        self.assertTrue(win.autosave(), "not tried again")

    def test_quitting_with_work_running(self):
        win = self.open_roll(2)
        win._export_left, win._export_total = 3, 10
        win._sheets[win.group] = True
        asked = self.answer("Go Back")
        self.assertFalse(self.quit())
        self.assertEqual(asked[0][0], "Quit now?")
        self.assertIn("7 of 10 files", asked[0][1])
        self.assertIn("contact sheet", asked[0][1])
        self.answer("Quit Anyway")
        self.assertTrue(self.quit())
        win._export_left = 0
        win._sheets.clear()


class StartTest(AppTestCase):
    """Starting the app (its event loop left out)."""

    def start(self, *args, env=None, platform="linux"):
        opened = []

        class Window(app.MainWindow):
            def __init__(self):
                super().__init__()
                opened.append(self)

            def open_session(self):
                opened.append("opened the session")
        fake = mock.Mock(return_value=mock.Mock(exec=lambda: 0))
        self.patch(app, "MainWindow", Window)
        with mock.patch.object(app, "QApplication", fake), mock.patch.object(sys, "argv", ["dumbconvert", *args]), \
                mock.patch.object(sys, "platform", platform), mock.patch.dict(os.environ, env or {}), \
                mock.patch.object(os, "execv", side_effect=OSError) as again:
            if not env:
                os.environ.pop("MallocSpaceEfficient", None)
            with self.assertRaises(SystemExit) as end:
                app.main()
        self.addCleanup(qapp.setStyleSheet, app.make_style())
        return opened, end.exception.code, again

    def test_it_opens_a_window_with_the_folders_given(self):
        opened, code, again = self.start(str(test_roll(2)))
        win = opened[0]
        self.assertEqual((code, opened[1]), (0, "opened the session"))
        again.assert_not_called()
        self.assertTrue(win._autosave_timer.isActive())
        win._autosave_timer.stop()
        idle(win)
        self.assertEqual(len(win.photos), 2)
        from support import close
        win.hide()
        close(win)

    def test_a_mac_starts_it_again_with_its_memory_setting(self):
        opened, code, again = self.start("a.tif", platform="darwin")
        self.assertEqual(again.call_args.args[1][1:], ["-m", "dumbconvert", "a.tif"])
        self.assertEqual(code, 0, "it could not restart, and did not carry on")
        opened[0]._autosave_timer.stop()
        opened, code, again = self.start(platform="darwin", env={"MallocSpaceEfficient": "1"})
        again.assert_not_called()
        opened[0]._autosave_timer.stop()

    def test_the_self_test_ends_with_its_result(self):
        with mock.patch.object(app, "self_test", return_value=1) as check:
            _opened, code, _again = self.start("scan.tif", env={"DUMBCONVERT_SELFTEST": "1"})
        check.assert_called_once_with("scan.tif")
        self.assertEqual(code, 1)

    def test_the_self_test_reports_a_missing_library(self):
        out = io.StringIO()
        with mock.patch.object(engine, "contact_sheet", side_effect=ImportError("no fonts")), \
                mock.patch("sys.stdout", out), mock.patch("traceback.print_exc"):
            code = app.self_test(str(test_file("small", size=(600, 900))))
        self.assertEqual(code, 1)
        self.assertIn("SELFTEST FAIL contact sheet: no fonts", out.getvalue())
        self.assertIn("SELFTEST FAILED: contact sheet\n", out.getvalue(), "something else failed too")

    def test_without_a_console_errors_go_to_a_log(self):
        log = app.MainWindow._data_dir() / "dumbconvert.log"
        old = log.with_name("dumbconvert.old.log")
        self.addCleanup(lambda: [f.unlink(missing_ok=True) for f in (log, old)])
        log.write_text("the run before")
        with mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            app._log_without_console()
            print("broken", file=sys.stderr)
            sys.stderr.close()
        self.assertIn("broken", log.read_text())
        self.assertEqual(old.read_text(), "the run before")
        with mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None), \
                mock.patch.object(Path, "mkdir", side_effect=OSError):
            app._log_without_console()                            # nowhere to write: starts all the same
            self.assertIsNone(sys.stderr)

    def test_the_vintage_theme(self):
        self.addCleanup(app.apply_theme, False)
        app.apply_theme(True)
        self.assertIn("border-radius: 0px", app.make_style())
        win = window()
        win.add_frames([test_file()])
        idle(win)
        painted(win)


if __name__ == "__main__":
    unittest.main()
