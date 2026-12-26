"""Interactive animated top-down touchpad schematic widget."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QWidget

from ttg.constants import EDGE_BOTTOM, EDGE_LEFT, EDGE_RIGHT, EDGE_TOP
from ttg.gesture_engine import compute_zone_geometry
from ttg.gui.theme import DARK_PALETTE, ThemePalette


class TouchpadVisualizerWidget(QWidget):
    """Draws the touchpad top view with 4 colored edge zones, animated arrows, and live HUD."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(360, 230)
        self.palette_theme: ThemePalette = DARK_PALETTE
        self.sensitivity: int = 5
        self.width_mm: float = 118.0
        self.height_mm: float = 72.0
        self.enabled_edges: dict[str, bool] = {
            EDGE_RIGHT: True,
            EDGE_LEFT: True,
            EDGE_BOTTOM: True,
            EDGE_TOP: False,
        }
        self.global_enabled: bool = True
        self.test_mode: bool = False

        # Live feedback state
        self._phase: float = 0.0
        self._active_edge: str | None = None
        self._active_dir: str = ""
        self._active_glow: float = 0.0
        self._finger_pos: tuple[float, float] | None = None
        self._hud_text: str = ""
        self._hud_edge: str | None = None
        self._hud_alpha: float = 0.0

        # Smooth 30fps animation timer — runs ONLY while widget is visible!
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        if not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event: Any) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def apply_theme(self, palette: ThemePalette) -> None:
        self.palette_theme = palette
        self.update()

    def update_config(
        self,
        *,
        sensitivity: int,
        global_enabled: bool,
        edges: dict[str, dict[str, Any]],
        test_mode: bool,
        width_mm: float = 118.0,
        height_mm: float = 72.0,
    ) -> None:
        self.sensitivity = sensitivity
        self.global_enabled = global_enabled
        self.test_mode = test_mode
        self.width_mm = width_mm or 118.0
        self.height_mm = height_mm or 72.0
        for edge in (EDGE_RIGHT, EDGE_LEFT, EDGE_BOTTOM, EDGE_TOP):
            self.enabled_edges[edge] = bool(edges.get(edge, {}).get("enabled", False))
        self.update()

    def handle_gesture_event(self, event: dict[str, Any], result: dict[str, Any] | None = None) -> None:
        kind = event.get("kind", "")
        edge = event.get("edge")
        nx = float(event.get("nx", 0.5))
        ny = float(event.get("ny", 0.5))
        direction = str(event.get("direction", ""))

        if kind in ("sample", "armed", "start", "delta"):
            self._finger_pos = (nx, ny)
        elif kind in ("end", "cancel"):
            self._finger_pos = None

        if kind == "armed" and edge:
            self._active_edge = edge
            self._active_glow = 0.85
            self._hud_text = "2× Ready — Slide!"
            self._hud_edge = edge
            self._hud_alpha = 0.95
        elif kind in ("start", "delta") and edge:
            self._active_edge = edge
            self._active_dir = direction
            self._active_glow = 1.0
            label = (result or {}).get("label", "")
            if label:
                prefix = {
                    EDGE_RIGHT: "Volume",
                    EDGE_LEFT: "Brightness",
                    EDGE_BOTTOM: "Media",
                    EDGE_TOP: "Custom",
                }.get(edge, edge.title())
                self._hud_text = f"{prefix}  {label}"
                self._hud_edge = edge
                self._hud_alpha = 1.0
        elif kind in ("end", "cancel"):
            self._active_dir = ""
        self.update()

    def _tick(self) -> None:
        self._phase = (self._phase + 0.04) % 1.0
        if self._active_glow > 0.0:
            self._active_glow = max(0.0, self._active_glow - 0.035)
            if self._active_glow == 0.0:
                self._active_edge = None
        if self._hud_alpha > 0.0:
            self._hud_alpha = max(0.0, self._hud_alpha - 0.022)
        self.update()

    def _edge_color(self, edge: str) -> QColor:
        mapping = {
            EDGE_RIGHT: self.palette_theme.edge_right,
            EDGE_LEFT: self.palette_theme.edge_left,
            EDGE_BOTTOM: self.palette_theme.edge_bottom,
            EDGE_TOP: self.palette_theme.edge_top,
        }
        return QColor(mapping[edge])

    def _draw_animated_arrows(
        self,
        painter: QPainter,
        rect: QRectF,
        orientation: str,
        color: QColor,
        active: bool,
    ) -> None:
        pen = QPen(color, 1.8 if active else 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx = rect.center().x()
        cy = rect.center().y()
        offset = math.sin(self._phase * math.tau) * (4.0 if active else 2.2)

        if orientation == "vertical":
            # Up chevron
            uy = cy - 16 - offset
            painter.drawLine(QPointF(cx - 4.5, uy + 4), QPointF(cx, uy))
            painter.drawLine(QPointF(cx, uy), QPointF(cx + 4.5, uy + 4))
            # Down chevron
            dy = cy + 16 + offset
            painter.drawLine(QPointF(cx - 4.5, dy - 4), QPointF(cx, dy))
            painter.drawLine(QPointF(cx, dy), QPointF(cx + 4.5, dy - 4))
        else:
            # Left chevron
            lx = cx - 22 - offset
            painter.drawLine(QPointF(lx + 4, cy - 4.5), QPointF(lx, cy))
            painter.drawLine(QPointF(lx, cy), QPointF(lx + 4, cy + 4.5))
            # Right chevron
            rx = cx + 22 + offset
            painter.drawLine(QPointF(rx - 4, cy - 4.5), QPointF(rx, cy))
            painter.drawLine(QPointF(rx, cy), QPointF(rx - 4, cy + 4.5))

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Keep true hardware aspect ratio (e.g. 118 x 72 mm) centered nicely.
        margin = 18.0
        avail_w = max(120.0, self.width() - margin * 2)
        avail_h = max(80.0, self.height() - margin * 2)
        ratio = max(1.2, min(2.0, self.width_mm / max(1.0, self.height_mm)))
        if avail_w / avail_h > ratio:
            pad_h = avail_h
            pad_w = pad_h * ratio
        else:
            pad_w = avail_w
            pad_h = pad_w / ratio

        pad_rect = QRectF((self.width() - pad_w) / 2.0, (self.height() - pad_h) / 2.0, pad_w, pad_h)
        radius = 22.0

        # Subtle outer halo
        clip_path = QPainterPath()
        clip_path.addRoundedRect(pad_rect, radius, radius)

        painter.fillPath(clip_path, QColor(self.palette_theme.pad_surface))
        painter.setClipPath(clip_path)

        geom = compute_zone_geometry(self.sensitivity, self.width_mm, self.height_mm)
        zw = pad_w * geom.edge_x
        zh = pad_h * geom.edge_y
        cw = pad_w * geom.corner_pad_x
        ch = pad_h * geom.corner_pad_y

        zone_rects = {
            EDGE_RIGHT: QRectF(pad_rect.right() - zw, pad_rect.top(), zw, pad_h),
            EDGE_LEFT: QRectF(pad_rect.left(), pad_rect.top(), zw, pad_h),
            EDGE_BOTTOM: QRectF(pad_rect.left() + cw, pad_rect.bottom() - zh, pad_w - 2 * cw, zh),
            EDGE_TOP: QRectF(pad_rect.left() + cw, pad_rect.top(), pad_w - 2 * cw, zh),
        }

        for edge, zrect in zone_rects.items():
            enabled = (self.global_enabled and self.enabled_edges.get(edge, False)) or (self.test_mode and edge == EDGE_TOP)
            is_active = self._active_edge == edge and self._active_glow > 0.05
            base_color = self._edge_color(edge)

            fill = QColor(base_color)
            if is_active:
                fill.setAlpha(int(95 + 100 * self._active_glow))
            elif enabled:
                fill.setAlpha(58)
            else:
                fill.setAlpha(18)

            painter.fillRect(zrect, fill)

            border_col = QColor(base_color)
            border_col.setAlpha(210 if is_active else (130 if enabled else 50))
            painter.setPen(QPen(border_col, 1.4 if is_active else 1.0))
            painter.drawRect(zrect)

            # Animated directional chevrons
            if enabled or is_active:
                arrow_col = QColor(base_color)
                arrow_col.setAlpha(255 if is_active else 190)
                orient = "vertical" if edge in (EDGE_LEFT, EDGE_RIGHT) else "horizontal"
                self._draw_animated_arrows(painter, zrect, orient, arrow_col, is_active)

        # Center area safe-cursor label (hide cleanly while value HUD is shown)
        painter.setClipping(False)
        if self._hud_alpha <= 0.08 or not self._hud_text:
            center_font = QFont()
            center_font.setPointSize(9)
            center_font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(center_font)
            muted = QColor(self.palette_theme.text_secondary)
            muted.setAlpha(145)
            painter.setPen(muted)
            painter.drawText(
                pad_rect.adjusted(zw + 30, zh + 22, -(zw + 30), -(zh + 22)),
                Qt.AlignmentFlag.AlignCenter,
                "Cursor & Multi-touch Area\n(100% Untouched)",
            )

        # Edge titles positioned cleanly inside the pad, away from animated arrows
        label_font = QFont()
        label_font.setPointSize(8)
        label_font.setWeight(QFont.Weight.Bold)
        painter.setFont(label_font)

        top_col = self._edge_color(EDGE_TOP)
        top_col.setAlpha(220 if self.enabled_edges.get(EDGE_TOP) or self.test_mode else 120)
        painter.setPen(top_col)
        painter.drawText(
            QRectF(pad_rect.left() + zw, pad_rect.top() + zh + 4, pad_w - 2 * zw, 16),
            Qt.AlignmentFlag.AlignCenter,
            "Custom",
        )

        bot_col = self._edge_color(EDGE_BOTTOM)
        bot_col.setAlpha(225 if self.enabled_edges.get(EDGE_BOTTOM) else 120)
        painter.setPen(bot_col)
        painter.drawText(
            QRectF(pad_rect.left() + zw, pad_rect.bottom() - zh - 20, pad_w - 2 * zw, 16),
            Qt.AlignmentFlag.AlignCenter,
            "Media Seek",
        )

        # Left/Right rotated vertical captions (hide gently while value HUD is shown)
        if self._hud_alpha <= 0.08 or not self._hud_text:
            for edge, caption, x_pos in (
                (EDGE_LEFT, "Brightness", pad_rect.left() + zw + 14),
                (EDGE_RIGHT, "Volume", pad_rect.right() - zw - 14),
            ):
                col = self._edge_color(edge)
                col.setAlpha(220 if self.enabled_edges.get(edge) else 110)
                painter.save()
                painter.translate(x_pos, pad_rect.center().y())
                painter.rotate(-90 if edge == EDGE_LEFT else 90)
                painter.setPen(col)
                painter.drawText(QRectF(-45, -10, 90, 20), Qt.AlignmentFlag.AlignCenter, caption)
                painter.restore()

        # Touchpad outer rim
        rim_col = QColor(self.palette_theme.pad_border)
        painter.setPen(QPen(rim_col, 1.8))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(pad_rect, radius, radius)

        # Live finger contact dot
        if self._finger_pos is not None:
            fx = pad_rect.left() + self._finger_pos[0] * pad_w
            fy = pad_rect.top() + self._finger_pos[1] * pad_h
            dot_col = self._edge_color(self._active_edge) if self._active_edge else QColor(self.palette_theme.accent)
            glow = QColor(dot_col)
            glow.setAlpha(85)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(QPointF(fx, fy), 16, 16)
            painter.setBrush(dot_col)
            painter.drawEllipse(QPointF(fx, fy), 7, 7)

        # Active gesture floating HUD value badge
        if self._hud_alpha > 0.02 and self._hud_text:
            hud_rect = QRectF(pad_rect.center().x() - 80, pad_rect.center().y() - 18, 160, 36)
            bg = QColor(self.palette_theme.bg_card)
            bg.setAlpha(int(248 * self._hud_alpha))
            border = self._edge_color(self._hud_edge) if self._hud_edge else QColor(self.palette_theme.accent)
            border.setAlpha(int(230 * self._hud_alpha))
            painter.setBrush(bg)
            painter.setPen(QPen(border, 1.5))
            painter.drawRoundedRect(hud_rect, 18, 18)

            txt = QColor(self.palette_theme.text_primary)
            txt.setAlpha(int(255 * self._hud_alpha))
            painter.setPen(txt)
            hud_font = QFont()
            hud_font.setPointSize(10)
            hud_font.setWeight(QFont.Weight.Bold)
            painter.setFont(hud_font)
            painter.drawText(hud_rect, Qt.AlignmentFlag.AlignCenter, self._hud_text)

        # Test Mode pill indicator
        if self.test_mode:
            pill = QRectF(pad_rect.center().x() - 56, pad_rect.top() - 12, 112, 22)
            painter.setBrush(QColor(self.palette_theme.warning))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(pill, 11, 11)
            painter.setPen(QColor("#111318"))
            tfont = QFont()
            tfont.setPointSize(8)
            tfont.setWeight(QFont.Weight.Bold)
            painter.setFont(tfont)
            painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, "TEST MODE")
