"""Smoke-тест мобильного Kivy-приложения (отдельный процесс, SDL2-окно).

Запускает scripts/smoke_mobile.py: демо-профиль → вход → вкладки → попапы →
скриншоты в docs/screenshots/. В среде без графического дисплея тест
пропускается (Kivy требует SDL2/OpenGL-окно).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="нужен графический дисплей (Kivy SDL2/OpenGL) для smoke-теста",
)
def test_mobile_kivy_smoke():
    env = dict(os.environ)
    env["KIVY_NO_ARGS"] = "1"
    env["KIVY_NO_CONSOLELOG"] = "1"
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "smoke_mobile.py")],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    output = (proc.stdout or "") + "\n" + (proc.stderr or "")
    assert proc.returncode == 0, output
    assert "files count: 4" in proc.stdout
    assert "accounts count: 1" in proc.stdout
    assert "mobile smoke done" in proc.stdout
    assert (ROOT / "docs" / "screenshots" / "mobile-files.png").is_file()
