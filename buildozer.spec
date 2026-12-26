[app]
# Название и идентификатор приложения.
title = DSC-VFS
package.name = dscvfsgui
package.domain = org.dscvfs

# Исходники проекта (корень репозитория; main.py — точка входа buildozer).
source.dir = .
source.include_exts = py,kv,png,jpg,jpeg,json,md,txt
source.exclude_dirs = tests,docs,scripts,.venv,venv,.git,__pycache__,build,dist,.pytest_cache,.ruff_cache,releases,.buildozer,bin

version = 0.1.0

# Зависимости Python. dsc_vfs_core собирается локальным p4a-рецептом из
# приватного репозитория ядра (нужен доступ к нему на машине сборки).
requirements = python3,kivy==2.3.2,sqlalchemy==2.0.59,pydantic==2.14.4,pydantic-core==2.50.5,bcrypt==5.1.0,pynacl==1.6.2,pycryptodome>=3.20,argon2-cffi>=23.1,paramiko>=3.4,smbprotocol>=1.13,cryptography>=42.0,certifi,dsc_vfs_core
p4a.local_recipes = ./p4a-recipes

orientation = portrait
fullscreen = 0

# Разрешения: сеть до внешних хранилищ (FTP/SFTP/WebDAV/S3/IMAP/SMB/VK),
# доступ к файлам устройства для выбора/сохранения файлов.
android.permissions = INTERNET,ACCESS_NETWORK_STATE,READ_EXTERNAL_STORAGE,WRITE_EXTERNAL_STORAGE,READ_MEDIA_IMAGES,READ_MEDIA_VIDEO

android.api = 33
android.minapi = 24
android.ndk = 25b
android.ndk_api = 24
android.archs = arm64-v8a, x86_64
android.accept_sdk_license = True
android.release_artifact = apk
# Пути к Android SDK/NDK можно задать переменными окружения ANDROIDSDK и
# ANDROIDNDK, а при необходимости раскомментировать ключи ниже.
# android.sdk_path = /path/to/android-sdk
# android.ndk_path = /path/to/android-sdk/ndk/25.2.9519653

# Манифест/иконки можно добавить позже; сейчас используются дефолтные p4a.

[buildozer]
log_level = 2
warn_on_root = 1
