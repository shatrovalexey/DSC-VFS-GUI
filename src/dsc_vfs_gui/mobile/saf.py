"""Выбор файлов и папок через Android Storage Access Framework (SAF).

Используется на Android 11+ (scoped storage), где прямой доступ к общему
хранилищу через ``FileChooserListView`` не работает для произвольных файлов.
Выбранные через ``ACTION_OPEN_DOCUMENT`` / ``ACTION_OPEN_DOCUMENT_TREE``
документы копируются во внутренний кэш приложения, после чего обычный
сервис загрузки работает с локальными путями.
"""

from __future__ import annotations

import re
import threading
import uuid
from pathlib import Path
from typing import Callable

from kivy.clock import Clock

_REQUEST_FILES = 0x5AF1
_REQUEST_FOLDER = 0x5AF2
_pending: dict[int, tuple[Callable, Callable]] = {}


def _safe_name(name: str, fallback: str = "file") -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", (name or "").strip())
    cleaned = cleaned.strip(". ")
    return cleaned or fallback


def _cache_root() -> Path:
    from jnius import autoclass

    activity = autoclass("org.kivy.android.PythonActivity").mActivity
    root = Path(str(activity.getCacheDir().getAbsolutePath())) / "saf"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _copy_stream(stream, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    buf = bytearray(65536)
    with dest.open("wb") as out:
        while True:
            n = stream.read(buf)
            if not n or n < 0:
                break
            out.write(bytes(buf[:n]))
    stream.close()


def _display_name(uri, fallback: str) -> str:
    from jnius import autoclass

    activity = autoclass("org.kivy.android.PythonActivity").mActivity
    resolver = activity.getContentResolver()
    cursor = None
    try:
        cursor = resolver.query(uri, None, None, None, None)
        if cursor is not None and cursor.moveToFirst():
            col = cursor.getColumnIndex(autoclass("android.provider.OpenableColumns").DISPLAY_NAME)
            if col >= 0:
                value = cursor.getString(col)
                if value:
                    return str(value)
    except Exception:
        pass
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
    segment = str(uri.getLastPathSegment() or "")
    segment = segment.rsplit("/", 1)[-1].rsplit(":", 1)[-1]
    return segment or fallback


def _copy_uri_to_cache(uri_str: str) -> Path:
    from jnius import autoclass

    activity = autoclass("org.kivy.android.PythonActivity").mActivity
    resolver = activity.getContentResolver()
    Uri = autoclass("android.net.Uri")
    uri = Uri.parse(uri_str)
    name = _safe_name(_display_name(uri, "file"))
    dest_dir = _cache_root() / uuid.uuid4().hex
    dest = dest_dir / name
    stream = resolver.openInputStream(uri)
    if stream is None:
        raise OSError(f"Не удалось открыть документ {uri_str}")
    _copy_stream(stream, dest)
    return dest


def _copy_document_tree(
    resolver,
    tree_uri,
    doc_id: str,
    dest: Path,
    *,
    depth: int = 0,
) -> None:
    if depth > 12:
        return
    from jnius import autoclass

    DocumentsContract = autoclass("android.provider.DocumentsContract")
    children_uri = DocumentsContract.buildChildDocumentsUriUsingTree(tree_uri, doc_id)
    cursor = resolver.query(children_uri, None, None, None, None)
    if cursor is None:
        return
    items: list[tuple[str, str, str]] = []
    try:
        id_idx = cursor.getColumnIndex("document_id")
        name_idx = cursor.getColumnIndex("display_name")
        mime_idx = cursor.getColumnIndex("mime_type")
        while cursor.moveToNext():
            child_id = str(cursor.getString(id_idx) if id_idx >= 0 else "")
            name = str(cursor.getString(name_idx) if name_idx >= 0 else "file")
            mime = str(cursor.getString(mime_idx) if mime_idx >= 0 else "")
            if child_id:
                items.append((child_id, name, mime))
    finally:
        cursor.close()
    dest.mkdir(parents=True, exist_ok=True)
    for child_id, name, mime in items:
        safe = _safe_name(name)
        child_dest = dest / safe
        if mime == "vnd.android.document/directory":
            _copy_document_tree(
                resolver, tree_uri, child_id, child_dest, depth=depth + 1
            )
        else:
            child_uri = DocumentsContract.buildDocumentUriUsingTree(tree_uri, child_id)
            stream = resolver.openInputStream(child_uri)
            if stream is not None:
                _copy_stream(stream, child_dest)


def _copy_tree_to_cache(uri_str: str) -> Path:
    from jnius import autoclass

    activity = autoclass("org.kivy.android.PythonActivity").mActivity
    resolver = activity.getContentResolver()
    Uri = autoclass("android.net.Uri")
    DocumentsContract = autoclass("android.provider.DocumentsContract")
    tree_uri = Uri.parse(uri_str)
    root_id = str(DocumentsContract.getTreeDocumentId(tree_uri))
    raw = str(tree_uri.getLastPathSegment() or "folder")
    root_name = _safe_name(raw.rsplit(":", 1)[-1].rsplit("/", 1)[-1] or "folder", "folder")
    dest = _cache_root() / uuid.uuid4().hex / root_name
    _copy_document_tree(resolver, tree_uri, root_id, dest)
    return dest


def _handle_result(request_code, result_code, intent) -> None:
    pair = _pending.pop(int(request_code), None)
    if pair is None:
        return
    on_done, on_error = pair
    try:
        from android import activity as android_activity

        android_activity.unbind(on_activity_result=_handle_result)
    except Exception:
        pass
    try:
        from jnius import autoclass

        Activity = autoclass("android.app.Activity")
        if intent is None or int(result_code) != int(Activity.RESULT_OK):
            Clock.schedule_once(lambda *_: on_error("Выбор отменён"), 0)
            return
        uris: list[str] = []
        clip = intent.getClipData()
        if clip is not None and int(clip.getItemCount()) > 0:
            for i in range(int(clip.getItemCount())):
                uris.append(str(clip.getItemAt(i).getUri().toString()))
        else:
            data = intent.getData()
            if data is not None:
                uris.append(str(data.toString()))
        if not uris:
            Clock.schedule_once(lambda *_: on_error("Документ не выбран"), 0)
            return
        is_tree = int(request_code) == _REQUEST_FOLDER

        def worker():
            try:
                if is_tree:
                    result = _copy_tree_to_cache(uris[0])
                    paths = None
                else:
                    result = None
                    paths = [_copy_uri_to_cache(u) for u in uris]
                err = None
            except Exception as exc:  # noqa: BLE001
                result = None
                paths = None
                err = str(exc) or exc.__class__.__name__
            if err is not None:
                Clock.schedule_once(lambda *_: on_error(err), 0)
            elif is_tree:
                Clock.schedule_once(lambda *_: on_done(result), 0)
            else:
                Clock.schedule_once(lambda *_: on_done(paths), 0)

        threading.Thread(target=worker, daemon=True).start()
    except Exception as exc:  # noqa: BLE001
        message = str(exc) or exc.__class__.__name__
        Clock.schedule_once(lambda *_: on_error(message), 0)


def _start(intent, request_code: int, on_done, on_error) -> None:
    from android import activity as android_activity
    from jnius import autoclass

    PythonActivity = autoclass("org.kivy.android.PythonActivity")
    python_activity = PythonActivity.mActivity
    _pending[request_code] = (on_done, on_error)
    android_activity.bind(on_activity_result=_handle_result)
    python_activity.startActivityForResult(intent, request_code)


def pick_files(
    on_done: Callable[[list[Path]], None],
    *,
    multiple: bool = True,
    on_error: Callable[[str], None] | None = None,
) -> None:
    """Открыть системный SAF-диалог выбора файлов и скопировать их в кэш."""
    from jnius import autoclass

    Intent = autoclass("android.content.Intent")
    intent = Intent(Intent.ACTION_OPEN_DOCUMENT)
    intent.addCategory(Intent.CATEGORY_OPENABLE)
    intent.setType("*/*")
    if multiple:
        intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, True)
    _start(intent, _REQUEST_FILES, on_done, on_error or (lambda _msg: None))


def pick_folder(
    on_done: Callable[[Path], None],
    *,
    on_error: Callable[[str], None] | None = None,
) -> None:
    """Открыть системный SAF-диалог выбора папки и скопировать её в кэш."""
    from jnius import autoclass

    Intent = autoclass("android.content.Intent")
    intent = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)
    _start(intent, _REQUEST_FOLDER, on_done, on_error or (lambda _msg: None))
