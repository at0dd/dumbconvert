"""Shared test setup: a headless app, settings kept away from yours, and test negatives made in code.

Nothing here touches your own key bindings, presets or saved session: QSettings and the app's data folder
are pointed at a temporary folder before the app module is used. Test scans are generated (no real
scans, no licensed sample packs in the repository).
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT, ROOT / "vendor" / "negpy"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import numpy as np  # noqa: E402
import tifffile  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QEnterEvent, QMouseEvent, QNativeGestureEvent, QPointingDevice, QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="dumbconvert-tests-"))
_INI = str(TMP / "settings.ini")


def _isolated_settings(*_args, **_kwargs):
    return QSettings(_INI, QSettings.IniFormat)


from dumbconvert import app, engine, exif_panel, keys  # noqa: E402, F401  (engine: for the tests)

for _module in (app, keys, exif_panel):
    _module.settings = _isolated_settings
app.MainWindow._data_dir = staticmethod(lambda: TMP)

app.srgb_windows()                     # as main() does, before the QApplication
qapp = QApplication.instance() or QApplication([])
qapp.setStyleSheet(app.make_style())


# ---------------------------------------------------------------------------
# Test negatives
# ---------------------------------------------------------------------------
# A colour negative as a camera scan sees it: bright light around the film, the orange film base as a
# border, and a picture inside (a grey ramp, colour patches, a sky-to-ground gradient). Dust specks are
# dark dots: dust blocks the light.
DUST = ((0.42, 0.55), (0.62, 0.40), (0.30, 0.70))      # in 0..1 of the whole scan
PATCHES = {                                             # name -> (scene colour 0..1, where in the picture)
    "grey_dark": ((0.12, 0.12, 0.12), (0.10, 0.75)),
    "grey_mid": ((0.35, 0.35, 0.35), (0.30, 0.75)),
    "grey_light": ((0.75, 0.75, 0.75), (0.50, 0.75)),
    "red": ((0.60, 0.15, 0.12), (0.70, 0.75)),
    "green": ((0.15, 0.50, 0.18), (0.90, 0.75)),
    "blue": ((0.12, 0.20, 0.60), (0.10, 0.25)),
    "skin": ((0.70, 0.50, 0.40), (0.30, 0.25)),
    "yellow": ((0.80, 0.70, 0.15), (0.50, 0.25)),
}
_BASE = np.array([0.78, 0.47, 0.30])                   # orange mask: what clear film passes
_GAMMA = np.array([0.55, 0.62, 0.70])                  # dye layers of different contrast (like real film)
_BW_BASE = np.array([0.55, 0.54, 0.50])                # B&W base plus fog, under a slightly warm light
_BW_GAMMA = np.array([0.65, 0.65, 0.65])
_FILES: dict = {}


def scene(h: int, w: int) -> np.ndarray:
    """The positive picture: a soft gradient with patches of known colour."""
    y, x = np.mgrid[0:h, 0:w]
    img = np.empty((h, w, 3), np.float64)
    img[:] = (0.25 + 0.35 * (y / h))[..., None] * np.array([0.9, 1.0, 1.1]) + 0.1 * (x / w)[..., None]
    ph, pw = int(h * 0.18), int(w * 0.14)
    for colour, (cx, cy) in PATCHES.values():
        y0, x0 = int(cy * h - ph / 2), int(cx * w - pw / 2)
        img[y0:y0 + ph, x0:x0 + pw] = colour
    return np.clip(img, 0.02, 1.0)


def negative(path: Path, size=(1200, 1800), portrait=False, exposure=1.0, dust=True, border=True,
             flat=1.0, bw=False) -> Path:
    """Write a 16-bit TIFF negative of `scene` and return its path.
    `flat` below 1 squeezes the scene's tones toward a mid grey, like fog or an overcast day.
    `bw`: a B&W negative, a grey film base (base plus fog) instead of the orange mask."""
    base, gamma = (_BW_BASE, _BW_GAMMA) if bw else (_BASE, _GAMMA)
    h, w = size
    if portrait:
        h, w = w, h
    film = np.empty((h, w, 3))
    film[:] = base
    m = (int(h * 0.08), int(w * 0.07)) if border else (0, 0)          # film border around the picture
    ih, iw = h - 2 * m[0], w - 2 * m[1]
    pic = scene(ih, iw)
    pic = 0.35 * (pic / 0.35) ** flat * exposure
    if bw:
        pic = pic.mean(-1, keepdims=True)
    film[m[0]:m[0] + ih, m[1]:m[1] + iw] = base * np.clip(pic, 1e-3, None) ** (-gamma) * 0.08
    # grain: colour speckle like a real scan, the same every run
    film *= 1.0 + 0.04 * np.random.default_rng(7).standard_normal((h, w, 3))
    film = np.clip(film, 0.002, base)
    scan = np.ones((h, w, 3)) if border else film                      # the light panel around the film
    if border:
        e = (int(h * 0.04), int(w * 0.035))
        scan[e[0]:h - e[0], e[1]:w - e[1]] = film[e[0]:h - e[0], e[1]:w - e[1]]
    if dust:
        yy, xx = np.mgrid[0:h, 0:w]
        for cx, cy in DUST:
            scan[(xx - cx * w) ** 2 + (yy - cy * h) ** 2 < (h / 300) ** 2] = 0.01
    path.parent.mkdir(parents=True, exist_ok=True)
    tifffile.imwrite(path, (scan * 65535).astype(np.uint16), photometric="rgb")
    return path


def light_falloff(h: int, w: int) -> np.ndarray:
    """Uneven light, like a lens's vignetting on a light panel: darker to the right and the bottom.
    Not symmetric, so a flat field applied flipped or turned shows."""
    y, x = np.mgrid[0:h, 0:w] / np.array([h, w])[:, None, None]
    return (1 - 0.35 * x) * (1 - 0.25 * y ** 2)


def flat_photo(path: Path, size=(1200, 1800), orientation: int = 1) -> Path:
    """A flat-field photo (the bare light panel under `light_falloff`), stored in sensor layout and
    tagged with an EXIF `orientation`, as a camera writes a scan it shows flipped or turned."""
    h, w = size
    img = np.repeat(light_falloff(h, w)[..., None], 3, -1) * 0.8
    path.parent.mkdir(parents=True, exist_ok=True)
    tifffile.imwrite(path, (img * 65535).astype(np.uint16), photometric="rgb",
                     extratags=[(274, "H", 1, orientation, True)])
    return path


def test_file(name: str = "frame", **kwargs) -> Path:
    """A test negative, made once per test run."""
    key = (name, tuple(sorted(kwargs.items())))
    if key not in _FILES:
        _FILES[key] = negative(TMP / "scans" / f"{name}-{len(_FILES)}.tif", **kwargs)
    return _FILES[key]


def test_roll(frames: int = 4, name: str = "Test roll") -> Path:
    """A folder of test negatives (exposed a little differently, like a real roll)."""
    folder = TMP / "rolls" / str(frames) / name       # by length: a longer roll never reuses a shorter one
    if not folder.exists():
        for i in range(frames):
            negative(folder / f"frame{i + 1:02d}.tif", exposure=0.8 + 0.15 * i)
    return folder


# X-T5 DNG ColorMatrix1 (XYZ -> camera), as Fujifilm's Pixel Shift Combiner writes it
_XT5_COLOR_MATRIX = (1.1809, -0.5358, -0.1141, -0.4248, 1.2164, 0.2343, -0.0514, 0.1097, 0.5848)


def raw_flat_photo(path: Path, size=(600, 900), level=(0.40, 0.95, 0.62)) -> Path:
    """A flat-field photo as a camera raw: a LinearRaw DNG of a white light panel, the same falloff
    in every channel, its green near the white level as un-white-balanced camera data is."""
    h, w = size
    y, x = np.mgrid[0:h, 0:w]
    r2 = ((y - h / 2) / (h / 2)) ** 2 + ((x - w / 2) / (w / 2)) ** 2
    img = (1.0 - 0.15 * r2)[..., None] * np.array(level)
    tags = [
        (50706, "B", 4, (1, 4, 0, 0), True),                                  # DNGVersion
        (50708, "s", 0, "Test Camera", True),                                 # UniqueCameraModel
        (50721, 10, 9, [v for c in _XT5_COLOR_MATRIX for v in (round(c * 10000), 10000)], True),
        (50778, "H", 1, 21, True),                                            # CalibrationIlluminant1 D65
        (50728, 5, 3, (7347, 10000, 10000, 10000, 4624, 10000), True),        # AsShotNeutral
        (50717, "I", 3, (65535,) * 3, True),                                  # WhiteLevel
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    tifffile.imwrite(path, (img * 65535).astype(np.uint16), photometric=34892, planarconfig="contig",
                     subfiletype=0, extratags=tags, metadata=None)
    return path


# ---------------------------------------------------------------------------
# Driving the window
# ---------------------------------------------------------------------------
def pump(seconds: float = 0.1):
    end = time.time() + seconds
    while time.time() < end:
        qapp.processEvents()
        time.sleep(0.005)


def idle(win, timeout: float = 120.0) -> bool:
    """Wait until every render and background job of the window has finished."""
    end = time.time() + timeout
    calm = 0
    while time.time() < end:
        qapp.processEvents()
        busy = (win.preview_busy or win.render_timer.isActive() or win._settle_timer.isActive()
                or win.pool.activeThreadCount() or win.preview_pool.activeThreadCount()
                or win._reveal_timer.isActive() or win._fade_timer.isActive())
        calm = 0 if busy else calm + 1
        if calm >= 10:
            return True
        time.sleep(0.01)
    raise TimeoutError("the window kept working for too long")


_OPEN: list = []


def window(width: int = 1440, height: int = 900):
    win = app.MainWindow()
    _OPEN.append(win)
    win.resize(width, height)
    win.show()
    win.activateWindow()
    pump(0.2)
    return win


def close(win):
    import shiboken6
    if not shiboken6.isValid(win):
        return
    if win in _OPEN:
        _OPEN.remove(win)
    idle(win)
    # The window filters the whole application's events (and so does its wheel guard): PySide keeps
    # every application-wide filter alive, which would keep the window and all it holds for good.
    qapp.removeEventFilter(win)
    if getattr(win, "_wheel_guard", None) is not None:
        qapp.removeEventFilter(win._wheel_guard)
    win._unsaved_ok = True if hasattr(win, "_unsaved_ok") else None
    win.hide()
    win.deleteLater()
    pump(0.1)
    # processEvents() never runs deferred deletes: without this every test's window stayed alive,
    # its app-wide event filters with it, and the suite slowed down test after test.
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    # The window's own thread pools keep their threads for good (the app keeps them for its whole
    # life), and each thread keeps a NegPy engine with decoded scans: end them with the window.
    for name in ("preview_pool", "export_pool", "zoom_pool"):
        pool = getattr(win, name, None)
        if pool is not None:
            pool.clear()
            pool.waitForDone(30000)
            setattr(win, name, None)          # the last reference: the pool and its threads end
    engine.forget_processors()
    # Qt still holds a few of the window's own helpers (event filters, click handlers), and through
    # them the Python side of the window: empty it, so its frames, pictures and caches are freed.
    win.__dict__.clear()
    import gc
    gc.collect()


def shown_picture(win) -> np.ndarray:
    """The preview as an RGB array."""
    img = win.preview.source.toImage().convertToFormat(win.preview.source.toImage().Format.Format_RGB888)
    a = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())
    return a[:, :img.width() * 3].reshape(img.height(), img.width(), 3).copy()


def close_all():
    """Every window a test opened and left open."""
    for win in list(_OPEN):
        close(win)
    _OPEN.clear()


class AppTestCase(unittest.TestCase):
    """A test that opens the window; whatever it opened is closed again."""

    def tearDown(self):
        if getattr(self, "win", None) is not None:
            close(self.win)
            self.win = None
        close_all()

    def open_roll(self, frames=4):
        self.win = window()
        self.add_roll(frames)
        return self.win

    def add_roll(self, frames=2):
        self.win.add_rolls([test_roll(frames)])
        idle(self.win)

    def open_frame(self, **kw):
        self.win = window()
        self.win.add_frames([test_file(**kw)])
        idle(self.win)
        return self.win

    def patch(self, target, name, value):
        """Replace an attribute for the rest of this test."""
        p = mock.patch.object(target, name, value)
        p.start()
        self.addCleanup(p.stop)
        return value

    def pref(self, key, value):
        """A preference for this test only."""
        app.set_pref(key, value)
        self.addCleanup(app.set_pref, key, app.PREF_DEFAULTS[key])

    def answer(self, button):
        """Answer the message boxes the window waits on by clicking `button` (its text); returns what they asked."""
        asked = []

        class Box(QMessageBox):
            def exec(self):
                asked.append((self.text(), self.informativeText()))
                next(b for b in self.buttons() if b.text() == button).click()
                return 0

            def open(self):                    # only tells something: nothing to answer
                asked.append((self.text(), self.informativeText()))
        self.patch(app, "QMessageBox", Box)
        return asked

    def choose(self, entry=None, module=app):
        """Choose `entry` (its text) in the menus that open; returns the entries of each, as (text, enabled)."""
        shown = []

        class Menu(QMenu):
            def exec(self, *_a):
                shown.append([(a.text(), a.isEnabled()) for a in self.actions() if not a.isSeparator()])
                if entry is not None:
                    next(a for a in self.actions() if a.text() == entry).trigger()
        self.patch(module, "QMenu", Menu)
        return shown


# ---------------------------------------------------------------------------
# The mouse, sent straight to a widget
# ---------------------------------------------------------------------------
def mouse(widget, kind: str, pos, button=Qt.LeftButton, mods=Qt.NoModifier, held=True):
    """One mouse event: "press", "move" (with `button` held, unless not `held`), "release" or "double"."""
    pos = QPointF(pos)
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease,
         "double": QEvent.MouseButtonDblClick}[kind]
    down = Qt.NoButton if kind == "release" or not held else button
    QApplication.sendEvent(widget, QMouseEvent(t, pos, widget.mapToGlobal(pos), Qt.NoButton if kind == "move" else button,
                                               down, mods))


def drag(widget, *points, button=Qt.LeftButton):
    """Press at the first point, move through the others, let go at the last."""
    mouse(widget, "press", points[0], button)
    for q in points[1:]:
        mouse(widget, "move", q, button)
    mouse(widget, "release", points[-1], button)


def hover(widget, pos=None):
    pos = QPointF(pos if pos is not None else widget.rect().center())
    QApplication.sendEvent(widget, QEnterEvent(pos, pos, widget.mapToGlobal(pos)))
    mouse(widget, "move", pos, held=False)


def unhover(widget):
    QApplication.sendEvent(widget, QEvent(QEvent.Leave))


def wheel(widget, dy: int, pos=None, mods=Qt.NoModifier):
    pos = QPointF(pos if pos is not None else widget.rect().center())
    QApplication.sendEvent(widget, QWheelEvent(pos, widget.mapToGlobal(pos), QPoint(), QPoint(0, dy), Qt.NoButton, mods,
                                               Qt.NoScrollPhase, False))


def pinch(widget, amount: float, pos=None):
    """Two fingers on the trackpad, apart by `amount` (0.5 = half as large again)."""
    pos = QPointF(pos if pos is not None else widget.rect().center())
    QApplication.sendEvent(widget, QNativeGestureEvent(Qt.ZoomNativeGesture, QPointingDevice.primaryPointingDevice(), 2,
                                                       pos, pos, widget.mapToGlobal(pos), amount, QPointF()))


def painted(widget) -> np.ndarray:
    """The widget as drawn now, as an RGB array."""
    img = widget.grab().toImage()
    img = img.convertToFormat(img.Format.Format_RGB888)
    a = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())
    return a[:, :img.width() * 3].reshape(img.height(), img.width(), 3).astype(int)
