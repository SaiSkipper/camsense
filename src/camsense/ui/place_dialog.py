"""Name a place just drawn on the picture, and say whether it's one worker's or shared."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from ..core import Box
from ..core.places import MAX_NAME, Place, clean_name


class PlaceDialog(QDialog):
    def __init__(self, parent: QWidget | None, box: Box, taken: set[str]) -> None:
        super().__init__(parent)
        self.setWindowTitle("New place")
        self.box = box
        self.taken = taken
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)
        layout.addWidget(QLabel("Name", objectName="rowValue"))
        self.name = QLineEdit()
        self.name.setPlaceholderText("Desk 1, Till, Workbench…")
        self.name.setMaxLength(MAX_NAME + 20)  # clean_name has the final say
        layout.addWidget(self.name)
        self.worker = QRadioButton("One worker's place (a desk, a till, a workbench)")
        self.shared = QRadioButton("Shared area (break area, counter): only counts people")
        self.worker.setChecked(True)
        group = QButtonGroup(self)
        group.addButton(self.worker)
        group.addButton(self.shared)
        layout.addWidget(self.worker)
        layout.addWidget(self.shared)
        self.hint = QLabel("", objectName="subtle")
        layout.addWidget(self.hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        layout.addWidget(buttons)
        self.name.textChanged.connect(self._check)
        self._check()

    def _check(self) -> None:
        name = clean_name(self.name.text())
        if name is None:
            self.hint.setText(f"Give it a name of 1 to {MAX_NAME} letters.")
        elif name in self.taken:
            self.hint.setText("There's already a place with that name.")
        else:
            self.hint.setText("")
        self.ok_button.setEnabled(name is not None and name not in self.taken)

    def place(self) -> Place:
        return Place(clean_name(self.name.text()) or "", self.box, "shared" if self.shared.isChecked() else "worker")

    @staticmethod
    def ask(parent: QWidget | None, box: Box, taken: set[str]) -> Place | None:
        dialog = PlaceDialog(parent, box, taken)
        return dialog.place() if dialog.exec() == QDialog.DialogCode.Accepted else None
