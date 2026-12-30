"""The window's own small controls (faders, sliders, switches, tabs), driven with the mouse on their own."""

import os
import signal
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QToolTip

from support import AppTestCase, TMP, app, drag, hover, mouse, painted, pump, unhover


class WidgetTestCase(AppTestCase):
    def show(self, w, width=None):
        if width:
            w.resize(width, w.height())
        w.show()
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.hide)
        pump(0.02)
        unhover(w)                          # the pointer may rest where the widget opened
        QTest.qWait(20)
        return w

    def heard(self, signal_):
        got = []
        signal_.connect(lambda *a: got.append(a[0] if a else None))
        return got

    def settled(self, *fades):
        QTest.qWait(400)
        for f in fades:
            self.assertIn(f.t, (0.0, 1.0))


class SliderTest(WidgetTestCase):
    def slider(self, **kw):
        w = self.show(app.LineSlider("Tone", -1.0, 1.0, **kw), 300)
        return w, self.heard(w.changed)

    def test_dragging_the_line(self):
        w, got = self.slider()
        x0, x1 = w._track()
        drag(w, QPointF(x0, 15), QPointF((x0 + x1) / 2 + 20, 15), QPointF(x1 + 500, 15))
        self.assertEqual((got[0], got[-1], w.value()), (-1.0, 1.0, 1.0))
        mouse(w, "move", QPointF(x0, 15), held=False)
        self.assertEqual(w.value(), 1.0, "the line follows the mouse after letting go")
        mouse(w, "double", QPointF(x0, 15))
        self.assertEqual((w.value(), got[-1]), (0.0, 0.0))

    def test_the_name_is_only_a_label(self):
        w, got = self.slider()
        drag(w, QPointF(10, 15), QPointF(12, 15))
        self.assertEqual(got, [])

    def test_the_mouse_over_it_lights_it_up(self):
        w, _ = self.slider()
        rest = painted(w)
        hover(w, QPointF(280, 15))
        self.assertEqual(w.cursor().shape(), Qt.IBeamCursor, "the number does not look like it can be typed")
        lit = painted(w)
        self.assertGreater(abs(lit - rest).max(), 20)
        unhover(w)
        self.assertEqual(abs(painted(w) - rest).max(), 0)

    def test_typing_the_number(self):
        for text, want in (("+ 10", 0.5), ("–4", -0.2), ("2,0", 0.1), ("999", 1.0), ("much", 0.0), ("", 0.0)):
            with self.subTest(text):
                w, got = self.slider()
                mouse(w, "press", QPointF(290, 15))
                w.edit_number()                                  # a second click: the same field
                fields = w.findChildren(app.NumberEdit)
                self.assertEqual(len(fields), 1)
                fields[0].setText(text)
                QTest.keyClick(fields[0], Qt.Key_Return)
                self.assertAlmostEqual(w.value(), want)
                self.assertFalse(w._typing)

    def test_escape_leaves_the_number(self):
        w, got = self.slider()
        w.edit_number()
        field = w.findChild(app.NumberEdit)
        field.setText("10")
        QTest.keyClick(field, Qt.Key_Escape)
        self.assertEqual((got, w._typing), ([], False))

    def test_an_amount_counts_from_0_to_100(self):
        w = self.show(app.LineSlider("Glow", 0.0, 2.0, unipolar=True), 300)
        self.assertEqual(app.from_number(w, 50), 1.0)
        w.set_value(0.5)
        self.assertEqual(w.number(), 25)

    def test_straighten_slider(self):
        w = self.show(app.TickSlider(), 300)
        w.setRange(-100, 100)
        x0, x1 = w._span()
        rest = painted(w)
        hover(w)
        self.assertGreater(abs(painted(w) - rest).max(), 20)
        unhover(w)
        mouse(w, "move", QPointF(x1, 10), held=False)
        self.assertEqual(w.value(), 0)
        drag(w, QPointF(x0, 10), QPointF((x0 + x1) / 2, 10), QPointF(x1 + 50, 10))
        self.assertEqual(w.value(), 100)
        self.assertFalse(w.isSliderDown())


class FaderTest(WidgetTestCase):
    def fader(self, **kw):
        w = self.show(app.Stepper("Exposure", "plus", "minus", **kw))
        return w, self.heard(w.changed)

    def test_the_knob_follows_the_mouse(self):
        w, got = self.fader()
        t = w.track
        pad, h, middle, step = t._geometry()
        rest = painted(t)
        hover(t)
        self.assertGreater(abs(painted(t) - rest).max(), 20)
        unhover(t)
        drag(t, QPointF(20, middle - 5 * step), QPointF(20, middle - 10 * step))
        self.assertEqual((w.steps(), w.value(), got), (10, 1.5, [1.25, 1.5]))
        mouse(t, "double", QPointF(20, 10))
        self.assertEqual(w.steps(), 0)

    def test_the_arrows_step(self):
        w, got = self.fader()
        w.plus.click()
        w.plus.click()
        w.minus.click()
        self.assertEqual(got, [1.05, 1.1, 1.05])

    def test_typing_the_number_and_double_click_on_it(self):
        w, _ = self.fader()
        mouse(w.value_lbl, "press", QPointF(3, 3))
        w.edit_number()
        fields = w.findChildren(app.NumberEdit)
        self.assertEqual(len(fields), 1)
        fields[0].setText("7")
        QTest.keyClick(fields[0], Qt.Key_Return)
        self.assertEqual((w.steps(), w.value_lbl.text()), (7, "+7"))
        mouse(w.value_lbl, "double", QPointF(3, 3))
        self.assertEqual((w.steps(), w.value_lbl.text()), (0, "0"))

    def test_an_arrow_shows_the_value_goes_past_the_track(self):
        w, _ = self.fader(span=10)
        w.set_value(1.5)                                          # 10 steps: the end
        end = painted(w.track)
        w.set_value(1.55)
        self.assertGreater(abs(painted(w.track) - end)[:12].max(), 60)
        w.set_value(0.4)                                          # and at the other end
        self.assertEqual(w.steps(), -12)
        painted(w.track)

    def test_an_amount_has_its_zero_at_the_bottom(self):
        w, _ = self.fader(unipolar=True, lo=0.0, hi=1.0, default=0.0)
        pad, h, zero, _step = w.track._geometry()
        self.assertEqual(zero, pad + h)
        w.set_value(0.5)
        self.assertEqual(w.value_lbl.text(), "50")


class TabsAndSwitchesTest(WidgetTestCase):
    def test_tabs_are_chosen_by_click_or_drag(self):
        w = self.show(app.SlideTabs(["One", "Two", "Three"]), 306)
        got = self.heard(w.chosen)
        mouse(w, "press", QPointF(150, 14))
        mouse(w, "move", QPointF(290, 14))
        QTest.qWait(400)
        self.assertEqual((got, w._pos), ([1, 2], 2.0))
        mouse(w, "press", QPointF(290, 14))
        self.assertEqual(got, [1, 2], "the open tab was opened again")
        rest = painted(w)
        mouse(w, "move", QPointF(20, 14), held=False)
        self.assertEqual((w.current, w._hover), (2, 0))
        self.assertGreater(abs(painted(w) - rest).max(), 20)
        unhover(w)
        self.assertEqual(w._hover, -1)

    def test_a_switch_slides_and_shows_its_state(self):
        w = self.show(app.Switch())
        off = painted(w)
        w.click()
        QTest.qWait(300)
        self.assertEqual(w._pos, 1.0)
        self.assertGreater(abs(painted(w) - off).max(), 60)

    def test_the_vintage_theme_draws_its_own_controls(self):
        fader = app.Stepper("Exposure", "plus", "minus")
        amount = app.LineSlider("Glow", 0.0, 1.0, unipolar=True)
        for w, change in ((app.Switch(), lambda w: w.setChecked(True)),
                          (app.SlideTabs(["One", "Two"]), lambda w: w.select(1, animate=False)),
                          (fader, lambda w: w.set_value(1.5)), (amount, lambda w: w.set_value(0.5))):
            with self.subTest(type(w).__name__):
                self.show(w, 200 if not isinstance(w, app.Switch) else None)
                modern = painted(w)
                with mock.patch.object(app, "THEME", "vintage"):
                    old = painted(w)
                    self.assertGreater(abs(old - modern).max(), 40, "drawn like the normal theme")
                    change(w)
                    self.assertGreater(abs(painted(w) - old).max(), 40, "its value does not show")
                    w.setEnabled(False)
                    painted(w)

    def test_accent_colours(self):
        w = self.show(app.AccentPicker("not a colour"))
        self.assertEqual(w.current, "purple")
        got = self.heard(w.chosen)
        spots = {k: r.center() for k, r in w._rects()}
        other = next(k for k in spots if k != "purple")
        mouse(w, "move", spots[other], held=False)
        self.assertEqual(w.toolTip(), app.ACCENTS[other][0])
        mouse(w, "press", spots[other])
        mouse(w, "press", spots[other])
        self.assertEqual((got, w.current), ([other], other))
        unhover(w)
        self.assertIsNone(w._hover)


class ButtonTest(WidgetTestCase):
    def test_a_button_glides_to_its_hover_colour_and_back(self):
        for w in (app.button("Go"), app.button("Go", name="toggle"), app.button("Go", name="tab"), app.GearButton()):
            with self.subTest(w.objectName()):
                self.show(w)
                w._tint(0.5)                                      # half way: its own in-between colour
                painted(w)
                if not isinstance(w, app.GearButton):
                    self.assertIn("color: #", w.styleSheet())
                hover(w)
                self.settled(w._fade)
                self.assertEqual((w._fade.t, w.styleSheet()), (1.0, ""))
                unhover(w)
                self.settled(w._fade)
                self.assertEqual((w._fade.t, w.styleSheet()), (0.0, ""))

    def test_a_button_that_is_off_does_not_light_up(self):
        w = app.button("Go")
        w.setEnabled(False)
        self.show(w)
        hover(w)
        QTest.qWait(100)
        self.assertEqual(w._fade.t, 0.0)

    def test_the_trash_turns_red(self):
        w = self.show(app.TrashButton(lambda: None, "Remove"))
        rest = painted(w)
        w._tint(1.0)
        red = painted(w)
        changed = abs(red - rest).sum(-1) > 60
        self.assertTrue(changed.any())
        self.assertGreater(red[changed][:, 0].mean(), red[changed][:, 2].mean() + 30)
        self.assertEqual(w._t, 1.0, "drawing it changed it")

    def test_a_colour_dot_shows_chosen_and_edited(self):
        w = self.show(app.ColorDot(*app.HSL_BANDS[0]))
        rest = painted(w)
        w.setChecked(True)
        ring = painted(w)
        w.edited = True
        self.assertGreater(abs(ring - rest).max(), 60)
        self.assertGreater(abs(painted(w) - ring)[-4:].max(), 60, "no mark on an adjusted colour")

    def test_the_info_dot_tells_at_once(self):
        w = self.show(app.InfoDot())
        rest = painted(w)
        with mock.patch.object(QToolTip, "showText") as told:
            hover(w)
            told.assert_not_called()
            w.set_info("<b>f/8</b>", True)
            hover(w)
            self.assertEqual(told.call_args.args[1], "<b>f/8</b>")
        self.assertGreater(abs(painted(w) - rest).max(), 20)
        unhover(w)
        self.assertFalse(w._hover)

    def test_a_choice_card_reverses_under_the_mouse(self):
        w = self.show(app.ChoiceCard("Open a roll", "A folder"))
        got = self.heard(w.clicked)
        hover(w)
        self.settled(w._fade)
        self.assertIn(app.mix(app.COLORS["panel"], app.COLORS["select"], 1.0), w.styleSheet())
        mouse(w, "press", QPointF(5, 5))
        self.assertEqual(len(got), 1)
        unhover(w)
        self.settled(w._fade)
        self.assertEqual(w.styleSheet(), "")

    def test_the_joke_changes_and_is_drawn(self):
        w = app.BwJoke()
        self.show(w, 260)
        first = w.joke()
        QTest.qWait(100)
        hopping = painted(w)
        w._hop.stop()
        still = painted(w)
        self.assertGreater(abs(hopping - still).max(), 20)
        self.assertLess(np.ptp(still[20:50], axis=-1).max(), 25, "a colour on the black-and-white page")
        w.hide()
        w.show()
        self.assertNotEqual(w.joke(), first)


class DropOverlayTest(WidgetTestCase):
    def test_the_half_under_the_mouse_lights_up(self):
        w = app.DropOverlay(None)
        w.resize(800, 500)
        self.assertEqual((w.side_at(100), w.side_at(700)), ("roll", "frames"))
        roll = painted(w)
        w.side = "frames"
        frames = painted(w)
        self.assertGreater(abs(roll - frames)[:, :400].max(), 40)
        self.assertGreater(abs(roll - frames)[:, 400:].max(), 40)


class JobTest(unittest.TestCase):
    def test_a_job_that_fails_says_so(self):
        got = []
        with mock.patch("traceback.print_exc"):
            app.Job(lambda: 1 / 0, got.append).run()
        self.assertEqual(got, ["ERROR: division by zero"])

    def test_a_window_that_is_gone_is_not_told(self):
        def gone(_result):
            raise RuntimeError("Signal source has been deleted")
        app.Job(lambda: 1, gone).run()


class SystemTest(AppTestCase):
    """The file manager, the Trash, other processes, stored preferences."""

    def test_the_trash(self):
        f = TMP / "scan.tif"
        f.write_text("x")
        self.addCleanup(lambda: f.unlink(missing_ok=True))
        for answer in ((True, "/Trash/scan.tif"), True, (False, ""), False):
            with self.subTest(answer), mock.patch("PySide6.QtCore.QFile.moveToTrash", return_value=answer):
                self.assertFalse(app.move_to_trash(f), "said it moved a file that is still there")
        with mock.patch("PySide6.QtCore.QFile.moveToTrash", side_effect=OSError):
            self.assertFalse(app.move_to_trash(f))

        def move(path):
            Path(path).unlink()
            return True, "/Trash/scan.tif"
        with mock.patch("PySide6.QtCore.QFile.moveToTrash", side_effect=move):
            self.assertTrue(app.move_to_trash(f))

    def show_on(self, platform, path, sandbox=False, **popen):
        opened = []
        services = mock.Mock(openUrl=lambda url: opened.append(url.toLocalFile()))
        with mock.patch.object(sys, "platform", platform), mock.patch.object(app, "QDesktopServices", services), \
                mock.patch.object(Path, "exists", lambda p: sandbox), mock.patch.object(subprocess, "Popen", **popen) as run:
            app.show_in_file_manager(path)
        return opened, [c.args[0] for c in run.call_args_list]

    def test_showing_a_folder(self):
        folder = str(TMP)
        inside = TMP / "shown.jpg"
        inside.write_text("x")
        self.assertEqual(self.show_on("darwin", folder), ([folder], []))
        self.assertEqual(self.show_on("linux", folder), ([], [["xdg-open", folder]]))
        self.assertEqual(self.show_on("linux", str(inside)), ([], [["xdg-open", folder]]), "a file opens its folder")
        self.assertEqual(self.show_on("linux", folder, side_effect=OSError)[0], [folder], "no xdg-open: Qt tries")

    def test_showing_a_folder_from_a_sandbox(self):
        from types import SimpleNamespace
        for refused in (False, True):
            with self.subTest(refused=refused):
                message = mock.Mock(ErrorMessage="error")
                reply = mock.Mock()
                reply.type.return_value = "error" if refused else "reply"
                bus = mock.Mock()
                bus.sessionBus.return_value.call.return_value = reply
                dbus = SimpleNamespace(QDBusConnection=bus, QDBusMessage=message, QDBusUnixFileDescriptor=mock.Mock())
                with mock.patch.dict(sys.modules, {"PySide6.QtDBus": dbus}), mock.patch("builtins.print"):
                    opened, ran = self.show_on("linux", str(TMP), sandbox=True)
                self.assertEqual((opened, ran), ([str(TMP)] if refused else [], []))
                self.assertEqual(message.createMethodCall.call_args.args[-1], "OpenDirectory")

    @unittest.skipIf(sys.platform == "win32", "signals")
    def test_is_a_process_running(self):
        self.assertTrue(app.process_alive(os.getpid()))
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.assertTrue(app.process_alive(p.pid))
        p.send_signal(signal.SIGKILL)
        p.wait()
        self.assertFalse(app.process_alive(p.pid))

    def test_a_broken_preference_is_the_default(self):
        self.pref("border_px", "wide")
        self.assertEqual(app.pref("border_px"), app.PREF_DEFAULTS["border_px"])
        self.pref("border_px", "42")
        self.assertEqual(app.pref("border_px"), 42)
        self.pref("pro", "true")
        self.assertIs(app.pref("pro"), True)


if __name__ == "__main__":
    unittest.main()
