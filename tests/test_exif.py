"""Dates, places, cameras and lenses: read from what is typed, set per roll or per frame, written into the export."""

import io
import json
import time
import unittest
from datetime import date

import piexif
from PySide6.QtCore import QDate, QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDateEdit, QWidget

import support
from support import AppTestCase, engine, exif_panel, idle, pump


def forget_presets():
    support._isolated_settings().remove(exif_panel.PRESETS_KEY)
    exif_panel._store = None


class DateTextTest(unittest.TestCase):
    def test_dates_typed_any_common_way(self):
        for text, want in {
            "": "", "   ": "",
            "2024-06-21": "2024-06-21", "2024/6/1": "2024-06-01", "20240621": "2024-06-21",
            "21/06/2024": "2024-06-21", "21.6.24": "2024-06-21",
            "06/21/2024": "2024-06-21",                      # can only be month first
            "21 June 2024": "2024-06-21", "June 21, 2024": "2024-06-21", "21 giugno 2024": "2024-06-21",
            "3 Dec 95": "1995-12-03",
            "June 2024": "2024-06", "2024-06": "2024-06", "06/2024": "2024-06", "2024": "2024",
            "21/06/2024 14:30": "2024-06-21 14:30", "2024-06-21T9:05:10": "2024-06-21 09:05",
        }.items():
            with self.subTest(text):
                self.assertEqual(engine.normalize_date(text), want)

    def test_what_is_not_a_date_is_refused(self):
        for text in ("hello", "31/02/2024", "June", "1 2", "1500", str(date.today().year + 1), "1 2 3 4", "20241399"):
            with self.subTest(text):
                self.assertIsNone(engine.normalize_date(text))


class CoordinatesTest(unittest.TestCase):
    def test_coordinates_as_maps_give_them(self):
        for text, want in {
            "35.0116, 135.7681": (35.0116, 135.7681), "35.0116 135.7681": (35.0116, 135.7681),
            "33.8688° S, 151.2093° E": (-33.8688, 151.2093), "40.7128° N, 74.0060° W": (40.7128, -74.006),
            "-33.8688, -70.5": (-33.8688, -70.5),
            "https://www.google.com/maps/@35.0116,135.7681,15z": (35.0116, 135.7681),
            "https://maps.apple.com/?ll=35.0116,135.7681&q=Kyoto": (35.0116, 135.7681),
            "https://maps.apple.com/place?coordinate=35.0116%2C135.7681&name=Kyoto": (35.0116, 135.7681),
            "https://www.google.com/maps?q=-33.8688,151.2093": (-33.8688, 151.2093),
            "geo:35.0116,135.7681": (35.0116, 135.7681),
            "(35.0116, 135.7681)": (35.0116, 135.7681), "35.0116;135.7681": (35.0116, 135.7681), "10,20": (10, 20),
            "33.8688 s 70.5 w": (-33.8688, -70.5), "S 33.8688, W 70.5": (-33.8688, -70.5),
            "35.0116N135.7681E": (35.0116, 135.7681), "\u221233.8688, 70.5": (-33.8688, 70.5),
            "135.7681° E, 35.0116° N": (35.0116, 135.7681),
        }.items():
            with self.subTest(text):
                self.assertEqual(engine.parse_gps(text), want)

    def test_degrees_minutes_and_seconds(self):
        for text, want in {
            "35°00'42.0\"N 135°46'05.2\"E": (35.011667, 135.768111),      # Google Maps
            "35° 0′ 42″ N, 135° 46′ 5.2″ E": (35.011667, 135.768111),
            "35°00’42.0”N 135°46’05.2”E": (35.011667, 135.768111),
            "35°00'42.0''N 135°46'05.2''E": (35.011667, 135.768111),
            "35°00'42.0\"N135°46'05.2\"E": (35.011667, 135.768111),
            "33°52'7.7\"S 70°30'W": (-33.868806, -70.5), "35° 0.7' N, 135° 46.1' E": (35.011667, 135.768333),
            "-0°30', 10°15'": (-0.5, 10.25),
        }.items():
            with self.subTest(text):
                got = engine.parse_gps(text)
                self.assertIsNotNone(got)
                self.assertAlmostEqual(got[0], want[0], places=5)
                self.assertAlmostEqual(got[1], want[1], places=5)

    def test_what_is_not_a_place_on_earth_is_refused(self):
        for text in ("", None, "Kyoto", "35.0116", "95, 10", "10, 190", "35,0116 135,7681", "3511",
                     "Route 66, 10 Main Street", "10 Main Street, 90210", "35°70'N 135°46'E", "35 N, 40 N", "10 E, 20 E",
                     "10 20 30", "N 35 S, E 10", "35 0 42 N 135 46 5 E"):
            with self.subTest(text):
                self.assertIsNone(engine.parse_gps(text))


def feature(name, lat, lon, **props):
    return {"properties": {"name": name, **props}, "geometry": {"coordinates": [lon, lat]}}


class PlaceSearchTest(AppTestCase):
    """The place search, without the internet."""

    def setUp(self):
        exif_panel._place_cache.clear()
        self.addCleanup(exif_panel._place_cache.clear)
        self.asked, self.places = [], [feature("Kyoto", 35.01, 135.77, state="Kyoto Prefecture", country="Japan"),
                                       feature("Kyoto", 35.02, 135.78, state="Kyoto Prefecture", country="Japan"),
                                       feature("Kyotango", 35.62, 135.06, country="Japan")]

        def urlopen(req, timeout):
            self.asked.append(req)
            if self.places is None:
                raise OSError("offline")
            return io.BytesIO(json.dumps({"features": self.places}).encode())
        self.patch(exif_panel.urllib.request, "urlopen", urlopen)

    def field(self):
        host = QWidget()
        host.resize(600, 500)
        f = exif_panel.LocationField()
        f.setParent(host)
        f.setGeometry(20, 20, 250, 28)
        host.show()
        host.activateWindow()
        f.setFocus()
        self.addCleanup(host.deleteLater)
        self.picked, self.typed = [], []
        f.picked.connect(lambda *a: self.picked.append(a))
        f.coords_typed.connect(self.typed.append)
        self.host = host
        return f

    def search(self, f, text):
        f.clear()
        f._list.clear()                                   # the last search's rows
        QTest.keyClicks(f, text)
        end = time.time() + 10
        while time.time() < end and not (self.rows(f) and "Searching" not in self.rows(f)[0]):
            pump(0.05)
        return self.rows(f)

    @staticmethod
    def rows(f):
        return [f._list.itemWidget(f._list.item(i)).text() for i in range(f._list.count())]

    def test_the_same_place_is_listed_once_and_asked_for_once(self):
        got = exif_panel.search_places("Kyoto")
        self.assertEqual(got, [("Kyoto", "Kyoto Prefecture, Japan", 35.01, 135.77), ("Kyotango", "Japan", 35.62, 135.06)])
        self.assertEqual(exif_panel.search_places(" kyoto "), got)
        self.assertEqual(len(self.asked), 1, "the same words were sent twice")
        self.assertIn("q=Kyoto", self.asked[0].full_url)
        self.assertTrue(self.asked[0].get_header("User-agent").startswith("DumbConvert/"))

    def test_the_kept_answers_do_not_grow_for_ever(self):
        exif_panel._place_cache.update({str(i): [] for i in range(301)})
        exif_panel.search_places("Kyoto")
        self.assertEqual(list(exif_panel._place_cache), ["kyoto"])

    def test_a_place_is_picked_with_the_keys(self):
        f = self.field()
        rows = self.search(f, "Kyo")
        self.assertEqual(len(rows), 2)
        for key in (Qt.Key_Up, Qt.Key_Down, Qt.Key_Down):          # neither end is passed
            wants = QKeyEvent(QEvent.ShortcutOverride, key, Qt.NoModifier)
            QApplication.sendEvent(f, wants)
            self.assertTrue(wants.isAccepted(), "an open list left its keys to the window's shortcuts")
            QTest.keyClick(f, key)
        QTest.keyClick(f, Qt.Key_Return)
        self.assertEqual(self.picked, [("Kyotango, Japan", 35.62, 135.06)])
        self.assertEqual(f.text(), "Kyotango, Japan")
        self.assertFalse(f._list.isVisible())

    def test_a_click_picks_and_esc_closes(self):
        f = self.field()
        self.search(f, "Kyo")
        QTest.keyClick(f, Qt.Key_Escape)
        self.assertFalse(f._list.isVisible())
        self.search(f, "Kyot")
        f._list.itemClicked.emit(f._list.item(0))
        self.assertEqual(self.picked, [("Kyoto, Kyoto Prefecture, Japan", 35.01, 135.77)])

    def test_nothing_found_and_offline_say_so_and_cannot_be_picked(self):
        f = self.field()
        self.places = []
        self.assertIn("No places found", self.search(f, "Xyzzy")[0])
        f._list.itemClicked.emit(f._list.item(0))
        self.assertEqual(self.picked, [])
        self.places = None
        self.assertIn("not available", self.search(f, "Offline")[0])

    def test_short_text_and_coordinates_are_not_searched(self):
        f = self.field()
        for text in ("Ky", "35.01, 135.77"):
            f.clear()
            QTest.keyClicks(f, text)
            pump(0.7)
        self.assertEqual(self.asked, [])
        QTest.keyClick(f, Qt.Key_Return)
        self.assertEqual(self.typed, ["35.01, 135.77"])

    def test_an_answer_that_comes_late_is_dropped(self):
        f = self.field()
        f.setText("Osaka")
        f._on_results("Kyoto", [("Kyoto", "Japan", 35.0, 135.0)])
        self.assertEqual(self.rows(f), [])

    def test_leaving_the_field_closes_the_list(self):
        f = self.field()
        self.search(f, "Kyo")
        f.clearFocus()
        pump(0.4)
        self.assertFalse(f._list.isVisible())


class DateFieldTest(unittest.TestCase):
    def setUp(self):
        self.d = exif_panel.DateField()
        self.addCleanup(self.d.deleteLater)
        self.d.show()
        self.got = []
        self.d.changed_iso.connect(self.got.append)

    def test_a_date_shown_is_not_an_edit_and_a_picked_one_is(self):
        self.d.set_iso("2024-06-21")
        self.assertEqual((self.d.iso(), self.got), ("2024-06-21", []))
        self.d.setDate(QDate(2023, 1, 2))
        self.assertEqual(self.got, ["2023-01-02"])

    def test_a_partial_or_broken_date(self):
        for text, want in (("2024", "2024-01-01"), ("2024-06", "2024-06-01"), ("2024-13-40", ""), ("", ""), ("soon", "")):
            with self.subTest(text):
                self.d.set_iso(text)
                self.assertEqual(self.d.iso(), want)
        self.assertTrue(self.d.property("empty"))

    def test_delete_clears_the_date(self):
        for key in (Qt.Key_Delete, Qt.Key_Backspace):          # Backspace is "delete" on a Mac's keyboard
            with self.subTest(key):
                self.d.set_iso("2024-05-06")
                self.got.clear()
                self.d.setFocus()
                QTest.keyClick(self.d, key)
                self.assertEqual((self.d.iso(), self.got), ("", [""]))
                self.assertEqual(self.d.text(), "No date")
                QTest.keyClick(self.d, key)                    # nothing left to clear
                self.assertEqual((self.d.iso(), self.got), ("", [""]))

    def test_delete_while_typing_corrects_the_typing(self):
        self.d.set_iso("2024-05-06")
        self.d.setFocus()
        self.d.setSelectedSection(QDateEdit.DaySection)
        QTest.keyClicks(self.d, "1")
        QTest.keyClick(self.d, Qt.Key_Backspace)
        QTest.keyClicks(self.d, "2")
        self.assertEqual(self.got, [])
        QTest.keyClick(self.d, Qt.Key_Return)
        self.assertEqual((self.d.iso(), self.got), ("2024-05-02", ["2024-05-02"]))

    def test_a_click_anywhere_opens_the_calendar_on_this_month(self):
        QTest.mouseClick(self.d, Qt.LeftButton, Qt.NoModifier, self.d.rect().center() / 2)
        pump(0.2)
        cal = self.d.calendarWidget()
        self.assertTrue(cal.isVisible())
        self.assertEqual((cal.yearShown(), cal.monthShown()), (date.today().year, date.today().month))
        cal.window().close()


class PresetTest(AppTestCase):
    def setUp(self):
        forget_presets()
        self.addCleanup(forget_presets)

    def field(self):
        f = exif_panel.PresetField("cameras", "Camera")
        f.show()
        self.addCleanup(f.deleteLater)
        self.got = []
        f.committed.connect(self.got.append)
        return f

    def test_presets_are_saved_once_each(self):
        store = exif_panel.presets()
        for name in ("Leica M6", " Leica M6 ", "", "Nikon FM2"):
            store.add("cameras", name)
        self.assertEqual(exif_panel.PresetStore().presets, {"cameras": ["Leica M6", "Nikon FM2"], "lenses": []})

    def test_broken_presets_start_empty(self):
        support._isolated_settings().setValue(exif_panel.PRESETS_KEY, "{oops")
        self.assertEqual(exif_panel.PresetStore().presets, {"cameras": [], "lenses": []})

    def test_typing_commits_once(self):
        f = self.field()
        QTest.keyClicks(f, " Leica M6 ")
        QTest.keyClick(f, Qt.Key_Return)
        QTest.keyClick(f, Qt.Key_Return)
        self.assertEqual(self.got, ["Leica M6"])

    def test_the_menu_saves_the_value_and_offers_it_next_time(self):
        f = self.field()
        menus = self.choose(module=exif_panel)
        f._open_menu()
        self.assertEqual(menus[0], [("No presets yet", False), ("Save as Preset", False), ("Edit Presets…", True)])
        f.setPlaceholderText("Nikon FM2" + exif_panel.FROM_ROLL)        # empty, showing the roll's camera
        menus = self.choose("Save “Nikon FM2” as Preset", exif_panel)
        f._open_menu()
        self.assertEqual(exif_panel.presets().presets["cameras"], ["Nikon FM2"])
        self.assertTrue(f.property("saved"), "the field did not light up")
        self.choose("Nikon FM2", exif_panel)
        f._open_menu()
        self.assertEqual((f.text(), self.got), ("Nikon FM2", ["Nikon FM2"]))
        pump(1.0)
        self.assertFalse(f.property("saved"), "the field stayed lit")

    def test_editing_the_list(self):
        exif_panel.presets().set("cameras", ["Leica M6", "Nikon FM2"])
        f = self.field()

        def edit(dlg):
            remove = next(b for b in dlg.findChildren(exif_panel.QPushButton) if b.text() == "Remove")
            dlg.list.setCurrentRow(0)
            remove.click()
            next(b for b in dlg.findChildren(exif_panel.QPushButton) if b.text() == "Add").click()
            dlg.list.item(1).setText(" Olympus XA ")
            dlg._add("  ")                                # left empty: not kept
            return answer
        self.patch(exif_panel.PresetDialog, "exec", edit)
        answer = 0
        f._edit()
        self.assertEqual(exif_panel.presets().presets["cameras"], ["Leica M6", "Nikon FM2"], "Cancel kept the edit")
        answer = 1
        f._edit()
        self.assertEqual(exif_panel.presets().presets["cameras"], ["Nikon FM2", "Olympus XA"])
        self.assertEqual(f._model.stringList(), ["Nikon FM2", "Olympus XA"], "the suggestions kept the old list")


class ExifTabTest(AppTestCase):
    """The roll's details are every frame's defaults; the Exif tab gives a frame its own."""

    def setUp(self):
        forget_presets()
        self.addCleanup(forget_presets)
        self.lit = []                                     # fields that lit up (their timers would outlive the window)
        self.patch(exif_panel, "flash", lambda w, ms=0: self.lit.append(w))

    def tearDown(self):
        if self.win is not None:
            self.win.exif_panel._note_timer.stop()
        super().tearDown()

    def open_exif(self, frames=3):
        win = self.open_roll(frames)
        win.set_tab(1)
        self.fields = win.exif_panel.widgets
        return win

    def select(self, *rows):
        g = self.win.grid
        g.setCurrentRow(rows[0])
        for r in rows[1:]:
            g.item(r).setSelected(True)

    def type_into(self, w, text):
        w.setFocus()
        w.selectAll()
        QTest.keyClicks(w, text)
        QTest.keyClick(w, Qt.Key_Return)

    def bar(self, text):
        next(b for b in self.win.toolbar_exif.findChildren(support.app.QPushButton) if b.text() == text).click()

    def test_the_rolls_details_show_behind_every_frame(self):
        win = self.open_exif()
        self.type_into(win.camera_edit, "Nikon FM2")
        self.type_into(win.lens_edit, "50mm f/1.8")
        win.date_edit.setDate(QDate(2024, 6, 21))
        win.place_edit.picked.emit("Kyoto, Japan", 35.0116, 135.7681)
        g = win.group
        self.assertEqual((g.camera, g.lens, g.date, g.location, g.location_label),
                         ("Nikon FM2", "50mm f/1.8", "2024-06-21", "35.011600, 135.768100", "Kyoto, Japan"))
        self.assertEqual(self.lit, [win.camera_edit, win.lens_edit, win.date_edit, win.place_edit])
        self.assertIn("location Kyoto", win.statusBar().currentMessage())
        self.assertEqual(self.fields["camera_model"].placeholderText(), "Nikon FM2" + exif_panel.FROM_ROLL)
        self.assertEqual(self.fields["gps"].placeholderText(), "Kyoto, Japan" + exif_panel.FROM_ROLL)
        self.assertEqual(self.fields["capture_date"].iso(), "2024-06-21")
        win.place_edit.coords_typed.emit("-33.8688, 151.2093")
        self.assertEqual((g.location, g.location_label), ("-33.868800, 151.209300", ""))
        win.place_edit.coords_typed.emit("")
        self.assertEqual(g.location, "")

    def test_a_frames_own_value_wins_until_it_is_cleared(self):
        win = self.open_exif()
        win.group.camera = "Nikon FM2"
        self.select(1)
        self.type_into(self.fields["camera_model"], "Leica M6")
        self.assertEqual([win.exif_value(p, "camera_model") for p in win.photos], ["Nikon FM2", "Leica M6", "Nikon FM2"])
        self.assertIn("Saved · 1 frame", win.exif_panel.saved_note.text())
        self.fields["camera_model"].set_value("")
        win.exif_panel._emit("camera_model", "")
        self.assertEqual(win.exif_value(win.photos[1], "camera_model"), "Nikon FM2")

    def test_an_edit_reaches_the_selection_and_mixed_values_say_so(self):
        win = self.open_exif()
        self.select(0)
        self.type_into(self.fields["lens_model"], "35mm")
        self.fields["capture_date"].setDate(QDate(2024, 6, 21))
        stock = engine.film_stocks()[0]["id"]
        box = self.fields["film_stock_id"]
        box.activated.emit(box.findData(stock))
        self.select(0, 1)
        win.refresh_exif()
        self.assertEqual(win.exif_panel.info.text(), "2 frames")
        self.assertEqual(self.fields["lens_model"].placeholderText(), exif_panel.MULTIPLE)
        self.assertEqual(box.lineEdit().placeholderText(), exif_panel.MULTIPLE)
        self.assertEqual(self.fields["capture_date"].specialValueText(), exif_panel.MULTIPLE)
        self.type_into(self.fields["lens_model"], "50mm")
        self.assertEqual([p.exif.get("lens_model") for p in win.photos], ["50mm", "50mm", None])

    def test_a_place_is_kept_by_name_and_coordinates_replace_it(self):
        win = self.open_exif()
        self.select(0)
        self.fields["gps"].picked.emit("Kyoto, Japan", 35.0116, 135.7681)
        p = win.current
        self.assertEqual((p.exif["gps"], p.exif["gps_label"]), ("35.011600, 135.768100", "Kyoto, Japan"))
        self.assertEqual(self.fields["gps"].text(), "Kyoto, Japan")
        win.on_exif_edited("gps", "https://maps.google.com/@10.5,20.5,15z")
        self.assertEqual(p.exif["gps"], "10.500000, 20.500000")
        self.assertNotIn("gps_label", p.exif)

    def test_leaving_the_place_field_keeps_the_place_you_picked(self):
        """An address with two numbers in it is not taken for coordinates."""
        self.patch(exif_panel, "flash", lambda *_a, **_k: None)   # its timer outlives the window
        win = self.open_roll(2)
        label = "Route 66, 10 Main Street"
        win.on_roll_place(label, 34.5, -117.2)
        win.place_edit.setText(label)
        win.place_edit.editingFinished.emit()
        self.assertEqual((win.group.location, win.group.location_label), ("34.500000, -117.200000", label))

    def test_what_is_not_understood_changes_nothing(self):
        win = self.open_exif()
        self.select(0)
        win.on_exif_edited("capture_date", "someday")
        self.assertIn("not a date", win.statusBar().currentMessage())
        win.on_exif_edited("gps", "somewhere")
        self.assertIn("not understood", win.statusBar().currentMessage())
        self.assertEqual(win.current.exif, {})

    def test_copy_and_paste(self):
        win = self.open_exif()
        self.select(0)
        for text in ("Paste to Selected", "Paste to Whole Roll"):
            self.bar(text)
            self.assertIn("Copy EXIF", win.statusBar().currentMessage())
        first = win.current
        first.exif.update(camera_model="Leica M6", gps="1.000000, 2.000000", gps_label="Somewhere")
        self.bar("Copy EXIF")
        self.select(1)
        self.bar("Paste to Selected")
        self.assertEqual([p.exif.get("camera_model") for p in win.photos], ["Leica M6", "Leica M6", None])
        first.exif.pop("gps_label")                       # coordinates without a name: no old name may stay
        self.select(0)
        self.bar("Copy EXIF")
        self.bar("Paste to Whole Roll")
        self.assertEqual([p.exif.get("camera_model") for p in win.photos], ["Leica M6"] * 3)
        self.assertNotIn("gps_label", win.photos[1].exif)
        self.select(1, 2)
        self.bar("Clear Selected")
        self.assertEqual([bool(p.exif) for p in win.photos], [True, False, False])

    def test_a_frames_values_become_the_rolls(self):
        win = self.open_exif()
        self.select(1)
        stock = next(d for d in engine.film_stocks() if d["colorType"] == "B&W Negative")
        win.current.exif.update(camera_model="Leica M6", film_stock_id=stock["id"], gps="1.000000, 2.000000",
                                gps_label="Somewhere", capture_date="2024-06-21")
        self.bar("Set as Roll Defaults")
        g = win.group
        self.assertEqual((g.camera, g.date, g.location, g.location_label, g.stock_id),
                         ("Leica M6", "2024-06-21", "1.000000, 2.000000", "Somewhere", stock["id"]))
        self.assertEqual(win.current.exif, {}, "the frame kept its own copy")
        self.assertTrue(all(p.settings.grayscale for p in win.photos), "the roll does not convert for its new film")
        idle(win)

    def test_single_frames_have_no_roll_defaults(self):
        win = self.open_frame()
        win.set_tab(1)
        self.bar("Set as Roll Defaults")
        self.assertIn("need a roll", win.statusBar().currentMessage())

    def test_no_frame_no_fields(self):
        win = self.win = support.window()
        win.set_tab(1)
        self.assertEqual(win.exif_panel.info.text(), "No frame selected")
        self.assertFalse(win.exif_panel.isEnabled())


class ExportedExifTest(unittest.TestCase):
    """What was typed is in the exported file, where Photos and Lightroom look for it."""

    META = {"camera_make": "Nikon", "camera_model": "FM2", "lens_model": "50mm f/1.8", "capture_date": "1997-09-30",
            "gps": "35.5, -120.25"}

    def test_every_format_that_holds_exif_says_when_and_with_what(self):
        meta = engine.metadata_from_exif(self.META, "Roll 1", 7)
        opts = {"size": "long_edge", "long_edge": 400}
        for fmt in ("jpg", "tif", "webp", "heic", "avif", "png"):
            with self.subTest(fmt):
                out = engine.export(support.test_file(), support.TMP / "exif-out", engine.Settings(),
                                    engine.ExportOptions(fmt=fmt, **opts), meta)
                from PIL import Image
                import pillow_heif
                pillow_heif.register_heif_opener()
                with Image.open(out) as im:
                    ex = im.getexif()
                    self.assertIn("FM2", str(ex.get(272)))
                    self.assertEqual(str(ex.get_ifd(0x8769).get(36867))[:10], "1997:09:30")
                    if fmt == "tif":                # NegPy keeps a TIFF's place in its XMP packet
                        import tifffile
                        with tifffile.TiffFile(out) as t:
                            xmp = bytes(t.pages[0].tags[700].value).decode()
                        self.assertIn("<exif:GPSLatitude>35,30.0000N<", xmp)
                    else:
                        gps = ex.get_ifd(0x8825)
                        self.assertEqual((gps.get(1), gps.get(3)), ("N", "W"))

    def test_the_place_is_in_degrees_minutes_and_seconds(self):
        out = engine.export(support.test_file(), support.TMP / "exif-out", engine.Settings(),
                            engine.ExportOptions(size="long_edge", long_edge=400), engine.metadata_from_exif(self.META))
        gps = piexif.load(str(out))["GPS"]

        def degrees(v):
            return sum(n / d / 60 ** i for i, (n, d) in enumerate(v))
        self.assertAlmostEqual(degrees(gps[piexif.GPSIFD.GPSLatitude]), 35.5, places=4)
        self.assertAlmostEqual(degrees(gps[piexif.GPSIFD.GPSLongitude]), 120.25, places=4)

    def test_the_film_comes_from_the_catalogue(self):
        stock = next(d for d in engine.film_stocks() if d.get("iso"))
        meta = engine.metadata_from_exif({"film_stock_id": stock["id"], "push_pull": 1})
        self.assertEqual((meta.film, meta.film_iso, meta.push_pull), (stock["displayName"], stock["iso"], 1))
        self.assertIsNone(engine.metadata_from_exif({}).gps_latitude)


if __name__ == "__main__":
    unittest.main()
