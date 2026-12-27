# Децентрализованное невидимое хранилище

GUI для децентрализованного хранилища DSC-VFS - desktop (PySide6) и mobile (Kivy).

Документация: [docs/README.md](docs/README.md).

## Основное назначение

Файл делится на части; каждая часть шифруется своим ключом и размещается на произвольном аккаунте; при скачивании части качаются параллельно и собираются по порядку.

## Скачать готовые сборки

Версия **0.1.0** (файлы также лежат в каталоге [`releases/v0.1.0/`](releases/v0.1.0)):

| Платформа | Ссылка для скачивания | Размер |
| --- | --- | ---: |
| Windows x64 | [DSC-VFS-GUI-0.1.0-windows-x64.zip](https://github.com/shatrovalexey/DSC-VFS-GUI/raw/main/releases/v0.1.0/DSC-VFS-GUI-0.1.0-windows-x64.zip) | ~58 МБ |
| Linux x86_64 | [DSC-VFS-GUI-0.1.0-linux-x86_64.tar.gz](https://github.com/shatrovalexey/DSC-VFS-GUI/raw/main/releases/v0.1.0/DSC-VFS-GUI-0.1.0-linux-x86_64.tar.gz) | ~94 МБ |
| Android (arm64-v8a, x86_64) | [DSC-VFS-GUI-0.1.0-android-release-arm64-v8a-x86_64.apk](https://github.com/shatrovalexey/DSC-VFS-GUI/raw/main/releases/v0.1.0/DSC-VFS-GUI-0.1.0-android-release-arm64-v8a-x86_64.apk) | ~70 МБ |

- **Windows:** распакуйте архив и запустите `DSC-VFS-GUI.exe` (Windows 10/11 x64).
- **Linux:** распакуйте архив и запустите `DSC-VFS-GUI/DSC-VFS-GUI`; для запуска
  нужны стандартные библиотеки графического окружения X11/Wayland.
- **Android:** подписанный release APK, установите на устройство или эмулятор
  (разрешите установку из неизвестных источников); поддерживаются `arm64-v8a`
  и `x86_64`.

Контрольные суммы: [SHA256SUMS.txt](https://github.com/shatrovalexey/DSC-VFS-GUI/raw/main/releases/v0.1.0/SHA256SUMS.txt).

## Скриншоты

Desktop (PySide6, offscreen-рендер):

| Вход | Файлы |
| --- | --- |
| ![Вход](docs/screenshots/desktop-login.png) | ![Файлы](docs/screenshots/desktop-files.png) |
| ![Папки](docs/screenshots/desktop-folders.png) | ![Хранилища](docs/screenshots/desktop-accounts.png) |
| ![Статус](docs/screenshots/desktop-status.png) | ![Диалог аккаунта](docs/screenshots/desktop-account-dialog.png) |

Mobile (Kivy, окно 400×780):

| Вход | Файлы |
| --- | --- |
| ![Вход](docs/screenshots/mobile-login.png) | ![Файлы](docs/screenshots/mobile-files.png) |
| ![Папки](docs/screenshots/mobile-folders.png) | ![Хранилища](docs/screenshots/mobile-accounts.png) |
| ![Статус](docs/screenshots/mobile-status.png) | ![Попап аккаунта](docs/screenshots/mobile-account-popup.png) |

Скриншоты сделаны скриптами `scripts/smoke_desktop.py` и
`scripts/smoke_mobile.py` на демо-профиле с локальным подставным драйвером
хранилища (без сетевых обращений).

## Возможности (MVP)

- **Аутентификация:** регистрация по e-mail с кодом подтверждения; вход;
  2FA-код в режиме `prod` (в `dev` — без 2FA); смена пароля; восстановление
  пароля (случайный пароль от ядра); принудительная смена после
  восстановления; удаление аккаунта с уничтожением файлов.
- **Хранилища:** список аккаунтов (FTP, FTPS, SFTP, IMAP, WebDAV, S3, VK,
  SMB), добавление/редактирование/удаление, проверка подключения через
  фабрику драйверов (`build_driver(...).prepare()`), перенос частей при
  удалении аккаунта и уничтожение файлов, если аккаунт последний.
- **Файлы:** загрузка одного/нескольких файлов и папки (с сохранением
  структуры путей), прогресс, список с фильтром по папке, скачивание
  потоково через `StorageManager.fetch_parts_stream`, удаление, изменение
  уровня репликации `low`/`medium`/`high`.
- **Папки:** дерево, создание (в корне или вложенную), переименование,
  перемещение (в сервисе/desktop), удаление с переносом файлов в корень.
- **Статус:** состояние БД, тип БД, профиль, `app_env`, SMTP, размер части,
  число аккаунтов/файлов, объём, загружен ли ключ, состояние worker,
  активные загрузки, версия.
- **Настройки:** desktop — диалог настроек (PostgreSQL/SQLite, SMTP,
  `app_env`, размер части); mobile — экран настроек (SQLite, SMTP,
  `app_env`, размер части). При недоступной БД desktop при старте сразу
  открывает диалог настройки подключения.

## Архитектура

```
PySide6 desktop ─┐
                 ├─▶ VfsService (service.py) ─▶ dsc-vfs-core
Kivy mobile ─────┘   │  (единый фасад)
                     ├─ LocalKeyService (user_key только в памяти)
                     ├─ Database (PostgreSQL или SQLite)
                     └─ StorageManager → драйверы хранилищ
```

- `src/dsc_vfs_gui/service.py` — `VfsService`: все операции через ядро,
  преобразование ошибок в `GuiError`, прогресс-колбэки, проверка подключения
  аккаунта, управление кэшем драйверов и worker-процессом.
- `src/dsc_vfs_gui/keys.py` — `LocalKeyService` (локальный режим без
  key-ring-процесса): генерация `user_key`, оборачивание паролем
  (`crypto.wrap_user_key`), разворачивание при входе, шифрование/расшифровка
  паролей аккаунтов, перешифровка при смене/сбросе пароля.
- `src/dsc_vfs_gui/config.py` — профиль (`settings.json` ядра + `gui.json`
  без секретов), пути, маскирование URL БД, атомарное сохранение настроек.
- `src/dsc_vfs_gui/models.py`, `errors.py` — снимки моделей для UI и ошибки.
- `src/dsc_vfs_gui/desktop/` — PySide6: `app.py` (точка входа, разбор
  аргументов), `main_window.py`, `pages.py`, `dialogs.py`, `tasks.py`
  (фоновые задачи `QThreadPool` + доставка сигналов в UI-поток), `style.py`.
- `src/dsc_vfs_gui/mobile/` — Kivy: `app.py`, `widgets.py`, `saf.py`
  (выбор файлов/папок через Android SAF), `dscvfs.kv`, `__main__.py`
  (единый код для desktop-проверки и Android-сборки).
- `tests/` — сквозные тесты сервиса (SQLite + подставной драйвер), UI-тесты
  desktop (offscreen), smoke-тест mobile.
- `scripts/smoke_desktop.py`, `scripts/smoke_mobile.py` — демо-прогон и
  скриншоты.
- `main.py`, `buildozer.spec`, `p4a-recipes/`, `p4a-patches/` — сборка
  Android-APK (рецепты зависимостей и патчи python-for-android).

## Безопасность и секреты

- `user_key` генерируется на устройстве пользователя при регистрации и
  хранится только в памяти процесса GUI. В БД лежит `users.key_cipher` —
  ключ, обёрнутый паролем пользователя (AES-256-GCM средствами ядра).
- Пароли аккаунтов хранилищ шифруются `user_key`; при смене/сбросе пароля
  перешифровываются, если старый ключ ещё в памяти.
- Ключи частей файлов шифруются серверным `master_key` (как в ядре);
  `master_key` генерируется при первом запуске в `settings.json` профиля
  (права файла `0600`), в репозиторий и бандл не попадает.
- `gui.json` содержит только режим БД и последний e-mail/папку — без
  секретов. В исходниках и мобильном бандле нет паролей БД/SMTP/ключей;
  при первом запуске desktop пароль PostgreSQL и SMTP вводятся
  пользователем в диалоге настроек.
- В мобильном приложении используется локальная SQLite-БД: на телефон не
  устанавливаются и не вводятся учётные данные PostgreSQL.

## Режимы БД и профиль

- **Desktop:** по умолчанию PostgreSQL (как требует ядро). Можно выбрать
  SQLite-режим (`--sqlite` или в диалоге настроек) для автономного запуска.
  Если PostgreSQL недоступен, при старте открывается диалог настройки.
- **Mobile:** SQLite-файл в приватном каталоге приложения
  (`ANDROID_PRIVATE` на Android; `DSC_VFS_GUI_HOME` или
  `~/.config/dsc-vfs-gui` на Linux). Прямое подключение мобильного клиента
  к PostgreSQL не используется.
- Профиль по умолчанию: `~/.config/dsc-vfs-gui` (Linux),
  `%APPDATA%/DSC-VFS-GUI` (Windows), `~/Library/Application Support/DSC-VFS-GUI`
  (macOS), `DSC_VFS_GUI_HOME/...` — переопределяется переменной
  `DSC_VFS_GUI_HOME`; `DSC_VFS_CONFIG` задаёт путь к `settings.json`;
  `DSC_VFS_DB_URL` — явный SQLAlchemy URL.
- Почта: без настроенного SMTP коды подтверждения e-mail пишутся в журнал
  (desktop показывает путь к логу, в mobile на экране подтверждения есть
  кнопка «Показать журнал»). В `prod` без SMTP вход по 2FA невозможен —
  используйте `dev`-режим или настройте SMTP.

## Установка и запуск

### Требования

- Python **3.11+**, Git;
- доступ к репозиторию ядра `DSC-VFS-Core`: в `pyproject.toml` зависимость
  указана как `git+ssh://git@github.com/shatrovalexey/DSC-VFS-Core.git`;
  нужен настроенный SSH-доступ к GitHub либо замена зависимости на доступный
  URL/локальную копию ядра;
- для desktop — графическое окружение с поддержкой Qt (PySide6);
- для mobile на Linux — окружение с SDL2.

### Установка из исходников

```bash
git clone https://github.com/shatrovalexey/DSC-VFS-GUI.git
cd DSC-VFS-GUI
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install -U pip
pip install -e ".[desktop,mobile,dev]"
```

Если репозиторий ядра уже скачан рядом, его можно установить локально:

```bash
pip install -e ../DSC-VFS-Core
```

При этом убедитесь, что строка зависимости `dsc-vfs-core` в `pyproject.toml`
указывает на доступный вам источник, иначе pip попытается обратиться к
git-репозиторию по SSH.

После установки доступны команды `dsc-vfs-gui`, `dsc-vfs-gui-desktop`,
`dsc-vfs-gui-mobile`, а также запуск через модули
`python -m dsc_vfs_gui.desktop` и `python -m dsc_vfs_gui.mobile`.

### Desktop

```bash
python -m dsc_vfs_gui.desktop
# автономный профиль на SQLite:
python -m dsc_vfs_gui.desktop --home /tmp/dsc-profile --sqlite
# проверить запуск окна и выйти:
QT_QPA_PLATFORM=offscreen python -m dsc_vfs_gui.desktop \
  --home /tmp/dsc-profile --sqlite --smoke-test
```

Аргументы: `--home`, `--sqlite`, `--db-mode postgres|sqlite`,
`--smoke-test`.

### Mobile (Kivy)

На Linux-десктопе тот же код можно запустить для проверки вёрстки:

```bash
python -m dsc_vfs_gui.mobile
DSC_VFS_MOBILE_WINDOW=1 python -m dsc_vfs_gui.mobile   # окно 400×780
```

### Сборка Android

В репозитории есть `main.py` (точка входа buildozer), `buildozer.spec` и
локальные p4a-рецепты в `p4a-recipes/` (`dsc_vfs_core`, `bcrypt`,
`pydantic-core`, `pynacl`, `libsodium`, `sqlalchemy`).

Для сборки нужны:

- Linux/macOS (сборка проверялась на Linux);
- JDK 17+ (проверено на OpenJDK 21);
- Android SDK: platform `android-33`, build-tools `33.0.2`, platform-tools,
  emulator и NDK 25c (`ndk;25.2.9519653`); в `buildozer.spec` указан
  `android.ndk = 25b` — при использовании NDK 25c задайте путь в
  `android.ndk_path` или измените значение на `25c`;
- Python-окружение для сборки с `buildozer==1.6.0` и `cython==0.29.37`;
- Rust (`rustup`) с целями `aarch64-linux-android` и `x86_64-linux-android`;
- SSH-доступ к репозиторию ядра `DSC-VFS-Core`;
- системные зависимости buildozer/python-for-android (git, zip/unzip, cmake,
  autoconf, libtool, pkg-config, patch и т. п.).

Установите JDK 17+ и Android SDK/NDK. `adb`, `sdkmanager` и `avdmanager`
ищутся в `PATH`; для `buildozer` пути к SDK/NDK задаются в `buildozer.spec`
ключами `android.sdk_path` и `android.ndk_path` (раскомментируйте их и
подставьте свои пути) либо `buildozer` сам скачает SDK/NDK в
`~/.buildozer/android/platform`. Пример для Linux:

```bash
export JAVA_HOME="$HOME/.jdks/temurin-21"
export ANDROID_HOME="$HOME/Android/Sdk"
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$HOME/.cargo/bin:$PATH"
```

Подготовьте Rust-цели и отдельное окружение buildozer:

```bash
rustup target add aarch64-linux-android x86_64-linux-android
python3 -m venv .venv-build
source .venv-build/bin/activate
pip install "buildozer==1.6.0" "cython==0.29.37"
```

Из-за особенностей python-for-android 2026.05.09 перед сборкой нужно
применить патч `p4a-patches/0001-p4a-local-fixes.patch` к checkout-у
`python-for-android` (копирование `libpython3.so` в libs и пересоздание
venv для каждого ABI). Первый запуск buildozer создаёт этот checkout в
`.buildozer/android/platform/python-for-android`:

```bash
buildozer android debug   # первый запуск создаст checkout python-for-android
cd .buildozer/android/platform/python-for-android
git apply ../../../../p4a-patches/0001-p4a-local-fixes.patch
cd -
```

Для подписанного release APK задайте параметры release-keystore и выполните
сборку (в `buildozer.spec` уже указано `android.release_artifact = apk`):

```bash
export P4A_RELEASE_KEYSTORE=/path/to/release.keystore
export P4A_RELEASE_KEYALIAS=release
export P4A_RELEASE_KEYSTORE_PASSWD=...
export P4A_RELEASE_KEYALIAS_PASSWD=...
buildozer android release
```

Результат сборки:

```
bin/dscvfsgui-0.1.0-arm64-v8a_x86_64-release.apk
```

Отладочная сборка: `buildozer android debug` →
`bin/dscvfsgui-0.1.0-arm64-v8a_x86_64-debug.apk`.

Если release-сборка зависает на задаче Gradle `lintVitalAnalyzeRelease`,
отключите lint в сгенерированном `build.gradle` dist-а
(`android { lint { checkReleaseBuilds false; abortOnError false } }`) и
повторите сборку.

Установка на устройство или эмулятор:

```bash
adb install -r bin/dscvfsgui-0.1.0-arm64-v8a_x86_64-release.apk
adb shell am start -n org.dscvfs.dscvfsgui/org.kivy.android.PythonActivity
```

Для эмулятора Android 13 (`x86_64`) можно создать AVD и запустить его так:

```bash
sdkmanager "system-images;android-33;default;x86_64"
echo no | avdmanager create avd --force -n dsc33 \
  -k "system-images;android-33;default;x86_64" -d pixel_5
emulator -avd dsc33 -no-window -gpu swiftshader_indirect \
  -memory 1536 -cores 2 -no-audio -no-boot-anim &
adb wait-for-device
```

Если подключено несколько устройств, добавляйте к командам `adb` флаг
`-s <serial>`.

На эмуляторе Android 13 (`x86_64`) проверена работа приложения (debug-сборка,
совпадающая по коду с release): установка и запуск, регистрация,
подтверждение e-mail, вход, WebDAV-загрузка/скачивание файла с совпадением
SHA-256, SAF-выбор файла и папки. Release APK подписан и проверен
`apksigner` и `zipalign`. На реальных ARM-устройствах сборка пока не
проверялась.

## Тесты и проверки

Активируйте окружение проекта (`source .venv/bin/activate`, в Windows —
`.venv\Scripts\activate`), затем:

```bash
# все тесты GUI (сервис + desktop UI + mobile smoke)
python -m pytest -q

# линтер
ruff check src tests scripts

# полный прогон desktop-страниц и скриншоты
QT_QPA_PLATFORM=offscreen python scripts/smoke_desktop.py

# прогон mobile-приложения (нужен графический дисплей/SDL2)
KIVY_NO_ARGS=1 python scripts/smoke_mobile.py
```

Тесты ядра запускаются в отдельном репозитории `DSC-VFS-Core` (если он
расположен рядом с этим проектом):

```bash
cd ../DSC-VFS-Core && python -m pytest -q
```

- `tests/test_service.py` — 18 тестов: регистрация/верификация, 2FA,
  смена/сброс пароля, удаление аккаунта, CRUD аккаунтов и проверка
  подключения, загрузка/скачивание/удаление файлов, папки, репликация,
  перенос/уничтожение частей при удалении аккаунта, статус, reconfigure.
- `tests/test_desktop_ui.py` — 2 offscreen UI-теста: вход через экран входа
  и заполнение страниц данными + диалог аккаунта.
- `tests/test_mobile_smoke.py` — запуск `scripts/smoke_mobile.py` в отдельном
  процессе (пропускается без графического дисплея).

## Ограничения и что осталось

- **Android проверен на эмуляторе Android 13 (x86_64)**: запуск,
  регистрация/подтверждение e-mail, вход, WebDAV-хранилище и
  загрузка/скачивание файла, а также SAF-выбор файлов и папок. На реальном
  ARM-устройстве APK не проверялся. Автоматизированный ввод в диалог
  аккаунта через `adb` в Kivy `Popup` на эмуляторе не сработал (диалог и
  поля открываются, но текст не вводится); это ограничение автоматизации
  эмулятора, а не логики приложения. Работа Kivy-приложения на
  Linux-десктопе (400×780 и 800×600) проверена: вход, вкладки, списки,
  попапы, настройки, статус; на Android 11+ выбор файлов/папок идёт через
  SAF (`ACTION_OPEN_DOCUMENT` / `ACTION_OPEN_DOCUMENT_TREE`), на десктопе —
  через `FileChooserListView`.
- **Linux-сборка** проверена offscreen smoke-тестом; **Windows-сборка**
  собрана через PyInstaller, её запуск на реальной Windows не проверялся.
- Мобильный клиент работает с локальной **SQLite**-БД (не PostgreSQL) и
  локальным in-process сервисом ключей, без изолированного key-ring-процесса.
- В `prod` без SMTP вход по 2FA невозможен; коды подтверждения без SMTP
  доступны только в журнале приложения.
- Пустые файлы ядром не поддерживаются (`store_stream` не создаёт частей) —
  GUI отклоняет их с понятной ошибкой.
- Отмена длительной загрузки/скачивания не реализована (API
  `StorageManager` не поддерживает отмену; для полноценной отмены нужны
  изменения ядра); закрытие окна при активной операции запрашивает
  подтверждение.
- Вне MVP: публичные ссылки, WebDAV/mTLS, админ-панель, смена типа
  драйвера у существующего аккаунта, поиск/пагинация, фоновая загрузка в
  мобильной ОС. В desktop реализованы не все runtime-настройки ядра (только
  БД, SMTP, `app_env`, размер части).
- Найденный нюанс ядра: у связи `User.upload_tasks` нет каскада, поэтому
  `auth.delete_account` при наличии задач падает на `NOT NULL user_id`.
  GUI обходит это удалением задач загрузок перед удалением пользователя
  (`service.delete_account`); ядро не изменялось.
- Для установки из исходников и сборки Android-APK необходим доступ к
  репозиторию ядра `DSC-VFS-Core` (см. раздел «Установка и запуск»).
- P2-доработки: консольные команды `dsc-vfs-gui*` установлены и проверены
  (`--help`, offscreen `--smoke-test`); SAF на Android реализован и проверен
  на эмуляторе. Отмена загрузок и каскад `User.upload_tasks` в ядре остаются
  отложенными по причинам выше.

## Лицензия

ПО «Децентрализованное невидимое хранилище» (все версии) распространяется
по лицензии **Free for personal use / Commercial license required**:

- бесплатно для личного, некоммерческого, образовательного и домашнего
  использования;
- коммерческое использование требует отдельного письменного лицензионного
  договора с правообладателем;
- правообладатель: Шатров Алексей Сергеевич, контакт:
  [mail@ashatrov.ru](mailto:mail@ashatrov.ru).

Полный текст лицензии: [LICENSE.pdf](https://github.com/shatrovalexey/DSC-VFS-Solvent-v2/blob/main/LICENSE.pdf)
(копия в репозитории: [LICENSE.pdf](LICENSE.pdf)).
