"""Точка входа buildozer (сборка Android-APK мобильного приложения).

На Android пакет `dsc_vfs_core` устанавливается через p4a-рецепт
(`p4a-recipes/dsc_vfs_core`), а исходники GUI лежат в `src/`. При запуске
из исходников на desktop этот же файл добавляет `src` в sys.path.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if SRC.is_dir() and str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from dsc_vfs_gui.mobile.app import main  # noqa: E402

if __name__ == "__main__":
    main()
