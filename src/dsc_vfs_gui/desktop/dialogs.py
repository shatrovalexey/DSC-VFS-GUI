"""Диалоги desktop-приложения: аккаунт хранилища, папка, пароль, настройки."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..config import APP_TITLE, DB_MODE_POSTGRES, DB_MODE_SQLITE
from ..models import AccountInfo, AccountInput, FolderInfo
from ..service import VfsService
from .tasks import AsyncRunner

DRIVER_LIST: list[str] = [
    "ftp", "ftps", "sftp", "imap", "webdav", "s3", "vk", "smb",
]

DRIVER_TITLES: dict[str, str] = {
    "ftp": "FTP",
    "ftps": "FTPS",
    "sftp": "SFTP",
    "imap": "IMAP",
    "webdav": "WebDAV",
    "s3": "S3",
    "vk": "VK",
    "smb": "SMB",
}


def make_button(text: str, *, variant: str = "", parent: QWidget | None = None) -> QPushButton:
    """Кнопка с вариантом оформления (primary / danger / ghost / обычная)."""
    button = QPushButton(text, parent)
    if variant:
        button.setProperty("variant", variant)
    return button


class ChangePasswordDialog(QDialog):
    """Смена пароля пользователя."""

    def __init__(self, parent: QWidget | None, service: VfsService, runner: AsyncRunner) -> None:
        super().__init__(parent)
        self.service = service
        self.runner = runner
        self.setWindowTitle("Сменить пароль")
        self.setMinimumWidth(400)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.old_edit = QLineEdit()
        self.old_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.new_edit = QLineEdit()
        self.new_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.repeat_edit = QLineEdit()
        self.repeat_edit.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Текущий пароль", self.old_edit)
        form.addRow("Новый пароль", self.new_edit)
        form.addRow("Повтор нового пароля", self.repeat_edit)
        layout.addLayout(form)
        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_btn = make_button("Отмена")
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = make_button("Изменить пароль", variant="primary")
        self.save_btn.clicked.connect(self._submit)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.save_btn)
        layout.addLayout(buttons)

    def _set_busy(self, busy: bool) -> None:
        self.save_btn.setEnabled(not busy)
        self.cancel_btn.setEnabled(not busy)
        self.old_edit.setEnabled(not busy)
        self.new_edit.setEnabled(not busy)
        self.repeat_edit.setEnabled(not busy)

    def _submit(self) -> None:
        old = self.old_edit.text()
        new = self.new_edit.text()
        if not old or not new:
            self._show_error("Заполните все поля")
            return
        if len(new) < 6:
            self._show_error("Новый пароль должен содержать не менее 6 символов")
            return
        if new != self.repeat_edit.text():
            self._show_error("Новые пароли не совпадают")
            return
        self._set_busy(True)
        self.status_label.setProperty("state", "muted")
        self._style_status("")
        self.status_label.setText("Смена пароля…")
        self.runner.run(
            self.service.change_password,
            old,
            new,
            on_done=self._on_done,
            on_error=self._on_error,
        )

    def _style_status(self, state: str) -> None:
        self.status_label.setObjectName(state)
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

    def _show_error(self, message: str) -> None:
        self._style_status("error")
        self.status_label.setText(message)

    def _on_done(self, result: object) -> None:
        self._set_busy(False)
        QMessageBox.information(self, "Пароль", str(result or "Пароль изменён"))
        self.accept()

    def _on_error(self, message: str) -> None:
        self._set_busy(False)
        self._show_error(message)


class FolderDialog(QDialog):
    """Создание папки: имя + родительская папка."""

    def __init__(
        self,
        parent: QWidget | None,
        folders: list[FolderInfo],
        default_parent_id: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Новая папка")
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Например: Документы")
        form.addRow("Название", self.name_edit)
        self.parent_combo = QComboBox()
        self.parent_combo.addItem("Корень (без родителя)", None)
        for folder in folders:
            self.parent_combo.addItem(folder.path or folder.name, folder.id)
        if default_parent_id:
            idx = self.parent_combo.findData(default_parent_id)
            if idx >= 0:
                self.parent_combo.setCurrentIndex(idx)
        form.addRow("Родительская папка", self.parent_combo)
        layout.addLayout(form)
        self.error_label = QLabel("")
        self.error_label.setObjectName("error")
        layout.addWidget(self.error_label)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = make_button("Отмена")
        cancel.clicked.connect(self.reject)
        ok = make_button("Создать", variant="primary")
        ok.clicked.connect(self._accept)
        ok.setDefault(True)
        buttons.addWidget(cancel)
        buttons.addWidget(ok)
        layout.addLayout(buttons)

    def _accept(self) -> None:
        if not self.name_edit.text().strip():
            self.error_label.setText("Введите название папки")
            return
        self.accept()

    def folder_name(self) -> str:
        return self.name_edit.text().strip()

    def parent_id(self) -> str | None:
        return self.parent_combo.currentData()


class AccountDialog(QDialog):
    """Добавление/редактирование аккаунта внешнего хранилища."""

    def __init__(
        self,
        parent: QWidget | None,
        service: VfsService,
        runner: AsyncRunner,
        account: AccountInfo | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.runner = runner
        self.account = account
        self.setWindowTitle(
            "Изменить аккаунт хранилища" if account else "Новый аккаунт хранилища"
        )
        self.setMinimumWidth(520)
        root = QVBoxLayout(self)
        root.setSpacing(12)

        form = QFormLayout()
        self.driver_combo = QComboBox()
        for driver in DRIVER_LIST:
            self.driver_combo.addItem(DRIVER_TITLES.get(driver, driver), driver)
        self.label_edit = QLineEdit()
        self.label_edit.setPlaceholderText("Например: «Личный FTP»")
        self.host_edit = QLineEdit()
        self.host_edit.setPlaceholderText("ftp.example.com или 192.168.0.10")
        self.port_spin = QSpinBox()
        self.port_spin.setRange(0, 65535)
        self.port_spin.setSpecialValueText("по умолчанию")
        self.login_edit = QLineEdit()
        self.login_edit.setPlaceholderText("Логин (для VK — access_token)")
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("Папка (для SMB обязательна; для S3 — бакет)")
        self.enabled_check = QCheckBox("Аккаунт включён (участвует в хранении)")
        self.enabled_check.setChecked(True)
        self.timeout_connect_spin = QSpinBox()
        self.timeout_connect_spin.setRange(0, 3600)
        self.timeout_connect_spin.setSpecialValueText("по умолчанию")
        self.timeout_connect_spin.setSuffix(" с")
        self.timeout_op_spin = QSpinBox()
        self.timeout_op_spin.setRange(0, 3600)
        self.timeout_op_spin.setSpecialValueText("по умолчанию")
        self.timeout_op_spin.setSuffix(" с")

        form.addRow("Тип хранилища", self.driver_combo)
        form.addRow("Название", self.label_edit)
        form.addRow("Хост", self.host_edit)
        form.addRow("Порт", self.port_spin)
        form.addRow("Логин", self.login_edit)
        form.addRow("Пароль", self.password_edit)
        form.addRow("Путь / папка", self.path_edit)
        form.addRow("Таймаут соединения", self.timeout_connect_spin)
        form.addRow("Таймаут операции", self.timeout_op_spin)
        root.addLayout(form)
        root.addWidget(self.enabled_check)

        self.result_label = QLabel("")
        self.result_label.setWordWrap(True)
        self.result_label.setObjectName("muted")
        root.addWidget(self.result_label)

        buttons = QHBoxLayout()
        self.test_btn = make_button("Проверить подключение")
        self.test_btn.clicked.connect(self._test)
        buttons.addWidget(self.test_btn)
        buttons.addStretch(1)
        self.cancel_btn = make_button("Отмена")
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = make_button("Сохранить", variant="primary")
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._accept)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.save_btn)
        root.addLayout(buttons)

        if account is not None:
            self._fill(account)
            self.driver_combo.setEnabled(False)
            self.password_edit.setPlaceholderText("Оставьте пустым, чтобы не менять")

    def _fill(self, acc: AccountInfo) -> None:
        idx = self.driver_combo.findData(acc.driver)
        if idx >= 0:
            self.driver_combo.setCurrentIndex(idx)
        self.label_edit.setText(acc.label)
        self.host_edit.setText(acc.host)
        self.port_spin.setValue(int(acc.port or 0))
        self.login_edit.setText(acc.login)
        self.path_edit.setText(acc.path)
        self.enabled_check.setChecked(acc.enabled)
        self.timeout_connect_spin.setValue(int(acc.timeout_connect or 0))
        self.timeout_op_spin.setValue(int(acc.timeout_op or 0))

    def _fields(self) -> dict:
        return {
            "driver": self.driver_combo.currentData(),
            "label": self.label_edit.text().strip(),
            "host": self.host_edit.text().strip(),
            "port": int(self.port_spin.value()),
            "login": self.login_edit.text().strip(),
            "path": self.path_edit.text().strip(),
            "enabled": self.enabled_check.isChecked(),
            "timeout_connect": int(self.timeout_connect_spin.value()),
            "timeout_op": int(self.timeout_op_spin.value()),
        }

    def _set_busy(self, busy: bool) -> None:
        for widget in (
            self.driver_combo, self.label_edit, self.host_edit, self.port_spin,
            self.login_edit, self.password_edit, self.path_edit,
            self.enabled_check, self.timeout_connect_spin, self.timeout_op_spin,
            self.test_btn, self.save_btn, self.cancel_btn,
        ):
            widget.setEnabled(not busy)
        if not busy and self.account is not None:
            self.driver_combo.setEnabled(False)

    def _set_result(self, text: str, state: str = "muted") -> None:
        self.result_label.setObjectName(state)
        self.result_label.style().unpolish(self.result_label)
        self.result_label.style().polish(self.result_label)
        self.result_label.setText(text)

    def _test(self) -> None:
        fields = self._fields()
        password = self.password_edit.text()
        self._set_busy(True)
        self._set_result("Проверка подключения…")
        if self.account is not None:
            changes = dict(fields)
            changes.pop("driver", None)
            if password:
                changes["password"] = password
            self.runner.run(
                self.service.test_existing_account,
                self.account.id,
                changes,
                on_done=self._on_test_ok,
                on_error=self._on_test_error,
            )
        else:
            payload = AccountInput(password=password, **fields)
            self.runner.run(
                self.service.test_account_connection,
                payload,
                on_done=self._on_test_ok,
                on_error=self._on_test_error,
            )

    def _on_test_ok(self, _result: object) -> None:
        self._set_busy(False)
        self._set_result("Подключение установлено", "success")

    def _on_test_error(self, message: str) -> None:
        self._set_busy(False)
        self._set_result(message, "error")

    def _accept(self) -> None:
        fields = self._fields()
        driver = fields["driver"]
        if driver == "vk":
            if not fields["login"]:
                self._set_result("Для VK укажите access_token в поле «Логин»", "error")
                return
        else:
            if not fields["host"]:
                self._set_result("Укажите хост хранилища", "error")
                return
            if not fields["login"]:
                self._set_result("Укажите логин", "error")
                return
            if driver == "smb" and not fields["path"]:
                self._set_result("Для SMB укажите сетевой путь", "error")
                return
        self.accept()

    def account_input(self) -> AccountInput:
        fields = self._fields()
        return AccountInput(password=self.password_edit.text(), **fields)

    def account_changes(self) -> dict:
        fields = self._fields()
        fields.pop("driver", None)
        password = self.password_edit.text()
        if password:
            fields["password"] = password
        return fields


class SettingsDialog(QDialog):
    """Настройки подключения к БД, почты и окружения.

    Используется и для первичной настройки, если при старте не удалось
    подключиться к базе данных (`startup_error`).
    """

    def __init__(
        self,
        parent: QWidget | None,
        service: VfsService,
        runner: AsyncRunner,
        startup_error: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.runner = runner
        self.setWindowTitle(f"{APP_TITLE} — настройки")
        self.setMinimumSize(540, 520)
        root = QVBoxLayout(self)
        root.setSpacing(10)

        if startup_error:
            banner = QLabel(startup_error)
            banner.setObjectName("error")
            banner.setWordWrap(True)
            banner.setFrameShape(QFrame.Shape.StyledPanel)
            root.addWidget(banner)

        tabs = QTabWidget()
        root.addWidget(tabs, 1)

        # -- База данных ----------------------------------------------------
        db_tab = QWidget()
        db_layout = QVBoxLayout(db_tab)
        db_form = QFormLayout()
        self.db_mode_combo = QComboBox()
        self.db_mode_combo.addItem("PostgreSQL (сервер, как в ядре)", DB_MODE_POSTGRES)
        self.db_mode_combo.addItem("SQLite (локальный файл, автономный режим)", DB_MODE_SQLITE)
        current_mode = service.gui_config.db_mode or DB_MODE_POSTGRES
        idx = self.db_mode_combo.findData(current_mode)
        if idx >= 0:
            self.db_mode_combo.setCurrentIndex(idx)
        self.db_url_edit = QLineEdit(service.gui_config.db_url)
        self.db_url_edit.setPlaceholderText("Необязательно: полный SQLAlchemy URL (переопределяет поля ниже)")
        self.db_host_edit = QLineEdit(service.settings.db_host)
        self.db_port_spin = QSpinBox()
        self.db_port_spin.setRange(1, 65535)
        self.db_port_spin.setValue(int(service.settings.db_port or 5432))
        self.db_user_edit = QLineEdit(service.settings.db_user)
        self.db_password_edit = QLineEdit(service.settings.db_password)
        self.db_password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.db_name_edit = QLineEdit(service.settings.db_name)
        db_form.addRow("Режим базы данных", self.db_mode_combo)
        db_form.addRow("URL базы (необяз.)", self.db_url_edit)
        db_form.addRow("Хост PostgreSQL", self.db_host_edit)
        db_form.addRow("Порт PostgreSQL", self.db_port_spin)
        db_form.addRow("Пользователь", self.db_user_edit)
        db_form.addRow("Пароль", self.db_password_edit)
        db_form.addRow("Имя базы", self.db_name_edit)
        db_layout.addLayout(db_form)
        db_hint = QLabel(
            "Ядро DSC-VFS работает с PostgreSQL; SQLite-режим предназначен для "
            "автономного запуска и мобильного приложения (однопользовательский "
            "локальный файл)."
        )
        db_hint.setObjectName("muted")
        db_hint.setWordWrap(True)
        db_layout.addWidget(db_hint)
        db_layout.addStretch(1)
        tabs.addTab(db_tab, "База данных")

        # -- Почта и приложение --------------------------------------------
        app_tab = QWidget()
        app_layout = QVBoxLayout(app_tab)
        app_form = QFormLayout()
        self.app_env_combo = QComboBox()
        self.app_env_combo.addItem("prod — вход с 2FA-кодом по e-mail", "prod")
        self.app_env_combo.addItem("dev — вход без 2FA (локальная разработка)", "dev")
        env_idx = self.app_env_combo.findData(service.settings.app_env)
        if env_idx >= 0:
            self.app_env_combo.setCurrentIndex(env_idx)
        self.smtp_host_edit = QLineEdit(service.settings.smtp_host)
        self.smtp_host_edit.setPlaceholderText("Пусто — письма пишутся в лог")
        self.smtp_port_spin = QSpinBox()
        self.smtp_port_spin.setRange(1, 65535)
        self.smtp_port_spin.setValue(int(service.settings.smtp_port or 587))
        self.smtp_user_edit = QLineEdit(service.settings.smtp_user)
        self.smtp_password_edit = QLineEdit(service.settings.smtp_password)
        self.smtp_password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.smtp_from_edit = QLineEdit(service.settings.smtp_from)
        app_form.addRow("Режим приложения", self.app_env_combo)
        app_form.addRow("SMTP-сервер", self.smtp_host_edit)
        app_form.addRow("SMTP-порт", self.smtp_port_spin)
        app_form.addRow("SMTP-логин", self.smtp_user_edit)
        app_form.addRow("SMTP-пароль", self.smtp_password_edit)
        app_form.addRow("Отправитель (From)", self.smtp_from_edit)
        app_layout.addLayout(app_form)
        app_hint = QLabel(
            "В режиме prod для входа нужен код из письма; без настроенного SMTP "
            "вход в prod невозможен. В режиме dev код входа не запрашивается. "
            "Код подтверждения e-mail при регистрации без SMTP пишется в лог."
        )
        app_hint.setObjectName("muted")
        app_hint.setWordWrap(True)
        app_layout.addWidget(app_hint)
        app_layout.addStretch(1)
        tabs.addTab(app_tab, "Почта и приложение")

        # -- Дополнительно --------------------------------------------------
        extra_tab = QWidget()
        extra_layout = QVBoxLayout(extra_tab)
        extra_form = QFormLayout()
        self.chunk_kib_spin = QSpinBox()
        self.chunk_kib_spin.setRange(64, 16384)
        self.chunk_kib_spin.setSingleStep(64)
        self.chunk_kib_spin.setSuffix(" КБ")
        self.chunk_kib_spin.setValue(max(64, int(service.settings.chunk_size) // 1024))
        extra_form.addRow("Размер части файла", self.chunk_kib_spin)
        extra_layout.addLayout(extra_form)
        extra_hint = QLabel(
            "Размер части влияет на новые загрузки. Каталог данных и файл "
            "настроек показаны на странице «Статус»."
        )
        extra_hint.setObjectName("muted")
        extra_hint.setWordWrap(True)
        extra_layout.addWidget(extra_hint)
        extra_layout.addStretch(1)
        tabs.addTab(extra_tab, "Дополнительно")

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_btn = make_button("Отмена")
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = make_button("Сохранить и подключиться", variant="primary")
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._save)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.save_btn)
        root.addLayout(buttons)

    def _set_busy(self, busy: bool) -> None:
        self.save_btn.setEnabled(not busy)
        self.cancel_btn.setEnabled(not busy)
        self.db_mode_combo.setEnabled(not busy)
        self.db_url_edit.setEnabled(not busy)

    def _show_status(self, message: str, state: str = "muted") -> None:
        self.status_label.setObjectName(state)
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)
        self.status_label.setText(message)

    def _save(self) -> None:
        changes = {
            "db_host": self.db_host_edit.text().strip() or "127.0.0.1",
            "db_port": int(self.db_port_spin.value()),
            "db_user": self.db_user_edit.text().strip(),
            "db_password": self.db_password_edit.text(),
            "db_name": self.db_name_edit.text().strip() or "dsc_vfs_core",
            "app_env": self.app_env_combo.currentData(),
            "smtp_host": self.smtp_host_edit.text().strip(),
            "smtp_port": int(self.smtp_port_spin.value()),
            "smtp_user": self.smtp_user_edit.text().strip(),
            "smtp_password": self.smtp_password_edit.text(),
            "smtp_from": self.smtp_from_edit.text().strip() or "noreply@localhost",
            "chunk_size": int(self.chunk_kib_spin.value()) * 1024,
        }
        db_mode = self.db_mode_combo.currentData()
        db_url = self.db_url_edit.text().strip()
        self._set_busy(True)
        self._show_status("Проверка подключения и сохранение настроек…")
        self.runner.run(
            self.service.reconfigure,
            changes,
            db_mode=db_mode,
            db_url=db_url,
            on_done=self._on_saved,
            on_error=self._on_error,
        )

    def _on_saved(self, _result: object) -> None:
        self._set_busy(False)
        self.accept()

    def _on_error(self, message: str) -> None:
        self._set_busy(False)
        self._show_status(message, "error")
