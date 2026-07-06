# -*- coding: utf-8 -*-
"""
Dialog UI for the Cutbacks Detector plugin.

Built entirely in code (no ``.ui``/``.qrc`` to compile) so the plugin installs
and runs without a build step. It only reads user input and exposes it through
``read_config`` / ``selected_layer``; all processing is driven by the plugin
class so the dialog stays free of GIS logic.
"""

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from qgis.core import QgsMapLayerProxyModel, QgsUnitTypes
from qgis.gui import QgsColorButton, QgsFieldComboBox, QgsMapLayerComboBox

from . import core

# Display label -> (unit_mode, QgsUnitTypes.DistanceUnit or None).
# "Auto" and the explicit metric/imperial units use ellipsoidal measurement;
# "Map units" uses raw planar coordinate distance in the layer's own units.
_UNIT_CHOICES = [
    ("Auto (metres)", ("measured", QgsUnitTypes.DistanceMeters)),
    ("Map units (raw)", ("map_units", None)),
    ("Metres", ("measured", QgsUnitTypes.DistanceMeters)),
    ("Kilometres", ("measured", QgsUnitTypes.DistanceKilometers)),
    ("Centimetres", ("measured", QgsUnitTypes.DistanceCentimeters)),
    ("Millimetres", ("measured", QgsUnitTypes.DistanceMillimeters)),
    ("Feet", ("measured", QgsUnitTypes.DistanceFeet)),
    ("Yards", ("measured", QgsUnitTypes.DistanceYards)),
    ("Miles", ("measured", QgsUnitTypes.DistanceMiles)),
    ("Nautical miles", ("measured", QgsUnitTypes.DistanceNauticalMiles)),
    ("Degrees", ("measured", QgsUnitTypes.DistanceDegrees)),
]

_UNIT_LABELS = {
    QgsUnitTypes.DistanceMeters: "m",
    QgsUnitTypes.DistanceKilometers: "km",
    QgsUnitTypes.DistanceCentimeters: "cm",
    QgsUnitTypes.DistanceMillimeters: "mm",
    QgsUnitTypes.DistanceFeet: "ft",
    QgsUnitTypes.DistanceYards: "yd",
    QgsUnitTypes.DistanceMiles: "mi",
    QgsUnitTypes.DistanceNauticalMiles: "NM",
    QgsUnitTypes.DistanceDegrees: "deg",
}

HELP_TEXT = (
    "Cutbacks Detector inspects line and polygon vertices for two kinds of defect:\n"
    "  \u2022 Long segments (gaps): a segment between two consecutive vertices "
    "that is longer than a distance threshold \u2014 the jumps/breaks that hide "
    "when zoomed out.\n"
    "  \u2022 Sharp angles (kinks): a vertex where the line changes direction "
    "\u2014 from a gentle bend in a should-be-straight line to a spiky "
    "hairpin. A distance check can't catch these because they often sit "
    "between short segments.\n\n"
    "1. Pick a line or polygon layer. For polygons every ring (outer and "
    "inner holes) is checked, including the corner that closes the ring.\n"
    "2. Choose what to detect:\n"
    "   \u2013 Gaps: set the threshold and its unit. 'Auto (metres)' measures "
    "real-world distance for any CRS; 'Map units (raw)' uses the layer's own "
    "coordinate units.\n"
    "   \u2013 Kinks: set the min turn angle in degrees. A vertex is flagged "
    "when the line turns by at least that much (larger = sharper). Try 3-5\u00b0 "
    "to catch gentle kinks in a straight line; raise it to keep only sharp "
    "ones. Real corners (e.g. 90\u00b0) also count as turns, so on data with "
    "genuine corners expect those to show too.\n"
    "3. Choose outputs: an in-canvas point layer, a CSV report and/or a "
    "GeoJSON file.\n"
    "4. Run. Points are coloured by severity and labelled (gap size, or the "
    "angle in degrees).\n\n"
    "Fixing cutbacks: after a kinks run, the 'Fix cutbacks' button removes the "
    "flagged vertices so each line runs straight again. You first pick which "
    "severities to fix (e.g. only Low, or High + Critical), each shown with its "
    "count, so you can straighten the easy ones and leave the rest for manual "
    "review. Edits are applied to the source layer through an undoable edit "
    "session \u2014 review them, then press Ctrl+S to save or Ctrl+Z to undo. "
    "Run again to fix the remaining severities. Note: on shared boundaries, "
    "removing a vertex from one feature only can leave a sliver against its "
    "neighbour, so check adjacent features after fixing.\n\n"
    "Optionally restrict to selected features, pick an attribute as the "
    "source id, and cap the number of results for very noisy data."
)


class FixSeverityDialog(QDialog):
    """Lets the user pick which kink severities to straighten before fixing.

    Shows one checkbox per severity that actually occurred, with its count, so
    the user can, e.g., fix only the gentle ``Low`` ones and leave the sharp
    ``Critical`` ones for manual review. Doubles as the fix confirmation.
    """

    def __init__(self, counts, layer_name, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Fix cutbacks")
        self.setMinimumWidth(360)
        self._checks = {}

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "Choose which cutbacks to straighten in '{0}':".format(
                layer_name)))

        # Critical first, down to Low; skip severities that didn't occur.
        for severity in reversed(core.SEVERITY_ORDER):
            count = counts.get(severity, 0)
            if count <= 0:
                continue
            check = QCheckBox("{0}  ({1})".format(severity, count))
            check.setChecked(True)
            layout.addWidget(check)
            self._checks[severity] = check

        warning = QLabel(
            "Removes the flagged vertices so the lines run straight. Edits are "
            "undoable (Ctrl+Z) and are NOT saved automatically. On shared "
            "boundaries, removing a vertex from one feature can leave a sliver "
            "against its neighbour."
        )
        warning.setWordWrap(True)
        warning.setStyleSheet("color: #555; font-style: italic;")
        layout.addWidget(warning)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Fix selected")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selected_severities(self):
        return {sev for sev, check in self._checks.items()
                if check.isChecked()}


class CutbacksDetectorDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setWindowTitle(
            "Cutbacks Detector \u2014 vertex gap & kink finder")
        self.setMinimumWidth(460)
        self._build_ui()
        self._connect_signals()
        self._sync_field_combo()
        self._update_crs_hint()
        self._sync_mode()

    # -- UI construction ---------------------------------------------------

    def _build_ui(self):
        layout = QVBoxLayout(self)

        # Input group ------------------------------------------------------
        input_box = QGroupBox("Input")
        input_form = QFormLayout(input_box)

        self.layer_combo = QgsMapLayerComboBox()
        self.layer_combo.setFilters(
            QgsMapLayerProxyModel.LineLayer
            | QgsMapLayerProxyModel.PolygonLayer
        )
        input_form.addRow("Line/polygon layer:", self.layer_combo)

        self.field_combo = QgsFieldComboBox()
        self.field_combo.setAllowEmptyFieldName(True)
        input_form.addRow("Source id field\n(optional):", self.field_combo)

        self.selected_only_check = QCheckBox("Selected features only")
        input_form.addRow("", self.selected_only_check)

        self.crs_hint = QLabel("")
        self.crs_hint.setWordWrap(True)
        self.crs_hint.setStyleSheet("color: #555; font-style: italic;")
        input_form.addRow("", self.crs_hint)

        layout.addWidget(input_box)

        # Criteria group ---------------------------------------------------
        criteria_box = QGroupBox("Detection criteria")
        criteria_form = QFormLayout(criteria_box)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Long segments (gaps)", "gaps")
        self.mode_combo.addItem("Sharp angles (kinks)", "kinks")
        self.mode_combo.setToolTip(
            "Gaps: flag segments longer than a distance threshold.\n"
            "Kinks: flag vertices whose angle is sharper than a degree limit."
        )
        criteria_form.addRow("Detect:", self.mode_combo)

        self.threshold_spin = QDoubleSpinBox()
        self.threshold_spin.setDecimals(4)
        self.threshold_spin.setMinimum(0.0001)
        self.threshold_spin.setMaximum(1e9)
        self.threshold_spin.setValue(1.0)
        self.threshold_spin.setToolTip(
            "Segments longer than this are flagged as gaps."
        )
        self.threshold_label = QLabel("Threshold:")
        criteria_form.addRow(self.threshold_label, self.threshold_spin)

        self.unit_combo = QComboBox()
        for label, _ in _UNIT_CHOICES:
            self.unit_combo.addItem(label)
        self.unit_label_widget = QLabel("Unit:")
        criteria_form.addRow(self.unit_label_widget, self.unit_combo)

        self.angle_spin = QDoubleSpinBox()
        self.angle_spin.setDecimals(1)
        self.angle_spin.setMinimum(0.1)
        self.angle_spin.setMaximum(179.9)
        self.angle_spin.setSingleStep(1.0)
        self.angle_spin.setValue(5.0)
        self.angle_spin.setSuffix(" \u00b0")
        self.angle_spin.setToolTip(
            "Flag a vertex when the line's direction changes by at least this "
            "many degrees.\nSmall (e.g. 3-5\u00b0) catches even gentle bends in "
            "a should-be-straight line; large keeps only sharp kinks.\n"
            "Note: real corners (e.g. a 90\u00b0 corner) also count as turns."
        )
        self.angle_label = QLabel("Min turn angle:")
        criteria_form.addRow(self.angle_label, self.angle_spin)

        self.max_results_spin = QSpinBox()
        self.max_results_spin.setMinimum(0)
        self.max_results_spin.setMaximum(10_000_000)
        self.max_results_spin.setValue(0)
        self.max_results_spin.setToolTip(
            "Safety cap on the number of points collected (0 = unlimited)."
        )
        criteria_form.addRow("Max points:", self.max_results_spin)

        layout.addWidget(criteria_box)

        # Output group -----------------------------------------------------
        output_box = QGroupBox("Output")
        output_layout = QVBoxLayout(output_box)

        self.create_layer_check = QCheckBox("Add gap points layer to canvas")
        self.create_layer_check.setChecked(True)
        output_layout.addWidget(self.create_layer_check)

        self.highlight_check = QCheckBox("Label points with gap size")
        self.highlight_check.setChecked(True)
        output_layout.addWidget(self.highlight_check)

        self.csv_check = QCheckBox("Export CSV report")
        output_layout.addWidget(self._file_row(
            self.csv_check, "csv_path_edit", "csv_browse_btn",
            "CSV files (*.csv)", ".csv"))

        self.geojson_check = QCheckBox("Export GeoJSON")
        output_layout.addWidget(self._file_row(
            self.geojson_check, "geojson_path_edit", "geojson_browse_btn",
            "GeoJSON files (*.geojson)", ".geojson"))

        layout.addWidget(output_box)

        # Style group ------------------------------------------------------
        style_box = QGroupBox("Symbology")
        style_form = QFormLayout(style_box)

        self.color_by_severity_check = QCheckBox("Colour by severity")
        self.color_by_severity_check.setChecked(True)
        style_form.addRow("", self.color_by_severity_check)

        self.color_button = QgsColorButton()
        self.color_button.setColor(QColor("#e74c3c"))
        self.color_button.setToolTip(
            "Used only when 'Colour by severity' is off."
        )
        style_form.addRow("Single colour:", self.color_button)

        self.point_size_spin = QDoubleSpinBox()
        self.point_size_spin.setMinimum(0.5)
        self.point_size_spin.setMaximum(20.0)
        self.point_size_spin.setSingleStep(0.5)
        self.point_size_spin.setValue(3.0)
        style_form.addRow("Point size:", self.point_size_spin)

        layout.addWidget(style_box)

        # Progress ---------------------------------------------------------
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        # Buttons ----------------------------------------------------------
        button_row = QHBoxLayout()
        self.help_button = QPushButton("Help")
        self.fix_button = QPushButton("Fix cutbacks\u2026")
        self.fix_button.setEnabled(False)
        self.fix_button.setToolTip(
            "Straighten the cutbacks found in the last run by removing the "
            "flagged vertices.\nEdits are made on the source layer and are "
            "undoable (Ctrl+Z); remember to save.\nAvailable after a "
            "'Sharp angles (kinks)' run that found something."
        )
        self.run_button = QPushButton("Run")
        self.run_button.setDefault(True)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setEnabled(False)
        self.close_button = QPushButton("Close")

        button_row.addWidget(self.help_button)
        button_row.addStretch(1)
        button_row.addWidget(self.fix_button)
        button_row.addWidget(self.run_button)
        button_row.addWidget(self.cancel_button)
        button_row.addWidget(self.close_button)
        layout.addLayout(button_row)

    def _file_row(self, check, edit_attr, btn_attr, file_filter, default_ext):
        """Build a '[x] label  [path][...]' row and store its widgets."""
        container = QWidget()
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)

        row.addWidget(check)
        edit = QLineEdit()
        edit.setEnabled(False)
        edit.setPlaceholderText("Choose output file\u2026")
        button = QPushButton("\u2026")
        button.setEnabled(False)
        button.setFixedWidth(32)
        row.addWidget(edit, 1)
        row.addWidget(button)

        setattr(self, edit_attr, edit)
        setattr(self, btn_attr, button)

        def toggle(state):
            on = bool(state)
            edit.setEnabled(on)
            button.setEnabled(on)

        def browse():
            path, _ = QFileDialog.getSaveFileName(
                self, "Save output", edit.text(), file_filter)
            if path:
                if not path.lower().endswith(default_ext):
                    path += default_ext
                edit.setText(path)

        check.stateChanged.connect(toggle)
        button.clicked.connect(browse)
        return container

    # -- Signals -----------------------------------------------------------

    def _connect_signals(self):
        self.layer_combo.layerChanged.connect(self._sync_field_combo)
        self.layer_combo.layerChanged.connect(self._update_crs_hint)
        self.layer_combo.layerChanged.connect(
            lambda *_: self.fix_button.setEnabled(False))
        self.mode_combo.currentIndexChanged.connect(self._sync_mode)
        self.mode_combo.currentIndexChanged.connect(
            lambda *_: self.fix_button.setEnabled(False))
        self.help_button.clicked.connect(self._show_help)
        self.close_button.clicked.connect(self.close)
        self.color_by_severity_check.stateChanged.connect(
            lambda state: self.color_button.setEnabled(not bool(state))
        )
        self.color_button.setEnabled(False)

    def _current_mode(self):
        return self.mode_combo.currentData()

    def _sync_mode(self):
        """Show only the inputs relevant to the selected detection mode."""
        kink = (self._current_mode() == "kinks")
        for widget in (self.threshold_label, self.threshold_spin,
                       self.unit_label_widget, self.unit_combo):
            widget.setVisible(not kink)
        for widget in (self.angle_label, self.angle_spin):
            widget.setVisible(kink)

    def _sync_field_combo(self):
        layer = self.layer_combo.currentLayer()
        self.field_combo.setLayer(layer)

    def _update_crs_hint(self):
        layer = self.layer_combo.currentLayer()
        if layer is None:
            self.crs_hint.setText("No line or polygon layer available.")
            return
        crs = layer.crs()
        map_unit = QgsUnitTypes.toString(crs.mapUnits())
        self.crs_hint.setText(
            "CRS: {0} \u2014 map units: {1}. "
            "'Auto (metres)' is recommended.".format(
                crs.authid() or crs.description() or "unknown", map_unit
            )
        )

    def _show_help(self):
        from qgis.PyQt.QtWidgets import QMessageBox
        QMessageBox.information(self, "Cutbacks Detector \u2014 Help", HELP_TEXT)

    # -- Public API used by the plugin ------------------------------------

    def selected_layer(self):
        return self.layer_combo.currentLayer()

    def reset_progress(self):
        self.progress_bar.setValue(0)
        self.status_label.setText("")

    def set_progress(self, value):
        self.progress_bar.setValue(int(round(value)))

    def set_status(self, text):
        self.status_label.setText(text)

    def set_running(self, running):
        self.run_button.setEnabled(not running)
        self.cancel_button.setEnabled(running)
        self.close_button.setEnabled(not running)
        if running:
            self.fix_button.setEnabled(False)
            self.progress_bar.setValue(0)
            self.status_label.setText("Processing\u2026")

    def set_fix_enabled(self, enabled):
        self.fix_button.setEnabled(enabled)

    def read_config(self):
        """Validate and return the current dialog state as a dict.

        :raises ValueError: when the configuration is invalid.
        """
        mode = self._current_mode()

        threshold = self.threshold_spin.value()
        min_deflection = self.angle_spin.value()

        label, (unit_mode, target_unit) = _UNIT_CHOICES[
            self.unit_combo.currentIndex()
        ]

        if mode == "kinks":
            if not (0 < min_deflection < 180):
                raise ValueError(
                    "Min turn angle must be between 0 and 180 degrees.")
            unit_label = "\u00b0"
        else:
            if threshold <= 0:
                raise ValueError("Threshold must be greater than zero.")
            if unit_mode == "map_units":
                layer = self.layer_combo.currentLayer()
                if layer is not None:
                    unit_label = QgsUnitTypes.toAbbreviatedString(
                        layer.crs().mapUnits()
                    ) or "map units"
                else:
                    unit_label = "map units"
            else:
                unit_label = _UNIT_LABELS.get(target_unit, "m")

        id_field = self.field_combo.currentField() or None
        max_results = self.max_results_spin.value() or None

        return {
            "mode": mode,
            "threshold": threshold,
            "min_deflection": min_deflection,
            "unit_mode": unit_mode,
            "target_unit": target_unit,
            "unit_label": unit_label,
            "id_field": id_field,
            "selected_only": self.selected_only_check.isChecked(),
            "max_results": max_results,
            "create_layer": self.create_layer_check.isChecked(),
            "highlight": self.highlight_check.isChecked(),
            "export_csv": self.csv_check.isChecked(),
            "csv_path": self.csv_path_edit.text().strip(),
            "export_geojson": self.geojson_check.isChecked(),
            "geojson_path": self.geojson_path_edit.text().strip(),
            "color_by_severity": self.color_by_severity_check.isChecked(),
            "single_color": self.color_button.color().name(),
            "point_size": self.point_size_spin.value(),
        }
