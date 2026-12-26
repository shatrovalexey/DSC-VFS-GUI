"""p4a-рецепт для dsc-vfs-core (приватный git-репозиторий ядра).

Используется buildozer/python-for-android при сборке Android-APK.
Репозиторий ядра приватный: на машине сборки должны быть настроены
git-credentials или deploy-key (SSH/HTTPS) для github.com/shatrovalexey.

Рецепт не проверялся сборкой APK в среде разработки (нет Android SDK/NDK
и JDK); при необходимости поправьте `url`/`version` под нужную ревизию ядра.
"""

from __future__ import annotations

from pythonforandroid.recipe import PythonRecipe


class DscVfsCoreRecipe(PythonRecipe):
    """Установка dsc-vfs-core из git в site-packages целевого Python."""

    version = "0.1.0"
    url = "git+ssh://git@github.com/shatrovalexey/DSC-VFS-Core.git"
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
