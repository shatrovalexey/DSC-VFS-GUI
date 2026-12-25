"""Локальный сервис ключей пользователя для нативного GUI.

Повторяет локальный (непроцессный) режим `KeyRingService` веб-приложения,
но без HTTP и без RSA-обёртки: GUI работает с ядром напрямую, поэтому
`user_key` генерируется на машине пользователя, оборачивается паролем (KEK)
и хранится в БД только в виде `users.key_cipher`. В памяти ключ живёт в
`UserKeyStore` ядра и никуда не записывается.

Наружу (в UI/драйверы) открытый `user_key` не отдаётся: методы возвращают
только готовый шифротекст пароля аккаунта либо сам пароль для драйвера.
"""

from __future__ import annotations

import secrets
import threading

from dsc_vfs_core import crypto
from dsc_vfs_core.db import Database
from dsc_vfs_core.keyring import UserKeyError, UserKeyStore
from dsc_vfs_core.models import Account


class LocalKeyService:
    """Локальный хранитель ключей пользователя (аналог KeyRingService)."""

    def __init__(self, db: Database) -> None:
        self._db = db
        # UserKeyStore используется как потокобезопасный кэш user_id -> user_key;
        # RSA-поля не нужны (никакой передачи ключа по сети нет).
        self._store = UserKeyStore(private_key_pem="", public_key_pem="")
        self._lock = threading.RLock()
        # «Висящие» ключи регистрации до привязки к user_id.
        self._pending: dict[str, str] = {}

    # -- регистрация --------------------------------------------------------

    def prepare_register(self, password: str) -> tuple[str, str]:
        """Сгенерировать user_key и вернуть (pending_token, key_cipher)."""
        user_key = crypto.generate_user_key()
        token = secrets.token_urlsafe(24)
        with self._lock:
            self._pending[token] = user_key
        return token, crypto.wrap_user_key(user_key, password)

    def bind_user(self, pending_token: str, user_id: int) -> None:
        """Перенести подготовленный при регистрации ключ на user_id."""
        with self._lock:
            user_key = self._pending.pop(pending_token, None)
            if not user_key:
                raise UserKeyError("неизвестный токен генерации ключа")
            self._store.set(int(user_id), user_key)

    # -- вход / выход -------------------------------------------------------

    def unlock(self, user_id: int, key_cipher: str, password: str) -> None:
        """Развернуть user_key из key_cipher паролем и запомнить в памяти."""
        if not key_cipher:
            raise UserKeyError("У пользователя нет ключа шифрования")
        try:
            user_key = crypto.unwrap_user_key(key_cipher, password)
        except Exception as exc:  # noqa: BLE001 - неверный пароль / повреждённый шифр
            raise UserKeyError("Не удалось развернуть ключ пользователя") from exc
        with self._lock:
            self._store.set(int(user_id), user_key)

    def has_key(self, user_id: int) -> bool:
        return bool(self._store.get(int(user_id)))

    def drop(self, user_id: int) -> None:
        """Забыть ключ пользователя (выход, удаление аккаунта)."""
        with self._lock:
            self._store.drop(int(user_id))

    # -- пароли аккаунтов ---------------------------------------------------

    def _require_key(self, user_id: int) -> str:
        user_key = self._store.get(int(user_id))
        if not user_key:
            raise UserKeyError("нет актуального ключа пользователя — войдите заново")
        return user_key

    def encrypt_account_password(self, user_id: int, plain: str) -> str:
        return crypto.encrypt_account_password(plain, self._require_key(user_id))

    def decrypt_cipher(self, user_id: int, cipher_b64: str) -> str:
        if not cipher_b64:
            return ""
        return crypto.decrypt_account_password(cipher_b64, self._require_key(user_id))

    def decrypt_account_password(self, user_id: int, account_id: int) -> str:
        """Расшифровать пароль аккаунта пользователя (ключ не выдаётся)."""
        user_key = self._require_key(user_id)
        account = self._db.repos.accounts.get(int(account_id), int(user_id))
        if account is None:
            raise UserKeyError(f"аккаунт не найден: {account_id}")
        if not account.password_cipher:
            return ""
        return crypto.decrypt_account_password(account.password_cipher, user_key)

    # -- смена / сброс пароля ----------------------------------------------

    def rewrap_from_old(
        self,
        user_id: int,
        old_key_cipher: str,
        old_password: str,
        new_password: str,
    ) -> str:
        """Смена пароля: развернуть ключ старым паролем, обернуть новым."""
        try:
            user_key = crypto.unwrap_user_key(old_key_cipher, old_password)
        except Exception as exc:  # noqa: BLE001
            raise UserKeyError("Не удалось развернуть ключ пользователя") from exc
        with self._lock:
            self._store.set(int(user_id), user_key)
        return crypto.wrap_user_key(user_key, new_password)

    def reset_key(self, user_id: int, new_password: str) -> str:
        """Сброс пароля: новый ключ + перешифровка паролей аккаунтов.

        Старый ключ (если он ещё в памяти) используется для расшифровки
        паролей аккаунтов; иначе пароли аккаунтов придётся ввести заново.
        """
        new_user_key = crypto.generate_user_key()
        with self._lock:
            old_user_key = self._store.get(int(user_id))
        if old_user_key:
            self._reencrypt_passwords(int(user_id), old_user_key, new_user_key)
        with self._lock:
            self._store.set(int(user_id), new_user_key)
        return crypto.wrap_user_key(new_user_key, new_password)

    def _reencrypt_passwords(self, user_id: int, old_key: str, new_key: str) -> int:
        """Перешифровать пароли всех аккаунтов пользователя новым ключом."""
        accounts = self._db.repos.accounts.list(user_id)
        reencrypted = 0
        with self._db.session() as session:
            for account in accounts:
                if not account.password_cipher:
                    continue
                try:
                    plain = crypto.decrypt_account_password(
                        account.password_cipher, old_key
                    )
                except Exception:  # noqa: BLE001
                    continue
                db_account = session.get(Account, account.id)
                if db_account is None:
                    continue
                db_account.password_cipher = crypto.encrypt_account_password(
                    plain, new_key
                )
                reencrypted += 1
        return reencrypted
