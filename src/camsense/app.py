"""Start the CamSense desktop app:  python -m camsense"""

import sys


def main() -> int:
    if sys.platform == "win32":
        # Give the app its own taskbar icon instead of Python's.
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CamSense.App")
    from .ui.main_window import run

    return run()


if __name__ == "__main__":
    raise SystemExit(main())
