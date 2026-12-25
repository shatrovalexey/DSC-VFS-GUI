"""Модели данных для интерфейса (не зависят от сессий SQLAlchemy).

Ядро возвращает ORM-объекты, привязанные к сессии/соединению. Для GUI удобнее
простые неизменяемые снимки (dataclasses): их можно передавать между потоками,
хранить в виджетах и отображать без запросов к БД.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

REPLICATION_LEVELS: tuple[str, ...] = ("low", "medium", "high")

REPLICATION_TITLES: dict[str, str] = {
    "low": "Низкий",
    "medium": "Средний",
    "high": "Высокий",
}


def format_size(size: int) -> str:
    """Человекочитаемый размер (Б/КБ/МБ/ГБ)."""
    value = float(max(0, int(size or 0)))
    if value < 1024:
        return f"{int(value)} Б"
    for unit in ("КБ", "МБ", "ГБ", "ТБ"):
        value /= 1024.0
        if value < 1024 or unit == "ТБ":
            return f"{value:.1f} {unit}".replace(".0 ", " ")
    return f"{value:.1f} ТБ"


@dataclass(frozen=True)
class UserInfo:
    id: int
    username: str
    is_admin: bool = False
    banned: bool = False
    email_confirmed: bool = True
    must_change_password: bool = False
    created_at: dt.datetime | None = None


@dataclass(frozen=True)
class AccountInfo:
    id: int
    driver: str
    label: str
    host: str
    port: int
    login: str
    path: str
    enabled: bool
    timeout_connect: int
    timeout_op: int
    created_at: dt.datetime | None = None
    nodes_count: int = 0

    @property
    def title(self) -> str:
        """Отображаемое название: label или driver+host."""
        if self.label:
            return self.label
        target = self.host or self.login
        return f"{self.driver}: {target}" if target else self.driver


@dataclass
class AccountInput:
    """Данные формы аккаунта хранилища."""

    driver: str
    label: str = ""
    host: str = ""
    port: int = 0
    login: str = ""
    password: str = ""
    path: str = ""
    enabled: bool = True
    timeout_connect: int = 0
    timeout_op: int = 0


@dataclass(frozen=True)
class FolderInfo:
    id: str
    parent_id: str | None
    name: str
    path: str
    created_at: dt.datetime | None = None


@dataclass(frozen=True)
class FileInfo:
    id: str
    name: str
    size: int
    checksum: str
    replication: str
    folder: str
    folder_id: str | None
    created_at: dt.datetime | None = None

    @property
    def replication_title(self) -> str:
        return REPLICATION_TITLES.get(self.replication, self.replication)


@dataclass(frozen=True)
class NodeInfo:
    id: int
    file_item_id: str
    account_id: int
    remote_id: str
    position: int


@dataclass(frozen=True)
class UploadTaskInfo:
    task_id: int
    name: str
    replication: str
    status: str
    processed_chunks: int
    file_item_id: str | None
    error: str
    created_at: dt.datetime | None = None


@dataclass(frozen=True)
class LoginOutcome:
    """Результат шага входа: либо вошли, либо требуется код 2FA."""

    user: UserInfo | None = None
    two_factor_required: bool = False
    challenge_id: str | None = None


@dataclass(frozen=True)
class AccountDeleteImpact:
    """Последствия удаления аккаунта хранилища."""

    nodes_count: int
    other_enabled: int

    @property
    def will_destroy_files(self) -> bool:
        return self.nodes_count > 0 and self.other_enabled == 0


@dataclass(frozen=True)
class StatusInfo:
    db_ok: bool
    db_url: str
    config_dir: str
    data_dir: str
    app_env: str
    smtp_configured: bool
    chunk_size: int
    accounts_total: int
    accounts_enabled: int
    files_total: int
    files_size_total: int
    user: UserInfo | None = None
    key_loaded: bool = False
    backend: str = "postgres"
    extra: dict[str, str] = field(default_factory=dict)


def user_from_model(user) -> UserInfo:
    """Снимок User из ORM-объекта ядра."""
    return UserInfo(
        id=int(user.id),
        username=str(user.username),
        is_admin=bool(getattr(user, "is_admin", False)),
        banned=bool(getattr(user, "banned", False)),
        email_confirmed=bool(getattr(user, "email_confirmed", True)),
        must_change_password=bool(getattr(user, "must_change_password", False)),
        created_at=getattr(user, "created_at", None),
    )


def account_from_model(account, nodes_count: int = 0) -> AccountInfo:
    """Снимок Account из ORM-объекта ядра."""
    return AccountInfo(
        id=int(account.id),
        driver=str(account.driver),
        label=str(account.label or ""),
        host=str(account.host or ""),
        port=int(account.port or 0),
        login=str(account.login or ""),
        path=str(account.path or ""),
        enabled=bool(account.enabled),
        timeout_connect=int(getattr(account, "timeout_connect", 0) or 0),
        timeout_op=int(getattr(account, "timeout_op", 0) or 0),
        created_at=getattr(account, "created_at", None),
        nodes_count=int(nodes_count or 0),
    )


def folder_from_model(folder, path: str = "") -> FolderInfo:
    """Снимок Folder из ORM-объекта ядра."""
    return FolderInfo(
        id=str(folder.id),
        parent_id=getattr(folder, "parent_id", None),
        name=str(folder.name),
        path=path,
        created_at=getattr(folder, "created_at", None),
    )


def file_from_model(item) -> FileInfo:
    """Снимок FileItem из ORM-объекта ядра."""
    return FileInfo(
        id=str(item.id),
        name=str(item.name),
        size=int(item.size or 0),
        checksum=str(item.checksum or ""),
        replication=str(item.replication or "low"),
        folder=str(item.folder or ""),
        folder_id=getattr(item, "folder_id", None),
        created_at=getattr(item, "created_at", None),
    )


def task_from_model(task) -> UploadTaskInfo:
    """Снимок UploadTask из ORM-объекта ядра."""
    return UploadTaskInfo(
        task_id=int(task.id),
        name=str(task.name),
        replication=str(task.replication),
        status=str(task.status),
        processed_chunks=int(task.processed_chunks or 0),
        file_item_id=getattr(task, "file_item_id", None),
        error=str(task.error or ""),
        created_at=getattr(task, "created_at", None),
    )
