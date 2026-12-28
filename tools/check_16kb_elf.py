#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Thin wrapper delegating to ui-m3-expressive/tool/check_16kb_elf.py."""

import os
import sys
from pathlib import Path


def main() -> int:
    target = Path(__file__).resolve().parent.parent / "ui-m3-expressive" / "tool" / "check_16kb_elf.py"
    if not target.is_file():
        sys.stderr.write(f"error: missing {target}\n")
        return 1
    os.execv(sys.executable, [sys.executable, str(target), *sys.argv[1:]])


if __name__ == "__main__":
    raise SystemExit(main())
