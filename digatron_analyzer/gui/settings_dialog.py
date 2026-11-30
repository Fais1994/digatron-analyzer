"""Analysis settings dialog (thresholds, DCIR timing, ...)."""
from __future__ import annotations

from PySide6 import QtWidgets

from ..analysis import Settings

FIELDS = [
    # (attr, label, unit, min, max, decimals)
    ("temp_warn_c", "Cell temperature warning", "°C", -50, 200, 1),
    ("temp_crit_c", "Cell temperature critical", "°C", -50, 200, 1),
    ("dtdt_max_c_per_min", "Max. temperature rise rate", "°C/min", 0, 100, 2),
    ("dtdt_window_s", "dT/dt window", "s", 1, 3600, 0),
    ("v_max", "Over-voltage limit", "V", 0, 1000, 3),
    ("v_min", "Under-voltage limit", "V", -10, 1000, 3),
    ("dcir_dt_short_s", "DCIR time (short)", "s", 0.1, 3600, 1),
    ("dcir_dt_long_s", "DCIR time (long)", "s", 0.1, 3600, 1),
    ("dcir_min_delta_a", "DCIR min. current change", "A", 0.001, 10000, 3),
    ("rest_current_a", "Rest current threshold", "A", 0, 1000, 4),
    ("gap_factor", "Data gap factor (× median dt)", "", 2, 10000, 0),
]

CELL_TEMP_CHOICES = [("temp1", "Temperature 1"), ("temp2", "Temperature 2"),
                     ("chamber_temp1", "Chamber temp. 1"), ("chamber_temp2", "Chamber temp. 2")]


class SettingsDialog(QtWidgets.QDialog):
    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Analysis settings")
        form = QtWidgets.QFormLayout()
        self.spins = {}
        for attr, label, unit, lo, hi, dec in FIELDS:
            sp = QtWidgets.QDoubleSpinBox()
            sp.setRange(lo, hi)
            sp.setDecimals(dec)
            sp.setValue(getattr(settings, attr))
            if unit:
                sp.setSuffix(f" {unit}")
            form.addRow(label, sp)
            self.spins[attr] = sp
        box = QtWidgets.QGroupBox("Sensors checked against cell temperature limits")
        bl = QtWidgets.QVBoxLayout(box)
        self.checks = {}
        for key, label in CELL_TEMP_CHOICES:
            cb = QtWidgets.QCheckBox(label)
            cb.setChecked(key in settings.cell_temp_columns)
            bl.addWidget(cb)
            self.checks[key] = cb
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel
            | QtWidgets.QDialogButtonBox.StandardButton.RestoreDefaults)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.RestoreDefaults).clicked.connect(self._defaults)
        lay = QtWidgets.QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(box)
        lay.addWidget(buttons)

    def _defaults(self):
        d = Settings()
        for attr, sp in self.spins.items():
            sp.setValue(getattr(d, attr))
        for key, cb in self.checks.items():
            cb.setChecked(key in d.cell_temp_columns)

    def settings(self) -> Settings:
        s = Settings()
        for attr, sp in self.spins.items():
            setattr(s, attr, float(sp.value()))
        s.cell_temp_columns = [k for k, cb in self.checks.items() if cb.isChecked()]
        return s
