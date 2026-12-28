"""Startup loader with a rocket animation."""

import math
import random
import time

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo

from . import messages, store

WIDTH, HEIGHT = 560, 400
SCENE_H = 250
GROUND = 214
LAST = store.CONFIG / ".last-splash"


def pick_line():
    lines = list(messages.SPLASH_LINES) or ["Loading..."]
    try:
        last = int(LAST.read_text())
    except (OSError, ValueError):
        last = -1
    choices = [i for i in range(len(lines)) if i != last] or [0]
    index = random.choice(choices)
    try:
        store.ensure_dirs()
        LAST.write_text(str(index))
    except OSError:
        pass
    return lines[index]


def rounded(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


class Splash:
    def __init__(self, on_done, logo=None, seconds=None, checks=None):
        self.on_done = on_done
        self.logo = logo
        self.checks = checks
        self.seconds = float(seconds or messages.SPLASH_SECONDS)
        self.line = pick_line()
        self.mode = random.choice(("liftoff", "orbit", "zigzag", "loop"))
        self.phase = random.uniform(0, math.tau)
        self.speed = random.uniform(150, 190)
        self.sky = random.choice(((0.36, 0.58, 0.99), (0.98, 0.55, 0.35), (0.16, 0.12, 0.36)))
        self.obstacles = []
        x = 330.0
        while x < 4000:
            kind = random.choice(("pipe", "pipe", "block", "gap"))
            self.obstacles.append((x, kind, random.choice((26, 34, 42))))
            x += random.uniform(190, 280)
        self.clouds = [(random.uniform(0, 900), random.uniform(30, 90)) for _ in range(6)]
        self.smoke = []
        self.started = time.monotonic()
        self.ending = None
        self.finished = False

        self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.window.set_title("NegroBlip")
        self.window.set_decorated(False)
        self.window.set_resizable(False)
        self.window.set_keep_above(True)
        self.window.set_skip_taskbar_hint(True)
        self.window.set_skip_pager_hint(True)
        self.window.set_type_hint(Gdk.WindowTypeHint.SPLASHSCREEN)
        self.window.set_accept_focus(False)
        self.window.stick()
        screen = self.window.get_screen()
        visual = screen.get_rgba_visual()
        self.transparent = bool(visual and screen.is_composited())
        if self.transparent:
            self.window.set_visual(visual)
        self.window.set_app_paintable(True)
        self.window.set_default_size(WIDTH, HEIGHT)
        self.window.set_size_request(WIDTH, HEIGHT)

        area = Gtk.DrawingArea()
        area.set_size_request(WIDTH, HEIGHT)
        area.connect("draw", self._draw)
        area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        area.connect("button-press-event", lambda *_: self.finish())
        self.area = area
        self.window.add(area)

        display = Gdk.Display.get_default()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        geometry = monitor.get_geometry()
        self.window.move(geometry.x + (geometry.width - WIDTH) // 2, geometry.y + (geometry.height - HEIGHT) // 2)
        self.window.show_all()
        self.window.set_keep_above(True)
        self.timer = GLib.timeout_add(16, self._tick)

    def _checks_done(self):
        return self.checks is None or self.checks.done.is_set()

    def _tick(self):
        if self.finished:
            return False
        t = time.monotonic() - self.started
        if self.ending is None and t >= self.seconds - 0.6 and (self._checks_done() or t > self.seconds + 8):
            self.ending = t
        if self.ending is not None and t - self.ending >= 0.6:
            self.finish()
            return False
        self.area.queue_draw()
        return True

    def finish(self):
        if self.finished:
            return
        self.finished = True
        self.window.destroy()
        self.on_done()

    def _rocket_pose(self, t, progress):
        cx, cy = WIDTH * 0.68, 70
        if self.mode == "orbit":
            angle = self.phase + t * 2.2
            x, y = cx + math.cos(angle) * 80, cy + math.sin(angle) * 26
            return x, y, math.atan2(-math.sin(angle) * 80, -math.cos(angle) * 26)
        if self.mode == "zigzag":
            x = WIDTH / 2 + math.sin(t * 2.0 + self.phase) * 170
            y = cy + math.sin(t * 4) * 10
            return x, y, math.cos(t * 2.0 + self.phase) * 0.9
        if self.mode == "loop":
            angle = t * 2.6 + self.phase
            return cx + math.cos(angle) * 34, cy + math.sin(angle) * 34, math.atan2(-math.sin(angle), -math.cos(angle))
        x = cx + math.sin(t * 1.7 + self.phase) * 10
        y = cy + 20 - ease(progress * 2) * 30 + math.sin(t * 3) * 4
        return x, y, math.sin(t * 1.7 + self.phase) * 0.08

    def _jump(self, world_x):
        for ox, kind, height in self.obstacles:
            span = 120 if kind != "block" else 100
            center = ox + 18
            d = (world_x - center) / (span / 2)
            if -1 < d < 1:
                peak = (height + 24) if kind == "pipe" else (40 if kind == "block" else 46)
                return (1 - d * d) * peak
        return 0.0

    def _draw(self, widget, cr):
        t = time.monotonic() - self.started
        progress = min(1.0, t / self.seconds)
        end = 0.0 if self.ending is None else min(1.0, (t - self.ending) / 0.6)
        fade = ease(t / 0.3) * (1 - ease((end - 0.4) / 0.6))

        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0 if self.transparent else 1)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        cr.push_group()

        radius = 22 if self.transparent else 0
        rounded(cr, 1, 1, WIDTH - 2, HEIGHT - 2, radius)
        cr.save()
        cr.clip()
        cr.set_source_rgb(0.04, 0.01, 0.01)
        cr.paint()
        self._scene(cr, t, progress, end)
        cr.set_source_rgb(0.9, 0.1, 0.1)
        cr.rectangle(0, SCENE_H, WIDTH, 3)
        cr.fill()
        cr.restore()

        cr.set_source_rgba(1, 0.2, 0.2, 0.7)
        cr.set_line_width(1.5)
        rounded(cr, 1, 1, WIDTH - 2, HEIGHT - 2, radius)
        cr.stroke()

        reveal = ease((t - 0.15) / 0.4)
        self._text(cr, self.line, SCENE_H + 18 + (1 - reveal) * 8, 16, (1, 0.96, 0.96), alpha=reveal, bold=True)

        label, color = self._check_status(progress)
        self._text(cr, label, HEIGHT - 62, 12, color)

        bar_x, bar_y, bar_w = 50, HEIGHT - 34, WIDTH - 100
        rounded(cr, bar_x, bar_y, bar_w, 8, 4)
        cr.set_source_rgba(1, 1, 1, 0.1)
        cr.fill()
        shown = ease(progress)
        if self.checks is not None:
            shown = min(shown, max(0.05, self.checks.progress)) if not self._checks_done() else shown
        if self.ending is not None:
            shown = max(shown, 0.9 + 0.1 * end)
        fill = max(8, bar_w * min(1.0, shown))
        rounded(cr, bar_x, bar_y, fill, 8, 4)
        bar = cairo.LinearGradient(bar_x, 0, bar_x + bar_w, 0)
        bar.add_color_stop_rgb(0, 0.7, 0, 0)
        bar.add_color_stop_rgb(1, 1, 0.35, 0.3)
        cr.set_source(bar)
        cr.fill()

        cr.pop_group_to_source()
        cr.paint_with_alpha(fade if self.transparent else 1)
        return False

    def _check_status(self, progress):
        if self.checks is None:
            return "Loading...", (0.8, 0.65, 0.65)
        from .preflight import CHECKS
        paced = int(progress / 0.8 * len(CHECKS))
        index = min(paced, self.checks.step)
        if index < len(CHECKS):
            return f"{CHECKS[index][0]}...  ({index + 1}/{len(CHECKS)})", (0.85, 0.7, 0.7)
        issues = self.checks.issues
        errors = sum(1 for i in issues if i["level"] == "error")
        warnings = sum(1 for i in issues if i["level"] == "warning")
        tips = sum(1 for i in issues if i["level"] == "tip")
        mtu = getattr(self.checks, "mtu", None)
        suffix = f" · WAN MTU {mtu['mtu']}" if mtu else ""
        if errors or warnings:
            count = errors + warnings
            return f"System check found {count} issue{'s' if count != 1 else ''}{suffix}", (1, 0.6, 0.4)
        if tips:
            return f"Checks passed · {tips} optimization{'s' if tips != 1 else ''} available{suffix}", (0.5, 0.9, 0.6)
        return f"All checks passed{suffix}", (0.5, 0.9, 0.6)

    def _scene(self, cr, t, progress, end):
        cr.save()
        cr.rectangle(0, 0, WIDTH, SCENE_H)
        cr.clip()
        scroll = t * self.speed
        r, g, b = self.sky
        sky = cairo.LinearGradient(0, 0, 0, GROUND)
        sky.add_color_stop_rgb(0, r * 0.8, g * 0.8, b * 0.9)
        sky.add_color_stop_rgb(1, min(1, r + 0.2), min(1, g + 0.2), min(1, b + 0.1))
        cr.set_source(sky)
        cr.paint()

        for cx, cy in self.clouds:
            x = (cx - scroll * 0.15) % 900 - 120
            cr.set_source_rgba(1, 1, 1, 0.9)
            for dx, dy, rr in ((0, 0, 12), (14, -6, 15), (30, 0, 12)):
                cr.arc(x + dx, cy + dy, rr, 0, math.tau)
                cr.fill()

        for i in range(-1, 4):
            x = i * 260 - (scroll * 0.3) % 260
            cr.set_source_rgb(0.2, 0.62, 0.25)
            cr.arc(x + 80, GROUND + 10, 70, math.pi, 0)
            cr.fill()
            cr.set_source_rgb(0.12, 0.45, 0.16)
            cr.arc(x + 190, GROUND + 8, 40, math.pi, 0)
            cr.fill()

        self._rocket_layer(cr, t, progress, end)

        # Ground
        cr.set_source_rgb(0.78, 0.36, 0.12)
        cr.rectangle(0, GROUND, WIDTH, SCENE_H - GROUND)
        cr.fill()
        cr.set_source_rgb(0.45, 0.18, 0.05)
        cr.set_line_width(1.5)
        offset = scroll % 24
        for row in range(2):
            y = GROUND + 8 + row * 14
            cr.move_to(0, y)
            cr.line_to(WIDTH, y)
            for i in range(-1, WIDTH // 24 + 2):
                x = i * 24 - offset + (12 if row else 0)
                cr.move_to(x, y)
                cr.line_to(x, y + 14)
        cr.stroke()
        cr.set_source_rgb(0.3, 0.8, 0.2)
        cr.rectangle(0, GROUND, WIDTH, 7)
        cr.fill()

        hero_x = 150
        world_x = scroll + hero_x
        for ox, kind, height in self.obstacles:
            x = ox - scroll
            if x < -60 or x > WIDTH + 20:
                continue
            if kind == "pipe":
                self._pipe(cr, x, height)
            elif kind == "gap":
                cr.set_source_rgb(0.05, 0.03, 0.08)
                cr.rectangle(x - 6, GROUND, 48, SCENE_H - GROUND)
                cr.fill()
            else:
                hit = world_x - (ox + 18)
                bump = -8 * math.sin(min(1, hit / 30) * math.pi) if 0 < hit < 30 else 0
                self._block(cr, x + 6, GROUND - 136 + bump, hit > 0)
                if 0 < hit < 90:
                    k = hit / 90
                    cr.save()
                    cr.translate(x + 18, GROUND - 146 - 30 * math.sin(k * math.pi))
                    cr.scale(max(0.15, abs(math.cos(k * 12))), 1)
                    cr.arc(0, 0, 7, 0, math.tau)
                    cr.set_source_rgba(1, 0.82, 0.1, 1 - k * 0.6)
                    cr.fill()
                    cr.restore()

        lift = self._jump(world_x)
        self._hero(cr, hero_x, GROUND - lift, t, lift > 1)

        self._text(cr, "NEGROBLIP", 12, 13, (1, 1, 1), bold=True, spacing=4, shadow=True)
        cr.restore()

    def _pipe(self, cr, x, height):
        top = GROUND - height
        cr.set_source_rgb(0.1, 0.65, 0.15)
        cr.rectangle(x + 4, top + 10, 28, height - 10)
        cr.fill()
        cr.rectangle(x, top, 36, 11)
        cr.fill()
        cr.set_source_rgb(0.55, 0.95, 0.45)
        cr.rectangle(x + 8, top + 11, 5, height - 11)
        cr.fill()
        cr.rectangle(x + 4, top + 1, 5, 9)
        cr.fill()
        cr.set_source_rgb(0.02, 0.25, 0.04)
        cr.set_line_width(1.5)
        cr.rectangle(x, top, 36, 11)
        cr.rectangle(x + 4, top + 11, 28, height - 11)
        cr.stroke()

    def _block(self, cr, x, y, used):
        cr.set_source_rgb(*((0.55, 0.32, 0.18) if used else (0.98, 0.68, 0.12)))
        cr.rectangle(x, y, 24, 24)
        cr.fill()
        cr.set_source_rgb(0.35, 0.15, 0.02)
        cr.set_line_width(1.5)
        cr.rectangle(x, y, 24, 24)
        cr.stroke()
        if not used:
            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(16)
            cr.set_source_rgb(1, 1, 1)
            cr.move_to(x + 7, y + 18)
            cr.show_text("?")

    def _hero(self, cr, x, y, t, airborne):
        stride = math.sin(t * 18)
        bob = 0 if airborne else abs(stride) * 2
        cr.save()
        cr.translate(x, y - bob)
        cr.scale(1.25, 1.25)
        skin = (0.36, 0.22, 0.14)
        red = (0.88, 0.08, 0.08)
        blue = (0.12, 0.25, 0.85)

        def limb(px, py, angle, length, width, color):
            cr.save()
            cr.translate(px, py)
            cr.rotate(angle)
            cr.set_source_rgb(*color)
            cr.set_line_width(width)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.move_to(0, 0)
            cr.line_to(0, length)
            cr.stroke()
            cr.restore()
            return px - math.sin(angle) * length, py + math.cos(angle) * length

        legs = (-0.7, 0.6) if airborne else (stride * 0.7, -stride * 0.7)
        for angle, shade in ((legs[0], 0.75), (legs[1], 1.0)):
            fx, fy = limb(0, -14, angle, 11, 7, tuple(c * shade for c in blue))
            cr.set_source_rgb(0.35, 0.18, 0.06)
            cr.rectangle(fx - 3, fy - 1, 10, 5)
            cr.fill()

        arm = -2.4 if airborne else -stride * 0.9
        hx, hy = limb(-2, -25, arm, 9, 5, (0.65, 0.05, 0.05))
        cr.set_source_rgb(1, 1, 1)
        cr.arc(hx, hy, 3.2, 0, math.tau)
        cr.fill()

        cr.set_source_rgb(*red)
        rounded(cr, -8, -29, 16, 16, 4)
        cr.fill()
        cr.set_source_rgb(*blue)
        rounded(cr, -8, -21, 16, 10, 3)
        cr.fill()
        cr.rectangle(-4, -27, 9, 8)
        cr.fill()
        cr.set_source_rgb(1, 0.85, 0.2)
        cr.arc(3, -24, 1.4, 0, math.tau)
        cr.fill()

        arm2 = -2.0 if airborne else stride * 0.9
        hx, hy = limb(2, -25, arm2, 9, 5, red)
        cr.set_source_rgb(1, 1, 1)
        cr.arc(hx, hy, 3.2, 0, math.tau)
        cr.fill()

        # Head
        cr.set_source_rgb(*skin)
        cr.arc(1, -39, 11, 0, math.tau)
        cr.fill()
        cr.set_source_rgb(0.08, 0.05, 0.04)
        cr.arc(2, -37, 10.5, 0.05, math.pi * 0.95)
        cr.close_path()
        cr.fill()
        cr.set_source_rgb(1, 1, 1)
        cr.rectangle(3, -34, 6, 2.5)
        cr.fill()
        cr.set_source_rgb(*skin)
        cr.arc(12, -38, 3, 0, math.tau)
        cr.fill()
        # Sunglasses
        cr.set_source_rgb(1, 1, 1)
        rounded(cr, -1, -45, 15, 7, 2)
        cr.fill()
        cr.set_source_rgb(0.05, 0.05, 0.08)
        cr.rectangle(1, -43.5, 5, 4)
        cr.rectangle(8, -43.5, 4.5, 4)
        cr.fill()
        # Cap
        cr.set_source_rgb(*red)
        cr.arc(1, -45, 12, math.pi, 0)
        cr.close_path()
        cr.fill()
        rounded(cr, 4, -47, 14, 4, 2)
        cr.fill()
        cr.set_source_rgb(1, 1, 1)
        cr.arc(4, -51, 4, 0, math.tau)
        cr.fill()
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(6)
        cr.set_source_rgb(*red)
        cr.move_to(1.3, -48.8)
        cr.show_text("M")
        cr.restore()

    def _rocket_layer(self, cr, t, progress, end):
        x, y, tilt = self._rocket_pose(t, progress)
        y -= ease(end) * 220
        tail_x = x - math.sin(tilt) * 24
        tail_y = y + math.cos(tilt) * 24
        self.smoke.append([tail_x, tail_y, -math.sin(tilt) * 1.6 + random.uniform(-0.6, 0.6),
                           math.cos(tilt) * 1.6 + random.uniform(-0.3, 0.6), 1.0])
        alive = []
        for puff in self.smoke:
            puff[0] += puff[2]
            puff[1] += puff[3]
            puff[4] -= 0.03
            if puff[4] <= 0:
                continue
            alive.append(puff)
            life = puff[4]
            cr.set_source_rgba(1, 0.55 + 0.4 * (1 - life), 0.3 + 0.6 * (1 - life), 0.45 * life)
            cr.arc(puff[0], puff[1], 2 + (1 - life) * 8, 0, math.tau)
            cr.fill()
        self.smoke = alive[-80:]
        cr.save()
        cr.translate(x, y)
        cr.scale(0.7, 0.7)
        self._rocket(cr, 0, 0, tilt, t)
        cr.restore()

    def _text(self, cr, text, y, size, color, alpha=1.0, bold=False, spacing=0, shadow=False):
        layout = PangoCairo.create_layout(cr)
        font = Pango.FontDescription("Quicksand")
        font.set_absolute_size(size * Pango.SCALE)
        if bold:
            font.set_weight(Pango.Weight.BOLD)
        layout.set_font_description(font)
        layout.set_width((WIDTH - 60) * Pango.SCALE)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_alignment(Pango.Alignment.CENTER)
        if spacing:
            attrs = Pango.AttrList()
            attrs.insert(Pango.attr_letter_spacing_new(spacing * Pango.SCALE))
            layout.set_attributes(attrs)
        layout.set_text(text, -1)
        if shadow:
            cr.set_source_rgba(0, 0, 0, 0.6 * alpha)
            cr.move_to(31.5, y + 1.5)
            PangoCairo.show_layout(cr, layout)
        cr.set_source_rgba(*color, alpha)
        cr.move_to(30, y)
        PangoCairo.show_layout(cr, layout)

    def _rocket(self, cr, x, y, tilt, t):
        cr.save()
        cr.translate(x, y)
        cr.rotate(tilt)

        flame = 26 + 10 * math.sin(t * 31) + 6 * math.sin(t * 17)
        for scale, color in ((1.0, (1, 0.3, 0.05, 0.9)), (0.6, (1, 0.85, 0.3, 1))):
            cr.move_to(-9 * scale, 24)
            cr.curve_to(-10 * scale, 34, -2, 24 + flame * scale * 0.8, 0, 24 + flame * scale)
            cr.curve_to(2, 24 + flame * scale * 0.8, 10 * scale, 34, 9 * scale, 24)
            cr.close_path()
            cr.set_source_rgba(*color)
            cr.fill()

        cr.set_source_rgb(0.85, 0.08, 0.08)
        for side in (-1, 1):
            cr.move_to(side * 11, 4)
            cr.line_to(side * 24, 28)
            cr.line_to(side * 10, 22)
            cr.close_path()
            cr.fill()

        cr.move_to(0, -40)
        cr.curve_to(16, -26, 15, 6, 12, 26)
        cr.line_to(-12, 26)
        cr.curve_to(-15, 6, -16, -26, 0, -40)
        cr.close_path()
        body = cairo.LinearGradient(-14, 0, 14, 0)
        body.add_color_stop_rgb(0, 0.78, 0.78, 0.8)
        body.add_color_stop_rgb(0.45, 1, 1, 1)
        body.add_color_stop_rgb(1, 0.7, 0.7, 0.72)
        cr.set_source(body)
        cr.fill_preserve()
        cr.save()
        cr.clip()
        cr.set_source_rgb(0.9, 0.1, 0.1)
        cr.rectangle(-20, -42, 40, 18)
        cr.fill()
        cr.restore()

        cr.arc(0, -6, 8, 0, math.tau)
        cr.set_source_rgb(0.12, 0.05, 0.05)
        cr.fill_preserve()
        if self.logo is not None:
            cr.save()
            cr.clip()
            cr.translate(-8, -14)
            scale = 16 / self.logo.get_width()
            cr.scale(scale, scale)
            Gdk.cairo_set_source_pixbuf(cr, self.logo, 0, 0)
            cr.paint()
            cr.restore()
        cr.new_path()
        cr.arc(0, -6, 8, 0, math.tau)
        cr.set_source_rgb(0.85, 0.08, 0.08)
        cr.set_line_width(2)
        cr.stroke()

        cr.set_source_rgb(0.85, 0.08, 0.08)
        cr.rectangle(-2, 12, 4, 16)
        cr.fill()
        cr.restore()
