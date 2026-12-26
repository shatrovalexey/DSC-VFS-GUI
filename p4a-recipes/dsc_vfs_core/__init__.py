"""p4a-рецепт для dsc-vfs-core (приватный git-репозиторий ядра).

Используется buildozer/python-for-android при сборке Android-APK.
Репозиторий ядра приватный: на машине сборки должны быть настроены
git-credentials или deploy-key (SSH/HTTPS) для github.com/shatrovalexey.
Используется SSH через порт 443 (ssh.github.com), если порт 22 недоступен.

Рецепт проверен сборкой APK и запуском на эмуляторе Android 13 (x86_64).
"""

from __future__ import annotations

from pythonforandroid.recipe import PythonRecipe


class DscVfsCoreRecipe(PythonRecipe):
    """Установка dsc-vfs-core из git в site-packages целевого Python."""

    version = "7ec04b5635f8b6c449f9a807de372b88bdccf7fc"
    url = "git+ssh://git@ssh.github.com:443/shatrovalexey/DSC-VFS-Core.git"
    site_packages_name = "dsc_vfs_core"
    # Ядро — чистый Python (SQLAlchemy/pydantic/крипто); системные библиотеки
    # и psycopg на мобильном не нужны (используется SQLite).
    depends = [
        "setuptools",
        "sqlalchemy",
        "pydantic",
        "pycryptodome",
        "argon2-cffi",
        "paramiko",
        "smbprotocol",
        "cryptography",
    ]
    call_hostpython_via_targetpython = False


recipe = DscVfsCoreRecipe()
