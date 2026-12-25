"""Оформление desktop-приложения (единая светлая тема Qt)."""

from __future__ import annotations

import datetime as dt

STYLESHEET = """
* {
    font-family: "DejaVu Sans", "Segoe UI", "Noto Sans", Arial, sans-serif;
    font-size: 13px;
}
QMainWindow, QDialog, QWidget#root {
    background: #f4f6fb;
    color: #172033;
}
QWidget#authRoot {
    background: #eef2fb;
}
QFrame#card {
    background: #ffffff;
    border: 1px solid #e1e7f2;
    border-radius: 14px;
}
QFrame#topbar {
    background: #ffffff;
    border-bottom: 1px solid #e1e7f2;
}
QLabel#heading {
    font-size: 22px;
    font-weight: 700;
    color: #101828;
}
QLabel#subheading {
    font-size: 15px;
    font-weight: 600;
    color: #101828;
}
QLabel#muted {
    color: #667085;
}
QLabel#error {
    color: #b42318;
}
QLabel#success {
    color: #12805c;
}
QLabel#brand {
    font-size: 18px;
    font-weight: 700;
    color: #1d4ed8;
}
QPushButton {
    background: #e9eef7;
    color: #172033;
    border: 1px solid #d5deed;
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 600;
}
QPushButton:hover {
    background: #dde6f5;
}
QPushButton:pressed {
    background: #cfdcf0;
}
QPushButton:disabled {
    color: #98a2b3;
    background: #f0f3f8;
    border-color: #e4e9f2;
}
QPushButton[variant="primary"] {
    background: #2563eb;
    color: #ffffff;
    border: 1px solid #2563eb;
}
QPushButton[variant="primary"]:hover {
    background: #1d4ed8;
}
QPushButton[variant="primary"]:disabled {
    background: #a9bdf3;
    border-color: #a9bdf3;
    color: #ffffff;
}
QPushButton[variant="danger"] {
    background: #ffffff;
    color: #b42318;
    border: 1px solid #f0c2bd;
}
QPushButton[variant="danger"]:hover {
    background: #fff2f0;
}
QPushButton[variant="ghost"] {
    background: transparent;
    border: 1px solid transparent;
    color: #1d4ed8;
    padding: 6px 10px;
}
QPushButton[variant="ghost"]:hover {
    background: #eaf0fb;
}
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox {
    background: #ffffff;
    color: #172033;
    border: 1px solid #cfd8e6;
    border-radius: 7px;
    padding: 6px 9px;
    min-height: 20px;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid #2563eb;
}
QComboBox QAbstractItemView {
    background: #ffffff;
    selection-background-color: #dbe7ff;
    selection-color: #172033;
    border: 1px solid #cfd8e6;
}
QTableWidget, QTreeWidget {
    background: #ffffff;
    alternate-background-color: #f8fafd;
    border: 1px solid #e1e7f2;
    border-radius: 10px;
    gridline-color: #eef2f7;
    selection-background-color: #dbe7ff;
    selection-color: #101828;
    outline: 0;
}
QHeaderView::section {
    background: #f1f5fb;
    color: #475467;
    border: none;
    border-bottom: 1px solid #e1e7f2;
    padding: 8px 10px;
    font-weight: 600;
}
QTableWidget::item, QTreeWidget::item {
    padding: 6px 8px;
}
QListWidget#sidebar {
    background: #ffffff;
    border: none;
    border-right: 1px solid #e1e7f2;
    outline: 0;
    padding: 8px 6px;
}
QListWidget#sidebar::item {
    padding: 11px 14px;
    border-radius: 8px;
    margin: 2px 4px;
    color: #344054;
    font-weight: 600;
}
QListWidget#sidebar::item:selected {
    background: #e8f0fe;
    color: #1d4ed8;
}
QListWidget#sidebar::item:hover:!selected {
    background: #f3f6fb;
}
QTabWidget::pane {
    border: none;
}
QTabBar::tab {
    background: transparent;
    color: #667085;
    padding: 8px 14px;
    border-bottom: 2px solid transparent;
    font-weight: 600;
}
QTabBar::tab:selected {
    color: #1d4ed8;
    border-bottom: 2px solid #2563eb;
}
QProgressBar {
    background: #e6ecf6;
    border: none;
    border-radius: 6px;
    height: 12px;
    text-align: center;
    color: #172033;
}
QProgressBar::chunk {
    background: #2563eb;
    border-radius: 6px;
}
QCheckBox {
    spacing: 8px;
}
QScrollArea {
    border: none;
    background: transparent;
}
QStatusBar {
    background: #ffffff;
    border-top: 1px solid #e1e7f2;
    color: #475467;
}
"""


def format_dt(value: dt.datetime | None) -> str:
    """Отформатировать дату/время для таблиц (— для пустого значения)."""
    if value is None:
        return "—"
    if isinstance(value, str):
        return value
    try:
        if value.tzinfo is not None:
            value = value.astimezone()
    except (ValueError, OverflowError):
        pass
    return value.strftime("%d.%m.%Y %H:%M")
