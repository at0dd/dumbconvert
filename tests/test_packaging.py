"""packaging/slim.py: what it takes out of the built app, and that it stops a build that would not start."""

import contextlib
import importlib.util
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("slim", ROOT / "packaging" / "slim.py")
slim = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(slim)

MACHO = b"\xcf\xfa\xed\xfe"


class SlimTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = Path(tmp.name) / "DumbConvert.app"
        self.fw = self.app / "Contents" / "Frameworks"
        self.uses: dict[str, list[str]] = {}              # binary name -> what it links to (otool's answer)
        for name in ("imagecodecs/_jpegxl.abi3.so", "imagecodecs/_blosc.abi3.so",
                     "imagecodecs/__dot__dylibs/libjxl.dylib", "imagecodecs/__dot__dylibs/libhwy.dylib",
                     "imagecodecs/__dot__dylibs/libblosc.dylib",
                     "PySide6/QtCore.abi3.so", "PySide6/QtPdf.abi3.so",
                     "PySide6/Qt/lib/QtCore.framework/QtCore", "PySide6/Qt/lib/QtPdf.framework/Versions/A/QtPdf",
                     "PySide6/Qt/plugins/imageformats/libqpdf.dylib", "PySide6/Qt/plugins/imageformats/libqjpeg.dylib",
                     "PySide6/Qt/qml/QtQuick/plugin.dylib",
                     "onnxruntime/capi/onnxruntime_pybind11_state.so", "onnxruntime/capi/libonnxruntime.1.32.0.dylib"):
            self.binary(name)
        link = self.fw / "PySide6/Qt/lib/QtPdf.framework/QtPdf"
        link.symlink_to("Versions/A/QtPdf")
        self.uses["_jpegxl.abi3.so"] = ["@rpath/libjxl.dylib", "/usr/lib/libSystem.B.dylib"]
        self.uses["libjxl.dylib"] = ["@loader_path/libhwy.dylib"]
        self.uses["_blosc.abi3.so"] = ["@rpath/libblosc.dylib"]

    def binary(self, name, content=MACHO + b"code"):
        f = self.fw / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(content)

    def slim(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(slim, "links", lambda b: self.uses.get(b.name, [])), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = slim.main(self.app)
        left = {str(f.relative_to(self.fw)) for f in self.fw.rglob("*") if f.is_file() or f.is_symlink()}
        return code, left, err.getvalue()

    def test_only_what_the_app_uses_is_left(self):
        code, left, _ = self.slim()
        self.assertEqual(code, 0)
        self.assertEqual(left, {"imagecodecs/_jpegxl.abi3.so", "imagecodecs/__dot__dylibs/libjxl.dylib",
                                "imagecodecs/__dot__dylibs/libhwy.dylib",       # needed by a library a kept codec needs
                                "PySide6/QtCore.abi3.so", "PySide6/Qt/lib/QtCore.framework/QtCore",
                                "PySide6/Qt/plugins/imageformats/libqjpeg.dylib",
                                "onnxruntime/capi/onnxruntime_pybind11_state.so"})

    def test_a_link_to_something_removed_stops_the_build(self):
        for ref in ("@rpath/QtPdf.framework/Versions/A/QtPdf", "@rpath/libblosc.dylib"):
            with self.subTest(ref):
                self.setUp()
                self.uses["libqjpeg.dylib"] = [ref]
                code, _, err = self.slim()
                self.assertEqual(code, 1)
                self.assertIn(f"libqjpeg.dylib -> {ref}", err)

    def test_a_library_that_ships_elsewhere_too_is_not_missing(self):
        self.binary("PIL/libblosc.dylib")
        self.uses["libqjpeg.dylib"] = ["@rpath/libblosc.dylib"]
        self.assertEqual(self.slim()[0], 0)

    def test_an_app_without_the_optional_parts(self):
        import shutil
        shutil.rmtree(self.fw / "imagecodecs")
        shutil.rmtree(self.fw / "PySide6" / "Qt" / "qml")
        self.assertEqual(self.slim()[0], 0)

    def test_binaries_are_told_from_other_files(self):
        self.binary("notes.txt", b"text")
        self.assertTrue(slim.is_macho(self.fw / "PySide6/QtCore.abi3.so"))
        self.assertFalse(slim.is_macho(self.fw / "notes.txt"))
        self.assertFalse(slim.is_macho(self.fw / "missing"))

    @unittest.skipUnless(sys.platform == "darwin", "otool is a Mac tool")
    def test_links_reads_a_real_library(self):
        import numpy.linalg._umath_linalg as lib
        found = slim.links(Path(lib.__file__))
        self.assertTrue(any("libSystem" in f for f in found), found)


class LaunchTest(unittest.TestCase):
    def test_the_packaged_app_starts_the_same_main(self):
        code = ("import runpy, dumbconvert.app as a; a.main = lambda: print('started');"
                "runpy.run_path('packaging/launch.py', run_name='__main__');"
                "runpy.run_module('dumbconvert', run_name='__main__')")
        import os
        env = {**os.environ, "QT_QPA_PLATFORM": "offscreen",
               "PYTHONPATH": os.pathsep.join([str(ROOT), str(ROOT / "vendor" / "negpy")])}
        p = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(p.stdout.split(), ["started", "started"], p.stderr[-2000:])

    def test_the_build_ships_every_shader_folder(self):
        # a stage added to NegPy without its shaders in build.sh would only fail in the packaged app
        build = (ROOT / "packaging" / "build.sh").read_text()
        for folder in sorted((ROOT / "vendor/negpy/negpy/features").glob("*/shaders")):
            with self.subTest(folder.parent.name):
                self.assertIn(f"features/{folder.parent.name}/shaders", build)


if __name__ == "__main__":
    unittest.main()
