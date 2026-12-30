"""The engine around the conversion: scans read, flat fields, names, exports, contact sheets, white balance."""

import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import piexif
import tifffile
from PIL import Image

from support import TMP, engine, negative, test_file, test_roll


def folder(name) -> Path:
    f = TMP / "files" / name
    f.mkdir(parents=True, exist_ok=True)
    return f


class FileNameTest(unittest.TestCase):
    TOKENS = {"name": "P101", "roll": "Roma 24", "film": "Gold/200", "frame": "03", "camera": ""}

    def test_patterns(self):
        for pattern, want in {
            "{name}": "P101", "{roll}_{frame}": "Roma 24_03", "{film}": "Gold-200", "{nothing}{name}": "P101",
            "": "P101", "{camera}": "P101",                        # nothing left: the scan's own name
            "a:b*c?": "a-b-c", "roll {": "roll", "{roll": "roll", "{0}x": "0x",     # half typed: keep the words
            "../../etc": "etc",
        }.items():
            with self.subTest(pattern):
                self.assertEqual(engine.file_name(pattern, self.TOKENS), want)

    def test_a_taken_name_gets_a_number(self):
        engine.new_export_batch()
        self.addCleanup(engine.new_export_batch)
        f = folder("names") / "a.jpg"
        f.write_text("x")
        self.assertEqual(engine.unique_path(f, False).name, "a (2).jpg")
        self.assertEqual(engine.unique_path(f, False).name, "a (3).jpg", "two frames of one export share a file")
        self.assertEqual(engine.unique_path(f, True).name, "a.jpg")
        self.assertEqual(engine.unique_path(f, True).name, "a (4).jpg", "one export wrote over its own file")
        engine.new_export_batch()
        self.assertEqual(engine.unique_path(f, True).name, "a.jpg", "a later export cannot overwrite")


class ScanInfoTest(unittest.TestCase):
    def photo(self, name, **tags):
        exif = {"0th": {piexif.ImageIFD.Make: tags.get("make", ""), piexif.ImageIFD.Model: tags.get("model", "")},
                "Exif": {k: v for k, v in tags.get("exif", {}).items()}}
        f = folder("info") / name
        Image.new("RGB", (60, 40), "orange").save(f, exif=piexif.dump(exif))
        return f

    def test_the_scans_exposure(self):
        E = piexif.ExifIFD
        fast = self.photo("fast.jpg", exif={E.ExposureTime: (1, 125), E.FNumber: (8, 1), E.ISOSpeedRatings: 100})
        self.assertEqual(engine.scan_exposure(fast), ("1/125", "f/8", "ISO 100"))
        slow = self.photo("slow.jpg", exif={E.ExposureTime: (2, 1), E.FNumber: (0, 1)})      # 0: a manual lens
        self.assertEqual(engine.scan_exposure(slow), ("2s", "", ""))
        self.assertEqual(engine.scan_exposure(folder("info") / "missing.jpg"), ("", "", ""))

    def test_the_scanning_camera(self):
        E = piexif.ExifIFD
        d = engine.scan_details(self.photo("a.jpg", make="Canon", model="Canon EOS R5", exif={E.LensModel: "100mm Macro"}))
        self.assertEqual((d["camera"], d["lens"], d["size"], d["type"]), ("Canon EOS R5", "100mm Macro", (60, 40), "JPG"))
        self.assertGreater(d["bytes"], 0)
        d = engine.scan_details(self.photo("b.jpg", make="SONY", model="ILCE-7M4", exif={E.LensModel: "NO-LENS"}))
        self.assertEqual((d["camera"], d["lens"]), ("SONY ILCE-7M4", ""))

    def test_a_file_that_is_gone_or_broken_says_nothing(self):
        broken = folder("info") / "broken.dng"
        broken.write_bytes(b"not a raw")
        for f in (broken, folder("info") / "gone.tif"):
            with self.subTest(f.name):
                self.assertEqual(engine.scan_details(f)["size"], (0, 0))
                self.assertEqual(engine.source_long_edge(f), 0)
                self.assertEqual(engine.source_pixels(f), 0)
                self.assertIsNone(engine.negative_preview(f, engine.Settings(), 200))
                self.assertIsNone(engine.film_base_balance(f))

    def test_a_missing_scan_measures_no_contrast(self):
        self.assertTrue(engine.contrast_ready(folder("info") / "gone.tif", engine.Settings()))

    def test_scan_warnings(self):
        rng = np.random.default_rng(1)
        for name, level, says in (("dark", 0.05, "very dark"), ("fine", 0.6, ""), ("blown", 1.0, "overexposed")):
            with self.subTest(name):
                a = np.clip(level * (0.6 + 0.4 * rng.random((400, 600, 3))), 0, 1)
                if name == "blown":
                    a[:, :120] = 1.0
                f = folder("info") / f"{name}.tif"
                tifffile.imwrite(f, (a * 65535).astype(np.uint16), photometric="rgb")
                note = engine.scan_note(f)
                self.assertIn(says, note) if says else self.assertEqual(note, "")


class FilmBaseBalanceTest(unittest.TestCase):
    """A camera raw's white balance from its film base (a TIFF stands in for the raw's decode)."""

    def test_the_base_decodes_neutral(self):
        f = negative(folder("base") / "scan.tif", size=(400, 600))
        with mock.patch.object(engine, "CAMERA_RAW_EXTENSIONS", {".tif"}):
            wb = engine.film_base_balance(f)
            self.assertEqual(min(wb), 1.0)
            self.assertIs(engine.film_base_balance(f), wb, "measured twice")
            told = []
            self.assertEqual(len(engine.roll_white_balance([f, f], progress=lambda i, n: told.append((i, n)))), 3)
            self.assertEqual(told, [(0, 2), (1, 2)])
            bad = folder("base") / "bad.tif"
            bad.write_bytes(b"nothing")
            self.assertIsNone(engine.film_base_balance(bad))
        self.assertIsNone(engine.film_base_balance(f), "a scanner's file was balanced like a camera raw")

    def test_the_roll_takes_the_middle(self):
        self.assertIsNone(engine.median_white_balance([None, None]))
        got = engine.median_white_balance([(1.0, 2.0, 3.0), None, (1.0, 2.2, 3.4), (1.0, 9.0, 9.0)])
        self.assertEqual(got, (1.0, 2.2, 3.4))


class FlatFieldTest(unittest.TestCase):
    def vignette(self, h, w):
        y, x = np.mgrid[-1:1:h * 1j, -1:1:w * 1j]
        return np.clip(1 - 0.35 * (x ** 2 + y ** 2), 0, 1)

    def test_every_kind_of_photo_reads_as_linear_light(self):
        half = np.full((40, 60, 3), 0.5)
        f = folder("flat")
        tifffile.imwrite(f / "a16.tif", (half * 65535).astype(np.uint16), photometric="rgb")
        tifffile.imwrite(f / "grey.tif", (half[..., 0] * 65535).astype(np.uint16))
        Image.fromarray(np.full((40, 60, 3), 188, np.uint8)).save(f / "srgb.png")       # sRGB 188 is half the light
        for name in ("a16.tif", "grey.tif", "srgb.png"):
            with self.subTest(name):
                a = engine.load_linear(f / name)
                self.assertEqual((a.shape, a.dtype), ((40, 60, 3), np.float32))
                self.assertAlmostEqual(float(a.mean()), 0.5, delta=0.01)

    def test_a_camera_raw_reads_without_its_white_balance(self):
        raw = mock.MagicMock()
        raw.__enter__.return_value.postprocess.return_value = np.full((4, 6, 3), 65535, np.uint16)
        with mock.patch("rawpy.imread", return_value=raw):
            a = engine.load_linear(Path("panel.NEF"))
        self.assertEqual((a.dtype, float(a.max())), (np.float32, 1.0))
        asked = raw.__enter__.return_value.postprocess.call_args.kwargs
        self.assertEqual((asked["gamma"], asked["user_wb"], asked["no_auto_bright"]), ((1, 1), [1, 1, 1, 1], True))

    def test_it_evens_out_dark_corners(self):
        f = folder("flat")
        clean = negative(f / "clean.tif", size=(600, 900), dust=False, border=False)
        v = self.vignette(600, 900)[..., None]
        scan = tifffile.imread(clean) * v
        tifffile.imwrite(f / "dark-corners.tif", scan.astype(np.uint16), photometric="rgb")
        tifffile.imwrite(f / "panel.tif", (np.ones((600, 900, 3)) * v * 60000).astype(np.uint16), photometric="rgb")
        fixed = engine.preview(f / "dark-corners.tif", engine.Settings(flat_field=str(f / "panel.tif")), 600).astype(float)
        plain = engine.preview(f / "dark-corners.tif", engine.Settings(), 600).astype(float)
        want = engine.preview(clean, engine.Settings(), 600).astype(float)
        corner = np.s_[:60, :60]
        self.assertLess(abs(fixed[corner].mean() - want[corner].mean()), abs(plain[corner].mean() - want[corner].mean()) / 3)

    def test_a_flat_field_that_is_gone_is_left_out(self):
        self.assertEqual(engine.flat_profile_id(engine.Settings(flat_field=str(TMP / "gone.tif"))), "")
        self.assertIsNone(engine._gain_provider("other:thing"))


class WhiteBalanceTest(unittest.TestCase):
    @staticmethod
    def cast(a):
        return abs(np.log((a.reshape(-1, 3).mean(0) + 1) / (a.mean() + 1))).max()

    def test_auto_balances_a_cast_away_and_the_picker_trusts_its_spot(self):
        f = test_file()
        st = engine.Settings(cyan=1.25, yellow=0.8)
        c, m, y = engine.auto_wb(f, st)
        self.assertTrue(all(0.7 <= v <= 1.3 for v in (c, m, y)))
        grey = np.s_[205:235, 180:210]                             # inside the mid grey patch, 600 px wide
        before = engine.preview(f, st, 600).astype(float)
        point = ((180 + 15) / before.shape[1], (205 + 15) / before.shape[0])
        c, m, y = engine.auto_wb(f, st, point=point)
        st.cyan, st.magenta, st.yellow = c, m, y
        after = engine.preview(f, st, 600).astype(float)
        self.assertLess(self.cast(after[grey]), self.cast(before[grey]) / 2, "the picked spot is not grey")

    def test_a_black_picture_has_nothing_to_balance(self):
        with mock.patch.object(engine, "preview", lambda *a, **k: np.zeros((50, 60, 3), np.uint8)):
            self.assertEqual(engine.auto_wb(test_file(), engine.Settings()), (1.0, 1.0, 1.0))


class StraightenTest(unittest.TestCase):
    """Tilted film: measured, and never guessed."""

    @classmethod
    def setUpClass(cls):
        flat = tifffile.imread(test_file()).astype(np.uint16)
        chans = [Image.fromarray(flat[..., c]).convert("F").rotate(2.0, Image.BICUBIC, fillcolor=65535) for c in range(3)]
        cls.tilted = folder("tilt") / "tilted.tif"
        tifffile.imwrite(cls.tilted, np.clip(np.stack([np.asarray(c) for c in chans], -1), 0, 65535).astype(np.uint16),
                         photometric="rgb")

    def test_a_tilt_is_measured_and_its_correction_leaves_none(self):
        for measure in (engine.auto_straighten, engine.auto_level):
            with self.subTest(measure.__name__):
                angle = measure(self.tilted, engine.Settings())
                self.assertIsNotNone(angle)
                self.assertAlmostEqual(abs(angle), 2.0, delta=0.4)
        a = engine.preview(self.tilted, engine.Settings(fine_rotation=angle), 1200, uncropped=True)
        from negpy.features.geometry.skew import measure_frame_skew
        left = measure_frame_skew(a.astype(np.float32) / 255, fit_keystone=False)
        self.assertLess(abs(left.fine_rotation), 0.4, "straightened the wrong way")

    def test_no_edge_no_angle(self):
        bare = test_file("bare", border=False, dust=False)
        self.assertIsNone(engine.auto_level(bare, engine.Settings()))
        with mock.patch("negpy.features.geometry.skew.measure_frame_skew", lambda *a, **k: None):
            self.assertIsNone(engine.auto_straighten(bare, engine.Settings()))


class ExportOptionsTest(unittest.TestCase):
    """Sizes, resolution and colour profiles in the written file."""

    def export(self, **kw):
        engine.new_export_batch()
        meta = kw.pop("meta", None)
        return engine.export(test_file("small", size=(600, 900)), folder("out"), engine.Settings(),
                             engine.ExportOptions(overwrite=True, **kw), meta)

    def test_long_edge(self):
        with Image.open(self.export(size="long_edge", long_edge=500)) as im:
            self.assertEqual(max(im.size), 500)

    def test_print_size_writes_its_dpi_with_and_without_metadata(self):
        for meta in (None, engine.metadata_from_exif({"camera_model": "FM2"})):
            for fmt in ("jpg", "tif"):
                with self.subTest(fmt=fmt, meta=bool(meta)):
                    with Image.open(self.export(fmt=fmt, size="print", print_cm=5.08, dpi=200, meta=meta)) as im:
                        self.assertAlmostEqual(max(im.size), 400, delta=2)
                        self.assertAlmostEqual(float(im.info["dpi"][0]), 200, delta=1)

    def test_every_colour_space_is_tagged(self):
        from PIL import ImageCms
        import io
        names = {}
        for space in engine.COLOR_SPACES:
            for fmt in ("jpg", "avif"):
                with Image.open(self.export(fmt=fmt, color_space=space, size="long_edge", long_edge=300)) as im:
                    names[space, fmt] = ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(im.info["icc_profile"])))
        for fmt in ("jpg", "avif"):
            self.assertEqual(len({names[s, fmt] for s in engine.COLOR_SPACES}), 3, f"colour spaces share a profile: {names}")

    def test_without_negpys_profiles_srgb_is_still_tagged(self):
        class Broken:
            def _get_target_icc_bytes(self, *_a):
                raise OSError("no icc folder")
        with mock.patch.object(engine, "_processor", Broken):
            self.assertTrue(engine._icc("sRGB"))
            self.assertIsNone(engine._icc("Adobe RGB"))

    def test_black_and_white_comes_out_as_rgb(self):
        with mock.patch.object(engine, "_negpy_export", lambda *a: _tiff(np.full((8, 9), 1000, np.uint16))):
            self.assertEqual(engine._render16(Path("x"), engine.Settings(), engine.ExportOptions()).shape, (8, 9, 3))

    def test_a_dng_says_which_camera_and_film(self):
        stock = next(d for d in engine.film_stocks() if d["id"] and d["displayName"])
        meta = engine.metadata_from_exif({"camera_make": "Nikon", "camera_model": "FM2", "film_stock_id": stock["id"]})
        with tifffile.TiffFile(self.export(fmt="dng", size="long_edge", long_edge=300, meta=meta)) as t:
            tags = t.pages[0].tags
            self.assertEqual((tags[271].value, tags[272].value, tags[270].value),
                             ("Nikon", "FM2", f"Film: {stock['displayName']}"))

    def test_a_render_that_gives_nothing_is_an_error(self):
        class Empty:
            def process_export(self, *a, **k):
                return b"", None

            def release_source_cache(self):
                pass
        with mock.patch.object(engine, "_processor", Empty), mock.patch.object(engine, "to_config", lambda *a, **k: None):
            with self.assertRaisesRegex(RuntimeError, "could not export"):
                engine._negpy_export(test_file(), engine.Settings(), engine.ExportFormat.JPEG, engine.ExportOptions())


def _tiff(a) -> bytes:
    import io
    b = io.BytesIO()
    tifffile.imwrite(b, a)
    return b.getvalue()


class ExportMemoryTest(unittest.TestCase):
    def test_exports_wait_for_room_but_one_always_runs(self):
        budget = engine._MemoryBudget(100.0)
        order, inside = [], threading.Event()

        def second():
            with budget(50.0):
                order.append("second")
        with budget(500.0):                               # larger than the budget: alone, but it runs
            t = threading.Thread(target=second)
            t.start()
            self.assertFalse(inside.wait(0.2))
            order.append("first")
        t.join(5)
        self.assertEqual(order, ["first", "second"])
        self.assertEqual(budget.used, 0.0)
        with self.assertRaises(ValueError), budget(10.0):
            raise ValueError
        self.assertEqual(budget.used, 0.0, "a failed export kept its memory")

    def test_the_computers_memory(self):
        self.assertGreater(engine._ram_bytes(), 1e9)
        import os
        with mock.patch.object(os, "sysconf", side_effect=ValueError, create=True), mock.patch.object(sys, "platform", "linux"):
            self.assertEqual(engine._ram_bytes(), 8 * 2.0**30)


class GpuFallbackTest(unittest.TestCase):
    def setUp(self):
        for name, value in (("_gpu_failed", False), ("USE_GPU", True), ("_gpu_processors", {})):
            p = mock.patch.object(engine, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_a_computer_without_a_card_is_asked_once(self):
        for fake in (mock.Mock(side_effect=RuntimeError("no driver")), mock.Mock(return_value=mock.Mock(engine_gpu=None))):
            with self.subTest(fake), mock.patch.object(engine, "ImageProcessor", fake):
                engine._gpu_failed = False
                self.assertIsNone(engine._gpu_processor())
                self.assertFalse(engine.gpu_active())
                engine._gpu_processor()
                self.assertEqual(fake.call_count, 1)


class ContactSheetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frames = [(p, engine.Settings()) for p in sorted(test_roll(2).glob("*.tif"))]

    def sheet(self, frames=None, name="Roma", stock=None, **kw):
        engine.new_export_batch()
        opts = engine.SheetOptions(dpi=150, **kw)
        return engine.contact_sheet(frames or self.frames, folder("sheets"), name, opts, label="Roma", stock=stock)

    def size_mm(self, f):
        with Image.open(f) as im:
            return sorted(round(v / im.info["dpi"][0] * 25.4) for v in im.size)

    def test_the_paper_is_its_real_size(self):
        for paper, mm in (("a4", [210, 297]), ("letter", [216, 279])):
            with self.subTest(paper):
                got = self.size_mm(self.sheet(paper=paper)[0])
                self.assertTrue(all(abs(a - b) <= 1 for a, b in zip(got, mm)), f"{got} is not {mm}")

    def test_white_paper_and_plain_rows(self):
        black, white = (np.asarray(Image.open(self.sheet(white_paper=w)[0]).convert("L")).astype(int) for w in (False, True))
        self.assertLess(black[-5:, -5:].mean(), 40)
        self.assertGreater(white[-5:, -5:].mean(), 215)
        self.assertEqual(len(self.sheet(film_edges=False)), 1)

    def test_every_film_size_is_laid_out(self):
        for film in engine.SHEET_FILMS:
            with self.subTest(film):
                self.assertTrue(self.sheet(film=film)[0].stat().st_size > 10_000)

    def test_a_square_roll_is_told_as_medium_format(self):
        square = [(negative(folder("square") / "sq.tif", size=(500, 500), border=False), engine.Settings())]
        from negpy.services.film_edge import geometry
        with mock.patch.object(geometry, "film_geometry", wraps=geometry.film_geometry) as asked:
            self.sheet(square)
        self.assertEqual(asked.call_args.args, (geometry.SheetFormat.MEDIUM, "6×6"))

    def test_a_film_stock_prints_its_own_edge(self):
        for kind in ("ColorNegative", "B&W Negative"):
            for stock in ([s for s in engine.film_stocks() if s["colorType"] == kind and not s["id"].startswith("other")][0],
                          next(s for s in engine.OTHER_STOCKS if s["colorType"] == kind)):       # not in NegPy's catalogue
                with self.subTest(stock["id"]):
                    self.assertTrue(self.sheet(stock=stock)[0].exists())

    def test_a_long_roll_goes_on_the_next_sheet(self):
        with mock.patch.object(engine, "_sheet_tile", lambda p, st, n: (np.full((200, 300, 3), 90, np.uint8), engine.to_config(st))):
            outs = self.sheet(self.frames[:1] * 40, paper="20x25", film="6×9", name="Long")
        self.assertGreater(len(outs), 1)
        self.assertEqual(outs[0].name, f"Long contact sheet 1 of {len(outs)}.jpg")

    def test_a_frame_that_fails_leaves_its_place_and_all_failing_is_an_error(self):
        bad = folder("sheets") / "bad.tif"
        bad.write_bytes(b"nothing")
        told = []
        outs = engine.contact_sheet([self.frames[0], (bad, engine.Settings())], folder("sheets"), "",
                                    engine.SheetOptions(dpi=150), progress=lambda i, n: told.append((i, n)))
        self.assertTrue(outs[0].name.startswith("contact sheet"))
        self.assertEqual(told, [(1, 2), (2, 2)])
        with self.assertRaisesRegex(RuntimeError, "None of the frames"):
            self.sheet([(bad, engine.Settings())])
        with self.assertRaisesRegex(RuntimeError, "no frames"):
            engine.contact_sheet([], folder("sheets"), "x")

    def test_a_failure_leaves_no_half_written_file(self):
        out = folder("sheets-broken")
        with mock.patch("negpy.services.export.encoders.encode_jpeg", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                engine.contact_sheet(self.frames, out, "x", engine.SheetOptions(dpi=150))
        self.assertEqual(list(out.iterdir()), [])

    def test_the_line_above_the_frames(self):
        stock = {"displayName": "Tri-X 400", "iso": 400}
        self.assertEqual(engine.sheet_label("Roma", stock, 1, "Leica M6", "2024"), "Roma · Tri-X 400 @ EI 800 · Leica M6 · 2024")
        self.assertEqual(engine.sheet_label("Roma"), "Roma")


if __name__ == "__main__":
    unittest.main()
