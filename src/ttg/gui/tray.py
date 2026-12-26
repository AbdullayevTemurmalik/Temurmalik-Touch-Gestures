"""System tray icon and quick-control menu for Temurmalik Touch Gestures."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ttg.constants import APP_NAME, EDGE_BOTTOM, EDGE_LEFT, EDGE_RIGHT


def _create_fallback_icon(active: bool = True) -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    bg = QColor("#1f2633") if active else QColor("#374151")
    painter.setBrush(bg)
    painter.setPen(QColor("#4f8cff") if active else QColor("#6b7280"))
    painter.drawRoundedRect(4, 12, 56, 40, 10, 10)
    # Three colored edge stripes representing left, right, bottom zones
    painter.setPen(QColor(0, 0, 0, 0))
    painter.setBrush(QColor("#f5a623") if active else QColor("#9ca3af"))
    painter.drawRoundedRect(8, 18, 5, 26, 2, 2)
    painter.setBrush(QColor("#4f8cff") if active else QColor("#9ca3af"))
    painter.drawRoundedRect(51, 18, 5, 26, 2, 2)
    painter.setBrush(QColor("#22c58b") if active else QColor("#9ca3af"))
    painter.drawRoundedRect(16, 44, 32, 4, 2, 2)
    painter.end()
    return QIcon(pixmap)


class TrayController:
    """Manages the Plasma system tray icon and its context menu."""

    def __init__(
        self,
        *,
        on_open_settings: Callable[[], None],
        on_toggle_enabled: Callable[[bool], None],
        on_toggle_edge: Callable[[str, bool], None],
        on_toggle_test_mode: Callable[[bool], None],
        on_quit: Callable[[], None],
    ) -> None:
        self._on_open = on_open_settings
        self._on_toggle_enabled = on_toggle_enabled
        self._on_toggle_edge = on_toggle_edge
        self._on_toggle_test = on_toggle_test_mode
        self._on_quit = on_quit

        self.tray = QSystemTrayIcon()
        self.tray.setToolTip(APP_NAME)
        self.tray.setIcon(_create_fallback_icon(True))
        self.tray.activated.connect(self._handle_activated)

        self.menu = QMenu()
        self.act_open = QAction("Open Settings", self.menu)
        self.act_open.triggered.connect(self._on_open)
        self.menu.addAction(self.act_open)
        self.menu.addSeparator()

        self.act_enabled = QAction("Gestures Enabled", self.menu)
        self.act_enabled.setCheckable(True)
        self.act_enabled.triggered.connect(self._on_toggle_enabled)
        self.menu.addAction(self.act_enabled)

        self.act_test = QAction("Test Gesture Mode", self.menu)
        self.act_test.setCheckable(True)
        self.act_test.triggered.connect(self._on_toggle_test)
        self.menu.addAction(self.act_test)
        self.menu.addSeparator()

        self.edge_actions: dict[str, QAction] = {}
        for edge, label in (
            (EDGE_RIGHT, "Right Edge: Volume"),
            (EDGE_LEFT, "Left Edge: Brightness"),
            (EDGE_BOTTOM, "Bottom Edge: Media Seek"),
        ):
            act = QAction(label, self.menu)
            act.setCheckable(True)
            act.triggered.connect(lambda checked, e=edge: self._on_toggle_edge(e, checked))
            self.edge_actions[edge] = act
            self.menu.addAction(act)

        self.menu.addSeparator()
        self.act_quit = QAction("Quit", self.menu)
        self.act_quit.triggered.connect(self._on_quit)
        self.menu.addAction(self.act_quit)

        self.tray.setContextMenu(self.menu)

    def _handle_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._on_open()

    def sync_settings(self, settings: dict[str, Any]) -> None:
        enabled = bool(settings.get("enabled", True))
        self.act_enabled.blockSignals(True)
        self.act_enabled.setChecked(enabled)
        self.act_enabled.blockSignals(False)

        self.act_test.blockSignals(True)
        self.act_test.setChecked(bool(settings.get("test_mode", False)))
        self.act_test.blockSignals(False)

        edges = settings.get("edges", {})
        for edge, act in self.edge_actions.items():
            act.blockSignals(True)
            act.setChecked(bool(edges.get(edge, {}).get("enabled", False)))
            act.blockSignals(False)

        self.tray.setIcon(_create_fallback_icon(enabled))
        state_label = "Active" if enabled else "Paused"
        self.tray.setToolTip(f"{APP_NAME} ({state_label})")

    def show(self) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

    def hide(self) -> None:
        self.tray.hide()
