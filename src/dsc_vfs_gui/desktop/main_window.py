"""Главное окно desktop-приложения: оболочка и переключение экранов."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..models import UserInfo
from ..service import VfsService
from .dialogs import ChangePasswordDialog, SettingsDialog, make_button
from .pages import AccountsPage, AuthPage, FilesPage, FoldersPage, StatusPage
from .tasks import AsyncRunner


def _style_label(label: QLabel, text: str, state: str = "muted") -> None:
    label.setObjectName(state)
    style = label.style()
    if style is not None:
        style.unpolish(label)
        style.polish(label)
    label.setText(text)


class AppShell(QWidget):
    """Авторизованная часть: верхняя панель, меню разделов и страницы."""

    logout_requested = Signal()
    settings_requested = Signal()
    change_password_requested = Signal()

    def __init__(self, service: VfsService, runner: AsyncRunner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.runner = runner
        self.setObjectName("root")
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        topbar = QFrame()
        topbar.setObjectName("topbar")
        top = QHBoxLayout(topbar)
        top.setContentsMargins(20, 10, 20, 10)
        top.setSpacing(8)
        brand = QLabel("DSC-VFS")
        brand.setObjectName("brand")
        top.addWidget(brand)
        top.addStretch(1)
        self.user_label = QLabel("")
        self.user_label.setObjectName("muted")
        top.addWidget(self.user_label)
        change_btn = make_button("Сменить пароль", variant="ghost")
        change_btn.clicked.connect(self.change_password_requested.emit)
        settings_btn = make_button("Настройки", variant="ghost")
        settings_btn.clicked.connect(self.settings_requested.emit)
        logout_btn = make_button("Выйти")
        logout_btn.clicked.connect(self.logout_requested.emit)
        top.addWidget(change_btn)
        top.addWidget(settings_btn)
        top.addWidget(logout_btn)
        root.addWidget(topbar)

        body = QWidget()
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        self.sidebar = QListWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(190)
        for title in ("Файлы", "Папки", "Хранилища", "Статус"):
            self.sidebar.addItem(title)
        body_layout.addWidget(self.sidebar)

        self.content = QStackedWidget()
        self.files_page = FilesPage(self.service, self.runner)
        self.folders_page = FoldersPage(self.service, self.runner)
        self.accounts_page = AccountsPage(self.service, self.runner)
        self.status_page = StatusPage(self.service, self.runner)
        self.pages = [
            self.files_page, self.folders_page, self.accounts_page, self.status_page,
        ]
        for page in self.pages:
            if hasattr(page, "message"):
                page.message.connect(self.show_message)
            self.content.addWidget(page)
        self.status_page.open_settings.connect(self.settings_requested.emit)
        body_layout.addWidget(self.content, 1)
        root.addWidget(body, 1)

        bottom = QWidget()
        bottom_layout = QHBoxLayout(bottom)
        bottom_layout.setContentsMargins(20, 6, 20, 8)
        self.status_label = QLabel("")
        self.status_label.setObjectName("muted")
        self.status_label.setWordWrap(True)
        bottom_layout.addWidget(self.status_label)
        root.addWidget(bottom)

        self.sidebar.currentRowChanged.connect(self._on_nav)

    def _on_nav(self, row: int) -> None:
        if row < 0:
            return
        self.content.setCurrentIndex(row)
        page = self.pages[row]
        if page is self.files_page:
            page.refresh_folders()
        elif page in (self.folders_page, self.accounts_page, self.status_page):
            page.refresh()

    def enter(self, user: UserInfo | None) -> None:
        """Показать оболочку для вошедшего пользователя и загрузить данные."""
        self.user_label.setText(user.username if user else "")
        self.show_message("")
        self.sidebar.blockSignals(True)
        self.sidebar.setCurrentRow(0)
        self.sidebar.blockSignals(False)
        self.content.setCurrentIndex(0)
        self.files_page.refresh_folders()
        self.folders_page.refresh()
        self.accounts_page.refresh()
        self.status_page.refresh()

    def show_message(self, text: str) -> None:
        state = "error" if text.startswith("Ошибка") else "muted"
        _style_label(self.status_label, text, state)


class MainWindow(QMainWindow):
    """Главное окно: экран входа либо рабочая оболочка."""

    def __init__(self, service: VfsService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.runner = AsyncRunner(self)
        self.setWindowTitle("DSC-VFS — децентрализованное хранилище")
        self.resize(1160, 740)
        self.setMinimumSize(920, 600)

        self.stack = QStackedWidget()
        self.auth_page = AuthPage(service, self.runner)
        self.shell = AppShell(service, self.runner)
        self.stack.addWidget(self.auth_page)
        self.stack.addWidget(self.shell)
        self.setCentralWidget(self.stack)

        self.auth_page.authenticated.connect(self._on_authenticated)
        self.auth_page.open_settings.connect(self._open_settings)
        self.shell.logout_requested.connect(self._on_logout)
        self.shell.settings_requested.connect(self._open_settings)
        self.shell.change_password_requested.connect(self._open_change_password)

        if service.is_authenticated:
            self._on_authenticated()
        else:
            self._show_auth()

    def _show_auth(self) -> None:
        self.auth_page.reset()
        self.stack.setCurrentWidget(self.auth_page)

    def _on_authenticated(self) -> None:
        user = self.service.current_user()
        self.shell.enter(user)
        self.stack.setCurrentWidget(self.shell)

    def _on_logout(self) -> None:
        if self.runner.is_busy():
            QMessageBox.information(
                self, "Выход", "Дождитесь завершения текущей операции."
            )
            return
        self.service.logout()
        self._show_auth()

    def _open_settings(self) -> None:
        if self.runner.is_busy():
            QMessageBox.information(
                self, "Настройки", "Дождитесь завершения текущей операции."
            )
            return
        dialog = SettingsDialog(self, self.service, self.runner)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._show_auth()
            QMessageBox.information(
                self,
                "Настройки",
                "Настройки сохранены. Подключение перезапущено — войдите снова.",
            )

    def _open_change_password(self) -> None:
        dialog = ChangePasswordDialog(self, self.service, self.runner)
        dialog.exec()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self.runner.is_busy():
            answer = QMessageBox.question(
                self,
                "Закрытие",
                "Есть незавершённые операции. Всё равно закрыть приложение?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        try:
            self.service.close()
        except Exception:  # noqa: BLE001
            pass
        event.accept()
