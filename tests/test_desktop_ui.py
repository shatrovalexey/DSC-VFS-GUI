"""UI-тесты desktop-приложения PySide6 в offscreen-режиме.

Проверяют отрисовку экранов и прохождение основных сценариев через реальные
виджеты: экран входа, вход в dev-режиме, загрузку страниц с данными и диалог
аккаунта. Сеть и PostgreSQL не нужны (SQLite + подставной драйвер из conftest).
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from conftest import make_file, register_user  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from dsc_vfs_gui.desktop.dialogs import AccountDialog  # noqa: E402
from dsc_vfs_gui.desktop.main_window import MainWindow  # noqa: E402
from dsc_vfs_gui.desktop.style import STYLESHEET  # noqa: E402
from dsc_vfs_gui.models import AccountInput  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    """Один QApplication на модуль (offscreen, тема приложения)."""
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    yield app


def _pump(predicate, timeout: float = 10.0) -> bool:
    """Крутить цикл событий Qt, пока условие не выполнится."""
    app = QApplication.instance()
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    app.processEvents()
    return bool(predicate())


def test_login_flow_from_auth_page(make_service, captured_codes, qapp):
    """Неавторизованный пользователь видит вход, входит и попадает в оболочку."""
    svc = make_service(app_env="dev")
    register_user(svc, captured_codes, "ui-login@example.com", "secret-pass-123")
    svc.logout()

    window = MainWindow(svc)
    window.show()
    qapp.processEvents()
    assert window.stack.currentWidget() is window.auth_page
    auth = window.auth_page
    # Последний e-mail подставляется из gui.json.
    assert auth.email_edit.text() == "ui-login@example.com"

    auth.email_edit.setText("ui-login@example.com")
    auth.password_edit.setText("secret-pass-123")
    auth._login()
    assert _pump(
        lambda: window.stack.currentWidget() is window.shell and not window.runner.is_busy()
    )
    assert window.shell.user_label.text() == "ui-login@example.com"
    assert window.shell.files_page.table.rowCount() == 0
    window.close()
    qapp.processEvents()


def test_main_pages_show_data(make_service, captured_codes, qapp):
    """Файлы/папки/аккаунты/статус заполняются из сервиса; диалог открывается."""
    svc = make_service(app_env="dev")
    register_user(svc, captured_codes, "ui-pages@example.com", "secret-pass-123")
    svc.create_account(
        AccountInput(
            driver="ftp", label="Тестовый FTP", host="ui.local", port=21,
            login="u", password="p", path="/vfs",
        )
    )
    svc.create_folder("docs")
    src = make_file(Path(svc.home) / "ui.bin", 130_000)
    svc.upload_file(src, folder="docs")

    window = MainWindow(svc)
    window.show()
    qapp.processEvents()
    shell = window.shell
    assert window.stack.currentWidget() is shell

    files_page = shell.files_page
    assert files_page.table.rowCount() == 1
    assert files_page.table.item(0, 0).text() == "ui.bin"
    assert files_page.table.item(0, 2).text() == "docs"
    files_page.table.selectRow(0)
    qapp.processEvents()
    assert files_page.download_btn.isEnabled()

    shell.sidebar.setCurrentRow(1)
    qapp.processEvents()
    assert shell.folders_page.tree.topLevelItemCount() == 1

    shell.sidebar.setCurrentRow(2)
    qapp.processEvents()
    assert shell.accounts_page.table.rowCount() == 1
    shell.accounts_page.table.selectRow(0)
    qapp.processEvents()
    assert shell.accounts_page.edit_btn.isEnabled()

    shell.sidebar.setCurrentRow(3)
    qapp.processEvents()
    assert "подключена" in shell.status_page._values["db"].text()
    assert "SQLite" in shell.status_page._values["backend"].text()

    accounts = svc.list_accounts()
    dialog = AccountDialog(window, svc, window.runner, account=accounts[0])
    dialog.show()
    qapp.processEvents()
    assert dialog.host_edit.text() == "ui.local"
    assert not dialog.driver_combo.isEnabled()
    dialog.close()
    window.close()
    qapp.processEvents()
