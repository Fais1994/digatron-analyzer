"""Qt table model for pandas DataFrames with numeric sorting and row tinting."""
from __future__ import annotations

import numpy as np
import pandas as pd
from PySide6 import QtCore, QtGui

SORT_ROLE = QtCore.Qt.ItemDataRole.UserRole + 1


class DataFrameModel(QtCore.QAbstractTableModel):
    def __init__(self, df: pd.DataFrame | None = None, row_color=None, parent=None):
        super().__init__(parent)
        self._df = df if df is not None else pd.DataFrame()
        self._row_color = row_color   # callable(row: pd.Series) -> QColor | None

    def set_frame(self, df: pd.DataFrame, row_color=None) -> None:
        self.beginResetModel()
        self._df = df.reset_index(drop=True) if df is not None else pd.DataFrame()
        if row_color is not None:
            self._row_color = row_color
        self.endResetModel()

    @property
    def frame(self) -> pd.DataFrame:
        return self._df

    def rowCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self._df)

    def columnCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self._df.columns)

    @staticmethod
    def _fmt(v) -> str:
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return ""
        if isinstance(v, (float, np.floating)):
            if v == 0:
                return "0"
            av = abs(v)
            if av >= 1000:
                return f"{v:,.1f}"
            if av >= 1:
                return f"{v:.4f}".rstrip("0").rstrip(".")
            return f"{v:.5g}"
        if isinstance(v, pd.Timestamp):
            return v.strftime("%Y-%m-%d %H:%M:%S")
        return str(v)

    def data(self, index, role=QtCore.Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        v = self._df.iat[index.row(), index.column()]
        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            return self._fmt(v)
        if role == SORT_ROLE:
            if isinstance(v, (int, float, np.integer, np.floating)):
                return float(v) if not np.isnan(v) else float("-inf")
            return str(v)
        if role == QtCore.Qt.ItemDataRole.TextAlignmentRole:
            if isinstance(v, (int, float, np.integer, np.floating)):
                return int(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        if role == QtCore.Qt.ItemDataRole.BackgroundRole and self._row_color is not None:
            c = self._row_color(self._df.iloc[index.row()])
            return QtGui.QBrush(c) if c is not None else None
        if role == QtCore.Qt.ItemDataRole.ToolTipRole:
            return self._fmt(v)
        return None

    def headerData(self, section, orientation, role=QtCore.Qt.ItemDataRole.DisplayRole):
        if role != QtCore.Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == QtCore.Qt.Orientation.Horizontal:
            return str(self._df.columns[section])
        return str(section + 1)
