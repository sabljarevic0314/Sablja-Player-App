"""What a film may need beyond play and pause: picture, sound and subtitle adjustments, loops, chapters, snapshots, a timer.
One short menu with a submenu for each subject; the same menu on the right mouse button and on the Tools button."""

import os
import re
import time

from PySide6.QtCore import QStandardPaths, Qt, QTimer
from PySide6.QtWidgets import QInputDialog, QLabel, QMenu, QVBoxLayout, QWidget

from ..media import clock
from .core import Slider, label, row
from .effects import chip, place_popup

ASPECTS = (("Original", "-1"), ("16:9", "16:9"), ("4:3", "4:3"), ("21:9", "2.35:1"), ("1:1", "1:1"))
ZOOMS = (("Fit", 0, 0.0), ("Fill the window (crop)", 0, 1.0), ("125%", 0.322, 0.0), ("150%", 0.585, 0.0), ("200%", 1, 0.0))
COLOURS = ("brightness", "contrast", "saturation", "gamma", "hue")


def check(m, text, on, slot):
    a = m.addAction(text.replace("&", "&&"), slot)
    a.setCheckable(True)
    a.setChecked(bool(on))
    return a


class Tools:
    def __init__(self, ctx):
        self.ctx, self.c, self.engine = ctx, ctx.control, ctx.engine
        self.sleep = QTimer(ctx, singleShot=True, timeout=self._asleep)
        self.on_top = False

    # ---- the menu
    def menu(self):
        from .playing import tracks_menu
        c, e, ctx = self.c, self.engine, self.ctx
        m = QMenu(ctx)
        m.addAction("Play" if c.paused else "Pause", c.toggle)
        m.addAction("Leave full screen\tF" if ctx.isFullScreen() else "Full screen\tF", ctx.toggle_full)
        m.addSeparator()

        for title, sound in (("Audio", True), ("Subtitles", False)):
            tracks = tracks_menu(ctx, sound=sound, subs=not sound)
            tracks.setParent(m, tracks.windowFlags())
            tracks.setTitle(title)
            m.addMenu(tracks)

        pic = m.addMenu("Picture")
        sub, now = pic.addMenu("Shape\tX"), e.value("video-aspect-override", -1)
        for name, v in ASPECTS:
            check(sub, name, self._same_shape(now, v), lambda v=v, name=name: self.aspect(v, name))
        sub, now = pic.addMenu("Zoom"), (e.value("video-zoom", 0), e.value("panscan", 0))
        for name, zoom, pan in ZOOMS:
            check(sub, name, abs(now[0] - zoom) < 0.01 and now[1] == pan, lambda z=zoom, p=pan: (e.set("video-zoom", z), e.set("panscan", p)))
        sub = pic.addMenu("Turn")
        for angle in (0, 90, 180, 270):
            check(sub, f"{angle}°", e.value("video-rotate", 0) == angle, lambda a=angle: e.set("video-rotate", a))
        check(pic, "Deinterlace (old TV recordings)", e.value("deinterlace"), lambda: e.set("deinterlace", not e.value("deinterlace")))
        pic.addAction("Brightness and colours…", lambda: Colours(ctx).open())

        snd = m.addMenu("Sound")
        snd.addAction("Equaliser and speed…", lambda: ctx.bar.open_effects())
        sub = snd.addMenu("Volume boost")
        for db in (0, 3, 6, 9, 12):
            check(sub, f"+{db} dB" if db else "Off", c.boost == db, lambda db=db: c.set_boost(db))
        check(snd, "Mono (both ears the same)", str(e.value("audio-channels")) == "mono", self.mono)
        self._delay(snd, "audio-delay", "Sound", "J", "K", 0.05)

        sub = m.addMenu("Subtitle timing and size")
        self._delay(sub, "sub-delay", "Subtitles", "G", "H", 0.1)
        sub.addSeparator()
        sub.addAction("Bigger", lambda: self.sub_size(10))
        sub.addAction("Smaller", lambda: self.sub_size(-10))
        sub.addAction("Higher on the picture", lambda: self.sub_place(-5))
        sub.addAction("Lower on the picture", lambda: self.sub_place(5))

        play = m.addMenu("Playback")
        sub = play.addMenu(f"Speed: {c.speed:g}x")
        for v in (0.5, 0.75, 1, 1.25, 1.5, 1.75, 2):
            check(sub, f"{v:g}x", abs(c.speed - v) < 0.01, lambda v=v: c.set_speed(v))
        play.addAction("Go to time…\tT", self.go_to)
        chapters = e.value("chapter-list") or []
        if len(chapters) > 1:
            sub, at = play.addMenu(f"Chapters ({len(chapters)})"), e.value("chapter", -1)
            for n, ch in enumerate(chapters):
                check(sub, f"{clock(ch.get('time', 0))}  {ch.get('title') or f'Chapter {n + 1}'}", n == at, lambda n=n: e.set("chapter", n))
        play.addAction(self._loop_text(), self.loop)
        check(play, "Repeat this video", c.queue.repeat == "one", self.repeat)
        play.addAction("One picture forward\t.", lambda: e.do("frame-step"))
        play.addAction("One picture back\t,", lambda: e.do("frame-back-step"))
        sub = play.addMenu("Stop by itself")
        check(sub, "At the end of this video", c.stop_after, lambda: c.set_stop_after(not c.stop_after))
        for minutes in (15, 30, 60, 90):
            sub.addAction(f"In {minutes} minutes", lambda n=minutes: self.sleep_in(n))
        if self.sleep.isActive():
            sub.addAction(f"Cancel (in {clock(self.sleep.remainingTime() / 1000)})", lambda: self.sleep_in(0))

        m.addSeparator()
        m.addAction("Take a picture\tP", self.snapshot)
        check(m, "Window always on top", self.on_top, self.toggle_top)
        m.addAction("About this video\tI", self.info)
        m.addSeparator()
        m.addAction("Stop", ctx.bar.stop_now)
        if v := ctx.lib.video(c.path) if c.path and not c.remote else None:
            m.addAction("Remove from the library", lambda: (c.stop(), ctx.pages["videos"].remove([v])))
        elif c.path and not c.remote:
            sub = m.addMenu("Add to the library")
            for kind, name in ctx.pages["videos"].TABS[:3]:
                sub.addAction(name, lambda kind=kind, path=c.path: ctx.pages["videos"].add_paths([path], kind, show=False))
        return m

    def _delay(self, m, name, what, less, more, step):
        now = self.engine.value(name, 0.0)
        m.addAction(f"{what} earlier\t{less}", lambda: self.c.nudge(name, -step, f"{what} delay"))
        m.addAction(f"{what} later\t{more}", lambda: self.c.nudge(name, step, f"{what} delay"))
        if abs(now) > 0.001:
            m.addAction(f"In step again (now {now * 1000:+.0f} ms)", lambda: self.c.nudge(name, -self.engine.value(name, 0.0), f"{what} delay"))

    def key_here(self, k):
        """Letters for the video on screen. True when used."""
        e = self.engine
        act = {Qt.Key.Key_B: self.loop, Qt.Key.Key_P: self.snapshot, Qt.Key.Key_T: self.go_to, Qt.Key.Key_X: self.next_aspect,
               Qt.Key.Key_I: self.info, Qt.Key.Key_PageUp: lambda: e.do("add", "chapter", 1),
               Qt.Key.Key_PageDown: lambda: e.do("add", "chapter", -1)}.get(k)
        if act:
            act()
        return bool(act)

    # ---- picture
    @staticmethod
    def _same_shape(now, want):
        if want == "-1":
            return float(now or -1) <= 0
        a, b = want.split(":")
        return abs(float(now or -1) - float(a) / float(b)) < 0.01

    def aspect(self, value, name):
        self.engine.set("video-aspect-override", value)
        self.engine.osd(f"Shape: {name}")

    def next_aspect(self):
        now = self.engine.value("video-aspect-override", -1)
        at = next((n for n, (_, v) in enumerate(ASPECTS) if self._same_shape(now, v)), 0)
        name, value = ASPECTS[(at + 1) % len(ASPECTS)]
        self.aspect(value, name)

    def snapshot(self):
        folder = os.path.join(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation), "Sablja Player")
        stem = os.path.splitext(os.path.basename(self.c.path or "video"))[0] if "://" not in str(self.c.path) else "Stream"
        stem = re.sub(r'[<>:"/\\|?*]', "_", stem)[:80]
        file = os.path.join(folder, f"{stem} {clock(self.c.time).replace(':', '.')} {time.strftime('%H%M%S')}.png")
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            return self.ctx.toast(f"Could not make the folder {folder}")
        self.ctx.toast(f"Saved in {folder}" if self.engine.do("screenshot-to-file", file, "subtitles") else "Could not take a picture")

    # ---- sound and subtitles
    def mono(self):
        self.engine.set("audio-channels", "auto-safe" if str(self.engine.value("audio-channels")) == "mono" else "mono")

    def sub_size(self, step):
        size = max(40, min(300, self.ctx.lib.get("sub_size") + step))
        self.ctx.lib.set("sub_size", size)
        self.engine.set("sub-scale", size / 100)
        self.engine.osd(f"Subtitle size: {size}%")

    def sub_place(self, step):
        self.ctx.sub_pos = max(20, min(100, self.ctx.sub_pos + step))
        self.engine.set("sub-pos", self.ctx.sub_pos)

    # ---- playback
    def _loop_text(self):
        a, b = (self.engine.value(f"ab-loop-{x}", "no") for x in "ab")
        return ("Loop a part: set the end\tB" if b == "no" else "Loop a part: off\tB") if a != "no" else "Loop a part: set the start\tB"

    def loop(self):
        self.engine.do("ab-loop")
        a, b = (self.engine.value(f"ab-loop-{x}", "no") for x in "ab")
        self.engine.osd("Loop: off" if a == "no" else f"Loop from {clock(a)}. Press B at the end" if b == "no" else f"Loop {clock(a)} - {clock(b)}")

    def repeat(self):
        while True:
            self.c.cycle_repeat()
            if self.c.queue.repeat in ("one", "off"):
                return

    def go_to(self):
        text, ok = QInputDialog.getText(self.ctx, "Go to time", "Minutes:seconds, or hours:minutes:seconds", text=clock(self.c.time))
        if ok and (at := seconds(text)) is not None:
            self.c.seek(min(at, max(0, self.c.duration - 1)))

    def sleep_in(self, minutes):
        self.sleep.start(minutes * 60_000) if minutes else self.sleep.stop()
        self.ctx.toast(f"Pauses in {minutes} minutes" if minutes else "The timer is off")

    def _asleep(self):
        if self.c.active and not self.c.paused:
            self.c.toggle()

    # ---- window
    def toggle_top(self):
        from ..winapi import keep_on_top
        self.on_top = not self.on_top
        keep_on_top(int(self.ctx.winId()), self.on_top)

    def info(self):
        e, c = self.engine, self.c
        video = next((t for t in c.tracks_of("video")), {})
        sound = next((t for t in c.tracks_of("audio") if t["id"] == c.aid), {})
        rate, fps = e.value("video-bitrate"), e.value("container-fps")
        lines = (("File", "Stream" if e.remote else c.path), ("Length", clock(c.duration)),
                 ("Picture", " · ".join(str(x) for x in (f"{e.value('video-params/w', '?')}×{e.value('video-params/h', '?')}", video.get("codec"),
                                                          f"{fps:.3g} pictures a second" if fps else None,
                                                          f"{rate / 1e6:.1f} Mbit/s" if rate else None) if x)),
                 ("Decoded by", {"no": "the processor"}.get(str(e.value("hwdec-current", "no")), f"the graphics card ({e.value('hwdec-current')})")),
                 ("Sound", " · ".join(str(x) for x in (sound.get("codec"), sound.get("lang"), f"{sound.get('demux-samplerate')} Hz"
                                                       if sound.get("demux-samplerate") else None) if x) or "none"),
                 ("Pictures left out", f"{e.value('frame-drop-count', 0)} shown late, {e.value('decoder-frame-drop-count', 0)} not decoded"),
                 ("Loaded ahead", f"{max(0, e.ready - c.time):.0f} seconds"))
        Info(self.ctx, lines).open()


def seconds(text):
    """"1:02:03", "62:03" or "3723" as seconds; None when it is no time."""
    parts = text.strip().replace(".", ":").split(":")
    if not 1 <= len(parts) <= 3 or not all(p.isdecimal() for p in parts):
        return None
    total = 0
    for p in parts:
        total = total * 60 + int(p)
    return total


class Panel(QWidget):
    """A small window over the player that closes with a click elsewhere."""

    def __init__(self, ctx, title):
        super().__init__(ctx, Qt.WindowType.Popup)
        self.ctx = ctx
        self.setObjectName("card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(18, 14, 18, 16)
        self.lay.addWidget(label(title, "section"))

    def open(self):
        self.adjustSize()
        place_popup(self, self.ctx.bar.tools)


class Colours(Panel):
    def __init__(self, ctx):
        super().__init__(ctx, "Brightness and colours")
        self.sliders = {}
        for name in COLOURS:
            s, value = Slider(100), label("0")
            s.setRange(-100, 100)
            s.setFixedWidth(230)
            s.setAccessibleName(name.capitalize())
            s.valueChanged.connect(lambda v, name=name, value=value: (ctx.engine.set(name, v), value.setText(f"{v:+d}" if v else "0")))
            s.setValue(int(ctx.engine.value(name, 0)))
            head = label(name.capitalize(), muted=True)
            head.setFixedWidth(80)
            value.setFixedWidth(34)
            self.sliders[name] = s
            self.lay.addWidget(row(head, s, value))
        self.lay.addWidget(row(None, chip("Reset", lambda: [s.setValue(0) for s in self.sliders.values()])))


class Info(Panel):
    def __init__(self, ctx, lines):
        super().__init__(ctx, "About this video")
        for name, value in lines:
            head, text = label(name, muted=True), QLabel(str(value))
            head.setFixedWidth(130)
            text.setTextFormat(Qt.TextFormat.PlainText)
            text.setWordWrap(True)
            text.setFixedWidth(330)
            self.lay.addWidget(row(head, text))
