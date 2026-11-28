#!/usr/bin/env python3
"""把 mdBook 的全书单页 book/print.html 打成 A4 PDF（dist/ 下，不入库）。

用法：python3 scripts/build_pdf.py   （先跑 mdbook build，或加 --build）
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
PRINT_HTML = PROJECT / "book" / "print.html"
OUT = PROJECT / "dist" / "领域建模：函数式方法.pdf"
CHROME = "/opt/google/chrome/chrome"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", action="store_true", help="先跑 mdbook build")
    args = parser.parse_args()

    if args.build or not PRINT_HTML.is_file():
        subprocess.run(["mdbook", "build"], cwd=PROJECT, check=True)

    # chromium 的 headless 只有 HOME/TMPDIR/XDG_RUNTIME_DIR 都是短路径时才肯启动
    # （项目路径含空格和中文，socket 路径会超长）。
    home = tempfile.mkdtemp(prefix="c", dir="/tmp")
    os.chmod(home, 0o700)
    (Path(home) / "ud").mkdir()
    env = {**os.environ, "HOME": home, "TMPDIR": home, "XDG_RUNTIME_DIR": home}

    OUT.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        CHROME,
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--no-pdf-header-footer",
        f"--user-data-dir={home}/ud",
        "--allow-file-access-from-files",
        f"--print-to-pdf={OUT}",
        PRINT_HTML.as_uri(),
    ]
    try:
        subprocess.run(cmd, env=env, check=True, capture_output=True)
    finally:
        shutil.rmtree(home, ignore_errors=True)

    if not OUT.is_file():
        raise SystemExit(f"chromium 没有写出 PDF：{OUT}")
    size = OUT.stat().st_size
    print(f"{OUT}  {size / 1024 / 1024:.1f} MB  {size} bytes")


if __name__ == "__main__":
    sys.exit(main())
