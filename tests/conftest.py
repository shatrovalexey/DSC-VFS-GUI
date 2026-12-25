"""Общие фикстуры тестов GUI: временный профиль, SQLite, подставной драйвер.

Настоящие сетевые хранилища в тестах не используются: фабрика драйверов
подменяется локальным in-memory драйвером (`FakeDriver`). Это позволяет
проверить весь путь ядра — шифрование частей, репликацию, папки, задачи.
"""

from __future__ import annotations

import secrets
import shutil
from pathlib import Path

import pytest
from dsc_vfs_core.settings import AppSettings
from dsc_vfs_core.storage.base import StorageDriver, StorageError

import dsc_vfs_gui.service as service_mod
from dsc_vfs_gui.config import GuiConfig
from dsc_vfs_gui.service import VfsService

# Общее in-memory хранилище тестов: host -> {remote_id: bytes}.
STORE: dict[str, dict[str, bytes]] = {}
# Аккаунты, для которых подключение должно падать (проверка ошибок).
BAD_HOSTS: set[str] = {"bad.invalid"}


class FakeDriver(StorageDriver):
    """Локальный драйвер без сети (для тестов сервиса и UI)."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.connected = False

    def _connect(self) -> None:
        if self.account.host in BAD_HOSTS or self.password == "wrong":
            raise StorageError(f"подключение отклонено: {self.account.host}")
        self.connected = True
        STORE.setdefault(self.account.host or f"acc-{self.account.id}", {})

    def _do_store(self, message: bytes) -> str:
        bucket = STORE.setdefault(
            self.account.host or f"acc-{self.account.id}", {}
        )
        remote_id = f"rid-{secrets.token_hex(6)}"
        bucket[remote_id] = bytes(message)
        return remote_id

    def _do_fetch(self, remote_id: str) -> bytes:
        bucket = STORE.get(self.account.host or f"acc-{self.account.id}", {})
        if remote_id not in bucket:
            raise StorageError(f"часть не найдена: {remote_id}")
        return bucket[remote_id]

    def _do_purge(self, remote_id: str) -> bool:
        bucket = STORE.get(self.account.host or f"acc-{self.account.id}", {})
        bucket.pop(remote_id, None)
        return True

    def finish(self) -> None:
        self.connected = False


def fake_build_driver(
    account,
    password: str,
    chunk_size: int,
    storage_timeouts=None,
    op_retries: int = 3,
    retry_delay: float = 1.0,
) -> FakeDriver:
    return FakeDriver(
        account=account,
        password=password,
        chunk_size=chunk_size,
        op_retries=0,
        retry_delay=0.0,
    )


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """Изолировать тесты от переменных окружения и общего хранилища."""
    monkeypatch.delenv("DSC_VFS_DB_URL", raising=False)
    monkeypatch.delenv("DSC_VFS_CONFIG", raising=False)
    monkeypatch.delenv("DSC_VFS_GUI_HOME", raising=False)
    STORE.clear()
    yield
    STORE.clear()


@pytest.fixture()
def captured_codes(monkeypatch) -> dict[str, str]:
    """Перехват отправки кодов/паролей ядром (вместо почты)."""
    captured: dict[str, str] = {}

    def _capture(settings, to_email, code, purpose):
        captured["code"] = code
        captured[purpose] = code

    monkeypatch.setattr("dsc_vfs_core.auth.send_code", _capture)
    return captured


@pytest.fixture()
def home(tmp_path: Path) -> Path:
    return tmp_path / "profile"


@pytest.fixture()
def make_service(home: Path, monkeypatch):
    """Фабрика сервиса с SQLite-профилем и подставным драйвером."""
    monkeypatch.setattr(service_mod, "build_driver", fake_build_driver)
    services: list[VfsService] = []

    def _make(*, app_env: str = "dev", chunk_size: int = 64 * 1024, **kwargs) -> VfsService:
        home.mkdir(parents=True, exist_ok=True)
        settings_path = home / "settings.json"
        if not settings_path.exists():
            settings = AppSettings(
                data_dir=home / "data",
                config_file=settings_path,
                log_file=home / "data" / "logs" / "test.log",
                log_level="ERROR",
                app_env=app_env,
                chunk_size=chunk_size,
                smtp_host="",
                verify_account_on_save=True,
            )
            settings.save(settings_path)
        GuiConfig(db_mode="sqlite", db_url="").save(home / "gui.json")
        service = VfsService(
            home,
            default_db_mode="sqlite",
            use_chunk_worker=False,
            **kwargs,
        )
        # Настройки теста применяются после старта (модель изменяемая).
        service.settings.app_env = app_env
        service.settings.chunk_size = chunk_size
        services.append(service)
        return service

    yield _make
    for svc in services:
        svc.close()


def register_user(service: VfsService, codes: dict[str, str], email: str, password: str):
    """Зарегистрировать и подтвердить пользователя, вернуть UserInfo."""
    service.register(email, password)
    code = codes.get("verify_email") or codes.get("code")
    assert code, "код подтверждения не перехвачен"
    return service.verify_email(email, code, password)


def make_file(path: Path, size: int = 150_000) -> Path:
    """Создать тестовый файл с детерминированным содержимым."""
    data = bytes((i * 31 + 7) % 256 for i in range(size))
    path.write_bytes(data)
    return path


def copy_profile(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst, dirs_exist_ok=True)
    return dst
