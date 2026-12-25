"""Сквозные тесты прикладного сервиса GUI поверх ядра (SQLite + FakeDriver)."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import STORE, make_file, register_user

from dsc_vfs_gui.models import AccountInput
from dsc_vfs_gui.service import VfsService

EMAIL = "user@example.com"
PASSWORD = "secret-pass-123"


def _setup_user(service: VfsService, codes):
    user = register_user(service, codes, EMAIL, PASSWORD)
    assert user.username == EMAIL
    assert service.is_authenticated
    return user


def _add_account(service: VfsService, host: str = "storage1.local", **over) -> int:
    payload = AccountInput(
        driver="ftp",
        label=over.pop("label", f"acc-{host}"),
        host=host,
        port=21,
        login="ftpuser",
        password=over.pop("password", "ftp-pass"),
        path="/vfs",
        enabled=over.pop("enabled", True),
        timeout_connect=over.pop("timeout_connect", 0),
        timeout_op=over.pop("timeout_op", 0),
    )
    acc = service.create_account(payload, verify=True)
    return acc.id


# ---------------------------------------------------------------------------
# Аутентификация
# ---------------------------------------------------------------------------


def test_register_verify_login_dev(make_service, captured_codes):
    """Регистрация → подтверждение кода → вход в dev-режиме."""
    svc = make_service(app_env="dev")
    user = _setup_user(svc, captured_codes)
    assert user.email_confirmed
    svc.logout()
    assert not svc.is_authenticated
    outcome = svc.login(EMAIL, PASSWORD)
    assert not outcome.two_factor_required
    assert outcome.user and outcome.user.username == EMAIL
    assert svc.is_authenticated


def test_login_wrong_password(make_service, captured_codes):
    svc = make_service(app_env="dev")
    _setup_user(svc, captured_codes)
    svc.logout()
    with pytest.raises(Exception) as excinfo:
        svc.login(EMAIL, "wrong-password")
    assert "Неверный e-mail или пароль" in str(excinfo.value)


def test_login_2fa_flow(make_service, captured_codes):
    """prod-режим: первый шаг возвращает challenge, второй — сессию."""
    svc = make_service(app_env="prod")
    _setup_user(svc, captured_codes)
    svc.logout()
    outcome = svc.login(EMAIL, PASSWORD)
    assert outcome.two_factor_required
    assert outcome.challenge_id
    code = captured_codes["login_2fa"]
    user = svc.complete_2fa(code)
    assert user.username == EMAIL
    assert svc.is_authenticated
    # Без активного challenge второй шаг невозможен.
    with pytest.raises(Exception):
        svc.complete_2fa("000000")


def test_change_password_keeps_account_passwords(make_service, captured_codes):
    svc = make_service(app_env="dev")
    _setup_user(svc, captured_codes)
    acc_id = _add_account(svc)
    assert "Пароль изменён" in svc.change_password(PASSWORD, "new-secret-456")
    svc.logout()
    svc.login(EMAIL, "new-secret-456")
    # Пароль аккаунта всё ещё расшифровывается новым ключом.
    svc.test_existing_account(acc_id)
    assert svc.get_account(acc_id).host == "storage1.local"


def test_reset_password_and_must_change(make_service, captured_codes):
    svc = make_service(app_env="dev")
    _setup_user(svc, captured_codes)
    _add_account(svc)
    svc.logout()
    msg = svc.reset_password(EMAIL)
    assert "новый пароль" in msg.lower()
    new_password = captured_codes["reset_password"]
    outcome = svc.login(EMAIL, new_password)
    assert outcome.user is not None
    assert outcome.user.must_change_password is True
    svc.change_password(new_password, "final-secret-789")
    svc.logout()
    svc.login(EMAIL, "final-secret-789")
    assert svc.is_authenticated


def test_delete_account_purges_files(make_service, captured_codes):
    svc = make_service(app_env="dev")
    _setup_user(svc, captured_codes)
    _add_account(svc)
    path = make_file(Path(svc.home) / "doc.bin", 100_000)
    svc.upload_file(path)
    assert STORE["storage1.local"]
    msg = svc.delete_account(PASSWORD)
    assert "файлы уничтожены" in msg
    assert not STORE["storage1.local"]
    assert not svc.is_authenticated
    with pytest.raises(Exception):
        svc.login(EMAIL, PASSWORD)


# ---------------------------------------------------------------------------
# Аккаунты хранилищ
# ---------------------------------------------------------------------------


def test_account_crud_and_validation(make_service, captured_codes):
    svc = make_service(app_env="dev")
    _setup_user(svc, captured_codes)
    assert svc.list_accounts() == []
    # Неизвестный драйвер.
    with pytest.raises(Exception) as excinfo:
        svc.create_account(AccountInput(driver="nope", host="h", login="u"))
    assert "Неизвестный тип" in str(excinfo.value)
    # Нет обязательного host для ftp.
    with pytest.raises(Exception) as excinfo:
        svc.create_account(AccountInput(driver="ftp", host="", login="u"))
    assert "host" in str(excinfo.value)
    # Проверка подключения при сохранении: плохой хост не сохраняется.
    with pytest.raises(Exception) as excinfo:
        svc.create_account(
            AccountInput(driver="ftp", host="bad.invalid", login="u", password="p")
        )
    assert "Не удалось подключиться" in str(excinfo.value)
    assert svc.list_accounts() == []
    # Успешное создание.
    acc_id = _add_account(svc)
    accounts = svc.list_accounts()
    assert len(accounts) == 1
    assert accounts[0].id == acc_id and accounts[0].enabled
    # Изменение без смены пароля.
    updated = svc.update_account(acc_id, {"label": "Новое имя", "enabled": False})
    assert updated.label == "Новое имя" and not updated.enabled
    # Смена host на плохой — подключение проверяется до сохранения.
    with pytest.raises(Exception):
        svc.update_account(acc_id, {"host": "bad.invalid"})
    assert svc.get_account(acc_id).host == "storage1.local"
    # Отключение проверки при сохранении (verify=False) не требует сети.
    svc.update_account(acc_id, {"label": "Без проверки"}, verify=False)
    assert svc.get_account(acc_id).label == "Без проверки"
    # Явная проверка подключения формы.
    svc.test_account_connection(
        AccountInput(driver="ftp", host="storage1.local", login="u", password="p")
    )
    with pytest.raises(Exception):
        svc.test_account_connection(
            AccountInput(driver="ftp", host="bad.invalid", login="u", password="p")
        )
    # Удаление пустого аккаунта.
    msg = svc.delete_storage_account(acc_id)
    assert msg == "Аккаунт удалён"
    assert svc.list_accounts() == []


def test_delete_last_account_destroys_files(make_service, captured_codes):
    svc = make_service(app_env="dev")
    _setup_user(svc, captured_codes)
    acc_id = _add_account(svc)
    path = make_file(Path(svc.home) / "one.bin")
    svc.upload_file(path)
    assert STORE["storage1.local"]
    impact = svc.account_delete_impact(acc_id)
    assert impact.nodes_count > 0 and impact.will_destroy_files
    msg = svc.delete_storage_account(acc_id)
    assert "файлов уничтожено" in msg
    assert not STORE["storage1.local"]
    assert svc.list_files() == []


def test_delete_account_migrates_parts(make_service, captured_codes):
    svc = make_service(app_env="dev")
    _setup_user(svc, captured_codes)
    acc1 = _add_account(svc, "storage1.local")
    acc2 = _add_account(svc, "storage2.local")
    path = make_file(Path(svc.home) / "mig.bin")
    file_info = svc.upload_file(path)
    assert STORE["storage1.local"]
    impact = svc.account_delete_impact(acc1)
    assert impact.nodes_count > 0 and not impact.will_destroy_files
    msg = svc.delete_storage_account(acc1)
    assert "перенесено" in msg
    assert not STORE["storage1.local"]
    assert STORE["storage2.local"]
    # Файл по-прежнему скачивается.
    dest = Path(svc.home) / "mig-out.bin"
    svc.download_file(file_info.id, dest)
    assert dest.read_bytes() == path.read_bytes()
    assert len(svc.list_accounts()) == 1 and svc.list_accounts()[0].id == acc2


# ---------------------------------------------------------------------------
# Файлы, папки, репликация
# ---------------------------------------------------------------------------


def test_upload_list_download_delete(make_service, captured_codes):
    svc = make_service(app_env="dev")
    _setup_user(svc, captured_codes)
    _add_account(svc)
    src = make_file(Path(svc.home) / "big.bin", 200_000)
    progress: list[tuple[int, int | None, str]] = []
    info = svc.upload_file(
        src,
        replication="low",
        progress_cb=lambda done, total, label: progress.append((done, total, label)),
    )
    assert info.name == "big.bin"
    assert info.size == 200_000
    assert info.replication == "low"
    assert progress and progress[-1][0] == progress[-1][1]
    listed = svc.list_files()
    assert [f.id for f in listed] == [info.id]
    nodes = svc.file_nodes(info.id)
    # chunk_size=64 КБ → 4 части (200 000 / 65 536).
    assert len(nodes) == 4
    assert sorted(n.position for n in nodes) == [0, 1, 2, 3]
    # Прогресс скачивания и целостность.
    dest = Path(svc.home) / "out" / "big-copy.bin"
    dl_progress: list[tuple[int, int | None, str]] = []
    out = svc.download_file(
        info.id, dest, progress_cb=lambda done, total, label: dl_progress.append((done, total, label))
    )
    assert out == dest and dest.read_bytes() == src.read_bytes()
    assert dl_progress and dl_progress[-1][0] == 200_000
    # Удаление.
    assert svc.delete_file(info.id) == "Файл удалён"
    assert svc.list_files() == []
    assert all(not bucket for bucket in STORE.values())


def test_upload_empty_file_rejected(make_service, captured_codes):
    svc = make_service(app_env="dev")
    _setup_user(svc, captured_codes)
    _add_account(svc)
    empty = Path(svc.home) / "empty.bin"
    empty.write_bytes(b"")
    with pytest.raises(Exception) as excinfo:
        svc.upload_file(empty)
    assert "пустой" in str(excinfo.value).lower()


def test_upload_path_directory(make_service, captured_codes):
    svc = make_service(app_env="dev")
    _setup_user(svc, captured_codes)
    _add_account(svc)
    root = Path(svc.home) / "project"
    (root / "sub").mkdir(parents=True)
    (root / "a.txt").write_bytes(b"aaa" * 30_000)
    (root / "sub" / "b.txt").write_bytes(b"bbb" * 10_000)
    results = svc.upload_path(root, folder="docs")
    names = sorted(f.name for f in results)
    assert names == ["a.txt", "b.txt"]
    folders = sorted(f.folder for f in results)
    assert folders == ["docs", "docs/sub"]
    folder_paths = {f.path for f in svc.list_folders()}
    assert {"docs", "docs/sub"} <= folder_paths
    assert len(svc.list_files(folder="docs/sub")) == 1
    assert len(svc.list_files(folder=None)) == 2
    assert svc.list_files(folder="") == []


def test_folders_crud_and_file_filter(make_service, captured_codes):
    svc = make_service(app_env="dev")
    _setup_user(svc, captured_codes)
    _add_account(svc)
    work = svc.create_folder("work")
    reports = svc.create_folder("reports", parent_id=work.id)
    assert reports.path == "work/reports"
    src = make_file(Path(svc.home) / "f.bin")
    info = svc.upload_file(src, folder="work/reports")
    assert len(svc.list_files(folder="work/reports")) == 1
    # Переименование обновляет путь и файл.
    renamed = svc.rename_folder(reports.id, "docs")
    assert renamed.path == "work/docs"
    assert svc.get_file(info.id).folder == "work/docs"
    # Перемещение.
    moved = svc.move_folder(renamed.id, None)
    assert moved.path == "docs"
    # Удаление папки: файл переносится в корень.
    svc.delete_folder(moved.id)
    assert svc.list_folders() == [] or all(f.id != moved.id for f in svc.list_folders())
    assert svc.get_file(info.id).folder == ""
    # Создание в несуществующем родителе.
    with pytest.raises(Exception):
        svc.create_folder("x", parent_id="missing")
    with pytest.raises(Exception) as excinfo:
        svc.create_folder("   ")
    assert "пустым" in str(excinfo.value)


def test_file_move_and_replication_levels(make_service, captured_codes):
    svc = make_service(app_env="dev")
    _setup_user(svc, captured_codes)
    _add_account(svc, "storage1.local")
    _add_account(svc, "storage2.local")
    folder = svc.create_folder("archive")
    src = make_file(Path(svc.home) / "rep.bin", 200_000)  # 4 части при 64 КБ
    info = svc.upload_file(src, replication="low")
    assert len(svc.file_nodes(info.id)) == 4
    # Повышение до high: каждая часть на обоих аккаунтах.
    msg = svc.set_replication(info.id, "high")
    assert "повышен" in msg
    nodes = svc.file_nodes(info.id)
    assert len(nodes) == 8
    assert len({n.account_id for n in nodes}) == 2
    assert svc.get_file(info.id).replication == "high"
    # Понижение до low: по одной копии на позицию.
    msg = svc.set_replication(info.id, "low")
    assert "понижен" in msg
    nodes = svc.file_nodes(info.id)
    assert len(nodes) == 4
    assert svc.get_file(info.id).replication == "low"
    # Перемещение файла в папку.
    moved = svc.move_file(info.id, folder.id)
    assert moved.folder == "archive"
    # Неверный уровень.
    with pytest.raises(Exception):
        svc.set_replication(info.id, "ultra")


def test_status_reports_state(make_service, captured_codes):
    svc = make_service(app_env="dev")
    _setup_user(svc, captured_codes)
    _add_account(svc, "storage1.local")
    src = make_file(Path(svc.home) / "st.bin", 70_000)
    svc.upload_file(src)
    st = svc.status()
    assert st.db_ok is True
    assert st.backend.startswith("SQLite")
    assert st.accounts_total == 1 and st.accounts_enabled == 1
    assert st.files_total == 1 and st.files_size_total == 70_000
    assert st.user and st.user.username == EMAIL
    assert st.key_loaded is True
    assert "***" not in st.db_url or st.db_url.startswith("sqlite")
    assert st.config_dir == str(svc.home)


def test_upload_without_account_fails(make_service, captured_codes):
    svc = make_service(app_env="dev")
    _setup_user(svc, captured_codes)
    src = make_file(Path(svc.home) / "noacc.bin")
    with pytest.raises(Exception) as excinfo:
        svc.upload_file(src)
    assert "учётных записей" in str(excinfo.value).lower()
    tasks = svc.list_upload_tasks()
    assert tasks and tasks[0].status == "failed"


def test_operations_require_login(make_service):
    svc = make_service(app_env="dev")
    with pytest.raises(Exception) as excinfo:
        svc.list_files()
    assert "Требуется вход" in str(excinfo.value)


def test_reconfigure_switches_profile(make_service, captured_codes, tmp_path):
    """Смена настроек (тот же профиль) не ломает данные и перезапускает ядро."""
    svc = make_service(app_env="dev")
    _setup_user(svc, captured_codes)
    _add_account(svc)
    src = make_file(Path(svc.home) / "cfg.bin")
    svc.upload_file(src)
    svc.reconfigure({"app_env": "dev", "chunk_size": 64 * 1024}, db_mode="sqlite")
    assert svc.settings.app_env == "dev"
    assert not svc.is_authenticated  # после перезапуска требуется вход
    svc.login(EMAIL, PASSWORD)
    assert len(svc.list_files()) == 1
    # Недоступная PostgreSQL не сохраняется как новая конфигурация.
    with pytest.raises(Exception):
        svc.reconfigure(
            {"db_host": "bad.invalid", "db_port": 1, "db_password": "x"},
            db_mode="postgres",
        )
    assert svc.gui_config.db_mode == "sqlite"

