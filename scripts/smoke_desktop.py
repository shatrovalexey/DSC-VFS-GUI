"""Демо-профиль и скриншоты desktop-приложения (offscreen, без сети).

Запуск:
    QT_QPA_PLATFORM=offscreen .venv/bin/python scripts/smoke_desktop.py

Скрипт создаёт временный профиль с SQLite-БД и подставным локальным
драйвером хранилища, наполняет его файлами/папками/аккаунтами, открывает
главное окно PySide6 и сохраняет скриншоты страниц в docs/screenshots/.
Нужен только для проверки интерфейса и документации (в продукт не входит).
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Подставной драйвер хранилища (без сети) — общий с тестами.
import dsc_vfs_core.auth as core_auth  # noqa: E402
from conftest import STORE, fake_build_driver  # noqa: E402
from dsc_vfs_core.settings import AppSettings  # noqa: E402

import dsc_vfs_gui.service as service_mod  # noqa: E402
from dsc_vfs_gui.config import GuiConfig  # noqa: E402
from dsc_vfs_gui.models import AccountInput  # noqa: E402
from dsc_vfs_gui.service import VfsService  # noqa: E402

service_mod.build_driver = fake_build_driver

CODES: dict[str, str] = {}


def _capture(settings, to_email, code, purpose):
    CODES["code"] = code
    CODES[purpose] = code


core_auth.send_code = _capture


def _seed_profile(home: Path) -> VfsService:
    home.mkdir(parents=True, exist_ok=True)
    settings = AppSettings(
        data_dir=home / "data",
        config_file=home / "settings.json",
        log_file=home / "data" / "logs" / "demo.log",
        log_level="ERROR",
        app_env="dev",
        chunk_size=64 * 1024,
        smtp_host="",
        verify_account_on_save=True,
    )
    settings.save(home / "settings.json")
    GuiConfig(db_mode="sqlite").save(home / "gui.json")
    service = VfsService(home, default_db_mode="sqlite", use_chunk_worker=False)
    service.settings.app_env = "dev"
    service.settings.chunk_size = 64 * 1024
    service.register("demo@example.com", "secret-pass-123")
    service.verify_email("demo@example.com", CODES["verify_email"], "secret-pass-123")
    service.create_account(
        AccountInput(
            driver="ftp", label="Личный FTP", host="storage1.local", port=21,
            login="demo", password="ftp-pass", path="/vfs",
        )
    )
    service.create_account(
        AccountInput(
            driver="webdav", label="Рабочий WebDAV", host="storage2.local",
            port=443, login="demo", password="webdav-pass", path="/vfs",
        )
    )
    docs = service.create_folder("Документы")
    reports = service.create_folder("Отчёты", parent_id=docs.id)
    photos = service.create_folder("Фото")

    src_dir = home / "samples"
    src_dir.mkdir(exist_ok=True)
    samples = [
        ("Отчёт за декабрь.pdf", reports.id, "docs/reports", 340_000, "high"),
        ("Договор поставки.docx", docs.id, "docs", 125_000, "medium"),
        ("photo-2026-12-25.jpg", photos.id, "photos", 210_000, "low"),
        ("README.txt", None, "", 12_000, "low"),
    ]
    for name, _folder_id, path, size, replication in samples:
        file_path = src_dir / name
        file_path.write_bytes((bytes(range(256)) * (size // 256 + 1))[:size])
        service.upload_file(
            file_path, folder=path, replication=replication
        )
    return service


def main() -> int:
    from dsc_vfs_gui.desktop.app import build_application
    from dsc_vfs_gui.desktop.dialogs import AccountDialog, SettingsDialog
    from dsc_vfs_gui.desktop.main_window import MainWindow

    out_dir = ROOT / "docs" / "screenshots"
    out_dir.mkdir(parents=True, exist_ok=True)
    profile = Path(tempfile.mkdtemp(prefix="dsc-vfs-desktop-demo-"))
    app = build_application(["dsc-vfs-gui-desktop"])

    # Экран входа: отдельный неавторизованный сервис в том же профиле.
    service = _seed_profile(profile)
    service.logout()
    window = MainWindow(service)
    window.show()
    app.processEvents()
    window.grab().save(str(out_dir / "desktop-login.png"))
    print("saved desktop-login.png")

    # Авторизованная часть.
    service.login("demo@example.com", "secret-pass-123")
    window._on_authenticated()
    app.processEvents()
    window.grab().save(str(out_dir / "desktop-files.png"))
    print("saved desktop-files.png")

    for row, name in ((1, "desktop-folders.png"), (2, "desktop-accounts.png"), (3, "desktop-status.png")):
        window.shell.sidebar.setCurrentRow(row)
        app.processEvents()
        window.grab().save(str(out_dir / name))
        print("saved", name)

    # Диалоги (без exec — только отрисовка).
    accounts = service.list_accounts()
    dialog = AccountDialog(window, service, window.runner, account=accounts[0])
    dialog.show()
    app.processEvents()
    dialog.grab().save(str(out_dir / "desktop-account-dialog.png"))
    print("saved desktop-account-dialog.png")
    dialog.close()

    settings_dialog = SettingsDialog(window, service, window.runner)
    settings_dialog.show()
    app.processEvents()
    settings_dialog.grab().save(str(out_dir / "desktop-settings-dialog.png"))
    print("saved desktop-settings-dialog.png")
    settings_dialog.close()

    window.close()
    service.close()
    app.processEvents()
    shutil.rmtree(profile, ignore_errors=True)
    print("done; stored buckets:", {k: len(v) for k, v in STORE.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
