"""Конфигурация GUI-приложения (пути, файл настроек ядра, режим БД).

Ядро хранит свои настройки в `AppSettings` (JSON). GUI добавляет рядом
небольшой файл `gui.json` с параметрами, которых нет в ядре: режим БД
(PostgreSQL как в ядре или локальный SQLite для автономного/мобильного
запуска), выбранный e-mail и т.п. Секреты в `gui.json` не пишутся.
"""

from __future__ import annotations

import json
import os
import stat
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from dsc_vfs_core.settings import AppSettings

APP_TITLE = "DSC-VFS"
APP_VERSION = "0.1.0"

DB_MODE_POSTGRES = "postgres"
DB_MODE_SQLITE = "sqlite"


def default_home() -> Path:
    """Каталог настроек приложения для текущей платформы.

    Переопределяется переменной окружения `DSC_VFS_GUI_HOME` (удобно для
    тестов и переносимых установок). На Android используется приватный
    каталог приложения (`ANDROID_PRIVATE`).
    """
    env = os.environ.get("DSC_VFS_GUI_HOME")
    if env:
        return Path(env).expanduser()
    android_private = os.environ.get("ANDROID_PRIVATE")
    if android_private:
        return Path(android_private) / "dsc-vfs-gui"
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "DSC-VFS-GUI"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "DSC-VFS-GUI"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "dsc-vfs-gui"


@dataclass
class GuiConfig:
    """Параметры GUI, не входящие в AppSettings ядра."""

    db_mode: str = DB_MODE_POSTGRES
    # Явный SQLAlchemy URL (имеет приоритет над db_mode; удобен для тестов/CI).
    db_url: str = ""
    # Последний использованный e-mail (для удобства входа; не секрет).
    last_email: str = ""
    last_folder: str = ""

    @classmethod
    def load(cls, path: Path, default_db_mode: str = DB_MODE_POSTGRES) -> GuiConfig:
        if not path.exists():
            return cls(db_mode=default_db_mode)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls(db_mode=default_db_mode)
        if not isinstance(raw, dict):
            return cls(db_mode=default_db_mode)
        return cls(
            db_mode=str(raw.get("db_mode") or default_db_mode),
            db_url=str(raw.get("db_url") or ""),
            last_email=str(raw.get("last_email") or ""),
            last_folder=str(raw.get("last_folder") or ""),
        )

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


def default_settings(home: Path, config_file: Path) -> AppSettings:
    """Настройки ядра по умолчанию для нового GUI-профиля."""
    return AppSettings(
        data_dir=home / "data",
        config_file=config_file,
        log_file=home / "data" / "logs" / "dsc_vfs_gui.log",
    )


def load_settings(home: Path) -> tuple[AppSettings, Path]:
    """Загрузить (или создать) настройки ядра в каталоге профиля.

    Возвращает (settings, путь_файла_настроек). Путь к файлу можно
    переопределить переменной окружения `DSC_VFS_CONFIG` (конвенция ядра).
    """
    home.mkdir(parents=True, exist_ok=True)
    env_path = os.environ.get("DSC_VFS_CONFIG")
    settings_path = Path(env_path).expanduser() if env_path else home / "settings.json"
    if settings_path.exists():
        settings = AppSettings.load(settings_path)
        # Пути внутри профиля: не даём относительным путям ядра «уехать»
        # в рабочий каталог процесса.
        if not settings.data_dir.is_absolute():
            settings = settings.model_copy(update={"data_dir": home / "data"})
        if not settings.log_file.is_absolute():
            settings = settings.model_copy(
                update={"log_file": settings.data_dir / "logs" / "dsc_vfs_gui.log"}
            )
        settings = settings.model_copy(
            update={"config_file": settings_path, "log_file": settings.log_file}
        )
    else:
        settings = default_settings(home, settings_path)
        save_settings(settings, settings_path)
    return settings, settings_path


def save_settings(settings: AppSettings, path: Path) -> None:
    """Сохранить настройки ядра и ограничить права файла (0600)."""
    settings.save(path)
    try:
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        # На некоторых ФС (Windows, Android) chmod может не поддерживаться.
        pass


def mask_database_url(url: str) -> str:
    """Скрыть пароль в URL БД для отображения в статусе."""
    if "@" not in url:
        return url
    scheme, _, rest = url.partition("://")
    creds, _, host = rest.rpartition("@")
    if ":" in creds:
        user = creds.split(":", 1)[0]
        return f"{scheme}://{user}:***@{host}"
    return url
