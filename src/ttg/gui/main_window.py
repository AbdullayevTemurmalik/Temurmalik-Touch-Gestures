"""Premium minimalist KDE Plasma-style Settings GUI for Temurmalik Touch Gestures."""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
from typing import Any

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ttg.autostart import is_autostart_enabled, set_autostart_enabled
from ttg.constants import (
    APP_NAME,
    EDGE_BOTTOM,
    EDGE_LEFT,
    EDGE_RIGHT,
    EDGE_TOP,
    IPC_SOCKET_PATH,
    MEDIA_SEEK_INTERVALS,
    VERSION,
)
from ttg.devices import list_touchpads
from ttg.gui.theme import build_stylesheet, get_palette
from ttg.gui.touchpad_widget import TouchpadVisualizerWidget
from ttg.gui.tray import TrayController
from ttg.ipc import send_ipc_request
from ttg.settings import SettingsManager


class IPCSubscriber(QObject):
    """Background reader receiving live gesture & status broadcasts from ttg-service."""

    message_received = Signal(dict)
    connection_changed = Signal(bool)

    def __init__(self) -> None:
        super().__init__()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.2)

    def _safe_emit(self, signal: Any, value: Any) -> None:
        if self._stop.is_set():
            return
        try:
            signal.emit(value)
        except RuntimeError:
            self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            if not IPC_SOCKET_PATH.exists():
                self._safe_emit(self.connection_changed, False)
                self._stop.wait(1.5)
                continue
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                    sock.connect(str(IPC_SOCKET_PATH))
                    sock.sendall(b'{"cmd":"subscribe"}\n')
                    sock.settimeout(0.5)
                    self._safe_emit(self.connection_changed, True)
                    buf = b""
                    while not self._stop.is_set():
                        try:
                            chunk = sock.recv(4096)
                        except socket.timeout:
                            continue
                        if not chunk:
                            break
                        buf += chunk
                        while b"\n" in buf:
                            line, buf = buf.split(b"\n", 1)
                            line = line.strip()
                            if not line:
                                continue
                            try:
                                obj = json.loads(line.decode("utf-8"))
                                if isinstance(obj, dict):
                                    self._safe_emit(self.message_received, obj)
                            except (UnicodeDecodeError, json.JSONDecodeError):
                                pass
            except OSError:
                self._safe_emit(self.connection_changed, False)
                self._stop.wait(1.5)


class MainWindow(QMainWindow):
    """Main Settings window."""

    def __init__(self, start_in_tray: bool = False) -> None:
        super().__init__()
        self.settings_mgr = SettingsManager()
        self.settings = self.settings_mgr.get_all()
        self._quitting = False
        self._service_connected = False
        self._last_device_state = "unknown"

        self.setWindowTitle(APP_NAME)
        self.resize(860, 820)
        self.setMinimumSize(680, 580)

        self._build_ui()
        self._apply_theme(self.settings.get("theme", "dark"))
        self._populate_devices()
        self._sync_ui_from_settings()

        self.tray = TrayController(
            on_open_settings=self._restore_window,
            on_toggle_enabled=lambda val: self._patch_setting({"enabled": val}),
            on_toggle_edge=self._toggle_edge,
            on_toggle_test_mode=lambda val: self._patch_setting({"test_mode": val}),
            on_quit=self._quit_app,
        )
        self.tray.sync_settings(self.settings)
        self.tray.show()

        self.ipc_sub = IPCSubscriber()
        self.ipc_sub.message_received.connect(self._on_ipc_message)
        self.ipc_sub.connection_changed.connect(self._on_service_connection)
        self.ipc_sub.start()

        # Debounce rapid slider changes so we don't spam disk/IPC.
        self._pending_patch: dict[str, Any] = {}
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(120)
        self._save_timer.timeout.connect(self._flush_pending_patch)

        if start_in_tray and self.tray.tray.isVisible():
            self.hide()

    def _build_card(self) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("Card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        return card, layout

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("RootWidget")
        self.setCentralWidget(root)

        outer = QVBoxLayout(root)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(12)

        # Header row
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel(APP_NAME)
        title.setObjectName("TitleLabel")
        subtitle = QLabel(f"Wayland-safe trackpad edge gestures  •  v{VERSION}")
        subtitle.setObjectName("SubtitleLabel")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box, 1)

        self.status_pill = QLabel("Connecting...")
        self.status_pill.setObjectName("StatusPill")
        self.status_pill.setFixedHeight(28)
        self.status_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(self.status_pill, 0, Qt.AlignmentFlag.AlignVCenter)

        self.btn_theme = QPushButton("Light")
        self.btn_theme.setFixedSize(78, 30)
        self.btn_theme.clicked.connect(self._toggle_theme)
        header.addWidget(self.btn_theme, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(header)

        # Optional warning banner (permission denied / service offline)
        self.banner = QFrame()
        self.banner.setObjectName("WarningBanner")
        banner_lay = QHBoxLayout(self.banner)
        banner_lay.setContentsMargins(12, 8, 12, 8)
        self.banner_label = QLabel("")
        self.banner_label.setWordWrap(True)
        banner_lay.addWidget(self.banner_label, 1)
        self.banner.setVisible(False)
        outer.addWidget(self.banner)

        # Scroll area for clean responsive fit
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("RootWidget")
        scroll_lay = QVBoxLayout(content)
        scroll_lay.setContentsMargins(0, 0, 4, 0)
        scroll_lay.setSpacing(12)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        # Card 1: Live Touchpad Schematic & Master Toggles
        pad_card, pad_lay = self._build_card()
        top_row = QHBoxLayout()
        sec_pad = QLabel("LIVE TOUCHPAD MAP")
        sec_pad.setObjectName("SectionLabel")
        top_row.addWidget(sec_pad)
        top_row.addStretch()

        self.chk_enabled = QCheckBox("Gestures Enabled")
        self.chk_enabled.toggled.connect(lambda v: self._patch_setting({"enabled": v}))
        top_row.addWidget(self.chk_enabled)

        self.chk_test_mode = QCheckBox("Test Mode")
        self.chk_test_mode.toggled.connect(lambda v: self._patch_setting({"test_mode": v}))
        top_row.addWidget(self.chk_test_mode)
        pad_lay.addLayout(top_row)

        self.visualizer = TouchpadVisualizerWidget()
        pad_lay.addWidget(self.visualizer)

        # Quick live feedback line
        self.live_hint = QLabel(
            "Slide directly along an outer edge — no tapping or keys needed. Center cursor & multi-finger gestures stay untouched."
        )
        self.live_hint.setObjectName("SubtitleLabel")
        self.live_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pad_lay.addWidget(self.live_hint)
        scroll_lay.addWidget(pad_card)

        # Card 2: Edge Zones Toggles
        edge_card, edge_lay = self._build_card()
        sec_edges = QLabel("EDGE ZONES")
        sec_edges.setObjectName("SectionLabel")
        edge_lay.addWidget(sec_edges)

        self.edge_checks: dict[str, QCheckBox] = {}
        edge_meta = [
            (EDGE_RIGHT, "Right Edge — Volume ↑↓", "#4f8cff", True),
            (EDGE_LEFT, "Left Edge — Brightness ↑↓", "#f5a623", True),
            (EDGE_BOTTOM, "Bottom Edge — Media Seek ←→", "#22c58b", True),
            (EDGE_TOP, "Top Edge — Custom (Reserved)", "#8b7cf6", True),
        ]
        grid_row1 = QHBoxLayout()
        grid_row2 = QHBoxLayout()
        for idx, (edge, text, color_hex, enabled_ui) in enumerate(edge_meta):
            cb = QCheckBox(text)
            cb.setEnabled(enabled_ui)
            cb.setStyleSheet(f"QCheckBox {{ color: {color_hex}; font-weight: 600; }}")
            cb.toggled.connect(lambda checked, e=edge: self._toggle_edge(e, checked))
            self.edge_checks[edge] = cb
            (grid_row1 if idx < 2 else grid_row2).addWidget(cb, 1)
        edge_lay.addLayout(grid_row1)
        edge_lay.addLayout(grid_row2)
        scroll_lay.addWidget(edge_card)

        # Card 3: Tuning & Sliders
        tune_card, tune_lay = self._build_card()
        sec_tune = QLabel("GESTURE TUNING")
        sec_tune.setObjectName("SectionLabel")
        tune_lay.addWidget(sec_tune)

        # Activation mode selector
        mode_row = QHBoxLayout()
        mode_lbl = QLabel("Activation Mode")
        mode_lbl.setMinimumWidth(180)
        mode_row.addWidget(mode_lbl)
        mode_row.addStretch()
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_buttons: dict[str, QPushButton] = {}
        for mode_key, mode_text in (
            ("edge_slide", "Instant Edge Slide"),
            ("double_tap", "Double-Tap && Slide (2×)"),
        ):
            btn = QPushButton(mode_text)
            btn.setObjectName("SegmentBtn")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _c, m=mode_key: self._patch_setting({"activation_mode": m}))
            self.mode_group.addButton(btn)
            self.mode_buttons[mode_key] = btn
            mode_row.addWidget(btn)
        tune_lay.addLayout(mode_row)

        self.sld_sens, self.lbl_sens = self._add_slider_row(tune_lay, "Sensitivity (Edge Width)", 1, 10, 5, lambda v: f"{v}/10")
        self.sld_sens.valueChanged.connect(self._on_sensitivity_changed)

        self.sld_speed, self.lbl_speed = self._add_slider_row(tune_lay, "Gesture Speed", 5, 25, 10, lambda v: f"{v / 10.0:.1f}x")
        self.sld_speed.valueChanged.connect(lambda v: self._queue_patch({"gesture_speed": round(v / 10.0, 2)}))

        self.sld_vol_step, self.lbl_vol_step = self._add_slider_row(tune_lay, "Volume Step", 1, 15, 5, lambda v: f"{v}%")
        self.sld_vol_step.valueChanged.connect(lambda v: self._queue_patch({"volume_step": int(v)}))

        self.sld_bri_step, self.lbl_bri_step = self._add_slider_row(tune_lay, "Brightness Step", 1, 15, 5, lambda v: f"{v}%")
        self.sld_bri_step.valueChanged.connect(lambda v: self._queue_patch({"brightness_step": int(v)}))

        # Media seek interval segmented buttons
        seek_row = QHBoxLayout()
        seek_lbl = QLabel("Media Seek Interval")
        seek_lbl.setMinimumWidth(180)
        seek_row.addWidget(seek_lbl)
        seek_row.addStretch()
        self.seek_group = QButtonGroup(self)
        self.seek_group.setExclusive(True)
        self.seek_buttons: dict[int, QPushButton] = {}
        for sec in MEDIA_SEEK_INTERVALS:
            btn = QPushButton(f"{sec}s")
            btn.setObjectName("SegmentBtn")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _c, s=sec: self._patch_setting({"media_seek_interval": s}))
            self.seek_group.addButton(btn)
            self.seek_buttons[sec] = btn
            seek_row.addWidget(btn)
        tune_lay.addLayout(seek_row)
        scroll_lay.addWidget(tune_card)

        # Card 4: Device, System & Actions
        sys_card, sys_lay = self._build_card()
        sec_sys = QLabel("DEVICE & SYSTEM")
        sec_sys.setObjectName("SectionLabel")
        sys_lay.addWidget(sec_sys)

        dev_row = QHBoxLayout()
        dev_lbl = QLabel("Touchpad Device")
        dev_lbl.setMinimumWidth(140)
        self.cmb_device = QComboBox()
        self.cmb_device.currentIndexChanged.connect(self._on_device_selected)
        btn_refresh = QPushButton("Refresh")
        btn_refresh.clicked.connect(self._populate_devices)
        dev_row.addWidget(dev_lbl)
        dev_row.addWidget(self.cmb_device, 1)
        dev_row.addWidget(btn_refresh)
        sys_lay.addLayout(dev_row)

        opts_row = QHBoxLayout()
        self.chk_autostart = QCheckBox("Start on login (Autostart)")
        self.chk_autostart.toggled.connect(self._on_autostart_toggled)
        self.chk_osd = QCheckBox("Show KDE OSD popups")
        self.chk_osd.toggled.connect(lambda v: self._patch_setting({"show_osd": v}))
        opts_row.addWidget(self.chk_autostart)
        opts_row.addWidget(self.chk_osd)
        opts_row.addStretch()
        sys_lay.addLayout(opts_row)

        # Backend info row
        self.backend_info = QLabel("Volume: —   •   Brightness: —   •   Browser Bridge: 0")
        self.backend_info.setObjectName("SubtitleLabel")
        sys_lay.addWidget(self.backend_info)
        scroll_lay.addWidget(sys_card)

        # Footer action buttons
        footer = QHBoxLayout()
        btn_test_vol = QPushButton("Preview Volume HUD")
        btn_test_vol.clicked.connect(lambda: self._preview_gesture(EDGE_RIGHT, 4, "up"))
        btn_test_bri = QPushButton("Preview Brightness HUD")
        btn_test_bri.clicked.connect(lambda: self._preview_gesture(EDGE_LEFT, 5, "up"))
        btn_test_seek = QPushButton("Preview Seek HUD")
        btn_test_seek.clicked.connect(lambda: self._preview_gesture(EDGE_BOTTOM, self.settings.get("media_seek_interval", 10), "right"))
        footer.addWidget(btn_test_vol)
        footer.addWidget(btn_test_bri)
        footer.addWidget(btn_test_seek)
        footer.addStretch()

        btn_reset = QPushButton("Reset Defaults")
        btn_reset.clicked.connect(self._reset_defaults)
        footer.addWidget(btn_reset)
        outer.addLayout(footer)

    def _add_slider_row(
        self,
        parent_layout: QVBoxLayout,
        label_text: str,
        low: int,
        high: int,
        initial: int,
        fmt: Any,
    ) -> tuple[QSlider, QLabel]:
        row = QHBoxLayout()
        lbl = QLabel(label_text)
        lbl.setMinimumWidth(180)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(low, high)
        slider.setValue(initial)
        val_lbl = QLabel(fmt(initial))
        val_lbl.setObjectName("ValueBadge")
        val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        slider.valueChanged.connect(lambda v, l=val_lbl, f=fmt: l.setText(f(v)))
        row.addWidget(lbl)
        row.addWidget(slider, 1)
        row.addWidget(val_lbl)
        parent_layout.addLayout(row)
        return slider, val_lbl

    def _apply_theme(self, theme_name: str) -> None:
        palette = get_palette(theme_name)
        self.setStyleSheet(build_stylesheet(palette))
        self.visualizer.apply_theme(palette)
        self.btn_theme.setText("Dark" if theme_name == "light" else "Light")

    def _toggle_theme(self) -> None:
        next_theme = "light" if self.settings.get("theme", "dark") == "dark" else "dark"
        self._apply_theme(next_theme)
        self._patch_setting({"theme": next_theme})

    def _populate_devices(self) -> None:
        self.cmb_device.blockSignals(True)
        self.cmb_device.clear()
        self.cmb_device.addItem("Auto-detect touchpad", "auto")
        devices = list_touchpads()
        selected_idx = 0
        pref_path = self.settings.get("device_path", "auto")
        for idx, dev in enumerate(devices, start=1):
            perm = "OK" if dev.readable else "no perm"
            self.cmb_device.addItem(f"{dev.name} ({dev.event_path}, {perm})", dev.event_path)
            if dev.event_path == pref_path:
                selected_idx = idx
        self.cmb_device.setCurrentIndex(selected_idx)
        self.cmb_device.blockSignals(False)

    def _on_device_selected(self, index: int) -> None:
        path = str(self.cmb_device.itemData(index) or "auto")
        self._patch_setting({"device_path": path})

    def _on_sensitivity_changed(self, value: int) -> None:
        self.visualizer.sensitivity = value
        self.visualizer.update()
        self._queue_patch({"sensitivity": int(value)})

    def _on_autostart_toggled(self, checked: bool) -> None:
        set_autostart_enabled(checked, start_in_tray=bool(self.settings.get("start_in_tray", True)))
        self._patch_setting({"autostart": checked})

    def _toggle_edge(self, edge: str, checked: bool) -> None:
        self._patch_setting({"edges": {edge: {"enabled": bool(checked)}}})

    def _queue_patch(self, patch: dict[str, Any]) -> None:
        self._pending_patch.update(patch)
        self._save_timer.start()

    def _flush_pending_patch(self) -> None:
        if not self._pending_patch:
            return
        patch = self._pending_patch
        self._pending_patch = {}
        self._patch_setting(patch)

    def _patch_setting(self, patch: dict[str, Any]) -> None:
        res = send_ipc_request({"cmd": "update_settings", "patch": patch})
        if res and res.get("ok") and isinstance(res.get("settings"), dict):
            self.settings = res["settings"]
        else:
            self.settings = self.settings_mgr.update(patch, save=True)
        self._sync_ui_from_settings()
        self.tray.sync_settings(self.settings)

    def _sync_ui_from_settings(self) -> None:
        s = self.settings
        self.chk_enabled.blockSignals(True)
        self.chk_enabled.setChecked(bool(s.get("enabled", True)))
        self.chk_enabled.blockSignals(False)

        self.chk_test_mode.blockSignals(True)
        self.chk_test_mode.setChecked(bool(s.get("test_mode", False)))
        self.chk_test_mode.blockSignals(False)

        self.chk_osd.blockSignals(True)
        self.chk_osd.setChecked(bool(s.get("show_osd", True)))
        self.chk_osd.blockSignals(False)

        self.chk_autostart.blockSignals(True)
        self.chk_autostart.setChecked(is_autostart_enabled() if not self._service_connected else bool(s.get("autostart", True)))
        self.chk_autostart.blockSignals(False)

        edges = s.get("edges", {})
        for edge, cb in self.edge_checks.items():
            cb.blockSignals(True)
            cb.setChecked(bool(edges.get(edge, {}).get("enabled", False)))
            cb.blockSignals(False)

        for slider, val in (
            (self.sld_sens, int(s.get("sensitivity", 5))),
            (self.sld_speed, int(round(float(s.get("gesture_speed", 1.0)) * 10))),
            (self.sld_vol_step, int(s.get("volume_step", 4))),
            (self.sld_bri_step, int(s.get("brightness_step", 5))),
        ):
            slider.blockSignals(True)
            slider.setValue(val)
            slider.blockSignals(False)

        self.lbl_sens.setText(f"{self.sld_sens.value()}/10")
        self.lbl_speed.setText(f"{self.sld_speed.value() / 10.0:.1f}x")
        self.lbl_vol_step.setText(f"{self.sld_vol_step.value()}%")
        self.lbl_bri_step.setText(f"{self.sld_bri_step.value()}%")

        mode = str(s.get("activation_mode", "edge_slide"))
        for m_key, btn in self.mode_buttons.items():
            btn.setChecked(m_key == mode)

        interval = int(s.get("media_seek_interval", 10))
        for sec, btn in self.seek_buttons.items():
            btn.setChecked(sec == interval)

        self.visualizer.update_config(
            sensitivity=int(s.get("sensitivity", 5)),
            global_enabled=bool(s.get("enabled", True)),
            edges=edges,
            test_mode=bool(s.get("test_mode", False)),
        )

    def _preview_gesture(self, edge: str, delta: float, direction: str) -> None:
        label = f"{int(delta):+d}s" if edge == EDGE_BOTTOM else f"{int(delta):+d}%"
        self.visualizer.handle_gesture_event(
            {"kind": "delta", "edge": edge, "direction": direction, "nx": 0.5, "ny": 0.5},
            {"label": label},
        )
        self.live_hint.setText(f"Preview: {edge.title()} edge → {label}")

    def _reset_defaults(self) -> None:
        reply = QMessageBox.question(
            self,
            "Reset Settings",
            "Reset all gesture settings back to defaults?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        res = send_ipc_request({"cmd": "reset_settings"})
        if res and res.get("ok") and isinstance(res.get("settings"), dict):
            self.settings = res["settings"]
        else:
            self.settings = self.settings_mgr.reset_defaults(save=True)
        self._apply_theme(self.settings.get("theme", "dark"))
        self._sync_ui_from_settings()
        self.tray.sync_settings(self.settings)

    def _on_service_connection(self, connected: bool) -> None:
        self._service_connected = connected
        if not connected:
            self.status_pill.setText("● Service Offline")
            self.banner_label.setText(
                "Background service (ttg-service) is not running. Start it with: systemctl --user start temurmalik-touch-gestures.service"
            )
            self.banner.setVisible(True)

    def _on_ipc_message(self, msg: dict[str, Any]) -> None:
        mtype = msg.get("type")
        if mtype == "status":
            dev_state = str(msg.get("device_state", "unknown"))
            self._last_device_state = dev_state
            if isinstance(msg.get("settings"), dict):
                self.settings = msg["settings"]
                self._sync_ui_from_settings()
                self.tray.sync_settings(self.settings)

            if dev_state == "ready":
                self.status_pill.setText("● Ready")
                self.banner.setVisible(False)
            elif dev_state == "permission_denied":
                self.status_pill.setText("● Permission Needed")
                self.banner_label.setText(
                    str(msg.get("last_error", "Read permission needed for touchpad device."))
                )
                self.banner.setVisible(True)
            else:
                self.status_pill.setText(f"● {dev_state.replace('_', ' ').title()}")
                err = str(msg.get("last_error", ""))
                self.banner_label.setText(err)
                self.banner.setVisible(bool(err))

            dev = msg.get("device")
            if isinstance(dev, dict):
                self.visualizer.width_mm = float(dev.get("width_mm", 118.0))
                self.visualizer.height_mm = float(dev.get("height_mm", 72.0))

            vol_b = msg.get("volume_backend", "—")
            bri_b = msg.get("brightness_backend", "—")
            vol_p = msg.get("volume_percent")
            bri_p = msg.get("brightness_percent")
            br_cnt = int(msg.get("browser_clients", 0))
            players = msg.get("mpris_players") or []
            self.backend_info.setText(
                f"Volume: {vol_b} ({vol_p if vol_p is not None else '—'}%)  •  "
                f"Brightness: {bri_b} ({bri_p if bri_p is not None else '—'}%)  •  "
                f"MPRIS: {len(players)}  •  Browser Bridge: {br_cnt}"
            )
        elif mtype == "gesture_event":
            event = msg.get("event") or {}
            result = msg.get("result") or {}
            self.visualizer.handle_gesture_event(event, result)
            if event.get("kind") == "armed":
                edge = str(event.get("edge", "")).title()
                self.live_hint.setText(f"{edge} edge armed (2×) — now slide!")
            elif event.get("kind") == "delta":
                lbl = result.get("label", "")
                edge = str(event.get("edge", "")).title()
                if lbl:
                    self.live_hint.setText(f"Last gesture: {edge} edge → {lbl}")

    def _restore_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_app(self) -> None:
        self._quitting = True
        self.ipc_sub.stop()
        self.tray.hide()
        QApplication.quit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._quitting and self.tray.tray.isVisible():
            event.ignore()
            self.hide()
            return
        self.ipc_sub.stop()
        self.tray.hide()
        super().closeEvent(event)


def launch_gui(start_in_tray: bool = False) -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    win = MainWindow(start_in_tray=start_in_tray)
    if not (start_in_tray and win.tray.tray.isVisible()):
        win.show()
    return app.exec()
