"""Запуск мобильного приложения: `python -m dsc_vfs_gui.mobile`.

На Android/iOS размер окна задаёт система. На desktop для проверки
мобильной вёрстки можно выставить `DSC_VFS_MOBILE_WINDOW=1` — окно
создаётся узким (400×780) ещё до инициализации Kivy.
"""

from __future__ import annotations

import os

if os.environ.get("DSC_VFS_MOBILE_WINDOW"):
    from kivy.config import Config

    Config.set("graphics", "width", "400")
    Config.set("graphics", "height", "780")

from .app import main  # noqa: E402

if __name__ == "__main__":
    main()
