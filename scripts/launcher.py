"""What CamSense.exe runs: the app, or, with --check FOLDER, a quick try-out of the packed program.

The release workflow runs the check before it publishes, because a packed program can miss a file
that is there when the same code runs from its folder.
"""

import sys
import traceback
from pathlib import Path


def check(folder: Path) -> None:
    import numpy as np
    from PySide6.QtWidgets import QApplication

    from camsense.core import models
    from camsense.core.analyzer import Analyzer
    from camsense.ui import theme
    from camsense.ui.setup_dialog import SetupDialog

    if not Path(theme.CHEVRON).is_file():
        raise RuntimeError("the window's pictures are not packed")
    app = QApplication([])
    SetupDialog(folder / "models")
    app.processEvents()
    models.download(folder / "models")  # checks each file's fingerprint
    for team in (False, True):
        analyzer = Analyzer(folder / "models", team=team)
        analyzer.analyze(np.zeros((480, 640, 3), dtype=np.uint8), 1)
        analyzer.close()


def main() -> int:
    if sys.argv[1:2] != ["--check"]:
        from camsense.app import main as start

        return start()
    folder = Path(sys.argv[2])
    folder.mkdir(parents=True, exist_ok=True)
    try:
        check(folder)
    except BaseException:  # a packed window has no console, so the reason goes to a file
        (folder / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        return 1
    (folder / "ok.txt").write_text("ok", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
