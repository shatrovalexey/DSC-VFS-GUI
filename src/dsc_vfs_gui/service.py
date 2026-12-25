"""Прикладной сервис GUI поверх ядра dsc-vfs-core.

Единственная точка, через которую интерфейсы (PySide6 desktop и Kivy mobile)
обращаются к ядру. Никакого HTTP-клиента: сервис напрямую использует
`Database`, репозитории, `auth`, `StorageManager` и локальный сервис ключей.

Все публичные методы потокобезопасны в той мере, в которой это нужно GUI:
операции с файлами можно запускать из рабочих потоков, состояние сессии
(текущий пользователь) меняется только из UI-потока.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable, Iterable
from contextlib import contextmanager
from pathlib import Path

from dsc_vfs_core import auth, crypto
from dsc_vfs_core.db import Database
from dsc_vfs_core.keyring import UserKeyError
from dsc_vfs_core.log import setup_logging
from dsc_vfs_core.models import Account, FileItem, Folder, UploadTask, User
from dsc_vfs_core.settings import AppSettings
from dsc_vfs_core.storage.base import StorageDriver, StorageError
from dsc_vfs_core.storage.driver_cache import DriverCache
from dsc_vfs_core.storage.factory import ALL_DRIVERS, build_driver
from dsc_vfs_core.storage.manager import StorageManager
from dsc_vfs_core.storage.worker import ChunkWorkerClient
from sqlalchemy import delete, func, select, text

from .config import (
    APP_VERSION,
    DB_MODE_POSTGRES,
    DB_MODE_SQLITE,
    GuiConfig,
    default_home,
    load_settings,
    mask_database_url,
    save_settings,
)
from .errors import GuiError, friendly_error
from .keys import LocalKeyService
from .models import (
    REPLICATION_LEVELS,
    REPLICATION_TITLES,
    AccountDeleteImpact,
    AccountInfo,
    AccountInput,
    FileInfo,
    FolderInfo,
    LoginOutcome,
    NodeInfo,
    StatusInfo,
    UploadTaskInfo,
    UserInfo,
    account_from_model,
    file_from_model,
    folder_from_model,
    task_from_model,
    user_from_model,
)

# Обязательные поля аккаунта по типу драйвера (как в веб-API).
DRIVER_REQUIRED: dict[str, tuple[str, ...]] = {
    d: ("host", "login") for d in ("ftp", "ftps", "sftp", "imap", "webdav", "s3")
}
DRIVER_REQUIRED["vk"] = ("login",)
DRIVER_REQUIRED["smb"] = ("host", "login", "path")

REPLICATION_ORDER: dict[str, int] = {"low": 0, "medium": 1, "high": 2}

# Колбэк прогресса: (выполнено_единиц, всего_единиц_или_None, подпись).
ProgressCallback = Callable[[int, int | None, str], None]


@contextmanager
def _translate_errors():
    """Перевести ожидаемые исключения ядра в `GuiError`."""
    try:
        yield
    except GuiError:
        raise
    except auth.AuthError as exc:
        raise GuiError(str(exc)) from exc
    except StorageError as exc:
        raise GuiError(f"Ошибка хранилища: {exc}") from exc
    except UserKeyError as exc:
        raise GuiError(str(exc)) from exc
    except ValueError as exc:
        raise GuiError(str(exc)) from exc


class VfsService:
    """Фасад приложения: сессия пользователя + операции ядра."""

    def __init__(
        self,
        home: Path | str | None = None,
        *,
        default_db_mode: str = DB_MODE_POSTGRES,
        use_chunk_worker: bool = True,
        connect: bool = True,
    ) -> None:
        self.home = Path(home).expanduser() if home is not None else default_home()
        self.home.mkdir(parents=True, exist_ok=True)
        self.settings, self.settings_path = load_settings(self.home)
        self.gui_config_path = self.home / "gui.json"
        self.gui_config = GuiConfig.load(
            self.gui_config_path, default_db_mode=default_db_mode
        )
        if not self.gui_config_path.exists():
            # Зафиксировать выбранный по умолчанию режим БД в профиле, чтобы
            # следующий запуск использовал его же без флага командной строки.
            try:
                self.gui_config.save(self.gui_config_path)
            except OSError:
                pass
        self.use_chunk_worker = use_chunk_worker
        self.db: Database | None = None
        self.chunk_worker: ChunkWorkerClient | None = None
        self._keys: LocalKeyService | None = None
        self._current_user_id: int | None = None
        self._pending_login: tuple[str, str, str | None] | None = None
        # Один кэш драйверов на пользователя (как в веб-приложении).
        self._driver_caches: dict[int, DriverCache] = {}
        self._lock = threading.RLock()
        if connect:
            self.start()

    # -- жизненный цикл -----------------------------------------------------

    @property
    def db_url(self) -> str:
        """SQLAlchemy URL текущей конфигурации."""
        env = os.environ.get("DSC_VFS_DB_URL")
        if env:
            return env
        if self.gui_config.db_url:
            return self.gui_config.db_url
        if self.gui_config.db_mode == DB_MODE_SQLITE:
            path = Path(self.settings.data_dir) / "dsc_vfs_gui.db"
            path.parent.mkdir(parents=True, exist_ok=True)
            return f"sqlite:///{path}"
        return self.settings.database_url()

    @property
    def is_sqlite(self) -> bool:
        return self.db_url.startswith("sqlite")

    def start(self) -> None:
        """Инициализировать настройки, БД, worker-процесс и сервис ключей."""
        with _translate_errors():
            self.settings.ensure_dirs()
            setup_logging(
                self.settings.log_level,
                self.settings.log_file,
                self.settings.log_max_bytes,
                self.settings.log_backup_count,
            )
            # Серверный master-ключ шифрует ключи частей (FileNode.password).
            self.settings.ensure_master_key()
            url = self.db_url
            try:
                db = Database(url)
                db.create_all()
            except Exception as exc:  # noqa: BLE001 - показываем пользователю
                raise GuiError(
                    "Не удалось подключиться к базе данных: "
                    + friendly_error(exc)
                ) from exc
            self.db = db
            self._keys = LocalKeyService(db)
            # Зависшие загрузки после прошлого запуска помечаем failed.
            try:
                db.repos.tasks.fail_stuck()
            except Exception:  # noqa: BLE001 - не критично для старта
                pass
            # Изолированный worker частей имеет смысл для многопользовательской
            # PostgreSQL-конфигурации; в SQLite-режиме (в т.ч. на мобильных)
            # работаем inline-драйверами в потоках — без multiprocessing.
            if self.use_chunk_worker and not self.is_sqlite:
                worker = ChunkWorkerClient(self.settings)
                worker.start()
                self.chunk_worker = worker
            with self._lock:
                self._current_user_id = None
                self._pending_login = None
                self._driver_caches.clear()

    def stop(self) -> None:
        """Остановить worker, закрыть соединения с хранилищами и движок БД."""
        worker = self.chunk_worker
        self.chunk_worker = None
        if worker is not None:
            try:
                worker.stop()
            except Exception:  # noqa: BLE001
                pass
        for cache in list(self._driver_caches.values()):
            try:
                cache.close()
            except Exception:  # noqa: BLE001
                pass
        self._driver_caches.clear()
        if self.db is not None:
            try:
                self.db.engine.dispose()
            except Exception:  # noqa: BLE001
                pass
        self.db = None
        self._keys = None
        with self._lock:
            self._current_user_id = None
            self._pending_login = None

    close = stop

    def reconfigure(
        self,
        changes: dict,
        *,
        db_mode: str | None = None,
        db_url: str | None = None,
    ) -> None:
        """Применить новые настройки подключения/окружения и перезапустить ядро.

        Сначала проверяется доступность новой БД; при ошибке текущая
        конфигурация не меняется. `changes` — словарь полей AppSettings.
        """
        data = self.settings.model_dump()
        for key, value in (changes or {}).items():
            if key in data:
                data[key] = value
        data["config_file"] = self.settings_path
        new_settings = AppSettings.model_validate(data)
        new_gui = GuiConfig(
            db_mode=db_mode or self.gui_config.db_mode or DB_MODE_POSTGRES,
            db_url=(db_url if db_url is not None else self.gui_config.db_url).strip(),
            last_email=self.gui_config.last_email,
            last_folder=self.gui_config.last_folder,
        )
        # URL новой конфигурации (учитывает env DSC_VFS_DB_URL как приоритет).
        url = os.environ.get("DSC_VFS_DB_URL") or new_gui.db_url
        if not url:
            if new_gui.db_mode == DB_MODE_SQLITE:
                path = Path(new_settings.data_dir) / "dsc_vfs_gui.db"
                path.parent.mkdir(parents=True, exist_ok=True)
                url = f"sqlite:///{path}"
            else:
                url = new_settings.database_url()
        self._probe_url(url)
        save_settings(new_settings, self.settings_path)
        new_gui.save(self.gui_config_path)
        self.stop()
        self.settings = new_settings
        self.gui_config = new_gui
        self.start()

    @staticmethod
    def _probe_url(url: str) -> None:
        """Проверить подключение к БД до сохранения настроек."""
        probe: Database | None = None
        try:
            probe = Database(url)
            with probe.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception as exc:  # noqa: BLE001
            raise GuiError(
                "Не удалось подключиться к базе данных: " + friendly_error(exc)
            ) from exc
        finally:
            if probe is not None:
                probe.engine.dispose()

    # -- вспомогательное ----------------------------------------------------

    def _require_db(self) -> Database:
        if self.db is None:
            raise GuiError("Ядро не инициализировано")
        return self.db

    def _require_keys(self) -> LocalKeyService:
        if self._keys is None:
            raise GuiError("Сервис ключей не инициализирован")
        return self._keys

    @property
    def current_user_id(self) -> int | None:
        return self._current_user_id

    @property
    def is_authenticated(self) -> bool:
        return self._current_user_id is not None

    def _require_user_id(self) -> int:
        uid = self._current_user_id
        if uid is None:
            raise GuiError("Требуется вход в систему")
        return uid

    def _require_key(self, uid: int) -> None:
        if not self._require_keys().has_key(uid):
            raise GuiError(
                "Ключ пользователя не загружен в память — выйдите и войдите заново"
            )

    # -- аутентификация -----------------------------------------------------

    def register(self, email: str, password: str) -> UserInfo:
        """Зарегистрировать пользователя; на e-mail уходит код подтверждения."""
        email = (email or "").strip().lower()
        with _translate_errors():
            token, key_cipher = self._require_keys().prepare_register(password)
            try:
                user = auth.register(
                    self._require_db(),
                    self.settings,
                    email,
                    password,
                    key_cipher=key_cipher,
                )
            except RuntimeError as exc:
                raise GuiError(str(exc)) from exc
            self._require_keys().bind_user(token, user.id)
            return user_from_model(user)

    def verify_email(
        self, email: str, code: str, password: str | None = None
    ) -> UserInfo:
        """Подтвердить e-mail кодом и войти (ключ уже в памяти после регистрации)."""
        email = (email or "").strip().lower()
        with _translate_errors():
            user = auth.verify_email(self._require_db(), email, code)
            if not self._require_keys().has_key(user.id):
                if not password:
                    raise GuiError(
                        "Ключ пользователя не найден в памяти. Войдите заново с паролем."
                    )
                self._require_keys().unlock(user.id, user.key_cipher, password)
            with self._lock:
                self._current_user_id = user.id
                self._pending_login = None
            self._remember_email(email)
            return user_from_model(user)

    def login(self, email: str, password: str) -> LoginOutcome:
        """Вход по e-mail/паролю; в prod-режиме может потребоваться код 2FA."""
        email = (email or "").strip().lower()
        with _translate_errors():
            try:
                user, challenge_id, token = auth.login(
                    self._require_db(),
                    self.settings,
                    email,
                    password,
                    token_ttl=self.settings.token_ttl_seconds,
                )
            except auth.AuthError:
                raise
            except RuntimeError as exc:
                # Например, SMTP не настроен для отправки кода 2FA.
                raise GuiError(str(exc)) from exc
            if token is None:
                with self._lock:
                    self._pending_login = (email, password, challenge_id)
                return LoginOutcome(
                    user=user_from_model(user),
                    two_factor_required=True,
                    challenge_id=challenge_id,
                )
            self._require_keys().unlock(user.id, user.key_cipher, password)
            with self._lock:
                self._current_user_id = user.id
                self._pending_login = None
            self._remember_email(email)
            return LoginOutcome(user=user_from_model(user))

    def complete_2fa(self, code: str, challenge_id: str | None = None) -> UserInfo:
        """Второй шаг входа: код из письма + challenge_id → сессия."""
        with self._lock:
            pending = self._pending_login
        if pending is None:
            raise GuiError("Сессия входа истекла — войдите заново")
        email, password, stored_challenge = pending
        challenge = challenge_id or stored_challenge
        if not challenge:
            raise GuiError("Не найден идентификатор 2FA-вызова — войдите заново")
        with _translate_errors():
            user, _token = auth.complete_2fa_login(
                self._require_db(),
                self.settings,
                email,
                code,
                challenge,
                token_ttl=self.settings.token_ttl_seconds,
            )
            self._require_keys().unlock(user.id, user.key_cipher, password)
            with self._lock:
                self._current_user_id = user.id
                self._pending_login = None
            self._remember_email(email)
            return user_from_model(user)

    def logout(self) -> None:
        """Выйти: забыть ключ пользователя и закрыть его драйверы."""
        with self._lock:
            uid = self._current_user_id
            self._current_user_id = None
            self._pending_login = None
        if uid is not None:
            if self._keys is not None:
                self._keys.drop(uid)
            cache = self._driver_caches.pop(uid, None)
            if cache is not None:
                try:
                    cache.close()
                except Exception:  # noqa: BLE001
                    pass

    def current_user(self) -> UserInfo | None:
        """Снимок текущего пользователя (или None)."""
        uid = self._current_user_id
        if uid is None or self.db is None:
            return None
        user = self.db.repos.users.by_id(uid)
        if user is None:
            return None
        return user_from_model(user)

    def _remember_email(self, email: str) -> None:
        try:
            self.gui_config.last_email = email
            self.gui_config.save(self.gui_config_path)
        except OSError:
            pass

    def change_password(self, old_password: str, new_password: str) -> str:
        """Сменить пароль (ключ перешифровывается внутри сервиса ключей)."""
        uid = self._require_user_id()
        with _translate_errors():
            auth.change_password(
                self._require_db(), uid, old_password, new_password, self._require_keys()
            )
        return "Пароль изменён"

    def reset_password(self, email: str) -> str:
        """Восстановление пароля: новый пароль генерирует ядро и отправляет письмом."""
        email = (email or "").strip().lower()
        with _translate_errors():
            try:
                auth.reset_password(
                    self._require_db(), self.settings, email, self._require_keys()
                )
            except RuntimeError as exc:
                raise GuiError(str(exc)) from exc
        mode = (
            "письмо отправлено"
            if self.settings.smtp_host
            else "SMTP не настроен — новый пароль записан в лог"
        )
        return f"Если e-mail зарегистрирован, новый пароль сформирован ({mode})"

    def delete_account(self, password: str) -> str:
        """Удалить аккаунт пользователя и уничтожить его файлы в хранилищах."""
        uid = self._require_user_id()
        db = self._require_db()
        with _translate_errors():
            user = db.get(User, uid)
            if user is None or not crypto.verify_password(password, user.password_hash):
                raise GuiError("Неверный пароль")
            failed: list[str] = []
            manager = self._manager(uid)
            for item in db.repos.files.list(uid, limit=100_000):
                try:
                    manager.purge(item.id, user_id=uid)
                except Exception:  # noqa: BLE001 - продолжаем удаление
                    failed.append(item.id)
            # У связи User.upload_tasks в ядре нет каскада: ORM при удалении
            # пользователя пытается обнулить user_id (NOT NULL). Удаляем
            # задачи загрузок явно перед удалением пользователя.
            with db.session() as session:
                session.execute(
                    delete(UploadTask).where(UploadTask.user_id == uid)
                )
            auth.delete_account(db, uid)
            self._require_keys().drop(uid)
            cache = self._driver_caches.pop(uid, None)
            if cache is not None:
                try:
                    cache.close()
                except Exception:  # noqa: BLE001
                    pass
            with self._lock:
                self._current_user_id = None
                self._pending_login = None
        if failed:
            return (
                "Аккаунт удалён. Внимание: не удалось уничтожить части файлов "
                f"id={failed}; они могут остаться во внешних хранилищах"
            )
        return "Аккаунт удалён, файлы уничтожены"

    # -- аккаунты хранилищ -------------------------------------------------

    def list_accounts(self) -> list[AccountInfo]:
        uid = self._require_user_id()
        db = self._require_db()
        accounts = db.repos.accounts.list(uid)
        counts = db.repos.accounts.count_nodes_all(uid)
        return [
            account_from_model(acc, counts.get(acc.id, 0))
            for acc in accounts
        ]

    def get_account(self, account_id: int) -> AccountInfo:
        uid = self._require_user_id()
        db = self._require_db()
        acc = db.repos.accounts.get(int(account_id), uid)
        if acc is None:
            raise GuiError("Аккаунт не найден")
        return account_from_model(acc, db.repos.accounts.count_nodes(acc.id))

    @staticmethod
    def _normalize_account_data(driver: str, data: dict) -> dict:
        """Привести значения формы аккаунта к типам ядра."""
        def _int(value, default: int = 0) -> int:
            try:
                return max(0, int(value)) if value not in (None, "") else default
            except (TypeError, ValueError):
                return default

        return {
            "driver": str(driver or "").strip().lower(),
            "label": str(data.get("label") or "").strip(),
            "host": str(data.get("host") or "").strip(),
            "port": _int(data.get("port"), 0),
            "login": str(data.get("login") or "").strip(),
            "path": str(data.get("path") or "").strip(),
            "enabled": bool(data.get("enabled", True)),
            "timeout_connect": _int(data.get("timeout_connect"), 0),
            "timeout_op": _int(data.get("timeout_op"), 0),
        }

    @staticmethod
    def _validate_account_fields(driver: str, data: dict) -> None:
        """Проверить тип драйвера и обязательные поля."""
        if driver not in ALL_DRIVERS:
            raise GuiError(f"Неизвестный тип хранилища: {driver}")
        for field in DRIVER_REQUIRED.get(driver, ()):
            if str(data.get(field) or "").strip() == "":
                raise GuiError(f"Для типа {driver} не указано поле «{field}»")

    def _connection_test(
        self,
        *,
        driver: str,
        host: str,
        port: int,
        login: str,
        password: str,
        path: str,
        timeout_connect: int = 0,
        timeout_op: int = 0,
    ) -> None:
        """Проверить подключение через фабрику драйверов (prepare/finish)."""
        account = Account(
            user_id=0,
            driver=driver,
            label="",
            host=host,
            port=int(port or 0),
            login=login,
            password_cipher="",
            path=path,
            enabled=True,
        )
        account.timeout_connect = int(timeout_connect or 0)
        account.timeout_op = int(timeout_op or 0)
        sr = self.settings.storage_retries or {}
        driver_impl: StorageDriver | None = None
        try:
            driver_impl = build_driver(
                account=account,
                password=password,
                chunk_size=self.settings.chunk_size,
                storage_timeouts=self.settings.storage_timeouts,
                op_retries=max(0, int(sr.get("attempts", 3))),
                retry_delay=max(0.0, float(sr.get("delay", 1.0))),
            )
            driver_impl.prepare()
        except StorageError as exc:
            raise GuiError(f"Не удалось подключиться к {driver}: {exc}") from exc
        finally:
            if driver_impl is not None:
                try:
                    driver_impl.finish()
                except Exception:  # noqa: BLE001
                    pass

    def test_account_connection(self, payload: AccountInput) -> None:
        """Проверить подключение по данным формы (без сохранения аккаунта)."""
        raw = payload.__dict__
        data = self._normalize_account_data(payload.driver, raw)
        self._validate_account_fields(data["driver"], data)
        self._connection_test(
            driver=data["driver"],
            host=data["host"],
            port=data["port"],
            login=data["login"],
            password=payload.password,
            path=data["path"],
            timeout_connect=data["timeout_connect"],
            timeout_op=data["timeout_op"],
        )

    def test_existing_account(
        self, account_id: int, changes: dict | None = None
    ) -> None:
        """Проверить подключение существующего аккаунта (с учётом правок формы)."""
        uid = self._require_user_id()
        db = self._require_db()
        acc = db.repos.accounts.get(int(account_id), uid)
        if acc is None:
            raise GuiError("Аккаунт не найден")
        changes = dict(changes or {})
        merged = {
            "driver": acc.driver,
            "label": acc.label,
            "host": acc.host,
            "port": acc.port,
            "login": acc.login,
            "path": acc.path,
            "enabled": acc.enabled,
            "timeout_connect": acc.timeout_connect,
            "timeout_op": acc.timeout_op,
        }
        merged.update({k: v for k, v in changes.items() if k in merged})
        data = self._normalize_account_data(merged["driver"], merged)
        self._validate_account_fields(data["driver"], data)
        if changes.get("password") is not None:
            password = str(changes.get("password") or "")
        else:
            with _translate_errors():
                password = self._require_keys().decrypt_cipher(
                    uid, acc.password_cipher
                )
        self._connection_test(
            driver=data["driver"],
            host=data["host"],
            port=data["port"],
            login=data["login"],
            password=password,
            path=data["path"],
            timeout_connect=data["timeout_connect"],
            timeout_op=data["timeout_op"],
        )

    def create_account(
        self, payload: AccountInput, verify: bool | None = None
    ) -> AccountInfo:
        """Создать аккаунт хранилища; при настройке — проверить подключение."""
        uid = self._require_user_id()
        db = self._require_db()
        data = self._normalize_account_data(payload.driver, payload.__dict__)
        self._validate_account_fields(data["driver"], data)
        if verify is None:
            verify = bool(self.settings.verify_account_on_save)
        with _translate_errors():
            if verify:
                self._connection_test(
                    driver=data["driver"],
                    host=data["host"],
                    port=data["port"],
                    login=data["login"],
                    password=payload.password,
                    path=data["path"],
                    timeout_connect=data["timeout_connect"],
                    timeout_op=data["timeout_op"],
                )
            cipher = self._require_keys().encrypt_account_password(
                uid, payload.password
            )
            account = Account(
                user_id=uid,
                driver=data["driver"],
                label=data["label"],
                host=data["host"],
                port=data["port"],
                login=data["login"],
                password_cipher=cipher,
                path=data["path"],
                enabled=data["enabled"],
                timeout_connect=data["timeout_connect"],
                timeout_op=data["timeout_op"],
            )
            with db.session() as session:
                session.add(account)
                session.flush()
                account_id = account.id
            result = db.repos.accounts.get(account_id, uid)
            if result is None:
                raise GuiError("Не удалось создать аккаунт")
            return account_from_model(result, 0)

    def update_account(
        self,
        account_id: int,
        changes: dict,
        verify: bool | None = None,
    ) -> AccountInfo:
        """Изменить аккаунт; при смене параметров соединения — проверить его."""
        uid = self._require_user_id()
        db = self._require_db()
        acc = db.repos.accounts.get(int(account_id), uid)
        if acc is None:
            raise GuiError("Аккаунт не найден")
        allowed = {
            "driver", "label", "host", "port", "login", "password", "path",
            "enabled", "timeout_connect", "timeout_op",
        }
        data = {k: v for k, v in (changes or {}).items() if k in allowed}
        if "driver" in data and data["driver"] and data["driver"] != acc.driver:
            raise GuiError("Тип хранилища нельзя изменить у существующего аккаунта")
        merged = {
            "driver": acc.driver,
            "label": acc.label,
            "host": acc.host,
            "port": acc.port,
            "login": acc.login,
            "path": acc.path,
            "enabled": acc.enabled,
            "timeout_connect": acc.timeout_connect,
            "timeout_op": acc.timeout_op,
        }
        for key in merged:
            if key in data and data[key] is not None:
                merged[key] = data[key]
        normalized = self._normalize_account_data(merged["driver"], merged)
        self._validate_account_fields(normalized["driver"], normalized)
        if verify is None:
            verify = bool(self.settings.verify_account_on_save)
        conn_fields = {"host", "port", "login", "password", "path"}
        conn_changed = bool(conn_fields & set(data.keys())) and any(
            data[k] is not None for k in conn_fields & set(data.keys())
        )
        new_password: str | None = None
        if "password" in data and data["password"] is not None:
            new_password = str(data["password"])
        with _translate_errors():
            if verify and conn_changed:
                if new_password is not None:
                    password = new_password
                else:
                    password = self._require_keys().decrypt_cipher(
                        uid, acc.password_cipher
                    )
                self._connection_test(
                    driver=normalized["driver"],
                    host=normalized["host"],
                    port=normalized["port"],
                    login=normalized["login"],
                    password=password,
                    path=normalized["path"],
                    timeout_connect=normalized["timeout_connect"],
                    timeout_op=normalized["timeout_op"],
                )
            if new_password is not None:
                cipher = self._require_keys().encrypt_account_password(
                    uid, new_password
                )
            else:
                cipher = None
            with db.session() as session:
                db_acc = session.get(Account, int(account_id))
                if db_acc is None or db_acc.user_id != uid:
                    raise GuiError("Аккаунт не найден")
                db_acc.label = normalized["label"]
                db_acc.host = normalized["host"]
                db_acc.port = normalized["port"]
                db_acc.login = normalized["login"]
                db_acc.path = normalized["path"]
                db_acc.enabled = normalized["enabled"]
                db_acc.timeout_connect = normalized["timeout_connect"]
                db_acc.timeout_op = normalized["timeout_op"]
                if cipher is not None:
                    db_acc.password_cipher = cipher
        cache = self._driver_caches.get(uid)
        if cache is not None:
            cache.drop(int(account_id))
        result = db.repos.accounts.get(int(account_id), uid)
        if result is None:
            raise GuiError("Аккаунт не найден")
        return account_from_model(result, db.repos.accounts.count_nodes(result.id))

    def account_delete_impact(self, account_id: int) -> AccountDeleteImpact:
        """Оценить последствия удаления аккаунта (перенос или уничтожение)."""
        uid = self._require_user_id()
        db = self._require_db()
        acc = db.repos.accounts.get(int(account_id), uid)
        if acc is None:
            raise GuiError("Аккаунт не найден")
        nodes = db.repos.accounts.count_nodes(acc.id)
        others = [
            a for a in db.repos.accounts.list_except(uid, acc.id) if a.enabled
        ]
        return AccountDeleteImpact(nodes_count=nodes, other_enabled=len(others))

    def delete_storage_account(self, account_id: int) -> str:
        """Удалить аккаунт: части переносятся либо уничтожаются (если некуда)."""
        uid = self._require_user_id()
        db = self._require_db()
        account_id = int(account_id)
        acc = db.repos.accounts.get(account_id, uid)
        if acc is None:
            raise GuiError("Аккаунт не найден")
        nodes_count = db.repos.accounts.count_nodes(account_id)
        message = "Аккаунт удалён"
        with _translate_errors():
            if nodes_count:
                targets = [
                    a for a in db.repos.accounts.list_except(uid, account_id)
                    if a.enabled
                ]
                manager = self._manager(uid)
                if targets:
                    moved = manager.migrate_account(account_id, user_id=uid)
                    message = f"Аккаунт удалён, частей перенесено: {moved}"
                else:
                    destroyed = manager.destroy_account(account_id, user_id=uid)
                    message = f"Аккаунт удалён, файлов уничтожено: {destroyed}"
            with db.session() as session:
                db_acc = session.get(Account, account_id)
                if db_acc is not None and db_acc.user_id == uid:
                    session.delete(db_acc)
        cache = self._driver_caches.get(uid)
        if cache is not None:
            cache.drop(account_id)
        return message

    # -- папки --------------------------------------------------------------

    def list_folders(self) -> list[FolderInfo]:
        """Дерево папок пользователя с полными путями."""
        uid = self._require_user_id()
        db = self._require_db()
        with db.session() as session:
            folders = list(
                session.scalars(select(Folder).where(Folder.user_id == uid))
            )
        by_id = {f.id: f for f in folders}

        def path_of(folder: Folder) -> str:
            parts: list[str] = []
            cur: Folder | None = folder
            seen: set[str] = set()
            while cur is not None and cur.id not in seen:
                seen.add(cur.id)
                parts.append(cur.name)
                cur = by_id.get(cur.parent_id)
            return "/".join(reversed(parts))

        out = [folder_from_model(f, path_of(f)) for f in folders]
        out.sort(key=lambda item: item.path.lower())
        return out

    def create_folder(self, name: str, parent_id: str | None = None) -> FolderInfo:
        """Создать папку в корне или внутри parent_id."""
        uid = self._require_user_id()
        db = self._require_db()
        with _translate_errors():
            if parent_id is not None:
                parent = db.repos.folders.get(parent_id, uid)
                if parent is None:
                    raise GuiError("Родительская папка не найдена")
            folder = db.repos.folders.create(uid, name, parent_id=parent_id)
            path = db.repos.folders.path(folder.id, uid)
            return folder_from_model(folder, path)

    def rename_folder(self, folder_id: str, name: str) -> FolderInfo:
        """Переименовать папку."""
        uid = self._require_user_id()
        db = self._require_db()
        with _translate_errors():
            folder = db.repos.folders.rename(folder_id, uid, name)
            if folder is None:
                raise GuiError("Папка не найдена")
            return folder_from_model(folder, db.repos.folders.path(folder.id, uid))

    def move_folder(self, folder_id: str, parent_id: str | None) -> FolderInfo:
        """Переместить папку в другого родителя (None — корень)."""
        uid = self._require_user_id()
        db = self._require_db()
        with _translate_errors():
            folder = db.repos.folders.move(folder_id, uid, parent_id)
            if folder is None:
                raise GuiError("Папка или новый родитель не найдены")
            return folder_from_model(folder, db.repos.folders.path(folder.id, uid))

    def delete_folder(self, folder_id: str) -> str:
        """Удалить папку с поддеревом; файлы переносятся в корень."""
        uid = self._require_user_id()
        db = self._require_db()
        with _translate_errors():
            if not db.repos.folders.delete(folder_id, uid):
                raise GuiError("Папка не найдена")
        return "Папка удалена (файлы из неё перенесены в корень)"

    # -- файлы --------------------------------------------------------------

    def list_files(
        self,
        folder: str | None = None,
        limit: int = 500,
        offset: int = 0,
    ) -> list[FileInfo]:
        """Список файлов; folder=None — все, "" — корень, иначе путь папки."""
        uid = self._require_user_id()
        db = self._require_db()
        items = db.repos.files.list(
            uid, limit=limit, offset=offset, folder=folder
        )
        return [file_from_model(item) for item in items]

    def get_file(self, file_id: str) -> FileInfo:
        uid = self._require_user_id()
        db = self._require_db()
        item = db.repos.files.get(file_id, uid)
        if item is None:
            raise GuiError("Файл не найден")
        return file_from_model(item)

    def file_nodes(self, file_id: str) -> list[NodeInfo]:
        """Части файла (где физически лежат копии)."""
        uid = self._require_user_id()
        db = self._require_db()
        if db.repos.files.get(file_id, uid) is None:
            raise GuiError("Файл не найден")
        nodes = db.repos.nodes.for_file(file_id, uid)
        return [
            NodeInfo(
                id=n.id,
                file_item_id=n.file_item_id,
                account_id=n.account_id,
                remote_id=n.remote_id,
                position=n.position,
            )
            for n in nodes
        ]

    def list_upload_tasks(self, limit: int = 50) -> list[UploadTaskInfo]:
        """Последние задачи загрузки пользователя."""
        uid = self._require_user_id()
        db = self._require_db()
        with db.session() as session:
            tasks = list(
                session.scalars(
                    select(UploadTask)
                    .where(UploadTask.user_id == uid)
                    .order_by(UploadTask.id.desc())
                    .limit(limit)
                )
            )
        return [task_from_model(t) for t in tasks]

    def _manager(self, uid: int) -> StorageManager:
        """StorageManager для пользователя (с его кэшем драйверов)."""
        self._require_key(uid)
        keys = self._require_keys()

        def factory(account: Account) -> StorageDriver:
            password = ""
            if account.password_cipher:
                try:
                    password = keys.decrypt_cipher(uid, account.password_cipher)
                except UserKeyError as exc:
                    raise StorageError(
                        "Отсутствует ключ пользователя для расшифровки пароля аккаунта"
                    ) from exc
            return self._build_driver(account, password)

        cache = self._driver_caches.get(uid)
        if cache is None:
            cache = DriverCache(factory)
            self._driver_caches[uid] = cache
        sr = self.settings.storage_retries or {}
        return StorageManager(
            db=self._require_db(),
            chunk_size=self.settings.chunk_size,
            driver_factory=factory,
            driver_cache=cache,
            master_key=self.settings.master_key,
            storage_timeouts=self.settings.storage_timeouts,
            op_retries=max(0, int(sr.get("attempts", 3))),
            retry_delay=max(0.0, float(sr.get("delay", 1.0))),
            chunk_worker=self.chunk_worker,
            account_password=(
                lambda account_id, user_id: keys.decrypt_account_password(
                    user_id, account_id
                )
            ),
        )

    def _build_driver(self, account: Account, password: str) -> StorageDriver:
        sr = self.settings.storage_retries or {}
        return build_driver(
            account=account,
            password=password,
            chunk_size=self.settings.chunk_size,
            storage_timeouts=self.settings.storage_timeouts,
            op_retries=max(0, int(sr.get("attempts", 3))),
            retry_delay=max(0.0, float(sr.get("delay", 1.0))),
        )

    def _chunk_count(self, size: int) -> int:
        chunk = max(1, int(self.settings.chunk_size))
        return max(1, (max(0, int(size)) + chunk - 1) // chunk)

    def upload_file(
        self,
        local_path: Path | str,
        *,
        name: str | None = None,
        folder: str = "",
        replication: str = "low",
        progress_cb: ProgressCallback | None = None,
    ) -> FileInfo:
        """Загрузить один файл в распределённое хранилище (с прогрессом)."""
        uid = self._require_user_id()
        src = Path(local_path).expanduser()
        if not src.is_file():
            raise GuiError(f"Файл не найден: {src}")
        if replication not in REPLICATION_LEVELS:
            raise GuiError(f"Неверный уровень репликации: {replication}")
        size = src.stat().st_size
        if size <= 0:
            raise GuiError(f"Нельзя загрузить пустой файл: {src.name}")
        folder_norm = (folder or "").strip().strip("/\\")
        file_name = name or src.name
        db = self._require_db()
        task = db.repos.tasks.create(
            user_id=uid, name=file_name, replication=replication
        )
        total_chunks = self._chunk_count(size)
        last_reported = 0
        try:
            db.repos.tasks.update(task.id, uid, status="running")
            manager = self._manager(uid)

            def _on_chunk(done: int) -> None:
                nonlocal last_reported
                last_reported = done
                try:
                    db.repos.tasks.update(
                        task.id, uid, processed_chunks=done
                    )
                except Exception:  # noqa: BLE001 - прогресс не должен ломать загрузку
                    pass
                if progress_cb is not None:
                    progress_cb(done, total_chunks, file_name)

            with src.open("rb") as fh:
                file_id = manager.store_stream(
                    fh,
                    name=file_name,
                    user_id=uid,
                    size=size,
                    replication=replication,
                    folder=folder_norm,
                    progress_cb=_on_chunk,
                )
            db.repos.folders.set_file_folder_by_path(uid, file_id, folder_norm)
            db.repos.tasks.update(
                task.id, uid, status="done", file_item_id=file_id
            )
            item = db.repos.files.get(file_id, uid)
            if item is None:
                raise GuiError("Файл сохранён, но запись не найдена")
            if progress_cb is not None:
                progress_cb(total_chunks, total_chunks, file_name)
            return file_from_model(item)
        except GuiError as exc:
            db.repos.tasks.update(
                task.id, uid, status="failed", error=str(exc)[:1024]
            )
            raise
        except StorageError as exc:
            db.repos.tasks.update(
                task.id, uid, status="failed", error=str(exc)[:1024]
            )
            raise GuiError(f"Не удалось загрузить «{file_name}»: {exc}") from exc
        except Exception as exc:  # noqa: BLE001
            text_err = friendly_error(exc)
            db.repos.tasks.update(
                task.id, uid, status="failed", error=text_err[:1024]
            )
            raise GuiError(f"Не удалось загрузить «{file_name}»: {text_err}") from exc

    def upload_many(
        self,
        paths: Iterable[Path | str],
        *,
        folder: str = "",
        replication: str = "low",
        progress_cb: ProgressCallback | None = None,
    ) -> list[FileInfo]:
        """Загрузить несколько файлов в одну папку (последовательно)."""
        self._require_user_id()
        files = [Path(p).expanduser() for p in paths]
        if not files:
            raise GuiError("Не выбрано ни одного файла")
        for path in files:
            if not path.is_file():
                raise GuiError(f"Файл не найден: {path}")
        sizes = {p: int(p.stat().st_size) for p in files}
        empty = [p.name for p in files if sizes[p] <= 0]
        if empty:
            raise GuiError(f"Нельзя загрузить пустые файлы: {', '.join(empty)}")
        folder_norm = (folder or "").strip().strip("/\\")
        chunk_counts = {p: self._chunk_count(sizes[p]) for p in files}
        total_chunks = sum(chunk_counts.values())
        total_files = len(files)
        uploaded: list[FileInfo] = []
        offset = 0
        for index, file_path in enumerate(files, start=1):
            base_offset = offset
            file_label = file_path.name

            def _cb(done: int, _total: int | None, _label: str) -> None:
                if progress_cb is not None:
                    progress_cb(
                        base_offset + done,
                        total_chunks,
                        f"[{index}/{total_files}] {file_label}",
                    )

            uploaded.append(
                self.upload_file(
                    file_path,
                    folder=folder_norm,
                    replication=replication,
                    progress_cb=_cb,
                )
            )
            offset += chunk_counts[file_path]
        return uploaded

    def upload_path(
        self,
        local_path: Path | str,
        *,
        folder: str = "",
        replication: str = "low",
        progress_cb: ProgressCallback | None = None,
    ) -> list[FileInfo]:
        """Загрузить файл или целую папку (с сохранением структуры путей)."""
        self._require_user_id()
        root = Path(local_path).expanduser()
        base_folder = (folder or "").strip().strip("/\\")
        if root.is_file():
            return [
                self.upload_file(
                    root,
                    folder=base_folder,
                    replication=replication,
                    progress_cb=progress_cb,
                )
            ]
        if not root.is_dir():
            raise GuiError(f"Путь не найден: {root}")
        files = [
            p for p in sorted(root.rglob("*")) if p.is_file() and p.stat().st_size > 0
        ]
        if not files:
            raise GuiError("В выбранной папке нет непустых файлов")
        sizes = {p: p.stat().st_size for p in files}
        chunk_counts = {p: self._chunk_count(sizes[p]) for p in files}
        total_chunks = sum(chunk_counts.values())
        total_files = len(files)
        uploaded: list[FileInfo] = []
        offset = 0
        for index, file_path in enumerate(files, start=1):
            rel_parent = file_path.parent.relative_to(root).as_posix()
            if rel_parent == ".":
                rel_parent = ""
            target_folder = "/".join(
                part for part in (base_folder, rel_parent) if part
            )
            label = "/".join(
                part for part in (file_path.parent.relative_to(root).as_posix(), file_path.name)
                if part not in (".", "")
            )
            base_offset = offset

            def _cb(done: int, _total: int | None, _label: str) -> None:
                if progress_cb is not None:
                    progress_cb(
                        base_offset + done,
                        total_chunks,
                        f"[{index}/{total_files}] {label}",
                    )

            uploaded.append(
                self.upload_file(
                    file_path,
                    folder=target_folder,
                    replication=replication,
                    progress_cb=_cb,
                )
            )
            offset += chunk_counts[file_path]
        return uploaded

    def download_file(
        self,
        file_id: str,
        dest_path: Path | str,
        progress_cb: ProgressCallback | None = None,
    ) -> Path:
        """Выгрузить файл на локальный диск (потоково, через fetch_parts_stream)."""
        uid = self._require_user_id()
        db = self._require_db()
        item = db.repos.files.get(file_id, uid)
        if item is None:
            raise GuiError("Файл не найден")
        dest = Path(dest_path).expanduser()
        total = int(item.size or 0)
        manager = self._manager(uid)
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise GuiError(f"Не удалось создать каталог для файла: {exc}") from exc
        tmp = dest.with_name(dest.name + ".part")
        written = 0
        try:
            with tmp.open("wb") as out:
                for chunk in manager.fetch_parts_stream(file_id, uid):
                    out.write(chunk)
                    written += len(chunk)
                    if progress_cb is not None:
                        progress_cb(written, total or None, item.name)
            os.replace(tmp, dest)
        except StorageError as exc:
            tmp.unlink(missing_ok=True)
            raise GuiError(f"Не удалось скачать «{item.name}»: {exc}") from exc
        except OSError as exc:
            tmp.unlink(missing_ok=True)
            raise GuiError(f"Не удалось записать файл «{dest}»: {exc}") from exc
        except GuiError:
            tmp.unlink(missing_ok=True)
            raise
        except Exception as exc:  # noqa: BLE001
            tmp.unlink(missing_ok=True)
            raise GuiError(
                f"Не удалось скачать «{item.name}»: {friendly_error(exc)}"
            ) from exc
        if progress_cb is not None:
            progress_cb(total, total or None, item.name)
        return dest

    def delete_file(self, file_id: str) -> str:
        """Удалить файл из внешних хранилищ и из БД."""
        uid = self._require_user_id()
        with _translate_errors():
            manager = self._manager(uid)
            manager.purge(file_id, user_id=uid)
        return "Файл удалён"

    def set_replication(self, file_id: str, level: str) -> str:
        """Привести уровень репликации файла к заданному (вверх или вниз)."""
        uid = self._require_user_id()
        db = self._require_db()
        if level not in REPLICATION_ORDER:
            raise GuiError(f"Неверный уровень репликации: {level}")
        item = db.repos.files.get(file_id, uid)
        if item is None:
            raise GuiError("Файл не найден")
        current = item.replication if item.replication in REPLICATION_ORDER else "low"
        title = REPLICATION_TITLES.get(level, level)
        if REPLICATION_ORDER[level] > REPLICATION_ORDER[current]:
            with _translate_errors():
                changed = self._manager(uid).replicate_file(file_id, uid, level)
            if changed:
                return f"Уровень репликации повышен до «{title}», добавлено копий: {changed}"
            return f"Уровень репликации уже «{title}» — копии не требовались"
        if REPLICATION_ORDER[level] < REPLICATION_ORDER[current]:
            with _translate_errors():
                changed = self._manager(uid).dereplicate_file(file_id, uid, level)
            if changed:
                return f"Уровень репликации понижен до «{title}», удалено копий: {changed}"
            return f"Уровень репликации уже «{title}» — изменения не требуются"
        return f"Файл уже на уровне «{title}» — изменения не требуются"

    def move_file(self, file_id: str, folder_id: str | None) -> FileInfo:
        """Переместить файл в папку (None — корень)."""
        uid = self._require_user_id()
        db = self._require_db()
        with _translate_errors():
            item = db.repos.folders.move_file(file_id, uid, folder_id)
            if item is None:
                raise GuiError("Файл или папка не найдены")
        refreshed = db.repos.files.get(file_id, uid)
        return file_from_model(refreshed or item)

    # -- статус -------------------------------------------------------------

    def status(self) -> StatusInfo:
        """Сводное состояние приложения для страницы «Статус»."""
        db = self._require_db()
        uid = self._current_user_id
        try:
            db_ok = bool(db.ping())
        except Exception:  # noqa: BLE001
            db_ok = False
        user_info = self.current_user() if uid is not None else None
        accounts = self.list_accounts() if uid is not None else []
        files_total = 0
        files_size_total = 0
        active_tasks = 0
        if uid is not None:
            with db.session() as session:
                files_total = int(
                    session.scalar(
                        select(func.count(FileItem.id)).where(
                            FileItem.user_id == uid
                        )
                    )
                    or 0
                )
                files_size_total = int(
                    session.scalar(
                        select(func.coalesce(func.sum(FileItem.size), 0)).where(
                            FileItem.user_id == uid
                        )
                    )
                    or 0
                )
                active_tasks = int(
                    session.scalar(
                        select(func.count(UploadTask.id)).where(
                            UploadTask.user_id == uid,
                            UploadTask.status.in_(("pending", "running")),
                        )
                    )
                    or 0
                )
        key_loaded = bool(
            uid is not None and self._keys is not None and self._keys.has_key(uid)
        )
        backend = "SQLite (локальный файл)" if self.is_sqlite else "PostgreSQL"
        worker_state = (
            "включён"
            if self.chunk_worker is not None and self.chunk_worker.healthy()
            else ("выключен (inline-режим)" if not self.is_sqlite else "inline (SQLite)")
        )
        return StatusInfo(
            db_ok=db_ok,
            db_url=mask_database_url(self.db_url),
            config_dir=str(self.home),
            data_dir=str(self.settings.data_dir),
            app_env=self.settings.app_env,
            smtp_configured=bool(self.settings.smtp_host),
            chunk_size=int(self.settings.chunk_size),
            accounts_total=len(accounts),
            accounts_enabled=sum(1 for a in accounts if a.enabled),
            files_total=files_total,
            files_size_total=files_size_total,
            user=user_info,
            key_loaded=key_loaded,
            backend=backend,
            extra={
                "version": APP_VERSION,
                "active_tasks": str(active_tasks),
                "worker": worker_state,
                "verify_account_on_save": "да"
                if self.settings.verify_account_on_save
                else "нет",
            },
        )

    def remember_last_folder(self, folder: str) -> None:
        """Запомнить выбранный фильтр папки между запусками."""
        if self.gui_config.last_folder == folder:
            return
        self.gui_config.last_folder = folder
        try:
            self.gui_config.save(self.gui_config_path)
        except OSError:
            pass
