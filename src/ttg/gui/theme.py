"""Modern Dark & Light KDE/WhiteSur-inspired QSS themes and color palettes."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ThemePalette:
    name: str
    bg_window: str
    bg_card: str
    bg_card_alt: str
    border: str
    text_primary: str
    text_secondary: str
    accent: str
    accent_hover: str
    success: str
    warning: str
    danger: str
    edge_right: str
    edge_left: str
    edge_bottom: str
    edge_top: str
    pad_surface: str
    pad_border: str


DARK_PALETTE = ThemePalette(
    name="dark",
    bg_window="#14171d",
    bg_card="#1c2029",
    bg_card_alt="#232834",
    border="#2e3545",
    text_primary="#eef2f8",
    text_secondary="#9aa5b8",
    accent="#4f8cff",
    accent_hover="#6aa0ff",
    success="#2ec27e",
    warning="#f5b041",
    danger="#e05260",
    edge_right="#4f8cff",
    edge_left="#f5a623",
    edge_bottom="#22c58b",
    edge_top="#8b7cf6",
    pad_surface="#1a1f28",
    pad_border="#364054",
)

LIGHT_PALETTE = ThemePalette(
    name="light",
    bg_window="#f3f5f9",
    bg_card="#ffffff",
    bg_card_alt="#edf1f7",
    border="#d6dde8",
    text_primary="#18202c",
    text_secondary="#5b677b",
    accent="#2563eb",
    accent_hover="#1d4ed8",
    success="#16a34a",
    warning="#d97706",
    danger="#dc2626",
    edge_right="#2563eb",
    edge_left="#d97706",
    edge_bottom="#0d9488",
    edge_top="#7c3aed",
    pad_surface="#f7f9fc",
    pad_border="#c4cede",
)


def get_palette(theme_name: str) -> ThemePalette:
    return LIGHT_PALETTE if theme_name == "light" else DARK_PALETTE


def build_stylesheet(palette: ThemePalette) -> str:
    return f"""
    QMainWindow, QWidget#RootWidget {{
        background-color: {palette.bg_window};
        color: {palette.text_primary};
        font-family: "Inter", "Noto Sans", "Segoe UI", sans-serif;
        font-size: 13px;
    }}
    QLabel {{
        color: {palette.text_primary};
        background: transparent;
    }}
    QLabel#TitleLabel {{
        font-size: 19px;
        font-weight: 700;
        letter-spacing: -0.2px;
    }}
    QLabel#SubtitleLabel {{
        font-size: 12px;
        color: {palette.text_secondary};
    }}
    QLabel#SectionLabel {{
        font-size: 12px;
        font-weight: 700;
        color: {palette.text_secondary};
        text-transform: uppercase;
        letter-spacing: 0.6px;
    }}
    QLabel#ValueBadge {{
        color: {palette.accent};
        font-weight: 600;
        min-width: 44px;
    }}
    QLabel#StatusPill {{
        background-color: {palette.bg_card_alt};
        border: 1px solid {palette.border};
        border-radius: 14px;
        padding: 3px 12px;
        font-size: 12px;
        font-weight: 600;
    }}
    QFrame#Card {{
        background-color: {palette.bg_card};
        border: 1px solid {palette.border};
        border-radius: 14px;
    }}
    QFrame#WarningBanner {{
        background-color: {palette.bg_card_alt};
        border: 1px solid {palette.warning};
        border-radius: 10px;
    }}
    QPushButton {{
        background-color: {palette.bg_card_alt};
        color: {palette.text_primary};
        border: 1px solid {palette.border};
        border-radius: 9px;
        padding: 6px 13px;
        font-weight: 600;
    }}
    QPushButton:hover {{
        border-color: {palette.accent};
    }}
    QPushButton#PrimaryBtn {{
        background-color: {palette.accent};
        color: #ffffff;
        border: 1px solid {palette.accent};
    }}
    QPushButton#PrimaryBtn:hover {{
        background-color: {palette.accent_hover};
    }}
    QPushButton#SegmentBtn {{
        padding: 5px 12px;
        border-radius: 8px;
        font-size: 12px;
        font-weight: 600;
    }}
    QPushButton#SegmentBtn:checked {{
        background-color: {palette.accent};
        color: #ffffff;
        border-color: {palette.accent};
    }}
    QComboBox {{
        background-color: {palette.bg_card_alt};
        color: {palette.text_primary};
        border: 1px solid {palette.border};
        border-radius: 8px;
        padding: 6px 10px;
        min-height: 20px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {palette.bg_card};
        color: {palette.text_primary};
        border: 1px solid {palette.border};
        selection-background-color: {palette.accent};
        selection-color: #ffffff;
    }}
    QSlider::groove:horizontal {{
        height: 6px;
        background: {palette.bg_card_alt};
        border-radius: 3px;
    }}
    QSlider::sub-page:horizontal {{
        background: {palette.accent};
        border-radius: 3px;
    }}
    QSlider::handle:horizontal {{
        background: #ffffff;
        border: 2px solid {palette.accent};
        width: 14px;
        height: 14px;
        margin: -5px 0;
        border-radius: 8px;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 4px 0;
    }}
    QScrollBar::handle:vertical {{
        background: {palette.border};
        min-height: 28px;
        border-radius: 4px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {palette.accent};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: none;
    }}
    QCheckBox {{
        spacing: 8px;
        color: {palette.text_primary};
        font-weight: 500;
    }}
    QCheckBox::indicator {{
        width: 38px;
        height: 20px;
        border-radius: 10px;
        background-color: {palette.bg_card_alt};
        border: 1px solid {palette.border};
    }}
    QCheckBox::indicator:checked {{
        background-color: {palette.accent};
        border-color: {palette.accent};
    }}
    QScrollArea {{
        border: none;
        background: transparent;
    }}
    """
