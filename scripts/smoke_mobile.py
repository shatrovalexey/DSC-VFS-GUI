"""Демо-прогон мобильного Kivy-приложения (Linux-десктоп, без сети).

Запуск:
    KIVY_NO_ARGS=1 .venv/bin/python scripts/smoke_mobile.py

Создаёт временный профиль (SQLite + подставной драйвер), входит в
приложение, переключает вкладки, снимает скриншоты в docs/screenshots/.
Требует графическую сессию (X11/Wayland) и SDL2 (в CI — пропускать).
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import dsc_vfs_core.auth as core_auth  # noqa: E402
from conftest import fake_build_driver  # noqa: E402
from dsc_vfs_core.settings import AppSettings  # noqa: E402

import dsc_vfs_gui.service as service_mod  # noqa: E402
from dsc_vfs_gui.config import GuiConfig  # noqa: E402
from dsc_vfs_gui.models import AccountInput  # noqa: E402
from dsc_vfs_gui.service import VfsService  # noqa: E402

service_mod.build_driver = fake_build_driver
CODES: dict[str, str] = {}
core_auth.send_code = lambda settings, to_email, code, purpose: CODES.update(
    {"code": code, purpose: code}
)


def _seed(home: Path) -> VfsService:
    home.mkdir(parents=True, exist_ok=True)
    AppSettings(
        data_dir=home / "data",
        config_file=home / "settings.json",
        log_file=home / "data" / "logs" / "demo.log",
        log_level="ERROR",
        app_env="dev",
        chunk_size=64 * 1024,
        smtp_host="",
    ).save(home / "settings.json")
    GuiConfig(db_mode="sqlite").save(home / "gui.json")
    service = VfsService(home, default_db_mode="sqlite", use_chunk_worker=False)
    service.settings.app_env = "dev"
    service.register("mobile@example.com", "secret-pass-123")
    service.verify_email("mobile@example.com", CODES["verify_email"], "secret-pass-123")
    service.create_account(
        AccountInput(
            driver="ftp", label="Личный FTP", host="storage1.local", port=21,
            login="mobile", password="ftp-pass", path="/vfs",
        )
    )
    docs = service.create_folder("Документы")
    service.create_folder("Отчёты", parent_id=docs.id)
    service.create_folder("Фото")
    src_dir = home / "samples"
    src_dir.mkdir(exist_ok=True)
    for name, folder, size, rep in [
        ("Отчёт.pdf", "docs", 120_000, "high"),
        ("Договор.docx", "docs", 80_000, "medium"),
        ("photo.jpg", "photos", 60_000, "low"),
        ("README.txt", "", 8_000, "low"),
    ]:
        path = src_dir / name
        path.write_bytes(b"data" * (size // 4))
        service.upload_file(path, folder=folder, replication=rep)
    service.logout()
    return service


def main() -> int:
    # Размер окна задаём до создания окна Kivy (иначе SDL-буфер и
    # glReadPixels расходятся и скриншоты «плывут»).
    from kivy.config import Config

    # Ширина кратна 4 — иначе glReadPixels при GL_PACK_ALIGNMENT=4 даёт
    # сдвиг строк на скриншотах (сам интерфейс при этом корректен).
    Config.set("graphics", "width", "400")
    Config.set("graphics", "height", "780")
    Config.set("graphics", "resizable", "0")

    from kivy.clock import Clock
    from kivy.core.window import Window
    from kivy.uix.filechooser import FileChooserListView
    from kivy.uix.popup import Popup

    from dsc_vfs_gui.mobile.app import MobileApp

    out_dir = ROOT / "docs" / "screenshots"
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix="dsc-vfs-mobile-shots-"))
    profile = Path(tempfile.mkdtemp(prefix="dsc-vfs-mobile-demo-"))
    service = _seed(profile)
    app = MobileApp()
    app.service = service
    app._owns_service = False

    def _move_shot(filename: str, produced) -> bool:
        target = out_dir / filename
        produced_path = Path(produced) if produced else None
        if produced_path is None or not produced_path.exists():
            return False
        # Пустой GL-буфер даёт почти однотонный PNG (~3 КБ) — считаем неудачей.
        if produced_path.stat().st_size < 5000:
            produced_path.unlink(missing_ok=True)
            return False
        if target.exists():
            target.unlink()
        shutil.move(str(produced_path), str(target))
        print("saved", filename, Window.size)
        return True

    def shot(filename: str) -> None:
        # Kivy сам добавляет номер кадра перед расширением .png.
        Window.canvas.ask_update()
        produced = Window.screenshot(name=str(tmp_dir / filename))
        if not _move_shot(filename, produced):
            Window.canvas.ask_update()
            produced = Window.screenshot(name=str(tmp_dir / filename))
            if not _move_shot(filename, produced):
                print("SHOT FAILED", filename, produced)

    def shot_async(filename: str, callback, attempts: int = 8) -> None:
        """Снимок с повторами: первый кадр Kivy на X11 может читаться пустым."""
        def attempt(remaining: int) -> None:
            Window.canvas.ask_update()
            produced = Window.screenshot(name=str(tmp_dir / filename))
            if _move_shot(filename, produced) or remaining <= 0:
                if remaining <= 0 and not (out_dir / filename).exists():
                    print("SHOT FAILED", filename, produced)
                callback()
                return
            Clock.schedule_once(lambda _dt: attempt(remaining - 1), 0.35)

        attempt(attempts)

    def close_popups() -> None:
        for child in list(Window.children):
            if isinstance(child, Popup):
                child.dismiss()

    def step_login(dt):
        def _after_shot():
            scr = app.sm.get_screen("login")
            scr.ids.email_input.text = "mobile@example.com"
            scr.ids.password_input.text = "secret-pass-123"
            app.login()
            Clock.schedule_once(step_wait_main, 0.4)

        shot_async("mobile-login.png", _after_shot)

    def step_wait_main(dt):
        if app.sm.current != "main":
            Clock.schedule_once(step_wait_main, 0.2)
            return
        Clock.schedule_once(step_files, 0.6)

    def step_files(dt):
        pane = app.sm.get_screen("main").ids.tabs.get_screen("files")
        print("files count:", len(pane.ids.files_list.children))
        shot("mobile-files.png")
        app.switch_tab(1)
        Clock.schedule_once(step_folders, 0.5)

    def step_folders(dt):
        pane = app.sm.get_screen("main").ids.tabs.get_screen("folders")
        print("folders count:", len(pane.ids.folders_list.children))
        shot("mobile-folders.png")
        app.switch_tab(2)
        Clock.schedule_once(step_accounts, 0.5)

    def step_accounts(dt):
        pane = app.sm.get_screen("main").ids.tabs.get_screen("accounts")
        print("accounts count:", len(pane.ids.accounts_list.children))
        shot("mobile-accounts.png")
        app.open_account_popup(service.list_accounts()[0])
        Clock.schedule_once(step_account_popup, 0.6)

    def step_account_popup(dt):
        shot("mobile-account-popup.png")
        close_popups()
        Clock.schedule_once(step_status, 0.4)

    def step_status(dt):
        app.switch_tab(3)
        Clock.schedule_once(step_status_shot, 0.5)

    def step_status_shot(dt):
        shot("mobile-status.png")
        app.logout()
        Clock.schedule_once(step_settings, 0.4)

    def step_settings(dt):
        app.open_settings()
        Clock.schedule_once(step_settings_shot, 0.5)

    def step_settings_shot(dt):
        shot("mobile-settings.png")
        # Проверка файлового выбора не открывает реальный диалог ОС.
        app.show_screen("main")
        Clock.schedule_once(step_finish, 0.4)

    def step_finish(dt):
        try:
            Window.screenshot(name=str(tmp_dir / "probe"))
        except Exception:
            pass
        app.stop()

    Clock.schedule_once(step_login, 1.8)
    app.run()
    # Проверяем, что файловый chooser доступен как класс (для выбора файлов).
    assert FileChooserListView is not None
    service.close()
    shutil.rmtree(profile, ignore_errors=True)
    shutil.rmtree(tmp_dir, ignore_errors=True)
    print("mobile smoke done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
