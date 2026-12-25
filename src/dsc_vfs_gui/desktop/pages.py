"""Страницы desktop-приложения: вход, файлы, папки, хранилища, статус."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..errors import friendly_error
from ..models import AccountInfo, FileInfo, FolderInfo, format_size
from ..service import VfsService
from .dialogs import AccountDialog, FolderDialog, make_button
from .style import format_dt
from .tasks import AsyncRunner


def _set_label_state(label: QLabel, text: str, state: str = "muted") -> None:
    """Установить текст метки и её визуальное состояние (error/success/muted)."""
    label.setObjectName(state)
    style = label.style()
    if style is not None:
        style.unpolish(label)
        style.polish(label)
    label.setText(text)


def _make_table(headers: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    return table


class AuthPage(QWidget):
    """Экран входа/регистрации/подтверждения e-mail/2FA/смены пароля."""

    authenticated = Signal()
    open_settings = Signal()

    VIEW_LOGIN = 0
    VIEW_VERIFY = 1
    VIEW_TWOFA = 2
    VIEW_CHANGE = 3

    def __init__(self, service: VfsService, runner: AsyncRunner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.runner = runner
        self._pending_email = ""
        self._pending_password = ""
        self.setObjectName("authRoot")
        self._build_ui()
        self.reset()

    # -- построение ---------------------------------------------------------

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.addStretch(1)

        card = QFrame()
        card.setObjectName("card")
        card.setMinimumWidth(460)
        card.setMaximumWidth(500)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(28, 26, 28, 22)
        card_layout.setSpacing(10)

        brand = QLabel("DSC-VFS")
        brand.setObjectName("brand")
        title = QLabel("Ваше децентрализованное хранилище")
        title.setObjectName("heading")
        title.setWordWrap(True)
        subtitle = QLabel(
            "Файлы шифруются и распределяются по вашим хранилищам: "
            "FTP, SFTP, WebDAV, S3, IMAP, SMB, VK."
        )
        subtitle.setObjectName("muted")
        subtitle.setWordWrap(True)
        card_layout.addWidget(brand)
        card_layout.addWidget(title)
        card_layout.addWidget(subtitle)
        card_layout.addSpacing(6)

        self.views = QStackedWidget()
        self.views.addWidget(self._build_login_view())
        self.views.addWidget(self._build_verify_view())
        self.views.addWidget(self._build_twofa_view())
        self.views.addWidget(self._build_change_view())
        card_layout.addWidget(self.views)

        footer = QHBoxLayout()
        self.backend_label = QLabel("")
        self.backend_label.setObjectName("muted")
        footer.addWidget(self.backend_label)
        footer.addStretch(1)
        settings_btn = make_button("Настройки подключения", variant="ghost")
        settings_btn.clicked.connect(self.open_settings.emit)
        footer.addWidget(settings_btn)
        card_layout.addLayout(footer)

        outer.addWidget(card, 0, Qt.AlignmentFlag.AlignHCenter)
        outer.addStretch(2)

    def _build_login_view(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.login_tabs = QTabWidget()
        # Вход -----------------------------------------------------------------
        login_tab = QWidget()
        ll = QVBoxLayout(login_tab)
        ll.setContentsMargins(2, 12, 2, 2)
        ll.setSpacing(8)
        form = QFormLayout()
        form.setSpacing(8)
        self.email_edit = QLineEdit()
        self.email_edit.setPlaceholderText("you@example.com")
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setPlaceholderText("Пароль")
        self.password_edit.returnPressed.connect(self._login)
        form.addRow("E-mail", self.email_edit)
        form.addRow("Пароль", self.password_edit)
        ll.addLayout(form)
        self.login_msg = QLabel("")
        self.login_msg.setWordWrap(True)
        self.login_msg.setObjectName("error")
        ll.addWidget(self.login_msg)
        self.login_btn = make_button("Войти", variant="primary")
        self.login_btn.setDefault(True)
        self.login_btn.clicked.connect(self._login)
        ll.addWidget(self.login_btn)
        self.forgot_btn = make_button("Забыли пароль?", variant="ghost")
        self.forgot_btn.clicked.connect(self._forgot)
        ll.addWidget(self.forgot_btn)
        ll.addStretch(1)
        self.login_tabs.addTab(login_tab, "Вход")

        # Регистрация ----------------------------------------------------------
        reg_tab = QWidget()
        rl = QVBoxLayout(reg_tab)
        rl.setContentsMargins(2, 12, 2, 2)
        rl.setSpacing(8)
        rform = QFormLayout()
        rform.setSpacing(8)
        self.reg_email_edit = QLineEdit()
        self.reg_email_edit.setPlaceholderText("you@example.com")
        self.reg_password_edit = QLineEdit()
        self.reg_password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.reg_password_edit.setPlaceholderText("Не менее 6 символов")
        self.reg_repeat_edit = QLineEdit()
        self.reg_repeat_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.reg_repeat_edit.returnPressed.connect(self._register)
        rform.addRow("E-mail", self.reg_email_edit)
        rform.addRow("Пароль", self.reg_password_edit)
        rform.addRow("Повтор пароля", self.reg_repeat_edit)
        rl.addLayout(rform)
        reg_note = QLabel(
            "После регистрации на e-mail придёт код подтверждения. "
            "Первый зарегистрированный пользователь становится администратором."
        )
        reg_note.setObjectName("muted")
        reg_note.setWordWrap(True)
        rl.addWidget(reg_note)
        self.reg_msg = QLabel("")
        self.reg_msg.setWordWrap(True)
        self.reg_msg.setObjectName("error")
        rl.addWidget(self.reg_msg)
        self.reg_btn = make_button("Зарегистрироваться", variant="primary")
        self.reg_btn.clicked.connect(self._register)
        rl.addWidget(self.reg_btn)
        rl.addStretch(1)
        self.login_tabs.addTab(reg_tab, "Регистрация")

        layout.addWidget(self.login_tabs)
        return widget

    def _build_verify_view(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(10)
        title = QLabel("Подтверждение e-mail")
        title.setObjectName("subheading")
        layout.addWidget(title)
        self.verify_info = QLabel("")
        self.verify_info.setObjectName("muted")
        self.verify_info.setWordWrap(True)
        layout.addWidget(self.verify_info)
        form = QFormLayout()
        self.code_edit = QLineEdit()
        self.code_edit.setPlaceholderText("6 цифр")
        self.code_edit.setMaxLength(12)
        self.code_edit.returnPressed.connect(self._verify)
        form.addRow("Код из письма", self.code_edit)
        layout.addLayout(form)
        self.verify_msg = QLabel("")
        self.verify_msg.setWordWrap(True)
        self.verify_msg.setObjectName("error")
        layout.addWidget(self.verify_msg)
        self.verify_btn = make_button("Подтвердить", variant="primary")
        self.verify_btn.clicked.connect(self._verify)
        layout.addWidget(self.verify_btn)
        back = make_button("Назад ко входу", variant="ghost")
        back.clicked.connect(self._back_to_login)
        layout.addWidget(back)
        layout.addStretch(1)
        return widget

    def _build_twofa_view(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(10)
        title = QLabel("Двухфакторный вход")
        title.setObjectName("subheading")
        layout.addWidget(title)
        self.twofa_info = QLabel("")
        self.twofa_info.setObjectName("muted")
        self.twofa_info.setWordWrap(True)
        layout.addWidget(self.twofa_info)
        form = QFormLayout()
        self.twofa_edit = QLineEdit()
        self.twofa_edit.setPlaceholderText("6 цифр")
        self.twofa_edit.setMaxLength(12)
        self.twofa_edit.returnPressed.connect(self._twofa)
        form.addRow("Код входа", self.twofa_edit)
        layout.addLayout(form)
        self.twofa_msg = QLabel("")
        self.twofa_msg.setWordWrap(True)
        self.twofa_msg.setObjectName("error")
        layout.addWidget(self.twofa_msg)
        self.twofa_btn = make_button("Подтвердить", variant="primary")
        self.twofa_btn.clicked.connect(self._twofa)
        layout.addWidget(self.twofa_btn)
        back = make_button("Назад ко входу", variant="ghost")
        back.clicked.connect(self._back_to_login)
        layout.addWidget(back)
        layout.addStretch(1)
        return widget

    def _build_change_view(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(10)
        title = QLabel("Смена пароля")
        title.setObjectName("subheading")
        layout.addWidget(title)
        note = QLabel(
            "Пароль был восстановлен. Задайте новый пароль, чтобы продолжить."
        )
        note.setObjectName("muted")
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        form.setSpacing(8)
        self.forced_old_edit = QLineEdit()
        self.forced_old_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.forced_old_edit.setPlaceholderText("Временный пароль из письма")
        self.forced_new_edit = QLineEdit()
        self.forced_new_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.forced_repeat_edit = QLineEdit()
        self.forced_repeat_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.forced_repeat_edit.returnPressed.connect(self._forced_change)
        form.addRow("Текущий пароль", self.forced_old_edit)
        form.addRow("Новый пароль", self.forced_new_edit)
        form.addRow("Повтор пароля", self.forced_repeat_edit)
        layout.addLayout(form)
        self.forced_msg = QLabel("")
        self.forced_msg.setWordWrap(True)
        self.forced_msg.setObjectName("error")
        layout.addWidget(self.forced_msg)
        self.forced_btn = make_button("Сменить пароль и продолжить", variant="primary")
        self.forced_btn.clicked.connect(self._forced_change)
        layout.addWidget(self.forced_btn)
        logout = make_button("Выйти", variant="ghost")
        logout.clicked.connect(self._logout_from_change)
        layout.addWidget(logout)
        layout.addStretch(1)
        return widget

    # -- состояние ----------------------------------------------------------

    def _set_busy(self, busy: bool) -> None:
        for button in (
            self.login_btn, self.forgot_btn, self.reg_btn,
            self.verify_btn, self.twofa_btn, self.forced_btn,
        ):
            button.setEnabled(not busy)

    def reset(self) -> None:
        """Вернуть экран к форме входа и обновить подсказки из конфигурации."""
        self._pending_email = ""
        self._pending_password = ""
        self.views.setCurrentIndex(self.VIEW_LOGIN)
        self.login_tabs.setCurrentIndex(0)
        last_email = self.service.gui_config.last_email or ""
        self.email_edit.setText(last_email)
        self.reg_email_edit.setText(last_email)
        self.password_edit.clear()
        self.reg_password_edit.clear()
        self.reg_repeat_edit.clear()
        self.code_edit.clear()
        self.twofa_edit.clear()
        self.forced_old_edit.clear()
        self.forced_new_edit.clear()
        self.forced_repeat_edit.clear()
        for label in (
            self.login_msg, self.reg_msg, self.verify_msg,
            self.twofa_msg, self.forced_msg,
        ):
            _set_label_state(label, "", "error")
        self.backend_label.setText(
            "БД: SQLite (локальный файл)"
            if self.service.is_sqlite
            else "БД: PostgreSQL"
        )
        self._set_busy(False)

    # -- вход ---------------------------------------------------------------

    def _login(self) -> None:
        email = self.email_edit.text().strip()
        password = self.password_edit.text()
        if not email or not password:
            _set_label_state(self.login_msg, "Введите e-mail и пароль")
            return
        _set_label_state(self.login_msg, "Выполняется вход…", "muted")
        self._set_busy(True)
        self.runner.run(
            self.service.login,
            email,
            password,
            on_done=self._on_login_done,
            on_error=self._on_login_error,
        )

    def _on_login_done(self, outcome: object) -> None:
        self._set_busy(False)
        user = getattr(outcome, "user", None)
        if getattr(outcome, "two_factor_required", False):
            self._pending_email = self.email_edit.text().strip().lower()
            _set_label_state(
                self.twofa_info,
                f"На адрес {self._pending_email} отправлен одноразовый код. "
                "Введите его для входа.",
                "muted",
            )
            self.twofa_edit.clear()
            _set_label_state(self.twofa_msg, "", "error")
            self.views.setCurrentIndex(self.VIEW_TWOFA)
            self.twofa_edit.setFocus()
            return
        if user is not None and getattr(user, "must_change_password", False):
            self._pending_password = self.password_edit.text()
            _set_label_state(self.forced_msg, "", "error")
            self.views.setCurrentIndex(self.VIEW_CHANGE)
            self.forced_old_edit.setFocus()
            return
        self._finish_authenticated()

    def _on_login_error(self, message: str) -> None:
        self._set_busy(False)
        _set_label_state(self.login_msg, message)

    def _finish_authenticated(self) -> None:
        self._pending_password = ""
        self.password_edit.clear()
        self.reg_password_edit.clear()
        self.reg_repeat_edit.clear()
        self.authenticated.emit()

    # -- регистрация --------------------------------------------------------

    def _register(self) -> None:
        email = self.reg_email_edit.text().strip().lower()
        password = self.reg_password_edit.text()
        repeat = self.reg_repeat_edit.text()
        if "@" not in email or "." not in email.rpartition("@")[2]:
            _set_label_state(self.reg_msg, "Введите корректный e-mail")
            return
        if len(password) < 6:
            _set_label_state(self.reg_msg, "Пароль должен содержать не менее 6 символов")
            return
        if password != repeat:
            _set_label_state(self.reg_msg, "Пароли не совпадают")
            return
        self._pending_email = email
        self._pending_password = password
        _set_label_state(self.reg_msg, "Создание аккаунта…", "muted")
        self._set_busy(True)
        self.runner.run(
            self.service.register,
            email,
            password,
            on_done=self._on_register_done,
            on_error=self._on_register_error,
        )

    def _on_register_done(self, user: object) -> None:
        self._set_busy(False)
        username = getattr(user, "username", self._pending_email)
        self._pending_email = username
        hint = f"Код подтверждения отправлен на {username}."
        if not self.service.settings.smtp_host:
            hint += (
                "\nSMTP не настроен — код записан в лог: "
                f"{self.service.settings.log_file}"
            )
        _set_label_state(self.verify_info, hint, "muted")
        self.code_edit.clear()
        _set_label_state(self.verify_msg, "", "error")
        self.views.setCurrentIndex(self.VIEW_VERIFY)
        self.code_edit.setFocus()

    def _on_register_error(self, message: str) -> None:
        self._set_busy(False)
        self._pending_password = ""
        _set_label_state(self.reg_msg, message)

    def _verify(self) -> None:
        code = self.code_edit.text().strip()
        if not code:
            _set_label_state(self.verify_msg, "Введите код из письма")
            return
        if not self._pending_email:
            self._back_to_login()
            _set_label_state(self.login_msg, "Введите e-mail и пароль для входа")
            return
        _set_label_state(self.verify_msg, "Проверка кода…", "muted")
        self._set_busy(True)
        self.runner.run(
            self.service.verify_email,
            self._pending_email,
            code,
            self._pending_password or None,
            on_done=self._on_verify_done,
            on_error=self._on_verify_error,
        )

    def _on_verify_done(self, _user: object) -> None:
        self._set_busy(False)
        self._finish_authenticated()

    def _on_verify_error(self, message: str) -> None:
        self._set_busy(False)
        _set_label_state(self.verify_msg, message)

    def _twofa(self) -> None:
        code = self.twofa_edit.text().strip()
        if not code:
            _set_label_state(self.twofa_msg, "Введите код из письма")
            return
        _set_label_state(self.twofa_msg, "Проверка кода…", "muted")
        self._set_busy(True)
        self.runner.run(
            self.service.complete_2fa,
            code,
            on_done=self._on_twofa_done,
            on_error=self._on_twofa_error,
        )

    def _on_twofa_done(self, _user: object) -> None:
        self._set_busy(False)
        self._finish_authenticated()

    def _on_twofa_error(self, message: str) -> None:
        self._set_busy(False)
        _set_label_state(self.twofa_msg, message)

    def _forced_change(self) -> None:
        old = self.forced_old_edit.text()
        new = self.forced_new_edit.text()
        repeat = self.forced_repeat_edit.text()
        if not old or not new:
            _set_label_state(self.forced_msg, "Заполните все поля")
            return
        if len(new) < 6:
            _set_label_state(self.forced_msg, "Новый пароль должен содержать не менее 6 символов")
            return
        if new != repeat:
            _set_label_state(self.forced_msg, "Новые пароли не совпадают")
            return
        _set_label_state(self.forced_msg, "Смена пароля…", "muted")
        self._set_busy(True)
        self.runner.run(
            self.service.change_password,
            old,
            new,
            on_done=self._on_forced_done,
            on_error=self._on_forced_error,
        )

    def _on_forced_done(self, _result: object) -> None:
        self._set_busy(False)
        self._finish_authenticated()

    def _on_forced_error(self, message: str) -> None:
        self._set_busy(False)
        _set_label_state(self.forced_msg, message)

    def _forgot(self) -> None:
        email = self.email_edit.text().strip()
        if not email:
            email, ok = QInputDialog.getText(
                self, "Восстановление пароля", "Введите e-mail:"
            )
            if not ok or not email.strip():
                return
        _set_label_state(self.login_msg, "Отправка инструкций…", "muted")
        self.runner.run(
            self.service.reset_password,
            email.strip(),
            on_done=self._on_forgot_done,
            on_error=self._on_forgot_error,
        )

    def _on_forgot_done(self, message: object) -> None:
        _set_label_state(self.login_msg, str(message), "success")

    def _on_forgot_error(self, message: str) -> None:
        _set_label_state(self.login_msg, message)

    def _back_to_login(self) -> None:
        self._pending_email = ""
        self._pending_password = ""
        self.code_edit.clear()
        self.twofa_edit.clear()
        _set_label_state(self.verify_msg, "", "error")
        _set_label_state(self.twofa_msg, "", "error")
        self.views.setCurrentIndex(self.VIEW_LOGIN)

    def _logout_from_change(self) -> None:
        self.service.logout()
        self.reset()


class FilesPage(QWidget):
    """Список файлов, загрузка/скачивание, удаление, репликация."""

    message = Signal(str)

    def __init__(self, service: VfsService, runner: AsyncRunner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.runner = runner
        self._folders_loaded = False
        self._busy = False
        self._build_ui()
        self._set_busy(False)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(12)

        header = QHBoxLayout()
        heading = QLabel("Файлы")
        heading.setObjectName("heading")
        header.addWidget(heading)
        header.addStretch(1)
        refresh_btn = make_button("Обновить")
        refresh_btn.clicked.connect(self.refresh_folders)
        header.addWidget(refresh_btn)
        layout.addLayout(header)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        folder_label = QLabel("Папка:")
        folder_label.setObjectName("muted")
        self.folder_combo = QComboBox()
        self.folder_combo.setMinimumWidth(180)
        self.folder_combo.currentIndexChanged.connect(self._on_folder_changed)
        controls.addWidget(folder_label)
        controls.addWidget(self.folder_combo)
        controls.addSpacing(10)
        rep_label = QLabel("Репликация при загрузке:")
        rep_label.setObjectName("muted")
        self.upload_rep_combo = QComboBox()
        self.upload_rep_combo.addItem("Низкий", "low")
        self.upload_rep_combo.addItem("Средний", "medium")
        self.upload_rep_combo.addItem("Высокий", "high")
        controls.addWidget(rep_label)
        controls.addWidget(self.upload_rep_combo)
        controls.addStretch(1)
        self.upload_files_btn = make_button("Загрузить файлы…", variant="primary")
        self.upload_files_btn.clicked.connect(self._upload_files)
        self.upload_dir_btn = make_button("Загрузить папку…")
        self.upload_dir_btn.clicked.connect(self._upload_directory)
        controls.addWidget(self.upload_files_btn)
        controls.addWidget(self.upload_dir_btn)
        layout.addLayout(controls)

        self.table = _make_table(
            ["Имя", "Размер", "Папка", "Репликация", "Создан"]
        )
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3, 4):
            header_view.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._update_actions)
        self.table.doubleClicked.connect(self._download_selected)
        layout.addWidget(self.table, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.download_btn = make_button("Скачать…")
        self.download_btn.clicked.connect(self._download_selected)
        self.delete_btn = make_button("Удалить", variant="danger")
        self.delete_btn.clicked.connect(self._delete_selected)
        actions.addWidget(self.download_btn)
        actions.addWidget(self.delete_btn)
        actions.addStretch(1)
        rep_title = QLabel("Репликация файла:")
        rep_title.setObjectName("muted")
        actions.addWidget(rep_title)
        self.rep_combo = QComboBox()
        self.rep_combo.addItem("Низкий (1 копия)", "low")
        self.rep_combo.addItem("Средний (≈1/4 аккаунтов)", "medium")
        self.rep_combo.addItem("Высокий (все аккаунты)", "high")
        actions.addWidget(self.rep_combo)
        self.replicate_btn = make_button("Применить")
        self.replicate_btn.clicked.connect(self._apply_replication)
        actions.addWidget(self.replicate_btn)
        layout.addLayout(actions)

        self.progress_box = QWidget()
        pl = QVBoxLayout(self.progress_box)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(4)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        pl.addWidget(self.progress_bar)
        self.progress_label = QLabel("")
        self.progress_label.setObjectName("muted")
        self.progress_label.setWordWrap(True)
        pl.addWidget(self.progress_label)
        self.progress_box.hide()
        layout.addWidget(self.progress_box)

    # -- вспомогательное ----------------------------------------------------

    def _emit_message(self, text: str) -> None:
        self.message.emit(text)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for button in (self.upload_files_btn, self.upload_dir_btn):
            button.setEnabled(not busy)
        self.folder_combo.setEnabled(not busy)
        self.upload_rep_combo.setEnabled(not busy)
        self._update_actions()

    def _update_actions(self) -> None:
        enabled = (not self._busy) and self._selected_file() is not None
        for button in (self.download_btn, self.delete_btn, self.replicate_btn):
            button.setEnabled(enabled)
        self.rep_combo.setEnabled(not self._busy)

    def _selected_file(self) -> FileInfo | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        if item is None:
            return None
        file_info = item.data(Qt.ItemDataRole.UserRole)
        return file_info if isinstance(file_info, FileInfo) else None

    def _current_filter(self) -> str | None:
        """Выбранный фильтр: None — все файлы, "" — корень, иначе путь."""
        data = self.folder_combo.currentData()
        if data is None:
            return None
        return str(data)

    def _target_folder(self) -> str:
        """Папка назначения для загрузки (выбранная в фильтре или корень)."""
        data = self.folder_combo.currentData()
        return str(data) if isinstance(data, str) else ""

    def _show_progress(self, text: str) -> None:
        self.progress_bar.setValue(0)
        self.progress_label.setText(text)
        self.progress_box.show()

    def _hide_progress(self) -> None:
        self.progress_box.hide()

    # -- данные -------------------------------------------------------------

    def refresh_folders(self) -> None:
        """Перечитать список папок для фильтра и обновить файлы."""
        try:
            folders = self.service.list_folders()
        except Exception as exc:  # noqa: BLE001
            self._emit_message(f"Ошибка: {friendly_error(exc)}")
            folders = []
        prev = self.folder_combo.currentData() if self._folders_loaded else None
        self.folder_combo.blockSignals(True)
        self.folder_combo.clear()
        self.folder_combo.addItem("Все файлы", None)
        self.folder_combo.addItem("Корень", "")
        for folder in folders:
            self.folder_combo.addItem(folder.path, folder.path)
        idx = 0
        if prev is not None:
            found = self.folder_combo.findData(prev)
            if found >= 0:
                idx = found
        self.folder_combo.setCurrentIndex(idx)
        self.folder_combo.blockSignals(False)
        self._folders_loaded = True
        self.refresh_files()

    def refresh_files(self) -> None:
        folder = self._current_filter()
        try:
            files = self.service.list_files(folder=folder, limit=1000)
        except Exception as exc:  # noqa: BLE001
            self.table.setRowCount(0)
            self._emit_message(f"Ошибка: {friendly_error(exc)}")
            return
        self._populate(files)

    def _populate(self, files: list[FileInfo]) -> None:
        self.table.setRowCount(len(files))
        for row, file_info in enumerate(files):
            name_item = QTableWidgetItem(file_info.name)
            name_item.setData(Qt.ItemDataRole.UserRole, file_info)
            name_item.setToolTip(
                f"ID: {file_info.id}\nSHA-256: {file_info.checksum or '—'}"
            )
            size_item = QTableWidgetItem(format_size(file_info.size))
            size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            folder_item = QTableWidgetItem(file_info.folder or "Корень")
            rep_item = QTableWidgetItem(file_info.replication_title)
            created_item = QTableWidgetItem(format_dt(file_info.created_at))
            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, size_item)
            self.table.setItem(row, 2, folder_item)
            self.table.setItem(row, 3, rep_item)
            self.table.setItem(row, 4, created_item)
        self.table.clearSelection()
        self.table.setCurrentCell(-1, -1)
        self._update_actions()

    def _on_folder_changed(self, _index: int) -> None:
        folder = self._current_filter()
        if isinstance(folder, str):
            self.service.remember_last_folder(folder)
        self.refresh_files()

    # -- операции -----------------------------------------------------------

    def _on_progress(self, done: int, total: int | None, label: str) -> None:
        if total:
            percent = min(100, int(done * 100 / total))
            self.progress_bar.setValue(percent)
            self.progress_label.setText(f"{label} — {done} / {total} ({percent}%)")
        else:
            self.progress_bar.setValue(0)
            self.progress_label.setText(label)

    def _on_error(self, message: str) -> None:
        self._set_busy(False)
        self._hide_progress()
        self._emit_message(f"Ошибка: {message}")

    def _upload_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Выберите файлы для загрузки", str(Path.home()), "Все файлы (*)"
        )
        if not paths:
            return
        self._start_upload(
            self.service.upload_many,
            [Path(p) for p in paths],
            f"Загрузка файлов: {len(paths)}",
        )

    def _upload_directory(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self, "Выберите папку для загрузки", str(Path.home())
        )
        if not directory:
            return
        self._start_upload(
            self.service.upload_path,
            Path(directory),
            f"Загрузка папки «{Path(directory).name}»",
        )

    def _start_upload(self, fn, path_arg, title: str) -> None:
        folder = self._target_folder()
        replication = self.upload_rep_combo.currentData()
        self._set_busy(True)
        self._show_progress(f"{title}…")
        self.runner.run(
            fn,
            path_arg,
            folder=folder,
            replication=replication,
            with_progress=True,
            on_progress=self._on_progress,
            on_done=self._on_upload_done,
            on_error=self._on_error,
        )

    def _on_upload_done(self, result: object) -> None:
        self._set_busy(False)
        self._hide_progress()
        files = result if isinstance(result, list) else [result]
        self._emit_message(f"Загружено файлов: {len(files)}")
        self.refresh_folders()

    def _download_selected(self) -> None:
        file_info = self._selected_file()
        if file_info is None:
            return
        downloads = Path.home() / "Downloads"
        base = downloads if downloads.is_dir() else Path.home()
        dest, _ = QFileDialog.getSaveFileName(
            self, "Сохранить файл", str(base / file_info.name), "Все файлы (*)"
        )
        if not dest:
            return
        self._set_busy(True)
        self._show_progress(f"Скачивание «{file_info.name}»…")
        self.runner.run(
            self.service.download_file,
            file_info.id,
            Path(dest),
            with_progress=True,
            on_progress=self._on_progress,
            on_done=self._on_download_done,
            on_error=self._on_error,
        )

    def _on_download_done(self, path: object) -> None:
        self._set_busy(False)
        self._hide_progress()
        self._emit_message(f"Файл сохранён: {path}")

    def _delete_selected(self) -> None:
        file_info = self._selected_file()
        if file_info is None:
            return
        answer = QMessageBox.question(
            self,
            "Удалить файл",
            f"Удалить «{file_info.name}» из всех хранилищ? Действие необратимо.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._set_busy(True)
        self.runner.run(
            self.service.delete_file,
            file_info.id,
            on_done=self._on_delete_done,
            on_error=self._on_error,
        )

    def _on_delete_done(self, result: object) -> None:
        self._set_busy(False)
        self._emit_message(str(result))
        self.refresh_folders()

    def _apply_replication(self) -> None:
        file_info = self._selected_file()
        if file_info is None:
            return
        level = self.rep_combo.currentData()
        self._set_busy(True)
        self._show_progress(
            f"Изменение репликации «{file_info.name}» ({level})…"
        )
        self.runner.run(
            self.service.set_replication,
            file_info.id,
            level,
            on_done=self._on_replication_done,
            on_error=self._on_error,
        )

    def _on_replication_done(self, result: object) -> None:
        self._set_busy(False)
        self._hide_progress()
        self._emit_message(str(result))
        self.refresh_files()


class FoldersPage(QWidget):
    """Дерево папок: создание, переименование, удаление."""

    message = Signal(str)

    def __init__(self, service: VfsService, runner: AsyncRunner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.runner = runner
        self._folders: list[FolderInfo] = []
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(12)

        header = QHBoxLayout()
        heading = QLabel("Папки")
        heading.setObjectName("heading")
        header.addWidget(heading)
        header.addStretch(1)
        refresh_btn = make_button("Обновить")
        refresh_btn.clicked.connect(self.refresh)
        header.addWidget(refresh_btn)
        layout.addLayout(header)

        hint = QLabel(
            "Папки структурируют файлы в хранилище. При удалении папки её файлы "
            "переносятся в корень и не теряются."
        )
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Название", "Путь"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setRootIsDecorated(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tree.itemSelectionChanged.connect(self._update_actions)
        layout.addWidget(self.tree, 1)

        buttons = QHBoxLayout()
        self.create_btn = make_button("Создать папку…", variant="primary")
        self.create_btn.clicked.connect(self._create)
        self.rename_btn = make_button("Переименовать…")
        self.rename_btn.clicked.connect(self._rename)
        self.delete_btn = make_button("Удалить", variant="danger")
        self.delete_btn.clicked.connect(self._delete)
        buttons.addWidget(self.create_btn)
        buttons.addWidget(self.rename_btn)
        buttons.addWidget(self.delete_btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self._update_actions()

    def _emit_message(self, text: str) -> None:
        self.message.emit(text)

    def _selected_folder(self) -> FolderInfo | None:
        item = self.tree.currentItem()
        if item is None:
            return None
        folder_id = item.data(0, Qt.ItemDataRole.UserRole)
        for folder in self._folders:
            if folder.id == folder_id:
                return folder
        return None

    def _update_actions(self) -> None:
        has_selection = self._selected_folder() is not None
        self.rename_btn.setEnabled(has_selection)
        self.delete_btn.setEnabled(has_selection)

    def refresh(self) -> None:
        try:
            folders = self.service.list_folders()
        except Exception as exc:  # noqa: BLE001
            self._emit_message(f"Ошибка: {friendly_error(exc)}")
            return
        self._folders = folders
        self.tree.clear()
        items: dict[str, QTreeWidgetItem] = {}
        for folder in folders:
            item = QTreeWidgetItem([folder.name, folder.path])
            item.setData(0, Qt.ItemDataRole.UserRole, folder.id)
            item.setToolTip(1, folder.path)
            items[folder.id] = item
        for folder in folders:
            item = items[folder.id]
            parent_item = items.get(folder.parent_id) if folder.parent_id else None
            if parent_item is not None:
                parent_item.addChild(item)
            else:
                self.tree.addTopLevelItem(item)
        self.tree.expandAll()
        self.tree.clearSelection()
        self.tree.setCurrentItem(None)
        self._update_actions()

    def _create(self) -> None:
        selected = self._selected_folder()
        dialog = FolderDialog(
            self, self._folders, default_parent_id=selected.id if selected else None
        )
        if dialog.exec() != FolderDialog.DialogCode.Accepted:
            return
        try:
            folder = self.service.create_folder(dialog.folder_name(), dialog.parent_id())
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Папки", friendly_error(exc))
            return
        self._emit_message(f"Создана папка «{folder.path}»")
        self.refresh()

    def _rename(self) -> None:
        folder = self._selected_folder()
        if folder is None:
            return
        new_name, ok = QInputDialog.getText(
            self, "Переименовать папку", "Новое название:", text=folder.name
        )
        if not ok or not new_name.strip():
            return
        try:
            updated = self.service.rename_folder(folder.id, new_name.strip())
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Папки", friendly_error(exc))
            return
        self._emit_message(f"Папка переименована: «{updated.path}»")
        self.refresh()

    def _delete(self) -> None:
        folder = self._selected_folder()
        if folder is None:
            return
        answer = QMessageBox.question(
            self,
            "Удалить папку",
            f"Удалить папку «{folder.path}» и вложенные папки? "
            "Файлы будут перенесены в корень.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = self.service.delete_folder(folder.id)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Папки", friendly_error(exc))
            return
        self._emit_message(result)
        self.refresh()


class AccountsPage(QWidget):
    """Аккаунты внешних хранилищ: добавление, правка, проверка, удаление."""

    message = Signal(str)

    def __init__(self, service: VfsService, runner: AsyncRunner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.runner = runner
        self._accounts: list[AccountInfo] = []
        self._busy = False
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(12)

        header = QHBoxLayout()
        heading = QLabel("Хранилища")
        heading.setObjectName("heading")
        header.addWidget(heading)
        header.addStretch(1)
        refresh_btn = make_button("Обновить")
        refresh_btn.clicked.connect(self.refresh)
        header.addWidget(refresh_btn)
        layout.addLayout(header)

        hint = QLabel(
            "Аккаунты внешних хранилищ (FTP, FTPS, SFTP, IMAP, WebDAV, S3, VK, SMB), "
            "по которым распределяются зашифрованные части файлов. Пароли шифруются "
            "ключом пользователя и в открытом виде не хранятся."
        )
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.table = _make_table(
            ["Название", "Тип", "Хост", "Логин", "Путь", "Вкл.", "Частей"]
        )
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, 7):
            header_view.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._update_actions)
        self.table.doubleClicked.connect(self._edit)
        layout.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.add_btn = make_button("Добавить аккаунт…", variant="primary")
        self.add_btn.clicked.connect(self._add)
        self.edit_btn = make_button("Изменить…")
        self.edit_btn.clicked.connect(self._edit)
        self.delete_btn = make_button("Удалить", variant="danger")
        self.delete_btn.clicked.connect(self._delete)
        self.test_btn = make_button("Проверить подключение")
        self.test_btn.clicked.connect(self._test)
        buttons.addWidget(self.add_btn)
        buttons.addWidget(self.edit_btn)
        buttons.addWidget(self.delete_btn)
        buttons.addWidget(self.test_btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self._update_actions()

    def _emit_message(self, text: str) -> None:
        self.message.emit(text)

    def _selected(self) -> AccountInfo | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        if item is None:
            return None
        acc = item.data(Qt.ItemDataRole.UserRole)
        return acc if isinstance(acc, AccountInfo) else None

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.add_btn.setEnabled(not busy)
        self._update_actions()

    def _update_actions(self) -> None:
        has_selection = self._selected() is not None
        self.edit_btn.setEnabled(has_selection and not self._busy)
        self.delete_btn.setEnabled(has_selection and not self._busy)
        self.test_btn.setEnabled(has_selection and not self._busy)

    def refresh(self) -> None:
        try:
            accounts = self.service.list_accounts()
        except Exception as exc:  # noqa: BLE001
            self._emit_message(f"Ошибка: {friendly_error(exc)}")
            return
        self._accounts = accounts
        self.table.setRowCount(len(accounts))
        for row, acc in enumerate(accounts):
            title_item = QTableWidgetItem(acc.title)
            title_item.setData(Qt.ItemDataRole.UserRole, acc)
            title_item.setToolTip(f"ID: {acc.id}")
            self.table.setItem(row, 0, title_item)
            self.table.setItem(row, 1, QTableWidgetItem(acc.driver))
            self.table.setItem(row, 2, QTableWidgetItem(acc.host or "—"))
            self.table.setItem(row, 3, QTableWidgetItem(acc.login))
            self.table.setItem(row, 4, QTableWidgetItem(acc.path or "—"))
            enabled_item = QTableWidgetItem("Да" if acc.enabled else "Нет")
            enabled_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, 5, enabled_item)
            nodes_item = QTableWidgetItem(str(acc.nodes_count))
            nodes_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row, 6, nodes_item)
        self.table.clearSelection()
        self.table.setCurrentCell(-1, -1)
        self._update_actions()

    def _add(self) -> None:
        dialog = AccountDialog(self, self.service, self.runner)
        if dialog.exec() != AccountDialog.DialogCode.Accepted:
            return
        payload = dialog.account_input()
        self._set_busy(True)
        self.runner.run(
            self.service.create_account,
            payload,
            on_done=self._on_created,
            on_error=self._on_error,
        )

    def _on_created(self, account: object) -> None:
        self._set_busy(False)
        title = getattr(account, "title", "аккаунт")
        self._emit_message(f"Аккаунт «{title}» добавлен")
        self.refresh()

    def _edit(self) -> None:
        acc = self._selected()
        if acc is None:
            return
        dialog = AccountDialog(self, self.service, self.runner, account=acc)
        if dialog.exec() != AccountDialog.DialogCode.Accepted:
            return
        changes = dialog.account_changes()
        self._set_busy(True)
        self.runner.run(
            self.service.update_account,
            acc.id,
            changes,
            on_done=self._on_updated,
            on_error=self._on_error,
        )

    def _on_updated(self, account: object) -> None:
        self._set_busy(False)
        title = getattr(account, "title", "аккаунт")
        self._emit_message(f"Аккаунт «{title}» сохранён")
        self.refresh()

    def _delete(self) -> None:
        acc = self._selected()
        if acc is None:
            return
        try:
            impact = self.service.account_delete_impact(acc.id)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Хранилища", friendly_error(exc))
            return
        if impact.will_destroy_files:
            text = (
                f"Это последний доступный аккаунт хранилища. При удалении "
                f"безвозвратно уничтожатся все файлы ({impact.nodes_count} частей). "
                "Продолжить?"
            )
        elif impact.nodes_count:
            text = (
                f"В аккаунте размещено {impact.nodes_count} частей файлов. "
                "Они будут перенесены в другие включённые аккаунты. Продолжить?"
            )
        else:
            text = "Удалить аккаунт хранилища?"
        answer = QMessageBox.question(
            self,
            "Удалить аккаунт",
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._set_busy(True)
        self.runner.run(
            self.service.delete_storage_account,
            acc.id,
            on_done=self._on_deleted,
            on_error=self._on_error,
        )

    def _on_deleted(self, result: object) -> None:
        self._set_busy(False)
        self._emit_message(str(result))
        self.refresh()

    def _test(self) -> None:
        acc = self._selected()
        if acc is None:
            return
        self._set_busy(True)
        self._emit_message(f"Проверка подключения «{acc.title}»…")
        self.runner.run(
            self.service.test_existing_account,
            acc.id,
            on_done=self._on_test_ok,
            on_error=self._on_error,
        )

    def _on_test_ok(self, _result: object) -> None:
        self._set_busy(False)
        self._emit_message("Подключение установлено")

    def _on_error(self, message: str) -> None:
        self._set_busy(False)
        self._emit_message(f"Ошибка: {message}")


class StatusPage(QWidget):
    """Сводное состояние приложения (БД, профиль, файлы, ключи)."""

    open_settings = Signal()

    ROWS: list[tuple[str, str]] = [
        ("user", "Пользователь"),
        ("db", "База данных"),
        ("backend", "Тип БД"),
        ("db_url", "URL БД"),
        ("config_dir", "Каталог настроек"),
        ("data_dir", "Каталог данных"),
        ("app_env", "Режим приложения"),
        ("smtp", "SMTP"),
        ("chunk", "Размер части файла"),
        ("accounts", "Аккаунты хранилищ"),
        ("files", "Файлы"),
        ("total_size", "Объём файлов"),
        ("key", "Ключ пользователя"),
        ("worker", "Фоновый worker частей"),
        ("tasks", "Активные загрузки"),
        ("version", "Версия GUI"),
    ]

    def __init__(self, service: VfsService, runner: AsyncRunner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.runner = runner
        self._values: dict[str, QLabel] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(12)
        header = QHBoxLayout()
        heading = QLabel("Статус")
        heading.setObjectName("heading")
        header.addWidget(heading)
        header.addStretch(1)
        refresh_btn = make_button("Обновить")
        refresh_btn.clicked.connect(self.refresh)
        settings_btn = make_button("Настройки подключения…")
        settings_btn.clicked.connect(self.open_settings.emit)
        header.addWidget(refresh_btn)
        header.addWidget(settings_btn)
        layout.addLayout(header)

        card = QFrame()
        card.setObjectName("card")
        grid = QGridLayout(card)
        grid.setContentsMargins(20, 16, 20, 16)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(8)
        for row, (key, title) in enumerate(self.ROWS):
            title_label = QLabel(title)
            title_label.setObjectName("muted")
            value_label = QLabel("—")
            value_label.setWordWrap(True)
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(title_label, row, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(value_label, row, 1)
            self._values[key] = value_label
        grid.setColumnStretch(1, 1)
        layout.addWidget(card)
        layout.addStretch(1)

    def _set(self, key: str, value: str, state: str | None = None) -> None:
        label = self._values[key]
        label.setText(value)
        if state is not None:
            _set_label_state(label, value, state)

    def refresh(self) -> None:
        try:
            st = self.service.status()
        except Exception as exc:  # noqa: BLE001
            for key in self._values:
                self._set(key, "—")
            self._set("db", f"Ошибка: {friendly_error(exc)}", "error")
            return
        self._set("user", st.user.username if st.user else "не выполнен вход")
        self._set("db", "подключена" if st.db_ok else "недоступна", None if st.db_ok else "error")
        if st.db_ok:
            self._set("db", "подключена", "success")
        self._set("backend", st.backend)
        self._set("db_url", st.db_url)
        self._set("config_dir", st.config_dir)
        self._set("data_dir", st.data_dir)
        self._set(
            "app_env",
            "prod (2FA по e-mail)" if st.app_env == "prod" else f"{st.app_env} (без 2FA)",
        )
        self._set("smtp", "настроен" if st.smtp_configured else "не настроен (письма в лог)")
        self._set("chunk", format_size(st.chunk_size))
        self._set("accounts", f"{st.accounts_total} (включено: {st.accounts_enabled})")
        self._set("files", str(st.files_total))
        self._set("total_size", format_size(st.files_size_total))
        self._set("key", "загружен в память" if st.key_loaded else "не загружен")
        self._set("worker", st.extra.get("worker", "—"))
        self._set("tasks", st.extra.get("active_tasks", "0"))
        self._set("version", st.extra.get("version", "—"))
