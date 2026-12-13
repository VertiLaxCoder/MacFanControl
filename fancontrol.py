"""Mac Fan Control - Bootcamp/Windows.

Entry point. Run this file (as Administrator) to launch the GUI.
"""

from __future__ import annotations

import ctypes
import sys

from ui import main


def _is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _relaunch_as_admin() -> None:
    """Re-execute the current script with elevation via UAC."""
    params = " ".join(f'"{a}"' for a in sys.argv)
    rc = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable, params, None, 1
    )
    if rc <= 32:
        print(
            "Failed to relaunch as administrator. "
            "Please right-click and choose 'Run as administrator'.",
            file=sys.stderr,
        )
        sys.exit(1)


if __name__ == "__main__":
    if not _is_admin():
        _relaunch_as_admin()
        sys.exit(0)
    main()
