# -*- coding: utf-8 -*-
"""Programmatic FAD Change dialog (Qt5/Qt6)."""

import os

from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
    QPushButton, QVBoxLayout)


class FadChangeDialog(QDialog):
    def __init__(self, parent=None):
        super(FadChangeDialog, self).__init__(parent)
        self.setWindowTitle("FAD Change - two FAD status rasters")
        self.setWindowIcon(QIcon(os.path.join(
            os.path.dirname(__file__), "icon_change.png")))
        self.resize(780, 520)

        self.input_a = QLineEdit()
        self.button_a = QPushButton("Select...")
        row_a = QHBoxLayout()
        row_a.addWidget(QLabel("FAD status A (T1)"))
        row_a.addWidget(self.input_a, 1)
        row_a.addWidget(self.button_a)

        self.input_b = QLineEdit()
        self.button_b = QPushButton("Select...")
        row_b = QHBoxLayout()
        row_b.addWidget(QLabel("FAD status B (T2)"))
        row_b.addWidget(self.input_b, 1)
        row_b.addWidget(self.button_b)

        self.output_edit = QLineEdit()
        self.output_button = QPushButton("Select...")
        self.output_edit.setPlaceholderText(
            "Leave empty to write next to FAD status A")
        row_out = QHBoxLayout()
        row_out.addWidget(QLabel("Output folder"))
        row_out.addWidget(self.output_edit, 1)
        row_out.addWidget(self.output_button)

        self.add_to_map = QCheckBox("Add result to map")
        self.add_to_map.setChecked(True)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlainText(
            "Change assessment compares two FAD status rasters produced by "
            "the FAD status tool.\n\n"
            "Both inputs must contain the same window size and grid. "
            "The output is FOS_change.tif (0-200, 100 = unchanged; 250 = "
            "foreground gain, 251 = foreground loss, 252 = stable "
            "background, 253 = special, 254 = missing) with statistics.")

        self.start_button = QPushButton("Start change")
        self.help_button = QPushButton("FAD change guide")
        self.close_button = QPushButton("Close")
        self.start_button.setDefault(True)
        buttons = QHBoxLayout()
        buttons.addWidget(self.help_button)
        buttons.addWidget(self.add_to_map)
        buttons.addStretch(1)
        buttons.addWidget(self.start_button)
        buttons.addWidget(self.close_button)

        layout = QVBoxLayout(self)
        layout.addLayout(row_a)
        layout.addLayout(row_b)
        layout.addLayout(row_out)
        layout.addWidget(self.log, 1)
        layout.addLayout(buttons)

        self.close_button.clicked.connect(self.close)
