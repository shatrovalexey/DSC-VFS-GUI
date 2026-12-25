"""Фоновые задачи Qt для длительных операций (сеть/хранилища/БД).

Операции ядра могут блокировать UI на секунды и дольше (загрузка файла,
проверка подключения, отправка письма). Они выполняются в пуле потоков
`QThreadPool`; результаты и прогресс доставляются в UI-поток через сигналы.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

from ..errors import friendly_error


class TaskSignals(QObject):
    """Сигналы задачи (эмитятся из рабочего потока, доставляются в UI)."""

    finished = Signal(object)
    failed = Signal(str)
    progress = Signal(object)


class Task(QRunnable):
    """Выполнить `fn(*args, **kwargs)` в фоновом потоке."""

    def __init__(
        self,
        fn: Callable,
        args: tuple,
        kwargs: dict,
        *,
        with_progress: bool = False,
    ) -> None:
        super().__init__()
        self.fn = fn
        self.args = args
        self.kwargs = dict(kwargs)
        self.with_progress = with_progress
        self.signals = TaskSignals()
        self.setAutoDelete(True)

    def run(self) -> None:  # noqa: D401 - QRunnable.run
        kwargs = dict(self.kwargs)
        if self.with_progress:
            kwargs["progress_cb"] = lambda *a: self.signals.progress.emit(a)
        try:
            result = self.fn(*self.args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - ошибка показывается пользователю
            self.signals.failed.emit(friendly_error(exc))
        else:
            self.signals.finished.emit(result)


class _Bridge(QObject):
    """Приёмник сигналов задачи, живущий в UI-потоке."""

    def __init__(
        self,
        runner: "AsyncRunner",
        task: Task,
        on_done: Callable[[object], None] | None,
        on_error: Callable[[str], None] | None,
        on_progress: Callable[[int, int | None, str], None] | None,
    ) -> None:
        super().__init__(runner)
        self._runner = runner
        self._task = task
        self._on_done = on_done
        self._on_error = on_error
        self._on_progress = on_progress
        task.signals.finished.connect(self._handle_done)
        task.signals.failed.connect(self._handle_error)
        task.signals.progress.connect(self._handle_progress)

    def _release(self) -> None:
        self._runner._forget(self)

    @Slot(object)
    def _handle_done(self, result: object) -> None:
        try:
            if self._on_done is not None:
                self._on_done(result)
        finally:
            self._release()

    @Slot(str)
    def _handle_error(self, message: str) -> None:
        try:
            if self._on_error is not None:
                self._on_error(message)
        finally:
            self._release()

    @Slot(object)
    def _handle_progress(self, payload: object) -> None:
        if self._on_progress is None:
            return
        args = payload if isinstance(payload, tuple) else (payload,)
        try:
            self._on_progress(*args)
        except TypeError:
            self._on_progress(args[0], None, "")


class AsyncRunner(QObject):
    """Запуск задач в общем пуле потоков с доставкой результата в UI-поток."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pool = QThreadPool.globalInstance()
        self._bridges: set[_Bridge] = set()

    def run(
        self,
        fn: Callable,
        *args,
        on_done: Callable[[object], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        on_progress: Callable[[int, int | None, str], None] | None = None,
        with_progress: bool = False,
        **kwargs,
    ) -> Task:
        """Запустить `fn` в фоне; вернуть задачу (для ожидания в тестах)."""
        task = Task(fn, args, kwargs, with_progress=with_progress)
        bridge = _Bridge(self, task, on_done, on_error, on_progress)
        self._bridges.add(bridge)
        self._pool.start(task)
        return task

    def _forget(self, bridge: _Bridge) -> None:
        self._bridges.discard(bridge)
        bridge.deleteLater()

    def is_busy(self) -> bool:
        """Есть ли незавершённые задачи."""
        return bool(self._bridges)

    def wait_for_done(self, timeout_ms: int = 15000) -> bool:
        """Дождаться завершения всех задач (используется в тестах/при закрытии)."""
        return self._pool.waitForDone(timeout_ms)
