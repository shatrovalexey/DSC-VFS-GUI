"""Мобильное приложение DSC-VFS на Kivy (общий сервисный слой с desktop).

Приложение использует ядро dsc-vfs-core напрямую через `VfsService` и
локальную SQLite-базу (на Android/iOS PostgreSQL недоступен). На desktop
Kivy-приложение можно запустить для разработки и проверки: интерфейс тот же.
"""

from __future__ import annotations

import threading
from functools import partial
from pathlib import Path

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.factory import Factory
from kivy.graphics import Color, Rectangle
from kivy.metrics import dp
from kivy.properties import BooleanProperty, NumericProperty, StringProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.checkbox import CheckBox
from kivy.uix.filechooser import FileChooserListView
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.screenmanager import NoTransition, Screen, ScreenManager
from kivy.uix.scrollview import ScrollView

from ..config import APP_TITLE, APP_VERSION, DB_MODE_SQLITE
from ..errors import friendly_error
from ..models import (
    REPLICATION_TITLES,
    AccountInput,
    FileInfo,
    format_size,
)
from ..service import VfsService
from .widgets import (
    DARK,
    ERROR,
    MUTED,
    SUCCESS,
    AccountRow,
    CardBox,
    FileRow,
    FlatButton,
    FolderRow,
    InputBox,
    LightSpinner,
    flat_button,
    label,
)

REPLICATION_BY_TITLE = {v: k for k, v in REPLICATION_TITLES.items()}
REPLICATION_TITLE = {k: v for k, v in REPLICATION_TITLES.items()}
DRIVER_LIST = ["ftp", "ftps", "sftp", "imap", "webdav", "s3", "vk", "smb"]

_KV_LOADED = False


class MobileScreen(Screen):
    """Экран с однотонным светлым фоном."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        with self.canvas.before:
            Color(0.957, 0.965, 0.984, 1)
            self._bg_rect = Rectangle(pos=self.pos, size=self.size)
        self.bind(
            pos=lambda inst, value: setattr(inst._bg_rect, "pos", value),
            size=lambda inst, value: setattr(inst._bg_rect, "size", value),
        )


class LoginScreen(MobileScreen):
    pass


class RegisterScreen(MobileScreen):
    pass


class VerifyScreen(MobileScreen):
    pass


class TwoFactorScreen(MobileScreen):
    pass


class ForceChangeScreen(MobileScreen):
    pass


class MainScreen(MobileScreen):
    pass


class SettingsScreen(MobileScreen):
    pass


class FilesPane(Screen):
    pass


class FoldersPane(Screen):
    pass


class AccountsPane(Screen):
    pass


class StatusPane(Screen):
    pass


class MessagePopup(Popup):
    """Модальное сообщение с прокруткой (ошибки, журнал, подтверждения)."""

    def __init__(self, title: str, message: str, **kwargs):
        kwargs.setdefault("size_hint", (0.9, 0.62))
        super().__init__(title=title, **kwargs)
        box = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(10))
        scroll = ScrollView(do_scroll_x=False)
        lbl = Label(
            text=message, color=DARK, size_hint_y=None, halign="left", valign="top"
        )
        lbl.bind(
            width=lambda inst, value: setattr(inst, "text_size", (value, None)),
            texture_size=lambda inst, value: setattr(inst, "height", value[1] + dp(8)),
        )
        scroll.add_widget(lbl)
        box.add_widget(scroll)
        box.add_widget(flat_button("OK", self.dismiss, primary=True))
        self.content = box


class ConfirmPopup(Popup):
    """Подтверждение опасного действия."""

    def __init__(self, title: str, message: str, on_yes, **kwargs):
        kwargs.setdefault("size_hint", (0.9, 0.48))
        super().__init__(title=title, **kwargs)
        box = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(10))
        lbl = Label(text=message, color=DARK, halign="center", valign="middle")
        lbl.bind(width=lambda inst, value: setattr(inst, "text_size", (value, None)))
        box.add_widget(lbl)
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        row.add_widget(flat_button("Отмена", self.dismiss))
        row.add_widget(flat_button("Продолжить", lambda: self._yes(on_yes), danger=True))
        box.add_widget(row)
        self.content = box

    def _yes(self, on_yes) -> None:
        self.dismiss()
        on_yes()


class InputPopup(Popup):
    """Ввод одной строки (переименование, e-mail для восстановления)."""

    def __init__(self, title: str, hint: str, default: str, on_ok, **kwargs):
        kwargs.setdefault("size_hint", (0.9, 0.42))
        super().__init__(title=title, **kwargs)
        self._on_ok = on_ok
        box = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(10))
        box.add_widget(label(hint, color=MUTED, font_size=12, height=20))
        self.input = InputBox(text=default, hint_text=hint)
        box.add_widget(self.input)
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        row.add_widget(flat_button("Отмена", self.dismiss))
        row.add_widget(flat_button("OK", self._ok, primary=True))
        box.add_widget(row)
        self.content = box

    def _ok(self) -> None:
        value = self.input.text
        self.dismiss()
        self._on_ok(value)


class FileChooserPopup(Popup):
    """Выбор файлов/папки на устройстве."""

    def __init__(self, *, dirselect: bool = False, multiselect: bool = False,
                 on_select, start_dir: Path | None = None, **kwargs):
        kwargs.setdefault("size_hint", (0.96, 0.92))
        super().__init__(
            title="Выберите папку" if dirselect else "Выберите файлы", **kwargs
        )
        self._on_select = on_select
        self._dirselect = dirselect
        box = BoxLayout(orientation="vertical", padding=dp(6), spacing=dp(6))
        path = str(start_dir or Path.home())
        if not Path(path).is_dir():
            path = str(Path.home())
        self.chooser = FileChooserListView(
            path=path, dirselect=dirselect, multiselect=multiselect
        )
        box.add_widget(self.chooser)
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        row.add_widget(flat_button("Отмена", self.dismiss))
        row.add_widget(flat_button("Выбрать", self._choose, primary=True))
        box.add_widget(row)
        self.content = box

    def _choose(self) -> None:
        selection = list(self.chooser.selection or [])
        if not selection:
            MessagePopup("Выбор", "Ничего не выбрано").open()
            return
        self.dismiss()
        if self._dirselect:
            self._on_select(selection[0])
        else:
            self._on_select(selection)


class RootScreenManager(ScreenManager):
    """Корневой менеджер экранов (создаётся программно)."""


class MobileApp(App):
    """Kivy-приложение DSC-VFS."""

    backend_text = StringProperty("БД: SQLite (локально)")
    user_text = StringProperty("")
    progress_visible = BooleanProperty(False)
    progress_value = NumericProperty(0)
    progress_text = StringProperty("")
    banner_text = StringProperty("")
    status_text = StringProperty("")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.service: VfsService | None = None
        self._owns_service = False
        self._pending_email = ""
        self._pending_password = ""
        self._auth_busy = False
        self._banner_event = None
        self._folders = []
        self._startup_error: str | None = None
        self.sm: ScreenManager | None = None

    # -- жизненный цикл -----------------------------------------------------

    def _load_kv(self) -> None:
        global _KV_LOADED
        if _KV_LOADED:
            return
        for cls in (
            FlatButton, InputBox, LightSpinner, CardBox,
            LoginScreen, RegisterScreen, VerifyScreen, TwoFactorScreen,
            ForceChangeScreen, MainScreen, SettingsScreen,
            FilesPane, FoldersPane, AccountsPane, StatusPane,
        ):
            Factory.register(cls.__name__, cls=cls)
        from kivy.lang import Builder

        Builder.load_file(str(Path(__file__).with_name("dscvfs.kv")))
        _KV_LOADED = True

    def build(self):
        self.title = f"{APP_TITLE} — мобильный клиент"
        self._load_kv()
        if self.service is None:
            self.service = VfsService(
                default_db_mode=DB_MODE_SQLITE,
                use_chunk_worker=False,
                connect=False,
            )
            self._owns_service = True
            try:
                self.service.start()
            except Exception as exc:  # noqa: BLE001
                self._startup_error = friendly_error(exc)
        self.sm = ScreenManager(transition=NoTransition())
        self.sm.add_widget(LoginScreen())
        self.sm.add_widget(RegisterScreen())
        self.sm.add_widget(VerifyScreen())
        self.sm.add_widget(TwoFactorScreen())
        self.sm.add_widget(ForceChangeScreen())
        self.sm.add_widget(MainScreen())
        self.sm.add_widget(SettingsScreen())
        try:
            self.sm.get_screen("main").ids.tabs.transition = NoTransition()
        except Exception:  # noqa: BLE001
            pass
        # Первый экран ScreenManager не раскладывает детей до перехода
        # (особенно с NoTransition), поэтому стартуем с регистрации и
        # переходим на вход уже штатным переключением экранов.
        self.sm.current = "register"
        # ScreenManager сам не выставляет размеры неактивным экранам, а
        # NoTransition не делает этого и при переключении — подгоняем вручную.
        self.sm.bind(current=self._on_screen_change)
        Window.bind(size=self._on_window_resize)
        self._fit_screens()
        Clock.schedule_once(lambda _dt: self._fit_screens(), 0)
        return self.sm

    def _fit_screens(self) -> None:
        """Подогнать размеры экранов под окно (важно для NoTransition)."""
        if self.sm is None:
            return
        size = Window.size
        self.sm.size = size
        for screen in self.sm.screens:
            screen.size = size
            screen.pos = (0, 0)
        # Экран — RelativeLayout: после ручной смены size его детей нужно
        # разложить явно (NoTransition сам этого не делает).
        self._sync_tab_size()
        self._force_layout()

    def _force_layout(self, widget=None) -> None:
        """Принудительно разложить дерево виджетов текущего экрана.

        ScreenManager с NoTransition не пересчитывает layout после смены
        размера экрана (в частности, для первого экрана при старте).
        """
        if widget is None:
            if self.sm is None:
                return
            widget = self.sm
        # Снизу вверх: сначала пересчитываются дочерние контейнеры (их
        # minimum_height/размеры), потом родители раскладывают детей.
        for child in list(widget.children):
            self._force_layout(child)
        do_layout = getattr(widget, "do_layout", None)
        if callable(do_layout):
            try:
                do_layout()
            except Exception:  # noqa: BLE001 - layout не должен ронять приложение
                pass

    def _sync_tab_size(self) -> None:
        """Подогнать активную вкладку и её экран под размер контента."""
        if self.sm is None:
            return
        try:
            tabs = self.sm.get_screen("main").ids.tabs
        except Exception:  # noqa: BLE001
            return
        current = tabs.current_screen
        if current is not None and tabs.size[0] > 0 and tabs.size[1] > 0:
            current.size = tabs.size
            current.pos = tabs.pos
            current.do_layout()

    def _on_screen_change(self, _sm, name: str) -> None:
        if self.sm is None:
            return
        try:
            screen = self.sm.get_screen(name)
        except Exception:  # noqa: BLE001
            return
        screen.size = self.sm.size
        screen.pos = (0, 0)
        screen.do_layout()
        Clock.schedule_once(lambda _dt: self._force_layout(), 0)

    def _on_window_resize(self, _window, _size) -> None:
        self._fit_screens()

    def on_start(self):
        self._fit_screens()
        self._update_backend_text()
        if self._startup_error:
            self.show_message("Ошибка запуска", self._startup_error)
        if self.service is not None and self.service.is_authenticated:
            self._enter_main()
        else:
            self._reset_login()
        Clock.schedule_once(lambda _dt: self._force_layout(), 0.05)

    def on_stop(self):
        if self._owns_service and self.service is not None:
            try:
                self.service.close()
            except Exception:  # noqa: BLE001
                pass

    # -- навигация и сообщения ---------------------------------------------

    def show_screen(self, name: str) -> None:
        if self.sm is not None:
            self.sm.current = name

    def show_message(self, title: str, message: str) -> None:
        MessagePopup(title=title, message=message).open()

    def notify(self, text: str, duration: float = 4.0) -> None:
        """Показать строку-уведомление над вкладками."""
        self.banner_text = text
        if self._banner_event is not None:
            self._banner_event.cancel()
        self._banner_event = Clock.schedule_once(
            lambda _dt: setattr(self, "banner_text", ""), duration
        )

    def _update_backend_text(self) -> None:
        if self.service is not None and self.service.is_sqlite:
            self.backend_text = "БД: SQLite (локальный файл)"
        else:
            self.backend_text = "БД: PostgreSQL"

    def _reset_login(self) -> None:
        scr = self.sm.get_screen("login")
        email = ""
        if self.service is not None:
            email = self.service.gui_config.last_email or ""
        scr.ids.email_input.text = email
        scr.ids.password_input.text = ""
        scr.ids.msg_label.text = ""
        self.sm.get_screen("register").ids.msg_label.text = ""
        self.sm.get_screen("verify").ids.msg_label.text = ""
        self.sm.get_screen("twofa").ids.msg_label.text = ""
        self.sm.get_screen("force_change").ids.msg_label.text = ""
        self.sm.current = "login"

    # -- фоновые задачи -----------------------------------------------------

    def _update_progress(self, done: int, total: int | None, text: str, _dt) -> None:
        self.progress_visible = True
        if total:
            self.progress_value = min(100, int(done * 100 / total))
            self.progress_text = f"{text} — {done} / {total}"
        else:
            self.progress_value = 0
            self.progress_text = str(text)

    def _async_done(self, result, on_done, with_progress: bool, _dt) -> None:
        if with_progress:
            self.progress_visible = False
        if on_done is not None:
            on_done(result)

    def _async_error(self, message: str, on_error, _dt) -> None:
        self.progress_visible = False
        if on_error is not None:
            on_error(message)
        else:
            self.show_message("Ошибка", message)

    def run_async(self, fn, *args, on_done=None, on_error=None,
                  with_progress: bool = False, progress_label: str = "", **kwargs) -> None:
        """Выполнить операцию ядра в фоне; результат вернуть в UI-поток."""
        if self.service is None:
            return
        if with_progress:
            self.progress_visible = True
            self.progress_value = 0
            self.progress_text = progress_label

            def _progress_cb(done, total, text):
                Clock.schedule_once(
                    partial(self._update_progress, done, total, text), 0
                )

            kwargs["progress_cb"] = _progress_cb

        def _worker():
            try:
                result = fn(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001 - показываем пользователю
                message = friendly_error(exc)
                Clock.schedule_once(partial(self._async_error, message, on_error), 0)
            else:
                Clock.schedule_once(
                    partial(self._async_done, result, on_done, with_progress), 0
                )

        threading.Thread(target=_worker, daemon=True, name="dsc-vfs-mobile").start()

    def _operation_error(self, message: str) -> None:
        self.progress_visible = False
        self.show_message("Ошибка", message)

    # -- аутентификация -----------------------------------------------------

    def _set_auth_busy(self, busy: bool) -> None:
        self._auth_busy = busy

    def _auth_error(self, screen_name: str, message: str) -> None:
        self._set_auth_busy(False)
        self.sm.get_screen(screen_name).ids.msg_label.text = message

    def login(self) -> None:
        if self.service is None or self._auth_busy:
            return
        scr = self.sm.get_screen("login")
        email = scr.ids.email_input.text.strip()
        password = scr.ids.password_input.text
        if not email or not password:
            scr.ids.msg_label.text = "Введите e-mail и пароль"
            return
        scr.ids.msg_label.text = "Выполняется вход…"
        self._set_auth_busy(True)
        self.run_async(
            self.service.login,
            email,
            password,
            on_done=self._on_login_done,
            on_error=lambda message: self._auth_error("login", message),
        )

    def _on_login_done(self, outcome) -> None:
        self._set_auth_busy(False)
        if outcome.two_factor_required:
            self._pending_email = (
                self.sm.get_screen("login").ids.email_input.text.strip().lower()
            )
            scr = self.sm.get_screen("twofa")
            scr.ids.info_label.text = (
                f"На адрес {self._pending_email} отправлен одноразовый код. "
                "Введите его для входа."
            )
            scr.ids.code_input.text = ""
            scr.ids.msg_label.text = ""
            self.sm.current = "twofa"
            return
        if outcome.user is not None and outcome.user.must_change_password:
            self._pending_password = self.sm.get_screen("login").ids.password_input.text
            self.sm.get_screen("force_change").ids.msg_label.text = ""
            self.sm.current = "force_change"
            return
        self._enter_main()

    def show_screen_register(self) -> None:
        self.sm.current = "register"

    def register(self) -> None:
        if self.service is None or self._auth_busy:
            return
        scr = self.sm.get_screen("register")
        email = scr.ids.email_input.text.strip().lower()
        password = scr.ids.password_input.text
        repeat = scr.ids.repeat_input.text
        if "@" not in email or "." not in email.rpartition("@")[2]:
            scr.ids.msg_label.text = "Введите корректный e-mail"
            return
        if len(password) < 6:
            scr.ids.msg_label.text = "Пароль должен содержать не менее 6 символов"
            return
        if password != repeat:
            scr.ids.msg_label.text = "Пароли не совпадают"
            return
        self._pending_email = email
        self._pending_password = password
        scr.ids.msg_label.text = "Создание аккаунта…"
        self._set_auth_busy(True)
        self.run_async(
            self.service.register,
            email,
            password,
            on_done=self._on_register_done,
            on_error=lambda message: self._auth_error("register", message),
        )

    def _on_register_done(self, user) -> None:
        self._set_auth_busy(False)
        username = getattr(user, "username", self._pending_email)
        self._pending_email = username
        text = f"Код подтверждения отправлен на {username}."
        if self.service is not None and not self.service.settings.smtp_host:
            text += (
                "\nSMTP не настроен — код записан в журнал приложения. "
                "Нажмите «Показать журнал»."
            )
        scr = self.sm.get_screen("verify")
        scr.ids.info_label.text = text
        scr.ids.code_input.text = ""
        scr.ids.msg_label.text = ""
        self.sm.current = "verify"

    def verify(self) -> None:
        if self.service is None or self._auth_busy:
            return
        scr = self.sm.get_screen("verify")
        code = scr.ids.code_input.text.strip()
        if not code:
            scr.ids.msg_label.text = "Введите код из письма"
            return
        if not self._pending_email:
            scr.ids.msg_label.text = "Войдите с e-mail и паролем"
            return
        scr.ids.msg_label.text = "Проверка кода…"
        self._set_auth_busy(True)
        self.run_async(
            self.service.verify_email,
            self._pending_email,
            code,
            self._pending_password or None,
            on_done=lambda _user: self._on_auth_success(),
            on_error=lambda message: self._auth_error("verify", message),
        )

    def twofa(self) -> None:
        if self.service is None or self._auth_busy:
            return
        scr = self.sm.get_screen("twofa")
        code = scr.ids.code_input.text.strip()
        if not code:
            scr.ids.msg_label.text = "Введите код из письма"
            return
        scr.ids.msg_label.text = "Проверка кода…"
        self._set_auth_busy(True)
        self.run_async(
            self.service.complete_2fa,
            code,
            on_done=lambda _user: self._on_auth_success(),
            on_error=lambda message: self._auth_error("twofa", message),
        )

    def forced_change(self) -> None:
        if self.service is None or self._auth_busy:
            return
        scr = self.sm.get_screen("force_change")
        old = scr.ids.old_input.text
        new = scr.ids.new_input.text
        repeat = scr.ids.repeat_input.text
        if not old or not new:
            scr.ids.msg_label.text = "Заполните все поля"
            return
        if len(new) < 6:
            scr.ids.msg_label.text = "Новый пароль должен содержать не менее 6 символов"
            return
        if new != repeat:
            scr.ids.msg_label.text = "Новые пароли не совпадают"
            return
        scr.ids.msg_label.text = "Смена пароля…"
        self._set_auth_busy(True)
        self.run_async(
            self.service.change_password,
            old,
            new,
            on_done=lambda _result: self._on_auth_success(),
            on_error=lambda message: self._auth_error("force_change", message),
        )

    def forgot_password(self) -> None:
        email = self.sm.get_screen("login").ids.email_input.text.strip()
        if not email:
            InputPopup(
                "Восстановление пароля", "E-mail", "", self._do_forgot
            ).open()
            return
        self._do_forgot(email)

    def _do_forgot(self, email: str) -> None:
        if self.service is None or not email.strip():
            return
        scr = self.sm.get_screen("login")
        scr.ids.msg_label.text = "Отправка инструкций…"
        self.run_async(
            self.service.reset_password,
            email.strip(),
            on_done=lambda message: setattr(scr.ids.msg_label, "text", str(message)),
            on_error=lambda message: setattr(scr.ids.msg_label, "text", message),
        )

    def back_to_login(self) -> None:
        self._pending_email = ""
        self._pending_password = ""
        self._reset_login()

    def logout_from_change(self) -> None:
        if self.service is not None:
            self.service.logout()
        self.back_to_login()

    def show_log_popup(self) -> None:
        if self.service is None:
            return
        path = Path(self.service.settings.log_file)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")[-4000:]
        except OSError as exc:
            text = f"Не удалось прочитать журнал {path}: {exc}"
        self.show_message("Журнал приложения", text or "Журнал пуст")

    def _on_auth_success(self) -> None:
        self._set_auth_busy(False)
        self._pending_password = ""
        self.sm.get_screen("login").ids.password_input.text = ""
        self._enter_main()

    def _enter_main(self) -> None:
        user = self.service.current_user() if self.service is not None else None
        self.user_text = user.username if user else ""
        self.banner_text = ""
        self.sm.current = "main"
        self.switch_tab(0)
        self.refresh_main()

    def logout(self) -> None:
        if self.service is None:
            return
        if self._auth_busy:
            self.notify("Дождитесь завершения операции")
            return
        self.service.logout()
        self.back_to_login()

    # -- основная оболочка и обновление списков ----------------------------

    def switch_tab(self, index: int) -> None:
        main = self.sm.get_screen("main")
        names = ["files", "folders", "accounts", "status"]
        if not 0 <= index < len(names):
            return
        tabs = main.ids.tabs
        tabs.current = names[index]
        pane = tabs.get_screen(names[index])
        pane.size = tabs.size
        pane.pos = tabs.pos
        Clock.schedule_once(lambda _dt: self._sync_tab_size(), 0)
        if index == 0:
            self.refresh_files()
        elif index == 1:
            self.refresh_folders()
        elif index == 2:
            self.refresh_accounts()
        else:
            self.refresh_status()

    def refresh_main(self) -> None:
        self.refresh_files()
        self.refresh_folders()
        self.refresh_accounts()
        self.refresh_status()

    def _files_pane(self):
        return self.sm.get_screen("main").ids.tabs.get_screen("files")

    def _folders_pane(self):
        return self.sm.get_screen("main").ids.tabs.get_screen("folders")

    def _accounts_pane(self):
        return self.sm.get_screen("main").ids.tabs.get_screen("accounts")

    def _selected_target_folder(self) -> str:
        text = self._files_pane().ids.folder_spinner.text
        if text in ("Все файлы", "Корень"):
            return ""
        return text

    def _selected_replication(self) -> str:
        text = self._files_pane().ids.rep_spinner.text
        return REPLICATION_BY_TITLE.get(text, "low")

    def on_folder_filter_change(self, text: str) -> None:
        if self.sm is None or self.sm.current != "main":
            return
        if self.service is None or not self.service.is_authenticated:
            return
        self._refresh_file_list()

    def refresh_files(self) -> None:
        if self.service is None or not self.service.is_authenticated:
            return
        try:
            folders = self.service.list_folders()
        except Exception as exc:  # noqa: BLE001
            self._operation_error(friendly_error(exc))
            return
        self._folders = folders
        pane = self._files_pane()
        spinner = pane.ids.folder_spinner
        current = spinner.text
        values = ["Все файлы", "Корень"] + [f.path for f in folders]
        spinner.values = values
        spinner.text = current if current in values else "Все файлы"
        self._refresh_file_list()

    def _refresh_file_list(self) -> None:
        if self.service is None or not self.service.is_authenticated:
            return
        spinner = self._files_pane().ids.folder_spinner
        current = spinner.text
        if current == "Все файлы":
            folder = None
        elif current == "Корень":
            folder = ""
        else:
            folder = current
        try:
            files = self.service.list_files(folder=folder, limit=500)
        except Exception as exc:  # noqa: BLE001
            self._operation_error(friendly_error(exc))
            return
        container = self._files_pane().ids.files_list
        container.clear_widgets()
        if not files:
            container.add_widget(
                label(
                    "Файлов пока нет. Загрузите файл или папку.",
                    color=MUTED, font_size=13, height=48, wrap=True,
                )
            )
            return
        for file_info in files:
            container.add_widget(FileRow(file_info, self.open_file_actions))

    # -- файлы --------------------------------------------------------------

    def _default_download_dir(self) -> Path:
        home = Path.home()
        downloads = home / "Downloads"
        if downloads.is_dir():
            return downloads
        return Path(self.service.settings.data_dir) / "downloads" if self.service else home

    def _default_download_path(self, file_name: str) -> Path:
        base = self._default_download_dir()
        try:
            base.mkdir(parents=True, exist_ok=True)
        except OSError:
            base = Path(self.service.settings.data_dir) if self.service else Path.home()
        return base / file_name

    def _chooser_start_dir(self) -> Path:
        candidates = [
            Path("/storage/emulated/0"),
            self._default_download_dir(),
            Path.home(),
        ]
        for path in candidates:
            if path.is_dir():
                return path
        return Path.home()

    def choose_files(self) -> None:
        if self.service is None or not self.service.is_authenticated:
            return

        def _selected(paths):
            paths = [p for p in paths if p]
            if not paths:
                return
            self.run_async(
                self.service.upload_many,
                [Path(p) for p in paths],
                folder=self._selected_target_folder(),
                replication=self._selected_replication(),
                with_progress=True,
                progress_label=f"Загрузка: {len(paths)}",
                on_done=self._after_upload,
                on_error=self._operation_error,
            )

        from kivy.utils import platform

        if platform == "android":
            from .saf import pick_files

            pick_files(
                _selected,
                multiple=True,
                on_error=lambda msg: self.notify(msg),
            )
            return

        FileChooserPopup(
            dirselect=False,
            multiselect=True,
            on_select=_selected,
            start_dir=self._chooser_start_dir(),
        ).open()

    def choose_folder(self) -> None:
        if self.service is None or not self.service.is_authenticated:
            return

        def _selected(path):
            if not path:
                return
            target = self._selected_target_folder()
            replication = self._selected_replication()
            folder_path = Path(path)
            self.run_async(
                self.service.upload_path,
                folder_path,
                folder=target,
                replication=replication,
                with_progress=True,
                progress_label=f"Загрузка папки «{folder_path.name}»",
                on_done=self._after_upload,
                on_error=self._operation_error,
            )

        from kivy.utils import platform

        if platform == "android":
            from .saf import pick_folder

            pick_folder(_selected, on_error=lambda msg: self.notify(msg))
            return

        FileChooserPopup(
            dirselect=True,
            multiselect=False,
            on_select=_selected,
            start_dir=self._chooser_start_dir(),
        ).open()

    def _after_upload(self, result) -> None:
        count = len(result) if isinstance(result, list) else 1
        self.notify(f"Загружено файлов: {count}")
        self.refresh_files()
        self.refresh_folders()

    def open_file_actions(self, file_info: FileInfo) -> None:
        if self.service is None:
            return
        box = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(6))
        box.add_widget(label(file_info.name, bold=True, color=DARK, font_size=15,
                             height=24, shorten=True))
        box.add_widget(label(
            f"Размер: {format_size(file_info.size)} · Папка: {file_info.folder or 'Корень'}",
            color=MUTED, font_size=12, height=20, shorten=True,
        ))
        box.add_widget(label(
            f"Репликация: {file_info.replication_title}",
            color=MUTED, font_size=12, height=20,
        ))
        box.add_widget(label("Сохранить на устройство:", color=DARK, font_size=12, height=20))
        self._dest_input = InputBox(
            text=str(self._default_download_path(file_info.name)),
            hint_text="/путь/к/файлу",
        )
        box.add_widget(self._dest_input)
        scroll = ScrollView(do_scroll_x=False)
        scroll.add_widget(box)
        content = BoxLayout(orientation="vertical", padding=dp(10), spacing=dp(6))
        content.add_widget(scroll)
        content.add_widget(flat_button(
            "Скачать",
            lambda: self._start_download(file_info, self._dest_input.text, popup),
            primary=True,
        ))
        content.add_widget(label("Изменить уровень репликации:", color=DARK, font_size=12, height=20))
        self._rep_spinner = LightSpinner(
            text=file_info.replication_title, values=["Низкий", "Средний", "Высокий"]
        )
        content.add_widget(self._rep_spinner)
        content.add_widget(flat_button(
            "Применить репликацию",
            lambda: self._start_replication(file_info, self._rep_spinner.text, popup),
        ))
        row = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(8))
        row.add_widget(flat_button(
            "Удалить", lambda: self._confirm_delete_file(file_info, popup), danger=True
        ))
        row.add_widget(flat_button("Закрыть", lambda: popup.dismiss()))
        content.add_widget(row)
        popup = Popup(title="Файл", content=content, size_hint=(0.94, 0.86))
        popup.open()

    def _start_download(self, file_info: FileInfo, dest_text: str, popup: Popup) -> None:
        dest = dest_text.strip()
        if not dest:
            self.show_message("Скачивание", "Укажите путь для сохранения файла")
            return
        popup.dismiss()
        self.run_async(
            self.service.download_file,
            file_info.id,
            Path(dest).expanduser(),
            with_progress=True,
            progress_label=f"Скачивание «{file_info.name}»",
            on_done=lambda path: self.notify(f"Файл сохранён: {path}"),
            on_error=self._operation_error,
        )

    def _start_replication(self, file_info: FileInfo, title: str, popup: Popup) -> None:
        level = REPLICATION_BY_TITLE.get(title, "low")
        popup.dismiss()
        self.run_async(
            self.service.set_replication,
            file_info.id,
            level,
            on_done=lambda result: (self.notify(str(result)), self.refresh_files()),
            on_error=self._operation_error,
        )

    def _confirm_delete_file(self, file_info: FileInfo, popup: Popup) -> None:
        popup.dismiss()
        ConfirmPopup(
            "Удалить файл",
            f"Удалить «{file_info.name}» из всех хранилищ? Действие необратимо.",
            lambda: self._delete_file(file_info),
        ).open()

    def _delete_file(self, file_info: FileInfo) -> None:
        self.run_async(
            self.service.delete_file,
            file_info.id,
            on_done=lambda result: (self.notify(str(result)), self.refresh_files()),
            on_error=self._operation_error,
        )

    # -- папки --------------------------------------------------------------

    def refresh_folders(self) -> None:
        if self.service is None or not self.service.is_authenticated:
            return
        try:
            folders = self.service.list_folders()
        except Exception as exc:  # noqa: BLE001
            self._operation_error(friendly_error(exc))
            return
        self._folders = folders
        pane = self._folders_pane()
        container = pane.ids.folders_list
        container.clear_widgets()
        if not folders:
            container.add_widget(
                label("Папок пока нет. Создайте первую папку выше.",
                      color=MUTED, font_size=13, height=44, wrap=True)
            )
        else:
            for folder in folders:
                container.add_widget(
                    FolderRow(folder, self._rename_folder, self._confirm_delete_folder)
                )
        spinner = pane.ids.parent_spinner
        current = spinner.text
        values = ["Корень"] + [f.path for f in folders]
        spinner.values = values
        spinner.text = current if current in values else "Корень"

    def create_folder(self) -> None:
        if self.service is None:
            return
        pane = self._folders_pane()
        name = pane.ids.new_folder_input.text.strip()
        if not name:
            self.notify("Введите название папки")
            return
        parent_text = pane.ids.parent_spinner.text
        parent_id = None
        if parent_text and parent_text != "Корень":
            for folder in self._folders:
                if folder.path == parent_text:
                    parent_id = folder.id
                    break
        try:
            created = self.service.create_folder(name, parent_id)
        except Exception as exc:  # noqa: BLE001
            self.show_message("Папки", friendly_error(exc))
            return
        pane.ids.new_folder_input.text = ""
        self.notify(f"Создана папка «{created.path}»")
        self.refresh_folders()
        self.refresh_files()

    def _rename_folder(self, folder) -> None:
        InputPopup(
            "Переименовать папку",
            "Новое название",
            folder.name,
            lambda value: self._do_rename_folder(folder, value),
        ).open()

    def _do_rename_folder(self, folder, value: str) -> None:
        if self.service is None or not value.strip():
            return
        try:
            updated = self.service.rename_folder(folder.id, value.strip())
        except Exception as exc:  # noqa: BLE001
            self.show_message("Папки", friendly_error(exc))
            return
        self.notify(f"Папка переименована: «{updated.path}»")
        self.refresh_folders()
        self.refresh_files()

    def _confirm_delete_folder(self, folder) -> None:
        ConfirmPopup(
            "Удалить папку",
            f"Удалить папку «{folder.path}» и вложенные папки? "
            "Файлы будут перенесены в корень.",
            lambda: self._delete_folder(folder),
        ).open()

    def _delete_folder(self, folder) -> None:
        if self.service is None:
            return
        try:
            result = self.service.delete_folder(folder.id)
        except Exception as exc:  # noqa: BLE001
            self.show_message("Папки", friendly_error(exc))
            return
        self.notify(result)
        self.refresh_folders()
        self.refresh_files()

    # -- аккаунты хранилищ --------------------------------------------------

    def refresh_accounts(self) -> None:
        if self.service is None or not self.service.is_authenticated:
            return
        try:
            accounts = self.service.list_accounts()
        except Exception as exc:  # noqa: BLE001
            self._operation_error(friendly_error(exc))
            return
        container = self._accounts_pane().ids.accounts_list
        container.clear_widgets()
        if not accounts:
            container.add_widget(
                label(
                    "Аккаунтов хранилищ пока нет. Добавьте FTP, SFTP, WebDAV, "
                    "S3, IMAP, SMB или VK — по ним будут распределяться файлы.",
                    color=MUTED, font_size=13, height=60, wrap=True,
                )
            )
            return
        for account in accounts:
            container.add_widget(AccountRow(account, self.open_account_popup))

    def open_account_popup(self, account=None) -> None:
        if self.service is None:
            return
        form = BoxLayout(orientation="vertical", padding=dp(10), spacing=dp(6),
                         size_hint_y=None)
        form.bind(minimum_height=form.setter("height"))

        def add_field(title: str, widget) -> None:
            form.add_widget(label(title, color=MUTED, font_size=12, height=18))
            form.add_widget(widget)

        driver_spinner = LightSpinner(
            text=account.driver if account else "ftp", values=DRIVER_LIST
        )
        if account is not None:
            driver_spinner.disabled = True
        label_input = InputBox(
            text=account.label if account else "", hint_text="Название (необязательно)"
        )
        host_input = InputBox(
            text=(account.host if account else ""), hint_text="ftp.example.com"
        )
        port_input = InputBox(
            text=str(account.port) if account and account.port else "",
            hint_text="Порт (0 — по умолчанию)",
            input_filter="int",
        )
        login_input = InputBox(
            text=(account.login if account else ""), hint_text="Логин / токен VK"
        )
        password_input = InputBox(
            text="",
            hint_text=(
                "Оставьте пустым, чтобы не менять" if account else "Пароль"
            ),
            password=True,
        )
        path_input = InputBox(
            text=(account.path if account else ""), hint_text="Путь / папка / бакет S3"
        )
        timeout_connect_input = InputBox(
            text=str(account.timeout_connect or 0) if account else "0",
            hint_text="Таймаут соединения, с (0 — по умолчанию)",
            input_filter="int",
        )
        timeout_op_input = InputBox(
            text=str(account.timeout_op or 0) if account else "0",
            hint_text="Таймаут операции, с (0 — по умолчанию)",
            input_filter="int",
        )
        enabled_row = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(8))
        enabled_check = CheckBox(active=account.enabled if account else True)
        enabled_row.add_widget(enabled_check)
        enabled_row.add_widget(label("Аккаунт включён (участвует в хранении)",
                                     color=DARK, font_size=13, height=22))
        result_label = label("", color=MUTED, font_size=12, height=40, wrap=True)

        add_field("Тип хранилища", driver_spinner)
        add_field("Название", label_input)
        add_field("Хост", host_input)
        add_field("Порт", port_input)
        add_field("Логин", login_input)
        add_field("Пароль", password_input)
        add_field("Путь / папка", path_input)
        add_field("Таймаут соединения", timeout_connect_input)
        add_field("Таймаут операции", timeout_op_input)
        form.add_widget(enabled_row)

        scroll = ScrollView(do_scroll_x=False)
        scroll.add_widget(form)
        content = BoxLayout(orientation="vertical", padding=dp(10), spacing=dp(6))
        content.add_widget(scroll)
        content.add_widget(result_label)

        def set_result(text: str, color=ERROR) -> None:
            result_label.color = color
            result_label.text = text

        def collect() -> dict:
            try:
                port = int(port_input.text.strip() or "0")
            except ValueError:
                port = 0
            try:
                timeout_connect = int(timeout_connect_input.text.strip() or "0")
            except ValueError:
                timeout_connect = 0
            try:
                timeout_op = int(timeout_op_input.text.strip() or "0")
            except ValueError:
                timeout_op = 0
            return {
                "driver": driver_spinner.text,
                "label": label_input.text.strip(),
                "host": host_input.text.strip(),
                "port": port,
                "login": login_input.text.strip(),
                "path": path_input.text.strip(),
                "enabled": bool(enabled_check.active),
                "timeout_connect": timeout_connect,
                "timeout_op": timeout_op,
            }

        def make_input() -> AccountInput:
            return AccountInput(password=password_input.text, **collect())

        def test_connection() -> None:
            set_result("Проверка подключения…", MUTED)
            if account is not None:
                changes = collect()
                changes.pop("driver", None)
                if password_input.text:
                    changes["password"] = password_input.text
                self.run_async(
                    self.service.test_existing_account,
                    account.id,
                    changes,
                    on_done=lambda _res: set_result("Подключение установлено", SUCCESS),
                    on_error=lambda message: set_result(message, ERROR),
                )
            else:
                self.run_async(
                    self.service.test_account_connection,
                    make_input(),
                    on_done=lambda _res: set_result("Подключение установлено", SUCCESS),
                    on_error=lambda message: set_result(message, ERROR),
                )

        def save() -> None:
            if account is not None:
                changes = collect()
                changes.pop("driver", None)
                if not password_input.text:
                    changes.pop("password", None)
                else:
                    changes["password"] = password_input.text
                self.run_async(
                    self.service.update_account,
                    account.id,
                    changes,
                    on_done=lambda acc: self._account_saved(acc, popup),
                    on_error=lambda message: set_result(message, ERROR),
                )
            else:
                self.run_async(
                    self.service.create_account,
                    make_input(),
                    on_done=lambda acc: self._account_saved(acc, popup),
                    on_error=lambda message: set_result(message, ERROR),
                )

        def delete() -> None:
            try:
                impact = self.service.account_delete_impact(account.id)
            except Exception as exc:  # noqa: BLE001
                set_result(friendly_error(exc), ERROR)
                return
            if impact.will_destroy_files:
                text = (
                    "Это последний доступный аккаунт. При удалении безвозвратно "
                    f"уничтожатся все файлы ({impact.nodes_count} частей). Продолжить?"
                )
            elif impact.nodes_count:
                text = (
                    f"В аккаунте {impact.nodes_count} частей. Они будут перенесены "
                    "в другие включённые аккаунты. Продолжить?"
                )
            else:
                text = "Удалить аккаунт хранилища?"
            ConfirmPopup(
                "Удалить аккаунт", text,
                lambda: self._delete_account(account.id, popup, set_result),
            ).open()

        row_test = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(8))
        row_test.add_widget(flat_button("Проверить подключение", test_connection))
        row_test.add_widget(flat_button("Сохранить", save, primary=True))
        content.add_widget(row_test)
        row_buttons = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(8))
        if account is not None:
            row_buttons.add_widget(flat_button("Удалить", delete, danger=True))
        row_buttons.add_widget(flat_button("Закрыть", lambda: popup.dismiss()))
        content.add_widget(row_buttons)

        popup = Popup(
            title="Аккаунт хранилища" if account is not None else "Новый аккаунт",
            content=content,
            size_hint=(0.95, 0.9),
        )
        popup.open()

    def _account_saved(self, account, popup: Popup) -> None:
        popup.dismiss()
        self.notify(f"Аккаунт «{account.title}» сохранён")
        self.refresh_accounts()

    def _delete_account(self, account_id: int, popup: Popup, set_result) -> None:
        def _done(result):
            popup.dismiss()
            self.notify(str(result))
            self.refresh_accounts()

        self.run_async(
            self.service.delete_storage_account,
            account_id,
            on_done=_done,
            on_error=lambda message: set_result(message, ERROR),
        )

    # -- статус и настройки -------------------------------------------------

    def refresh_status(self) -> None:
        if self.service is None:
            self.status_text = "Сервис не инициализирован"
            return
        try:
            st = self.service.status()
        except Exception as exc:  # noqa: BLE001
            self.status_text = f"Ошибка: {friendly_error(exc)}"
            return
        lines = [
            "Статус приложения",
            "",
            f"Пользователь: {st.user.username if st.user else 'не выполнен вход'}",
            f"База данных: {'подключена' if st.db_ok else 'недоступна'}",
            f"Тип БД: {st.backend}",
            f"URL БД: {st.db_url}",
            f"Каталог профиля: {st.config_dir}",
            f"Каталог данных: {st.data_dir}",
            f"Режим приложения: {st.app_env}",
            f"SMTP: {'настроен' if st.smtp_configured else 'не настроен (письма в журнал)'}",
            f"Размер части файла: {format_size(st.chunk_size)}",
            f"Аккаунты хранилищ: {st.accounts_total} (включено: {st.accounts_enabled})",
            f"Файлы: {st.files_total} ({format_size(st.files_size_total)})",
            f"Ключ пользователя: {'загружен в память' if st.key_loaded else 'не загружен'}",
            f"Фоновый worker: {st.extra.get('worker', '—')}",
            f"Активные загрузки: {st.extra.get('active_tasks', '0')}",
            f"Версия GUI: {APP_VERSION}",
        ]
        self.status_text = "\n".join(lines)

    def open_settings(self) -> None:
        if self.service is None:
            return
        scr = self.sm.get_screen("settings")
        settings = self.service.settings
        scr.ids.env_spinner.text = settings.app_env if settings.app_env in ("prod", "dev") else "prod"
        scr.ids.smtp_host_input.text = settings.smtp_host or ""
        scr.ids.smtp_port_input.text = str(settings.smtp_port or 587)
        scr.ids.smtp_user_input.text = settings.smtp_user or ""
        scr.ids.smtp_password_input.text = settings.smtp_password or ""
        scr.ids.smtp_from_input.text = settings.smtp_from or ""
        scr.ids.chunk_input.text = str(max(64, int(settings.chunk_size) // 1024))
        scr.ids.info_label.text = (
            f"Профиль: {self.service.home}\nЖурнал: {settings.log_file}"
        )
        scr.ids.msg_label.text = ""
        self.sm.current = "settings"

    def save_settings(self) -> None:
        if self.service is None:
            return
        scr = self.sm.get_screen("settings")
        try:
            smtp_port = int(scr.ids.smtp_port_input.text.strip() or "587")
            chunk_kib = max(64, int(scr.ids.chunk_input.text.strip() or "200"))
        except ValueError:
            scr.ids.msg_label.text = "Порт и размер части должны быть числами"
            return
        changes = {
            "app_env": scr.ids.env_spinner.text,
            "smtp_host": scr.ids.smtp_host_input.text.strip(),
            "smtp_port": smtp_port,
            "smtp_user": scr.ids.smtp_user_input.text.strip(),
            "smtp_password": scr.ids.smtp_password_input.text,
            "smtp_from": scr.ids.smtp_from_input.text.strip() or "noreply@localhost",
            "chunk_size": chunk_kib * 1024,
        }
        scr.ids.msg_label.text = "Сохранение и перезапуск подключения…"
        self.run_async(
            self.service.reconfigure,
            changes,
            db_mode=DB_MODE_SQLITE,
            on_done=self._on_settings_saved,
            on_error=lambda message: setattr(scr.ids.msg_label, "text", message),
        )

    def _on_settings_saved(self, _result) -> None:
        self._update_backend_text()
        self._reset_login()
        self.show_message("Настройки", "Настройки сохранены. Войдите снова.")


def main() -> None:
    """Точка входа мобильного приложения (также работает на desktop)."""
    MobileApp().run()


if __name__ == "__main__":
    main()
