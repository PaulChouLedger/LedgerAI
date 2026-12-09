"""
gui.complications.settings -- Settings / Identity Seal complication + overlay.

Extracted from carbon_demo.py `_draw_comp_settings`.
Regulator layout with rotating tourbillon cage, three CFG/NET/SYS meter arcs,
and a MODE aperture window.
"""

from __future__ import annotations

import math
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PyQt5.QtGui import QPainter

from PyQt5.QtCore import Qt, QPointF, QRectF
from PyQt5.QtGui import (
    QBrush, QColor, QFont, QLinearGradient, QPen, QRadialGradient,
)

# Horology steel-blue tone (matches unified palette)
GOLD = lambda a=255: QColor(145, 175, 215, a)  # noqa: E731

from gui.complications.base import BaseComplication
from gui.renderer import clamp
from gui.auraconnect_page import draw_auraconnect_page, handle_auraconnect_tap
from gui.wifi_page import WifiPageState, draw_wifi_page, handle_wifi_tap

# Shown on the Profile page. Placeholders: nothing on the device sets them yet.
OWNER_NAME = "Paul"
OWNER_PHONE = "+1 917 555 0137"

# The Settings menu: (label on the ring, page it opens). The labels are spaced
# evenly around the ring, the first one at MENU_START_DEG. draw_overlay draws
# them from this list and handle_overlay_tap finds the tapped one in it.
MENU = [
    ("WI-FI",       "wifi"),
    ("AURACONNECT", "auraconnect"),
    ("PROFILE",     "profile"),
    ("ALERTS",      "alerts"),
]
MENU_START_DEG = -180.0


def menu_angles():
    """(label, page, angle in degrees) for each menu entry, in atan2 coordinates."""
    step = 360.0 / len(MENU)
    return [(label, page, MENU_START_DEG + i * step) for i, (label, page) in enumerate(MENU)]


class SettingsComplication(BaseComplication):
    name = "Settings"
    label = "Settings"
    category = "System"
    has_overlay = True

    def __init__(self, bus):
        super().__init__(bus)
        self.owner_name = OWNER_NAME
        self.owner_phone = OWNER_PHONE
        self.emergency_enabled = True
        self._cfg_heat = 0.35
        self._net_flux = 0.25
        self._sys_load = 0.30
        self.settings_page = None       # None = main, "wifi" = WiFi config
        self._wifi_state = WifiPageState()

    # ------------------------------------------------------------------
    def draw_content(self, p: "QPainter", inner: float, t: float, accent: QColor) -> None:
        cfg = clamp(self._cfg_heat, 0.0, 1.0)
        net = clamp(self._net_flux, 0.0, 1.0)
        sysl = clamp(self._sys_load, 0.0, 1.0)

        # --- Curved "SETTINGS" along top arc ---
        _draw_curved_text(p, "SETTINGS", inner * 0.58, top=True,
                          color=QColor(225, 235, 250, 235), inner=inner)

        # --- Central rotating cage (tourbillon) ---
        cage_r = inner * 0.34
        p.save()
        p.rotate((t * 26.0) % 360.0)

        # Brushed silver cage ring
        pen = QPen(QColor(170, 195, 225, 165))
        pen.setWidthF(max(1.6, inner * 0.030))
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(0, 0), cage_r, cage_r)

        # Bridges
        for i in range(4):
            ang = (i / 4.0) * 2.0 * math.pi
            a = -ang + math.pi / 2
            x = cage_r * 0.92 * math.cos(a)
            y = cage_r * 0.92 * math.sin(a)
            p.drawLine(QPointF(0, 0), QPointF(x, y))

        # Micro teeth shimmer
        teeth = 14
        for i in range(teeth):
            ang = (2 * math.pi) * (i / teeth)
            a = -ang + math.pi / 2
            x1 = (cage_r * 0.92) * math.cos(a)
            y1 = (cage_r * 0.92) * math.sin(a)
            x2 = (cage_r * 1.06) * math.cos(a)
            y2 = (cage_r * 1.06) * math.sin(a)
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        # Jewel hub
        hub = cage_r * 0.14
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(0, 0, 0, 140)))
        p.drawEllipse(QPointF(0, 0), hub * 1.15, hub * 1.15)
        p.setBrush(QBrush(QColor(accent.red(), accent.green(), accent.blue(), 155)))
        p.drawEllipse(QPointF(0, 0), hub, hub)

        p.restore()

        # --- Three regulator arcs (CFG / NET / SYS) ---
        def meter(angle_center_deg: float, value: float, label: str, col: QColor):
            rr = inner * 0.74
            span = 64.0
            start = angle_center_deg - span * 0.5
            rect = QRectF(-rr, -rr, 2 * rr, 2 * rr)

            # Base arc
            base_pen = QPen(QColor(255, 255, 255, 26))
            base_pen.setWidthF(max(2.0, inner * 0.070))
            base_pen.setCapStyle(Qt.RoundCap)
            p.setPen(base_pen)
            p.drawArc(rect, int(start * 16), int(span * 16))

            # Value arc
            a = int(65 + 160 * value)
            pen2 = QPen(QColor(col.red(), col.green(), col.blue(), a))
            pen2.setWidthF(max(2.2, inner * (0.072 + 0.018 * value)))
            pen2.setCapStyle(Qt.RoundCap)
            p.setPen(pen2)
            p.drawArc(rect, int(start * 16), int((span * value) * 16))

            # Label
            if label:
                p.setPen(QColor(235, 242, 255, 195))
                f = QFont("Helvetica", max(7, int(inner * 0.14)))
                f.setBold(True)
                p.setFont(f)

                a_mid = math.radians(angle_center_deg - 90.0)
                tx = (inner * 0.42) * math.cos(a_mid)
                ty = (inner * 0.42) * math.sin(a_mid)
                p.drawText(QRectF(tx - inner * 0.26, ty - inner * 0.11,
                                  inner * 0.52, inner * 0.22),
                           Qt.AlignCenter, label)

        meter(310.0, cfg, "", accent)
        meter(90.0, net, "", QColor(accent.red() + 15, accent.green() + 10, accent.blue(), accent.alpha()))
        meter(230.0, sysl, "", QColor(accent.red() - 10, accent.green() + 5, accent.blue() + 5, accent.alpha()))

    # ------------------------------------------------------------------
    def draw_overlay(self, p, cx, cy, mind, t, trans):
        """Settings identity-seal overlay: enamel plate, guilloché, name cartouche, emergency jewel."""
        trans = clamp(trans, 0.0, 1.0)
        if trans <= 0.0:
            return

        p.save()
        try:
            p.setRenderHint(p.Antialiasing, True)

            # Sub-page routing.
            # Each branch returns directly; the `finally` block at the
            # bottom of this try restores the painter once. Calling
            # p.restore() here too would double-pop and strip the outer
            # rotation transform set up by _paint_normal, freezing the
            # perimeter complications (which draw AFTER this overlay).
            page = getattr(self, "settings_page", None)
            if page == "wifi":
                draw_wifi_page(p, cx, cy, mind, t, trans, self._wifi_state)
                return
            elif page == "auraconnect":
                draw_auraconnect_page(p, cx, cy, mind, t, trans)
                return
            elif page == "profile":
                _draw_profile_page(p, cx, cy, mind, t, trans, self)
                return
            elif page == "alerts":
                _draw_alerts_page(p, cx, cy, mind, t, trans, self)
                return

            # ----- Sizing — must match handle_overlay_tap below ─────
            # 0.27 = 0.30 * 0.9 — user asked for 10% smaller settings dial
            # while AuraConnect sub-page kept its 0.30.
            R = mind * 0.27

            r_bezel_outer = R * 0.98
            r_bezel_inner = R * 0.90
            r_chapter_out = R * 0.84
            r_chapter_in  = R * 0.74
            rg = R * 0.64  # guilloché field

            cart_w = R * 1.28
            cart_h = R * 0.40

            # ----- Alpha / colors -----
            A  = int(240 * trans)
            A2 = int(175 * trans)
            A3 = int(120 * trans)

            gold_strong = GOLD(A)
            gold_mid    = GOLD(A2)
            gold_faint  = GOLD(A3)

            base_dark = QColor(8, 9, 12, int(210 * trans))
            mid_dark  = QColor(14, 15, 20, int(200 * trans))

            # ----- Helpers -----
            def draw_radial_glow(radius, alpha):
                grad = QRadialGradient(QPointF(cx, cy), radius)
                grad.setColorAt(0.0, QColor(255, 255, 255, int(alpha * 0.12)))
                grad.setColorAt(0.55, QColor(255, 255, 255, int(alpha * 0.06)))
                grad.setColorAt(1.0, QColor(0, 0, 0, 0))
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(grad))
                p.drawEllipse(QPointF(cx, cy), radius, radius)

            def draw_bezel_depth():
                # Outer bevel highlight
                g1 = QRadialGradient(QPointF(cx, cy), r_bezel_outer)
                g1.setColorAt(0.70, QColor(255, 240, 200, int(34 * trans)))
                g1.setColorAt(0.86, QColor(255, 240, 200, int(62 * trans)))
                g1.setColorAt(1.00, QColor(0, 0, 0, 0))
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(g1))
                p.drawEllipse(QPointF(cx, cy), r_bezel_outer, r_bezel_outer)

                # Inner chamfer shadow
                g2 = QRadialGradient(QPointF(cx, cy), r_bezel_inner)
                g2.setColorAt(0.60, QColor(0, 0, 0, 0))
                g2.setColorAt(0.92, QColor(0, 0, 0, int(80 * trans)))
                g2.setColorAt(1.00, QColor(0, 0, 0, int(110 * trans)))
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(g2))
                p.drawEllipse(QPointF(cx, cy), r_bezel_inner, r_bezel_inner)

            def draw_arc_text(text, radius, angle_deg, font, color, letter_spacing_deg=6.0):
                """Draw text along an arc centered at (cx, cy)."""
                if not text:
                    return
                p.save()
                p.setFont(font)
                fm = p.fontMetrics()
                ch_h = fm.height()
                n = len(text)
                span = (n - 1) * letter_spacing_deg if n > 1 else 0.0
                start = angle_deg - span * 0.5

                for i, ch in enumerate(text):
                    a = math.radians(start + i * letter_spacing_deg)
                    x = cx + radius * math.cos(a)
                    y = cy + radius * math.sin(a)
                    ch_w = max(fm.horizontalAdvance(ch), ch_h)
                    p.save()
                    p.translate(x, y)
                    rot = math.degrees(a) + 90.0
                    p.rotate(rot)
                    rect = QRectF(-ch_w * 0.7, -ch_h * 0.6, ch_w * 1.4, ch_h * 1.2)
                    p.setPen(color)
                    p.drawText(rect, Qt.AlignCenter, ch)
                    p.restore()
                p.restore()

            # =========================================================
            # Base plate (deep enamel feel)
            # =========================================================
            p.setPen(Qt.NoPen)
            p.setBrush(base_dark)
            p.drawEllipse(QPointF(cx, cy), R, R)

            # Crystal gloss / reflection
            draw_radial_glow(R * 0.98, A)

            # Depth bevels
            draw_bezel_depth()

            # Gold bezel rings
            bezel_pen = QPen(gold_mid)
            bezel_pen.setWidthF(max(2.0, mind * 0.0042))
            p.setPen(bezel_pen)
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(cx, cy), r_bezel_outer, r_bezel_outer)

            inner_pen = QPen(gold_faint)
            inner_pen.setWidthF(max(1.2, mind * 0.0026))
            p.setPen(inner_pen)
            p.drawEllipse(QPointF(cx, cy), r_bezel_inner, r_bezel_inner)

            # =========================================================
            # Chapter ring (60 ticks) — skip ticks under menu labels
            # =========================================================
            # Menu label angular zones (degrees, with padding): span = (n-1)*7 + pad
            _label_zones = []
            for txt, _page, center in menu_angles():
                half_span = ((len(txt) - 1) * 7.0) / 2.0 + 8.0  # 8° pad
                _label_zones.append((center - half_span, center + half_span))

            def _tick_in_label_zone(tick_ang_deg):
                for lo, hi in _label_zones:
                    # Normalize to same range
                    ta = tick_ang_deg % 360
                    l = lo % 360
                    h = hi % 360
                    if l <= h:
                        if l <= ta <= h:
                            return True
                    else:  # wraps around 360
                        if ta >= l or ta <= h:
                            return True
                return False

            for i in range(60):
                ang_deg = (i / 60.0) * 360.0 - 90.0
                if _tick_in_label_zone(ang_deg):
                    continue
                ang = math.radians(ang_deg)
                is_major = (i % 5 == 0)
                tick_len = (R * 0.080) if is_major else (R * 0.045)
                tick_w = (mind * 0.0038) if is_major else (mind * 0.0022)

                rr_out = r_chapter_out
                rr_in = rr_out - tick_len
                x1 = cx + rr_in * math.cos(ang)
                y1 = cy + rr_in * math.sin(ang)
                x2 = cx + rr_out * math.cos(ang)
                y2 = cy + rr_out * math.sin(ang)

                col = GOLD(int((170 if is_major else 115) * trans))
                p.setPen(QPen(col, tick_w, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

            # Inner chapter ring boundary
            p.setPen(QPen(gold_faint, max(1.0, mind * 0.0018)))
            p.drawEllipse(QPointF(cx, cy), r_chapter_in, r_chapter_in)

            # =========================================================
            # Guilloché center (engine-turned concentric ellipses)
            # =========================================================
            p.setPen(Qt.NoPen)
            p.setBrush(mid_dark)
            p.drawEllipse(QPointF(cx, cy), rg, rg)

            gu_pen = QPen(QColor(255, 255, 255, int(24 * trans)))
            gu_pen.setWidthF(max(1.0, mind * 0.0016))
            p.setPen(gu_pen)
            p.setBrush(Qt.NoBrush)

            steps = 46
            for k in range(steps):
                frac = k / (steps - 1) if steps > 1 else 0.0
                rad = rg * (0.18 + 0.82 * frac)
                wob = 1.0 + 0.018 * math.sin(t * 0.9 + k * 0.55)
                p.drawEllipse(QPointF(cx, cy), rad * wob, rad)

            # Center cap
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, int(72 * trans)))
            p.drawEllipse(QPointF(cx, cy), rg * 0.10, rg * 0.10)

            # =========================================================
            # Perimeter menu (curved arc labels)
            # =========================================================
            menu_font = QFont("Helvetica Neue", max(9, int(mind * 0.016)))
            menu_font.setBold(True)
            menu_font.setLetterSpacing(QFont.PercentageSpacing, 112)

            menu_r = (r_chapter_in + r_chapter_out) * 0.5
            menu_col = QColor(255, 244, 220, int(220 * trans))

            for txt, _page, angle in menu_angles():
                draw_arc_text(txt, menu_r, angle, menu_font, menu_col,
                              letter_spacing_deg=7.0)

            # =========================================================
            # Starscape — Patek "Sky Moon" / Celestial-style. The whole
            # field rotates very slowly (~one revolution every 6 minutes,
            # like sidereal time), populated by ~40 fixed stars at
            # golden-ratio positions. A handful of "guide stars" carry
            # 4-pointed sparkle crosses; the dimmer field stars twinkle
            # at individual rates. Three constellation lines — drawn
            # extremely faintly — link sets of guide stars to suggest a
            # real sky map without being literal. No central body; the
            # depth IS the focal point.
            # =========================================================
            from PyQt5.QtGui import QPainterPath as _QPP

            p.save()
            star_clip = _QPP()
            star_clip.addEllipse(QPointF(cx, cy), rg * 0.96, rg * 0.96)
            p.setClipPath(star_clip)

            # Deep-sky vignette — slightly darker toward the edges,
            # a hint of color toward center, so the field has depth.
            sky_grad = QRadialGradient(QPointF(cx, cy), rg)
            # Subtle scheme tint: bluish-violet for blue scheme, warmer
            # plum for the red scheme.
            if pal_is_red := False:
                pass
            sky_grad.setColorAt(0.00, QColor(14, 18, 36, int(120 * trans)))
            sky_grad.setColorAt(0.65, QColor(7, 10, 22, int(150 * trans)))
            sky_grad.setColorAt(1.00, QColor(2, 4, 12, int(180 * trans)))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(sky_grad))
            p.drawEllipse(QPointF(cx, cy), rg, rg)

            # Slow sidereal rotation — full revolution every ~6 minutes.
            sky_rot_deg = (t * 1.0) % 360.0   # 1°/s

            # ── Generate star positions deterministically (golden ratio
            # pseudo-random). 42 background stars. Same pattern every
            # frame; only the rotation moves them.
            n_stars = 42
            stars = []
            for i in range(n_stars):
                # Polar pseudo-random positions inside the disc
                a = (i * 2.39996323) % (2.0 * math.pi)             # golden angle
                r_frac = math.sqrt((i + 0.5) / n_stars) * 0.94      # area-uniform
                base_size = 0.0006 + ((i * 0.314159) % 1.0) * 0.0014
                twinkle_speed = 0.7 + ((i * 0.5) % 3.5) * 0.3
                twinkle_phase = (i * 1.61803) % (2.0 * math.pi)
                stars.append((a, r_frac, base_size, twinkle_speed, twinkle_phase, i))

            # ── Constellation lines (very faint) connecting picked guide
            # stars. Indices chosen so they sweep through different
            # parts of the field.
            constellation_groups = [
                (3, 11, 18, 25),        # group 1
                (7, 14, 22, 31),        # group 2
                (5, 16, 27, 38),        # group 3
            ]
            line_alpha = int(28 * trans)
            const_pen = QPen(QColor(180, 200, 230, line_alpha))
            const_pen.setWidthF(max(0.45, mind * 0.0006))
            p.setPen(const_pen)
            for grp in constellation_groups:
                pts = []
                for idx in grp:
                    if idx >= len(stars):
                        continue
                    a, r_frac, *_ = stars[idx]
                    a_rot = a + math.radians(sky_rot_deg)
                    sx = cx + r_frac * rg * math.cos(a_rot)
                    sy = cy + r_frac * rg * math.sin(a_rot)
                    pts.append(QPointF(sx, sy))
                for i in range(len(pts) - 1):
                    p.drawLine(pts[i], pts[i + 1])

            # ── Guide stars — six of them, spaced through the indices —
            # get larger sizes + 4-pointed sparkle crosses.
            guide_indices = {0, 8, 17, 24, 30, 37}

            # ── Render every star
            p.setPen(Qt.NoPen)
            for (a, r_frac, base_size, tw_speed, tw_phase, i) in stars:
                a_rot = a + math.radians(sky_rot_deg)
                sx = cx + r_frac * rg * math.cos(a_rot)
                sy = cy + r_frac * rg * math.sin(a_rot)

                pulse = 0.55 + 0.45 * math.sin(t * tw_speed + tw_phase)
                is_guide = i in guide_indices
                size = mind * (base_size * (2.4 if is_guide else 1.0))
                a_alpha = int((220 if is_guide else 170) * pulse * trans)
                if a_alpha < 8:
                    continue

                # Soft halo around guide stars (and a smaller halo around
                # bright field stars).
                halo_r = size * (5.0 if is_guide else 2.8)
                halo = QRadialGradient(QPointF(sx, sy), halo_r)
                halo.setColorAt(0.0, QColor(220, 230, 250,
                                             int(a_alpha * (0.55 if is_guide else 0.30))))
                halo.setColorAt(1.0, QColor(0, 0, 0, 0))
                p.setBrush(QBrush(halo))
                p.drawEllipse(QPointF(sx, sy), halo_r, halo_r)

                # Star body
                p.setBrush(QColor(255, 252, 235, a_alpha))
                p.drawEllipse(QPointF(sx, sy), size, size)

                # 4-pointed sparkle for guide stars — two thin crossed
                # lines extending past the body.
                if is_guide:
                    arm = size * 4.0
                    sp_pen = QPen(QColor(255, 252, 235, int(a_alpha * 0.7)))
                    sp_pen.setWidthF(max(0.5, mind * 0.0008))
                    sp_pen.setCapStyle(Qt.RoundCap)
                    p.setPen(sp_pen)
                    p.drawLine(QPointF(sx - arm, sy), QPointF(sx + arm, sy))
                    p.drawLine(QPointF(sx, sy - arm), QPointF(sx, sy + arm))
                    p.setPen(Qt.NoPen)

            # ── Occasional shooting star — once every ~25 s, traverses
            # the field over ~1.2 s leaving a fading trail.
            shoot_period = 25.0
            shoot_dur = 1.2
            shoot_phase = t % shoot_period
            if shoot_phase < shoot_dur:
                # Deterministic per-event start angle so each shooting
                # star comes from a different direction.
                event_idx = int(t // shoot_period)
                start_a = (event_idx * 2.39996) % (2.0 * math.pi)
                # Shoot across the disc — start at one edge, end at
                # roughly the opposite edge but offset for variety.
                end_a = start_a + math.pi + ((event_idx * 0.7) % 0.6) - 0.3
                f = shoot_phase / shoot_dur     # 0..1 progress
                sx0 = cx + rg * 0.95 * math.cos(start_a)
                sy0 = cy + rg * 0.95 * math.sin(start_a)
                sxe = cx + rg * 0.95 * math.cos(end_a)
                sye = cy + rg * 0.95 * math.sin(end_a)
                # Position
                hx = sx0 + (sxe - sx0) * f
                hy = sy0 + (sye - sy0) * f
                # Trail — 16 fading dots back along the path
                head_alpha = int(220 * trans * (1.0 - f * 0.5))
                for k in range(16):
                    f_back = max(0.0, f - k * 0.025)
                    bx = sx0 + (sxe - sx0) * f_back
                    by = sy0 + (sye - sy0) * f_back
                    a_dot = int(head_alpha * (1.0 - k / 16) ** 2)
                    if a_dot < 6:
                        continue
                    p.setBrush(QColor(255, 252, 235, a_dot))
                    rd = mind * 0.0014 * (1.0 - k / 22)
                    p.drawEllipse(QPointF(bx, by), rd, rd)
                # Head halo
                head_halo = QRadialGradient(QPointF(hx, hy), mind * 0.008)
                head_halo.setColorAt(0.0, QColor(255, 252, 235, int(head_alpha * 0.6)))
                head_halo.setColorAt(1.0, QColor(0, 0, 0, 0))
                p.setBrush(QBrush(head_halo))
                p.drawEllipse(QPointF(hx, hy), mind * 0.008, mind * 0.008)

            p.restore()

            # =========================================================
            # Emergency jewel at 6 o'clock
            # =========================================================
            dot_r = mind * 0.011
            dot_x = cx
            dot_y = cy + R * 0.80

            if self.emergency_enabled:
                pulse = 0.55 + 0.45 * math.sin(time.time() * 2.0)
                dot_a = int((120 + 110 * pulse) * trans)
                halo_a = int((65 + 55 * pulse) * trans)
            else:
                dot_a = int(70 * trans)
                halo_a = int(20 * trans)

            # Halo glow
            halo = QRadialGradient(QPointF(dot_x, dot_y), dot_r * 3.2)
            halo.setColorAt(0.0, QColor(255, 215, 140, halo_a))
            halo.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(halo))
            p.drawEllipse(QPointF(dot_x, dot_y), dot_r * 3.2, dot_r * 3.2)

            # Jewel body
            p.setBrush(GOLD(dot_a))
            p.drawEllipse(QPointF(dot_x, dot_y), dot_r, dot_r)

            # Highlight spec
            p.setBrush(QColor(255, 255, 255, int(90 * trans)))
            p.drawEllipse(QPointF(dot_x - dot_r * 0.35, dot_y - dot_r * 0.35),
                          dot_r * 0.28, dot_r * 0.28)

        finally:
            p.restore()


    # ------------------------------------------------------------------
    # Overlay tap handling
    # ------------------------------------------------------------------

    def handle_overlay_tap(self, x, y, cx, cy, mind):
        """Handle a tap inside the settings overlay area.

        Returns True if the tap was consumed, False to let it propagate.
        """
        # MUST match draw_overlay R above. 0.27 = 0.30 * 0.9 (10% smaller).
        R = mind * 0.27

        # Sub-pages: check if tap is outside the sub-page circle → go back.
        # Each sub-page has its OWN draw radius — using the main settings
        # R here would mis-classify taps near the AuraConnect dial edge
        # (sub-page is 0.30·mind, settings is 0.27·mind).
        if self.settings_page in ("wifi", "auraconnect", "profile", "alerts"):
            if self.settings_page == "wifi":
                from gui.wifi_page import _WIFI_R_FRAC as _SUB_FRAC
            elif self.settings_page == "auraconnect":
                from gui.auraconnect_page import _R_FRAC as _SUB_FRAC
            else:
                _SUB_FRAC = 0.27
            sub_r = mind * _SUB_FRAC
            dx = x - cx
            dy = y - cy
            dist = math.sqrt(dx * dx + dy * dy)
            # Tap outside sub-page circle → back to settings main
            if dist > sub_r * 1.05:
                self.settings_page = None
                return True

        # WiFi sub-page active — delegate to WiFi tap handler
        if self.settings_page == "wifi":
            action = handle_wifi_tap(x, y, cx, cy, mind, self._wifi_state)
            if action == "back":
                self.settings_page = None
            return True  # always consume taps when WiFi page is active

        # AuraConnect sub-page
        if self.settings_page == "auraconnect":
            action = handle_auraconnect_tap(x, y, cx, cy, mind)
            if action == "back":
                self.settings_page = None
            return True

        # Profile sub-page
        if self.settings_page == "profile":
            # Back tap: upper 40% of overlay area
            if y < cy - R * 0.3:
                self.settings_page = None
            return True

        # Alerts sub-page
        if self.settings_page == "alerts":
            if y < cy - R * 0.3:
                self.settings_page = None
            return True

        # Main settings page — check menu item taps
        r_chapter_in = R * 0.74
        r_chapter_out = R * 0.84

        dx = x - cx
        dy = y - cy
        dist = math.sqrt(dx * dx + dy * dy)

        # Forgiving hit annulus — labels live near (r_in+r_out)/2; let
        # finger taps that are a bit inboard or outboard still register.
        if r_chapter_in * 0.55 < dist < r_chapter_out * 1.18:
            tap_angle = math.degrees(math.atan2(dy, dx))

            for _label, page_name, item_angle in menu_angles():
                diff = tap_angle - item_angle
                while diff > 180:
                    diff -= 360
                while diff < -180:
                    diff += 360

                if abs(diff) < 28:
                    if page_name == "wifi":
                        self.settings_page = "wifi"
                        self._wifi_state.trigger_scan()
                        return True
                    self.settings_page = page_name
                    return True

        return False


# ---------------------------------------------------------------------------
# Profile sub-page renderer
# ---------------------------------------------------------------------------

def _draw_profile_page(p, cx, cy, mind, t, trans, comp):
    """Draw the Profile sub-page: avatar, name, phone, voice status, user ID."""
    from core.state import state

    R = mind * 0.235
    base_dark = QColor(8, 9, 12, int(210 * trans))
    A  = int(240 * trans)
    A2 = int(175 * trans)
    A3 = int(120 * trans)
    gold_strong = GOLD(A)
    gold_mid    = GOLD(A2)
    gold_faint  = GOLD(A3)

    # --- Base plate ---
    p.setPen(Qt.NoPen)
    p.setBrush(base_dark)
    p.drawEllipse(QPointF(cx, cy), R, R)

    # Bezel ring
    bezel_pen = QPen(gold_mid)
    bezel_pen.setWidthF(max(2.0, mind * 0.0042))
    p.setPen(bezel_pen)
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(cx, cy), R * 0.98, R * 0.98)

    # Inner ring
    inner_pen = QPen(gold_faint)
    inner_pen.setWidthF(max(1.2, mind * 0.0026))
    p.setPen(inner_pen)
    p.drawEllipse(QPointF(cx, cy), R * 0.90, R * 0.90)

    # --- Chapter ring (subtle, 30 ticks) ---
    r_chapter_out = R * 0.84
    for i in range(30):
        ang = (i / 30.0) * 2.0 * math.pi - math.pi / 2.0
        is_major = (i % 5 == 0)
        tick_len = (R * 0.055) if is_major else (R * 0.030)
        tick_w = (mind * 0.0030) if is_major else (mind * 0.0018)
        rr_out = r_chapter_out
        rr_in = rr_out - tick_len
        x1 = cx + rr_in * math.cos(ang)
        y1 = cy + rr_in * math.sin(ang)
        x2 = cx + rr_out * math.cos(ang)
        y2 = cy + rr_out * math.sin(ang)
        col = GOLD(int((140 if is_major else 80) * trans))
        p.setPen(QPen(col, tick_w, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    # --- Guilloché (subtle concentric ellipses) ---
    rg = R * 0.64
    gu_pen = QPen(QColor(255, 255, 255, int(16 * trans)))
    gu_pen.setWidthF(max(1.0, mind * 0.0014))
    p.setPen(gu_pen)
    p.setBrush(Qt.NoBrush)
    for k in range(20):
        frac = k / 19.0
        rad = rg * (0.25 + 0.75 * frac)
        wob = 1.0 + 0.015 * math.sin(t * 0.7 + k * 0.6)
        p.drawEllipse(QPointF(cx, cy), rad * wob, rad)

    # --- "PROFILE" header ---
    header_font = QFont("Helvetica Neue", max(8, int(mind * 0.014)))
    header_font.setLetterSpacing(QFont.PercentageSpacing, 130)
    header_font.setBold(True)
    p.setFont(header_font)
    p.setPen(gold_faint)
    p.drawText(
        int(cx - R), int(cy - R * 0.92), int(2 * R), int(R * 0.20),
        Qt.AlignCenter, "PROFILE"
    )

    # --- Avatar circle with initials ---
    avatar_r = R * 0.18
    avatar_y = cy - R * 0.42

    # Dark circle
    p.setPen(QPen(gold_mid, max(1.5, mind * 0.003)))
    p.setBrush(QColor(18, 19, 24, int(230 * trans)))
    p.drawEllipse(QPointF(cx, avatar_y), avatar_r, avatar_r)

    # Initials
    name = str(comp.owner_name)
    parts = name.split()
    initials = "".join(w[0].upper() for w in parts if w)[:2]
    if not initials:
        initials = "?"
    init_font = QFont("Helvetica Neue", max(14, int(mind * 0.034)))
    init_font.setBold(True)
    p.setFont(init_font)
    p.setPen(gold_strong)
    p.drawText(
        QRectF(cx - avatar_r, avatar_y - avatar_r, avatar_r * 2, avatar_r * 2),
        Qt.AlignCenter, initials
    )

    # --- Owner name (large, gold) ---
    name_font = QFont("Helvetica Neue", max(12, int(mind * 0.036)))
    name_font.setBold(True)
    p.setFont(name_font)
    p.setPen(gold_strong)
    p.drawText(
        int(cx - R), int(cy - R * 0.18), int(2 * R), int(R * 0.20),
        Qt.AlignCenter, name
    )

    # --- Phone number (smaller, muted) ---
    phone_font = QFont("Helvetica Neue", max(9, int(mind * 0.020)))
    phone_font.setLetterSpacing(QFont.PercentageSpacing, 110)
    p.setFont(phone_font)
    p.setPen(gold_mid)
    p.drawText(
        int(cx - R), int(cy - R * 0.02), int(2 * R), int(R * 0.16),
        Qt.AlignCenter, str(comp.owner_phone)
    )

    # --- Divider ---
    p.setPen(QPen(gold_faint, max(1.0, mind * 0.0016)))
    p.drawLine(
        QPointF(cx - R * 0.48, cy + R * 0.18),
        QPointF(cx + R * 0.48, cy + R * 0.18)
    )

    # --- Voice Profile status ---
    row_y = cy + R * 0.28
    dot_r = mind * 0.008
    user_id = getattr(state, "active_user_id", None)
    enrolled = user_id is not None and str(user_id) != ""

    # Green dot
    dot_col = QColor(80, 210, 120, int(220 * trans)) if enrolled else QColor(120, 120, 130, int(160 * trans))
    p.setPen(Qt.NoPen)
    p.setBrush(dot_col)
    p.drawEllipse(QPointF(cx - R * 0.38, row_y), dot_r, dot_r)

    label_font = QFont("Helvetica Neue", max(9, int(mind * 0.018)))
    p.setFont(label_font)
    p.setPen(gold_mid)
    p.drawText(
        int(cx - R * 0.32), int(row_y - R * 0.06), int(R * 0.80), int(R * 0.12),
        Qt.AlignLeft | Qt.AlignVCenter, "Voice Profile"
    )

    status_text = "Enrolled" if enrolled else "Not Enrolled"
    status_col = QColor(80, 210, 120, int(200 * trans)) if enrolled else QColor(180, 140, 100, int(160 * trans))
    p.setPen(status_col)
    p.drawText(
        int(cx - R * 0.10), int(row_y - R * 0.06), int(R * 0.55), int(R * 0.12),
        Qt.AlignRight | Qt.AlignVCenter, status_text
    )

    # --- User ID ---
    row_y2 = cy + R * 0.46
    p.setPen(gold_mid)
    p.drawText(
        int(cx - R * 0.38), int(row_y2 - R * 0.06), int(R * 0.40), int(R * 0.12),
        Qt.AlignLeft | Qt.AlignVCenter, "User ID"
    )

    uid_str = str(user_id)[:12] if user_id else "\u2014"
    p.setPen(gold_faint)
    id_font = QFont("DejaVu Sans Mono", max(8, int(mind * 0.015)))
    p.setFont(id_font)
    p.drawText(
        int(cx - R * 0.10), int(row_y2 - R * 0.06), int(R * 0.55), int(R * 0.12),
        Qt.AlignRight | Qt.AlignVCenter, uid_str
    )

    # --- Back hint ---
    if trans > 0.72:
        hint_font = QFont("Helvetica Neue", max(7, int(mind * 0.011)))
        hint_font.setLetterSpacing(QFont.PercentageSpacing, 120)
        p.setFont(hint_font)
        a = int(40 * (trans - 0.72) / 0.28)
        a = max(0, min(40, a))
        p.setPen(QColor(255, 215, 140, a))
        p.drawText(
            int(cx - R), int(cy + R * 0.78), int(2 * R), int(R * 0.14),
            Qt.AlignCenter, "\u25C0  BACK"
        )


# ---------------------------------------------------------------------------
# Alerts sub-page renderer
# ---------------------------------------------------------------------------

def _draw_alerts_page(p, cx, cy, mind, t, trans, comp):
    """Draw the Alerts sub-page: toggle rows for system alerts, health checks, SOS."""
    R = mind * 0.235
    base_dark = QColor(8, 9, 12, int(210 * trans))
    A  = int(240 * trans)
    A2 = int(175 * trans)
    A3 = int(120 * trans)
    gold_strong = GOLD(A)
    gold_mid    = GOLD(A2)
    gold_faint  = GOLD(A3)

    # --- Base plate ---
    p.setPen(Qt.NoPen)
    p.setBrush(base_dark)
    p.drawEllipse(QPointF(cx, cy), R, R)

    # Bezel ring
    bezel_pen = QPen(gold_mid)
    bezel_pen.setWidthF(max(2.0, mind * 0.0042))
    p.setPen(bezel_pen)
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(cx, cy), R * 0.98, R * 0.98)

    # Inner ring
    inner_pen = QPen(gold_faint)
    inner_pen.setWidthF(max(1.2, mind * 0.0026))
    p.setPen(inner_pen)
    p.drawEllipse(QPointF(cx, cy), R * 0.90, R * 0.90)

    # --- Chapter ring (subtle, 30 ticks) ---
    r_chapter_out = R * 0.84
    for i in range(30):
        ang = (i / 30.0) * 2.0 * math.pi - math.pi / 2.0
        is_major = (i % 5 == 0)
        tick_len = (R * 0.055) if is_major else (R * 0.030)
        tick_w = (mind * 0.0030) if is_major else (mind * 0.0018)
        rr_out = r_chapter_out
        rr_in = rr_out - tick_len
        x1 = cx + rr_in * math.cos(ang)
        y1 = cy + rr_in * math.sin(ang)
        x2 = cx + rr_out * math.cos(ang)
        y2 = cy + rr_out * math.sin(ang)
        col = GOLD(int((140 if is_major else 80) * trans))
        p.setPen(QPen(col, tick_w, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    # --- Guilloché (subtle concentric ellipses) ---
    rg = R * 0.64
    gu_pen = QPen(QColor(255, 255, 255, int(16 * trans)))
    gu_pen.setWidthF(max(1.0, mind * 0.0014))
    p.setPen(gu_pen)
    p.setBrush(Qt.NoBrush)
    for k in range(20):
        frac = k / 19.0
        rad = rg * (0.25 + 0.75 * frac)
        wob = 1.0 + 0.015 * math.sin(t * 0.7 + k * 0.6)
        p.drawEllipse(QPointF(cx, cy), rad * wob, rad)

    # --- "ALERT SETTINGS" header ---
    header_font = QFont("Helvetica Neue", max(8, int(mind * 0.014)))
    header_font.setLetterSpacing(QFont.PercentageSpacing, 130)
    header_font.setBold(True)
    p.setFont(header_font)
    p.setPen(gold_faint)
    p.drawText(
        int(cx - R), int(cy - R * 0.92), int(2 * R), int(R * 0.20),
        Qt.AlignCenter, "ALERT SETTINGS"
    )

    # --- Toggle rows ---
    label_font = QFont("Helvetica Neue", max(9, int(mind * 0.018)))
    dot_r = mind * 0.008

    toggles = [
        ("System Alerts",  True),
        ("Health Checks",  True),
        ("Emergency SOS",  comp.emergency_enabled),
    ]

    base_y = cy - R * 0.42
    row_spacing = R * 0.28

    for idx, (label, enabled) in enumerate(toggles):
        row_y = base_y + idx * row_spacing

        # Status dot
        if enabled:
            dot_col = QColor(80, 210, 120, int(220 * trans))
        else:
            dot_col = QColor(210, 80, 80, int(220 * trans))
        p.setPen(Qt.NoPen)
        p.setBrush(dot_col)
        p.drawEllipse(QPointF(cx - R * 0.42, row_y), dot_r, dot_r)

        # Label
        p.setFont(label_font)
        p.setPen(gold_mid)
        p.drawText(
            int(cx - R * 0.35), int(row_y - R * 0.06), int(R * 0.55), int(R * 0.12),
            Qt.AlignLeft | Qt.AlignVCenter, label
        )

        # ON / OFF value
        status = "ON" if enabled else "OFF"
        status_col = QColor(80, 210, 120, int(200 * trans)) if enabled else QColor(210, 80, 80, int(200 * trans))
        p.setPen(status_col)
        val_font = QFont("Helvetica Neue", max(8, int(mind * 0.016)))
        val_font.setBold(True)
        p.setFont(val_font)
        p.drawText(
            int(cx + R * 0.10), int(row_y - R * 0.06), int(R * 0.38), int(R * 0.12),
            Qt.AlignRight | Qt.AlignVCenter, status
        )

        # Subtle separator after each row (except last)
        if idx < len(toggles) - 1:
            sep_y = row_y + row_spacing * 0.5
            p.setPen(QPen(GOLD(int(50 * trans)), max(0.8, mind * 0.0012)))
            p.drawLine(
                QPointF(cx - R * 0.42, sep_y),
                QPointF(cx + R * 0.42, sep_y)
            )

    # --- Divider before notification sound ---
    div_y = base_y + len(toggles) * row_spacing - row_spacing * 0.35
    p.setPen(QPen(gold_faint, max(1.0, mind * 0.0016)))
    p.drawLine(
        QPointF(cx - R * 0.48, div_y),
        QPointF(cx + R * 0.48, div_y)
    )

    # --- Notification Sound row ---
    sound_y = base_y + len(toggles) * row_spacing
    p.setFont(label_font)
    p.setPen(gold_mid)
    p.drawText(
        int(cx - R * 0.42), int(sound_y - R * 0.06), int(R * 0.60), int(R * 0.12),
        Qt.AlignLeft | Qt.AlignVCenter, "Notification Sound"
    )

    p.setPen(gold_faint)
    val_font2 = QFont("Helvetica Neue", max(8, int(mind * 0.016)))
    p.setFont(val_font2)
    p.drawText(
        int(cx + R * 0.05), int(sound_y - R * 0.06), int(R * 0.42), int(R * 0.12),
        Qt.AlignRight | Qt.AlignVCenter, "Default"
    )

    # --- Back hint ---
    if trans > 0.72:
        hint_font = QFont("Helvetica Neue", max(7, int(mind * 0.011)))
        hint_font.setLetterSpacing(QFont.PercentageSpacing, 120)
        p.setFont(hint_font)
        a = int(40 * (trans - 0.72) / 0.28)
        a = max(0, min(40, a))
        p.setPen(QColor(255, 215, 140, a))
        p.drawText(
            int(cx - R), int(cy + R * 0.78), int(2 * R), int(R * 0.14),
            Qt.AlignCenter, "\u25C0  BACK"
        )


# ---------------------------------------------------------------------------
# Helper: draw text curved along a circular arc
# ---------------------------------------------------------------------------

def _draw_curved_text(p, text, radius, top, color, inner):
    """Draw *text* along a circular arc inside the dial."""
    font = QFont("Helvetica", max(7, int(inner * 0.16)))
    font.setBold(True)
    font.setLetterSpacing(QFont.PercentageSpacing, 145)
    p.setFont(font)

    fm = p.fontMetrics()
    char_widths = [fm.horizontalAdvance(ch) for ch in text]
    total_w = sum(char_widths)
    span_rad = total_w / max(1.0, radius)

    if top:
        start_ang = -math.pi / 2 - span_rad / 2
        direction = 1.0
    else:
        start_ang = math.pi / 2 + span_rad / 2
        direction = -1.0

    shd_off = max(0.8, inner * 0.014)
    current_ang = start_ang
    baseline_shift = fm.ascent() * 0.15

    for ch in text:
        cw = char_widths[0]
        char_widths = char_widths[1:]
        current_ang += direction * (cw * 0.5) / radius

        x = radius * math.cos(current_ang)
        y = radius * math.sin(current_ang)

        p.save()
        p.translate(x, y)
        rot = math.degrees(current_ang) + (90 if top else -90)
        p.rotate(rot)

        ty = -fm.ascent() + baseline_shift
        rect = QRectF(- cw, ty, cw * 2, fm.height())

        p.setPen(QColor(0, 0, 0, 130))
        p.drawText(rect.translated(0, shd_off), Qt.AlignCenter, ch)
        p.setPen(color)
        p.drawText(rect, Qt.AlignCenter, ch)
        p.restore()

        current_ang += direction * (cw * 0.5) / radius
