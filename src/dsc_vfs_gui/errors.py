"""Ошибки прикладного слоя GUI.

Сервисный слой переводит исключения ядра (`AuthError`, `StorageError`,
`UserKeyError`, `ValueError`) в единое `GuiError` с понятным пользователю
текстом. Интерфейс показывает `str(exc)` и не зависит от типов ядра.
"""

from __future__ import annotations

from dsc_vfs_core.keyring import UserKeyError
from dsc_vfs_core.storage.base import StorageError


class GuiError(RuntimeError):
    """Ошибка, которую можно показать пользователю как есть."""


def friendly_error(exc: BaseException) -> str:
    """Преобразовать исключение в текст для пользователя (без трассировок)."""
    if isinstance(exc, GuiError):
        return str(exc)
    if isinstance(exc, StorageError):
        return f"Ошибка хранилища: {exc}"
    if isinstance(exc, UserKeyError):
        return f"Ошибка ключа пользователя: {exc}"
    text = str(exc).strip()
    return text or exc.__class__.__name__
