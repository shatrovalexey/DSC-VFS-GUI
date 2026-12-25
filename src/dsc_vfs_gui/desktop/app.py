"""Точка входа desktop-приложения DSC-VFS (PySide6)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog

from ..config import APP_TITLE, APP_VERSION, DB_MODE_POSTGRES, DB_MODE_SQLITE
from ..errors import friendly_error
from ..service import VfsService
from .dialogs import SettingsDialog
from .main_window import MainWindow
from .style import STYLESHEET
from .tasks import AsyncRunner


def build_application(argv: list[str] | None = None) -> QApplication:
    """Создать (или вернуть существующий) QApplication с темой приложения."""
    app = QApplication.instance()
    if app is None:
        app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_TITLE)
    app.setApplicationVersion(APP_VERSION)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    return app


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="dsc-vfs-gui-desktop",
        description="DSC-VFS — нативное desktop-приложение (PySide6) поверх ядра dsc-vfs-core.",
    )
    parser.add_argument(
        "--home",
        type=Path,
        default=None,
        help="Каталог профиля (настройки, данные). По умолчанию — системный каталог конфигурации.",
    )
    parser.add_argument(
        "--sqlite",
        action="store_true",
        help="Использовать локальную SQLite-базу вместо PostgreSQL (для нового профиля).",
    )
    parser.add_argument(
        "--db-mode",
        choices=[DB_MODE_POSTGRES, DB_MODE_SQLITE],
        default=DB_MODE_POSTGRES,
        help="Режим БД по умолчанию для нового профиля.",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Показать главное окно и сразу завершиться (проверка запуска).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    app = build_application([sys.argv[0] if sys.argv else "dsc-vfs-gui-desktop"])
    default_mode = DB_MODE_SQLITE if args.sqlite else args.db_mode
    home = args.home.expanduser() if args.home else None

    service = VfsService(home, default_db_mode=default_mode, connect=False)
    try:
        service.start()
    except Exception as exc:  # noqa: BLE001 - показываем диалог настройки
        runner = AsyncRunner()
        dialog = SettingsDialog(
            None, service, runner, startup_error=friendly_error(exc)
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return 1

    window = MainWindow(service)
    window.show()
    if args.smoke_test:
        QTimer.singleShot(800, app.quit)
    code = app.exec()
    try:
        service.close()
    except Exception:  # noqa: BLE001
        pass
    return code


if __name__ == "__main__":
    raise SystemExit(main())
