"""Speed and memory: the work a slider move repeats, what an export and a zoom hold, and camera raws
end to end.

The raw tests need real files, which the repository never holds. Point DUMBCONVERT_RAF at one Fuji .RAF
or a folder of them (X-Trans demosaic), DUMBCONVERT_RAW at raws of any camera or a folder of them (open,
zoom, export); they skip otherwise. Timings here are ratios against another step on the same machine,
never seconds, so they hold on any computer.
"""

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from support import engine, test_file

ROOT = Path(__file__).resolve().parent.parent


RAW_SUFFIXES = {".raf", ".rw2", ".arw", ".nef", ".cr2", ".cr3", ".dng", ".orf", ".pef", ".srw"}


def _files(var: str, suffixes: set[str]) -> list[Path]:
    where = os.environ.get(var, "")
    if not where:
        return []
    p = Path(where).expanduser()
    return sorted(f for f in p.iterdir() if f.suffix.lower() in suffixes) if p.is_dir() else [p]


RAFS = _files("DUMBCONVERT_RAF", {".raf"})
RAWS = _files("DUMBCONVERT_RAW", RAW_SUFFIXES)
needs_raf = unittest.skipUnless(RAFS, "set DUMBCONVERT_RAF to a .RAF file or a folder of them")
needs_raw = unittest.skipUnless(RAWS, "set DUMBCONVERT_RAW to a camera raw or a folder of them")


class SliderRenderTest(unittest.TestCase):
    """A slider move renders again from the kept decode and repeats no measurement of the scan."""

    def setUp(self):
        self.f = test_file("perf")
        engine.release_cache()

    def _count_meter_searches(self, gpu: bool) -> int:
        import negpy.services.rendering.image_processor as ip

        st = engine.Settings()
        engine.preview(self.f, st, 1200, keep_source=True, gpu=gpu)
        calls = []
        real = ip.resolve_meter_rect
        with patch.object(ip, "resolve_meter_rect", lambda *a, **k: calls.append(1) or real(*a, **k)):
            for d in (1.05, 1.1, 1.15):
                st = st.copy()
                st.density = d
                engine.preview(self.f, st, 1200, keep_source=True, gpu=gpu)
        return len(calls)

    def test_a_slider_move_does_not_look_for_the_picture_again(self):
        self.assertEqual(self._count_meter_searches(gpu=False), 0, "each render searched the scan for the picture")

    def test_the_viewer_render_does_not_look_for_the_picture_again(self):
        self.assertEqual(self._count_meter_searches(gpu=True), 0, "each viewer render searched the scan for the picture")

    def test_a_viewer_draft_prints_the_same_contrast_as_the_sharp_render(self):
        # drafts read the frame as the sharp render does: the picture does not jump when a slider is let go
        st = engine.Settings(contrast=1.3)
        keys = {engine._meter_key(self.f, st, False, size)[0] for size in (800, 1200, 1600, 3200, None)}
        self.assertEqual(len(keys), 1, "the viewer measures the frame again at another size")
        self.assertNotEqual(engine._meter_key(self.f, st, False, 480)[0], keys.pop(), "a thumbnail reads at its own size")

    def test_a_slider_move_does_not_decode_the_scan_again(self):
        import negpy.services.rendering.image_processor as ip

        for gpu in (False, True):
            with self.subTest(gpu=gpu):
                engine.release_cache()
                st = engine.Settings()
                engine.preview(self.f, st, 1600, keep_source=True, gpu=gpu)
                opened = []
                real = ip.loader_factory.get_loader
                with patch.object(ip.loader_factory, "get_loader", lambda *a, opened=opened, real=real, **k: opened.append(1) or real(*a, **k)):
                    for d in (1.05, 1.1, 1.15):
                        st = st.copy()
                        st.density = d
                        engine.preview(self.f, st, 1600, keep_source=True, gpu=gpu)
                self.assertEqual(opened, [], "a slider move decoded the scan again")


@needs_raf
class XTransDemosaicTest(unittest.TestCase):
    """NegPy's demosaic on real X-Trans RAFs: LibRaw's colours, sooner."""

    def _both(self, path: Path):
        import rawpy
        from negpy.infrastructure.loaders.ahd import NEGPY_ALGORITHM, postprocess

        kw = dict(gamma=(1, 1), no_auto_bright=True, adjust_maximum_thr=0.0, use_camera_wb=False,
                  user_wb=[1, 1, 1, 1], output_bps=16, output_color=rawpy.ColorSpace.raw, user_flip=0,
                  highlight_mode=0)
        with rawpy.imread(str(path)) as raw:
            t = time.perf_counter()
            ref = raw.postprocess(demosaic_algorithm=rawpy.DemosaicAlgorithm.AHD, **kw)
            t_libraw = time.perf_counter() - t
        with rawpy.imread(str(path)) as raw:
            t = time.perf_counter()
            ours = postprocess(raw, str(path), demosaic_algorithm=NEGPY_ALGORITHM, **kw)
            t_ours = time.perf_counter() - t
        return ref, ours, t_libraw, t_ours

    def test_gives_libraws_colours_sooner(self):
        for path in RAFS:
            with self.subTest(path.name):
                ref, ours, t_libraw, t_ours = self._both(path)
                self.assertEqual(ours.shape, ref.shape)
                means = [a.reshape(-1, 3).mean(0) for a in (ours.astype(np.float64), ref.astype(np.float64))]
                np.testing.assert_allclose(means[0], means[1], rtol=0.01)
                self.assertLess(t_ours, t_libraw, f"NegPy {t_ours:.1f} s, LibRaw {t_libraw:.1f} s")


def _in_fresh_process(code: str, *args: str) -> str:
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "MallocSpaceEfficient": "1",
           "PYTHONPATH": str(ROOT) + os.pathsep + os.environ.get("PYTHONPATH", "")}
    out = subprocess.run([sys.executable, "-c", code, *args], capture_output=True, text=True, env=env, timeout=900)
    if out.returncode:
        raise AssertionError(out.stderr[-2000:])
    return out.stdout.strip().splitlines()[-1]


# Peak of every NumPy buffer alive during one export, per scan pixel: on any system the same count.
_EXPORT_PEAK = ("import sys,tempfile,tracemalloc; from pathlib import Path; from dumbconvert import engine\n"
                "p=Path(sys.argv[1]); tracemalloc.start()\n"
                "engine._export(p, Path(tempfile.mkdtemp()), engine.Settings(), engine.ExportOptions(fmt='jpg'))\n"
                "print(tracemalloc.get_traced_memory()[1] / engine.source_pixels(p))")


class MemoryTest(unittest.TestCase):
    """What an export needs at its peak, and what a zoom keeps once it is no longer needed."""

    def test_an_export_stays_inside_its_memory_budget(self):
        # engine._export_memory lets exports overlap on EXPORT_BYTES_PER_PIXEL per scan pixel
        big = test_file("big", size=(3000, 4500))
        per_px = float(_in_fresh_process(_EXPORT_PEAK, str(big)))
        self.assertLessEqual(per_px, engine.EXPORT_BYTES_PER_PIXEL, f"{per_px:.0f} bytes per scan pixel")

    def _gpu(self):
        import threading

        engine.preview(test_file("big", size=(3000, 4500)), engine.Settings(), 1600, gpu=True)
        ip = engine._gpu_processors.get(threading.get_ident())
        if ip is None:
            self.skipTest("no graphics card")
        return ip

    def test_a_zoom_rendered_ahead_keeps_no_textures(self):
        # only the picture is kept for the zoom; the card's full-resolution textures are gigabytes
        ip = self._gpu()
        engine.preview_full(test_file("big", size=(3000, 4500)), engine.Settings(), background=True)
        self.assertEqual(len(ip.engine_gpu._tex_cache), 0, "the textures of a zoom rendered ahead are kept")
        engine.release_cache()

    def test_leaving_a_frame_frees_its_zoom(self):
        ip = self._gpu()
        engine.preview_full(test_file("big", size=(3000, 4500)), engine.Settings())
        self.assertTrue(ip.engine_gpu._tex_cache, "a zoom being looked at keeps its textures for the next edit")
        engine.release_cache()
        self.assertEqual(len(ip.engine_gpu._tex_cache), 0, "the zoom's textures stay after leaving the frame")


@needs_raw
class RawEndToEndTest(unittest.TestCase):
    """Camera raws of any make opened, previewed, zoomed and exported the way the app does it."""

    def test_the_first_picture_does_not_wait_for_the_full_decode(self):
        # the preview takes a quick shrunk decode (half size, or a third on X-Trans); zoom the full one
        code = ("import sys,time; from pathlib import Path; from dumbconvert import engine\n"
                "p=Path(sys.argv[1]); st=engine.Settings()\n"
                "t=time.perf_counter(); engine.preview(p, st, 1600); a=time.perf_counter()-t\n"
                "engine.release_cache(); t=time.perf_counter(); engine.preview_full(p, st); b=time.perf_counter()-t\n"
                "print(a, b)")
        for path in RAWS:
            with self.subTest(path.name):
                first, zoom = map(float, _in_fresh_process(code, str(path)).split())
                self.assertLess(first, zoom, f"first picture {first:.1f} s, zoom {zoom:.1f} s")

    def test_every_export_format_reads_back_at_the_scan_size(self):
        from PIL import Image

        out = Path(tempfile.mkdtemp())
        for path in RAWS:
            side = engine.source_long_edge(path)
            for fmt in ("jpg", "tif", "png", "dng"):
                with self.subTest(f"{path.name} {fmt}"):
                    f = engine.export(path, out, engine.Settings(),
                                      engine.ExportOptions(fmt=fmt, overwrite=True, pattern=f"{path.stem}_{fmt}"))
                    self.assertGreater(f.stat().st_size, 100_000)
                    if fmt == "dng":
                        continue
                    with Image.open(f) as im:
                        # a full-frame export, cropped at most by NegPy's film detection
                        self.assertGreater(max(im.size), 0.6 * side, f"{fmt} is {im.size}, the scan {side} px")
                        px = np.asarray(im.convert("RGB").resize((64, 64)))
                        self.assertGreater(px.std(), 3, "the export is a flat colour")

    def test_an_export_stays_inside_its_memory_budget(self):
        for path in RAWS:
            with self.subTest(path.name):
                per_px = float(_in_fresh_process(_EXPORT_PEAK, str(path)))
                self.assertLessEqual(per_px, engine.EXPORT_BYTES_PER_PIXEL, f"{per_px:.0f} bytes per scan pixel")


if __name__ == "__main__":
    unittest.main()
