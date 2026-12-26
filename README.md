# DSC-VFS GUI

Нативное GUI для децентрализованного хранилища DSC-VFS поверх ядра
[`dsc-vfs-core`](https://github.com/shatrovalexey/DSC-VFS-Core): два клиента
на общем сервисном слое — **desktop (PySide6)** и **mobile (Kivy)**.
Веб-интерфейс не используется: оба приложения вызывают ядро напрямую
(репозитории, `auth`, `StorageManager`, драйверы хранилищ).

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

## Запуск

В `.venv` проекта уже установлены PySide6, Kivy, pytest, ruff и ядро
`dsc-vfs-core` (из `git+ssh://git@github.com/shatrovalexey/DSC-VFS-Core.git`).
Переустановка пакета: `.venv/bin/pip install -e ".[desktop,mobile,dev]"`
(для ядра из git+ssh нужен доступ к репозиторию; локально можно
`.venv/bin/pip install -e ../DSC-VFS-Core`).

### Desktop

```bash
.venv/bin/python -m dsc_vfs_gui.desktop
# автономный профиль на SQLite:
.venv/bin/python -m dsc_vfs_gui.desktop --home /tmp/dsc-profile --sqlite
# проверить запуск окна и выйти:
QT_QPA_PLATFORM=offscreen .venv/bin/python -m dsc_vfs_gui.desktop --home /tmp/dsc-profile --sqlite --smoke-test
```

Аргументы: `--home`, `--sqlite`, `--db-mode postgres|sqlite`,
`--smoke-test`. Пакет установлен в `.venv` в editable-режиме, поэтому
доступны команды `.venv/bin/dsc-vfs-gui`, `.venv/bin/dsc-vfs-gui-desktop`,
`.venv/bin/dsc-vfs-gui-mobile` (после переустановки окружения:
`.venv/bin/pip install --no-deps -e .`).

### Mobile (Kivy)

На Linux-десктопе тот же код можно запустить для проверки вёрстки:

```bash
.venv/bin/python -m dsc_vfs_gui.mobile
DSC_VFS_MOBILE_WINDOW=1 .venv/bin/python -m dsc_vfs_gui.mobile   # окно 400×780
```

### Сборка Android (проверено на эмуляторе Android 13 x86_64)

В репозитории есть `main.py` (точка входа buildozer), `buildozer.spec` и
локальные p4a-рецепты в `p4a-recipes/` (`dsc_vfs_core`, `bcrypt`,
`pydantic-core`, `pynacl`, `libsodium`, `sqlalchemy`). Для сборки нужны
Android SDK/NDK 25c (`ndk;25.2.9519653`), JDK 17+ (проверено на OpenJDK 21),
`buildozer 1.6.0`/`cython`, Rust (`rustup`) с целями
`aarch64-linux-android` и `x86_64-linux-android`, а также SSH-доступ к
приватному репозиторию ядра (`git@ssh.github.com:443`).

Локальные пути этой машины (не входят в git): SDK/NDK/AVD/Gradle и
артефакты — `/mnt/disk4/dsc-android/`, переменные окружения —
`source /home/tishaishii/android-env.sh`, venv —
`source /home/tishaishii/android-venv/bin/activate`.

Из-за особенностей p4a 2026.05.09 на чистом клоне перед сборкой примените
`p4a-patches/0001-p4a-local-fixes.patch` к `python-for-android`
(копирование `libpython3.so` в libs и пересоздание venv для каждого ABI).
Затем:

```bash
source /home/tishaishii/android-env.sh
source /home/tishaishii/android-venv/bin/activate
buildozer android debug
```

Результат: `bin/dscvfsgui-0.1.0-arm64-v8a_x86_64-debug.apk`.
Для эмулятора Android 33 (`x86_64`):

```bash
source /home/tishaishii/android-env.sh
echo no | avdmanager create avd --force -n dsc33 \
  -k "system-images;android-33;default;x86_64" -d pixel_5
emulator -avd dsc33 -no-window -gpu swiftshader_indirect \
  -memory 1536 -cores 2 -no-audio -no-boot-anim &
adb -s emulator-5554 wait-for-device
adb -s emulator-5554 install -r bin/dscvfsgui-0.1.0-arm64-v8a_x86_64-debug.apk
adb -s emulator-5554 shell am start -n \
  org.dscvfs.dscvfsgui/org.kivy.android.PythonActivity
```

Проверено на эмуляторе Android 13 (`x86_64`):
- APK устанавливается и запускается; пройдены регистрация, подтверждение
  e-mail кодом из журнала приложения и вход;
- WebDAV-аккаунт `10.0.2.2:8080` создан; файл `test-upload.bin`
  (120 000 байт) загружен и скачан с совпадением SHA-256;
- SAF-выбор проверен через системный диалог: выбран файл
  `Download/test-upload.bin` и папка `Download/saf-dir` с `dir-file.txt`,
  оба файла загружены.

## Тесты и проверки

```bash
# все тесты GUI (сервис + desktop UI + mobile smoke): 21 passed
.venv/bin/python -m pytest -q

# линтер: All checks passed!
.venv/bin/ruff check src tests scripts

# полный прогон desktop-страниц и скриншоты
QT_QPA_PLATFORM=offscreen .venv/bin/python scripts/smoke_desktop.py

# прогон mobile-приложения (нужен графический дисплей/SDL2)
KIVY_NO_ARGS=1 .venv/bin/python scripts/smoke_mobile.py

# тесты ядра в .venv (после переустановки dsc-vfs-core из git+ssh): 54 passed, 1 skipped
cd ../DSC-VFS-Core && ../DSC-VFS-GUI/.venv/bin/python -m pytest -q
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
  поля открываются, но текст не вводится); WebDAV-сценарий и создание
  аккаунта проверены запуском Python-сценария внутри процесса приложения.
  Работа Kivy-приложения на Linux-десктопе (400×780 и 800×600) проверена:
  вход, вкладки, списки, попапы, настройки, статус; на Android 11+ выбор
  файлов/папок идёт через SAF (`ACTION_OPEN_DOCUMENT` /
  `ACTION_OPEN_DOCUMENT_TREE`), на десктопе — через `FileChooserListView`.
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
- `dsc-vfs-core` в `.venv` переустановлен из `git+ssh` (актуальный HEAD);
  тесты ядра в этом окружении: 54 passed, 1 skipped; тесты GUI: 21 passed.
- P2-доработки: консольные команды `dsc-vfs-gui*` установлены и проверены
  (`--help`, offscreen `--smoke-test`); SAF на Android реализован и проверен
  на эмуляторе. Отмена загрузок и каскад `User.upload_tasks` в ядре остаются
  отложенными по причинам выше.
