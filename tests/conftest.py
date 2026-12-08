import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # UI and PDF tests run without a screen
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
