"""Виджеты Kivy с единым оформлением (плоские кнопки, поля, карточки)."""

from __future__ import annotations

from kivy.graphics import Color, RoundedRectangle
from kivy.metrics import dp
from kivy.properties import ListProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput

PRIMARY = [0.15, 0.39, 0.92, 1]
SECONDARY = [0.91, 0.93, 0.97, 1]
DANGER_BG = [1.0, 0.95, 0.94, 1]
DANGER_FG = [0.71, 0.14, 0.1, 1]
WHITE = [1, 1, 1, 1]
DARK = [0.06, 0.09, 0.2, 1]
MUTED = [0.4, 0.48, 0.6, 1]
SUCCESS = [0.07, 0.5, 0.36, 1]
ERROR = [0.71, 0.14, 0.1, 1]


def paint_rounded(widget, color, radius: int = 10):
    """Нарисовать скруглённый фон под виджетом (canvas.before)."""
    with widget.canvas.before:
        color_instr = Color(*color)
        rect = RoundedRectangle(pos=widget.pos, size=widget.size, radius=[dp(radius)])

    def _update(*_args):
        color_instr.rgba = color
        rect.pos = widget.pos
        rect.size = widget.size

    widget.bind(pos=_update, size=_update)
    return color_instr, rect


class FlatButton(Button):
    """Кнопка с плоским скруглённым фоном и настраиваемым цветом."""

    bg_color = ListProperty(SECONDARY)

    def __init__(self, **kwargs):
        kwargs.setdefault("background_normal", "")
        kwargs.setdefault("background_down", "")
        kwargs.setdefault("background_color", (0, 0, 0, 0))
        kwargs.setdefault("size_hint_y", None)
        kwargs.setdefault("height", dp(42))
        kwargs.setdefault("color", DARK)
        kwargs.setdefault("font_size", "14sp")
        if "bg_color" not in kwargs and kwargs.get("color") == [1, 1, 1, 1]:
            pass
        super().__init__(**kwargs)
        self._bg_color, _ = paint_rounded(self, self.bg_color)
        self.bind(bg_color=self._refresh, disabled=self._refresh)

    def _refresh(self, *_args):
        if self.disabled:
            self._bg_color.rgba = [0.84, 0.87, 0.92, 1]
        else:
            self._bg_color.rgba = self.bg_color


class InputBox(TextInput):
    """Поле ввода со скруглённой подложкой."""

    bg_color = ListProperty([0.95, 0.965, 0.99, 1])

    def __init__(self, **kwargs):
        kwargs.setdefault("background_normal", "")
        kwargs.setdefault("background_active", "")
        kwargs.setdefault("background_color", (0, 0, 0, 0))
        kwargs.setdefault("foreground_color", DARK)
        kwargs.setdefault("cursor_color", PRIMARY)
        kwargs.setdefault("hint_text_color", [0.55, 0.6, 0.7, 1])
        kwargs.setdefault("padding", (dp(10), dp(10)))
        kwargs.setdefault("size_hint_y", None)
        kwargs.setdefault("height", dp(44))
        kwargs.setdefault("multiline", False)
        super().__init__(**kwargs)
        paint_rounded(self, self.bg_color, radius=8)


class LightSpinner(Spinner):
    """Spinner в светлом оформлении (тёмный текст на светлом фоне)."""

    def __init__(self, **kwargs):
        kwargs.setdefault("background_normal", "")
        kwargs.setdefault("background_down", "")
        kwargs.setdefault("background_color", (0, 0, 0, 0))
        kwargs.setdefault("color", DARK)
        kwargs.setdefault("size_hint_y", None)
        kwargs.setdefault("height", dp(42))
        kwargs.setdefault("font_size", "14sp")
        super().__init__(**kwargs)
        paint_rounded(self, [0.95, 0.965, 0.99, 1], radius=8)


class CardBox(BoxLayout):
    """Белая карточка со скруглёнными углами."""

    def __init__(self, **kwargs):
        kwargs.setdefault("orientation", "vertical")
        kwargs.setdefault("padding", dp(14))
        kwargs.setdefault("spacing", dp(10))
        kwargs.setdefault("size_hint_y", None)
        super().__init__(**kwargs)
        paint_rounded(self, WHITE, radius=14)
        self.bind(minimum_height=self._set_height)

    def _set_height(self, *_args):
        self.height = self.minimum_height


def label(text: str = "", *, bold: bool = False, color=MUTED, font_size: int = 13,
          height: int = 22, wrap: bool = False, shorten: bool = False) -> Label:
    """Быстро создать подпись (высота по умолчанию — фиксированная)."""
    lbl = Label(
        text=text,
        bold=bold,
        color=color,
        font_size=f"{font_size}sp",
        size_hint_y=None,
        height=dp(height),
        shorten=shorten,
    )
    if wrap:
        lbl.bind(width=lambda inst, width: setattr(inst, "text_size", (width, None)))
    return lbl


def flat_button(text: str, on_release, *, primary: bool = False,
                danger: bool = False, height: int = 42, width: int | None = None) -> FlatButton:
    """Создать кнопку с обработчиком нажатия."""
    if primary:
        bg, fg = PRIMARY, WHITE
    elif danger:
        bg, fg = DANGER_BG, DANGER_FG
    else:
        bg, fg = SECONDARY, DARK
    kwargs = {"text": text, "bg_color": bg, "color": fg, "height": dp(height)}
    if width is not None:
        kwargs["size_hint_x"] = None
        kwargs["width"] = dp(width)
    button = FlatButton(**kwargs)
    button.bind(on_release=lambda *a: on_release())
    return button


class FileRow(BoxLayout):
    """Строка файла в списке (название, параметры, кнопка действий)."""

    def __init__(self, file_info, on_action, **kwargs):
        super().__init__(orientation="horizontal", size_hint_y=None, height=dp(66),
                         padding=(dp(10), dp(6)), spacing=dp(6), **kwargs)
        paint_rounded(self, WHITE, radius=12)
        from ..models import format_size

        text_box = BoxLayout(orientation="vertical", spacing=dp(2))
        name = label(
            file_info.name, bold=True, color=DARK, font_size=14, height=22, shorten=True
        )
        details = label(
            f"{format_size(file_info.size)} · {file_info.folder or 'Корень'} · "
            f"репликация: {file_info.replication_title}",
            color=MUTED, font_size=12, height=20, shorten=True,
        )
        text_box.add_widget(name)
        text_box.add_widget(details)
        self.add_widget(text_box)
        action = flat_button("Действия", lambda: on_action(file_info), width=88, height=38)
        self.add_widget(action)


class FolderRow(BoxLayout):
    """Строка папки (путь, переименовать, удалить)."""

    def __init__(self, folder, on_rename, on_delete, **kwargs):
        super().__init__(orientation="horizontal", size_hint_y=None, height=dp(52),
                         padding=(dp(10), dp(6)), spacing=dp(6), **kwargs)
        paint_rounded(self, WHITE, radius=12)
        self.add_widget(
            label(folder.path or folder.name, bold=True, color=DARK, font_size=14,
                  height=24, shorten=True)
        )
        self.add_widget(flat_button("Имя", lambda: on_rename(folder), width=54, height=36))
        self.add_widget(
            flat_button("Удалить", lambda: on_delete(folder), danger=True,
                        width=74, height=36)
        )


class AccountRow(BoxLayout):
    """Строка аккаунта хранилища."""

    def __init__(self, account, on_edit, **kwargs):
        super().__init__(orientation="horizontal", size_hint_y=None, height=dp(66),
                         padding=(dp(10), dp(6)), spacing=dp(6), **kwargs)
        paint_rounded(self, WHITE, radius=12)
        box = BoxLayout(orientation="vertical", spacing=dp(2))
        box.add_widget(
            label(account.title, bold=True, color=DARK, font_size=14, height=22,
                  shorten=True)
        )
        status = "вкл." if account.enabled else "выкл."
        box.add_widget(
            label(
                f"{account.driver} · {account.host or '—'} · {account.login} · "
                f"частей: {account.nodes_count} · {status}",
                color=MUTED, font_size=12, height=20, shorten=True,
            )
        )
        self.add_widget(box)
        self.add_widget(flat_button("Изменить", lambda: on_edit(account), width=84, height=38))


__all__ = [
    "AccountRow",
    "CardBox",
    "DANGER_BG",
    "DANGER_FG",
    "DARK",
    "ERROR",
    "FileRow",
    "FlatButton",
    "FolderRow",
    "InputBox",
    "LightSpinner",
    "MUTED",
    "PRIMARY",
    "SECONDARY",
    "SUCCESS",
    "WHITE",
    "flat_button",
    "label",
    "paint_rounded",
]
