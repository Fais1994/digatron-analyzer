"""Main application window."""
from __future__ import annotations

import json
import os
import tempfile
import traceback

from PySide6 import QtCore, QtGui, QtWidgets

from .. import __version__
from ..analysis import Analysis, Settings, analyse
from ..loader import TEMPERATURE_COLUMNS, load_files, label_for
from ..report import export_csv, export_excel
from . import theme
from .plot_panel import PlotPanel
from .settings_dialog import SettingsDialog
from .table_model import SORT_ROLE, DataFrameModel

FILE_FILTER = "Digatron exports (*.xlsx *.xlsm *.xls *.csv *.txt);;All files (*)"

DEFAULT_VARS = ["voltage", "current", "temp1", "temp2", "chamber_temp1", "chamber_temp2", "ah_calc"]
UNIT_ORDER = ["V", "A", "°C", "°C/min", "Ah", "Wh", "W", "mΩ"]


# ---------------------------------------------------------------------------
class Worker(QtCore.QObject):
    progress = QtCore.Signal(int, str)
    finished = QtCore.Signal(object)
    failed = QtCore.Signal(str)

    def __init__(self, paths: list[str], settings: Settings):
        super().__init__()
        self.paths, self.settings = paths, settings

    @QtCore.Slot()
    def run(self):
        try:
            data = load_files(self.paths, progress=lambda p, m: self.progress.emit(int(p * 0.8), m))
            self.progress.emit(85, "Analysing steps")
            a = analyse(data, self.settings)
            self.progress.emit(100, "Done")
            self.finished.emit(a)
        except Exception as e:  # noqa: BLE001 - shown to the user
            self.failed.emit(f"{e}\n\n{traceback.format_exc()}")


def _table(model: DataFrameModel) -> QtWidgets.QTableView:
    view = QtWidgets.QTableView()
    proxy = QtCore.QSortFilterProxyModel(view)
    proxy.setSourceModel(model)
    proxy.setSortRole(SORT_ROLE)
    view.setModel(proxy)
    view.horizontalHeader().setSortIndicator(-1, QtCore.Qt.SortOrder.AscendingOrder)
    view.setSortingEnabled(True)
    view.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
    view.setAlternatingRowColors(False)
    view.horizontalHeader().setStretchLastSection(True)
    view.verticalHeader().setDefaultSectionSize(22)
    view.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
    return view


def _source_row(view: QtWidgets.QTableView, index: QtCore.QModelIndex) -> int:
    return view.model().mapToSource(index).row()


# ---------------------------------------------------------------------------
class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Digatron Analyzer {__version__}")
        self.resize(1500, 950)
        self.setAcceptDrops(True)
        self.qsettings = QtCore.QSettings("DigatronAnalyzer", "DigatronAnalyzer")
        try:
            self.settings = Settings.from_dict(json.loads(self.qsettings.value("analysis", "{}")))
        except (TypeError, ValueError):
            self.settings = Settings()
        self.paths: list[str] = []
        self.analysis: Analysis | None = None
        self._thread: QtCore.QThread | None = None

        self._build_actions()
        self._build_central()
        self._build_docks()
        self.statusBar().showMessage("Open or drop one or more Digatron Excel/CSV files of the same test.")
        self.progress = QtWidgets.QProgressBar()
        self.progress.setMaximumWidth(220)
        self.progress.setVisible(False)
        self.statusBar().addPermanentWidget(self.progress)
        geo = self.qsettings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)

    # ------------------------------------------------------------------ UI
    def _build_actions(self):
        tb = self.addToolBar("Main")
        tb.setMovable(False)
        tb.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        st = self.style()
        SP = QtWidgets.QStyle.StandardPixmap

        def act(text, icon, slot, shortcut=None):
            a = QtGui.QAction(st.standardIcon(icon), text, self)
            a.triggered.connect(slot)
            if shortcut:
                a.setShortcut(shortcut)
            return a

        self.act_open = act("Open files…", SP.SP_DialogOpenButton, self.open_files, QtGui.QKeySequence.StandardKey.Open)
        self.act_add = act("Add files…", SP.SP_FileDialogNewFolder, self.add_files)
        self.act_report = act("Export report…", SP.SP_DialogSaveButton, self.export_report, QtGui.QKeySequence.StandardKey.Save)
        self.act_png = act("Save plot image…", SP.SP_DesktopIcon, self.export_png)
        self.act_csv = act("Export merged data (CSV)…", SP.SP_FileIcon, self.export_data)
        self.act_settings = act("Settings…", SP.SP_FileDialogDetailedView, self.edit_settings)
        self.act_reset = act("Reset zoom", SP.SP_BrowserReload, lambda: self.plot.reset_zoom(), "Home")
        for a in (self.act_open, self.act_add, self.act_report, self.act_png, self.act_settings, self.act_reset):
            tb.addAction(a)
        tb.addSeparator()
        tb.addWidget(QtWidgets.QLabel(" X axis: "))
        self.x_combo = QtWidgets.QComboBox()
        for label, key in (("Elapsed (auto)", "auto"), ("Elapsed (h)", "h"), ("Elapsed (min)", "min"), ("Elapsed (s)", "s"), ("Date / time", "datetime")):
            self.x_combo.addItem(label, key)
        self.x_combo.currentIndexChanged.connect(self.refresh_plots)
        tb.addWidget(self.x_combo)
        self.cb_shade = QtWidgets.QCheckBox("Shade steps")
        self.cb_shade.setChecked(True)
        self.cb_shade.toggled.connect(self.refresh_plots)
        self.cb_labels = QtWidgets.QCheckBox("Step labels")
        self.cb_labels.setChecked(True)
        self.cb_labels.toggled.connect(self.refresh_plots)
        tb.addWidget(self.cb_shade)
        tb.addWidget(self.cb_labels)
        tb.addSeparator()
        legend = QtWidgets.QLabel(" ".join(
            f"<span style='color:{theme.CATEGORY[c]}; font-size:14px'>■</span> {c}" for c in theme.CATEGORY))
        legend.setTextFormat(QtCore.Qt.TextFormat.RichText)
        tb.addWidget(legend)

        m = self.menuBar().addMenu("&File")
        for a in (self.act_open, self.act_add, None, self.act_report, self.act_png, self.act_csv, None):
            m.addSeparator() if a is None else m.addAction(a)
        m.addAction("Quit", self.close, QtGui.QKeySequence.StandardKey.Quit)
        m = self.menuBar().addMenu("&Analysis")
        m.addAction(self.act_settings)
        m = self.menuBar().addMenu("&Help")
        m.addAction("About", self.about)

    def _build_central(self):
        self.tabs = QtWidgets.QTabWidget()
        self.plot = PlotPanel()
        self.plot.stepClicked.connect(self._select_step_row)
        self.tabs.addTab(self.plot, "Plots")

        self.steps_model = DataFrameModel()
        self.steps_view = _table(self.steps_model)
        self.steps_view.doubleClicked.connect(self._zoom_to_step)
        self.tabs.addTab(self.steps_view, "Steps")

        self.cycles_model = DataFrameModel()
        self.tabs.addTab(_table(self.cycles_model), "Cycles")

        self.dcir_model = DataFrameModel()
        self.dcir_view = _table(self.dcir_model)
        self.tabs.addTab(self.dcir_view, "DCIR")

        self.flags_model = DataFrameModel()
        self.flags_view = _table(self.flags_model)
        self.flags_view.doubleClicked.connect(self._zoom_to_flag)
        self.tabs.addTab(self.flags_view, "Flags")
        self.setCentralWidget(self.tabs)

    def _build_docks(self):
        # Left: files + variables
        left = QtWidgets.QWidget()
        ll = QtWidgets.QVBoxLayout(left)
        ll.addWidget(QtWidgets.QLabel("<b>Files</b> (merged in time order)"))
        self.file_list = QtWidgets.QListWidget()
        self.file_list.setMaximumHeight(110)
        ll.addWidget(self.file_list)
        ll.addWidget(QtWidgets.QLabel("<b>Variables</b> (one panel per unit)"))
        self.var_list = QtWidgets.QListWidget()
        self.var_list.itemChanged.connect(self._vars_changed)
        ll.addWidget(self.var_list, 1)
        dock = QtWidgets.QDockWidget("Test", self)
        dock.setWidget(left)
        dock.setFeatures(QtWidgets.QDockWidget.DockWidgetFeature.DockWidgetMovable)
        self.addDockWidget(QtCore.Qt.DockWidgetArea.LeftDockWidgetArea, dock)

        # Right: summary
        right = QtWidgets.QWidget()
        rl = QtWidgets.QVBoxLayout(right)
        self.verdict = QtWidgets.QLabel("")
        self.verdict.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        rl.addWidget(self.verdict)
        self.summary_model = DataFrameModel()
        sv = QtWidgets.QTableView()
        sv.setModel(self.summary_model)
        sv.verticalHeader().setVisible(False)
        sv.horizontalHeader().setStretchLastSection(True)
        sv.verticalHeader().setDefaultSectionSize(22)
        sv.setWordWrap(True)
        self.summary_view = sv
        rl.addWidget(sv, 1)
        dock = QtWidgets.QDockWidget("Full-profile summary", self)
        dock.setWidget(right)
        dock.setFeatures(QtWidgets.QDockWidget.DockWidgetFeature.DockWidgetMovable)
        self.addDockWidget(QtCore.Qt.DockWidgetArea.RightDockWidgetArea, dock)
        self.resizeDocks([dock], [380], QtCore.Qt.Orientation.Horizontal)

    # ------------------------------------------------------------- loading
    def open_files(self):
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(self, "Open Digatron export(s)", self._last_dir(), FILE_FILTER)
        if paths:
            self.load(paths)

    def add_files(self):
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(self, "Add file(s) to this test", self._last_dir(), FILE_FILTER)
        if paths:
            self.load(self.paths + [p for p in paths if p not in self.paths])

    def _last_dir(self) -> str:
        return str(self.qsettings.value("last_dir", os.path.expanduser("~")))

    def dragEnterEvent(self, e: QtGui.QDragEnterEvent):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e: QtGui.QDropEvent):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            add = bool(self.paths) and QtWidgets.QMessageBox.question(
                self, "Add or replace?", "Add the dropped file(s) to the current test?\n(No = open as a new test)") \
                == QtWidgets.QMessageBox.StandardButton.Yes
            self.load(self.paths + paths if add else paths)

    def load(self, paths: list[str]):
        if self._thread is not None:
            return
        self.qsettings.setValue("last_dir", os.path.dirname(paths[0]))
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self._pending_paths = paths
        self._thread = QtCore.QThread(self)
        self._worker = Worker(paths, self.settings)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._on_loaded)
        self._worker.failed.connect(self._on_failed)
        self._worker.finished.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._thread_done)
        self._thread.start()

    def _thread_done(self):
        self._thread.deleteLater()
        self._thread = None

    def _on_progress(self, p: int, msg: str):
        self.progress.setValue(p)
        self.statusBar().showMessage(msg)

    def _on_failed(self, msg: str):
        self.progress.setVisible(False)
        self.statusBar().showMessage("Loading failed")
        QtWidgets.QMessageBox.critical(self, "Could not load file(s)", msg[:3000])

    def _on_loaded(self, a: Analysis):
        self.progress.setVisible(False)
        self.paths = list(self._pending_paths)
        self.set_analysis(a)
        n = len(a.data.df)
        msg = f"Loaded {n:,} samples, {len(a.segments)} steps from {len(self.paths)} file(s)."
        if a.data.warnings:
            msg += "  ⚠ " + " | ".join(a.data.warnings)
        self.statusBar().showMessage(msg)

    # ------------------------------------------------------------- display
    def set_analysis(self, a: Analysis):
        self.analysis = a
        cell = a.data.metadata.get("CellID", "")
        self.setWindowTitle(f"Digatron Analyzer {__version__} — {cell or os.path.basename(self.paths[0])}")
        self.file_list.clear()
        for p in self.paths:
            self.file_list.addItem(os.path.basename(p))
        # variables
        prev = self._checked_vars()
        self.var_list.blockSignals(True)
        self.var_list.clear()
        cols = a.data.numeric_columns
        preferred = [c for c in DEFAULT_VARS + ["power", "ah_step_calc", "wh_calc", "wh_step_calc"]
                     + [f"dTdt_{c}" for c in TEMPERATURE_COLUMNS] + ["dcir", "set_current", "set_voltage", "ah_total", "ah_step"]
                     if c in cols]
        skip = {"seg", "owner", "step", "cycle", "t", "dah", "dwh"}
        ordered = preferred + sorted(c for c in cols if c not in preferred and c not in skip)
        checked = prev or [c for c in DEFAULT_VARS if c in cols]
        for c in ordered:
            lab, unit = label_for(c)
            it = QtWidgets.QListWidgetItem(f"{lab}" + (f"  [{unit}]" if unit else ""))
            it.setData(QtCore.Qt.ItemDataRole.UserRole, c)
            it.setFlags(it.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(QtCore.Qt.CheckState.Checked if c in checked else QtCore.Qt.CheckState.Unchecked)
            self.var_list.addItem(it)
        self.var_list.blockSignals(False)

        def step_color(row):
            return theme.category_color(row["Type"], alpha=30)

        def flag_color(row):
            c = {"Critical": theme.STATUS_CRITICAL, "Serious": theme.STATUS_SERIOUS,
                 "Warning": theme.STATUS_WARNING}.get(row["Severity"])
            if c is None:
                return None
            q = QtGui.QColor(c)
            q.setAlpha(45)
            return q

        self.steps_model.set_frame(a.steps, step_color)
        self.cycles_model.set_frame(a.cycles)
        self.dcir_model.set_frame(a.dcir)
        flags = a.flags.copy()
        self.flags_model.set_frame(flags, flag_color)
        summ = a.summary.copy()
        summ["Value"] = [f"{v} {u}".strip()
                         for v, u in zip(summ["Value"].map(DataFrameModel._fmt), summ["Unit"])]
        self.summary_model.set_frame(summ[["Metric", "Value"]])
        self.summary_view.resizeColumnsToContents()
        self.steps_view.resizeColumnsToContents()
        self.flags_view.resizeColumnsToContents()
        n_bad = int(flags["Severity"].isin(["Critical", "Serious"]).sum()) if len(flags) else 0
        n_warn = int((flags["Severity"] == "Warning").sum()) if len(flags) else 0
        if n_bad:
            txt, col = f"⚠ FAULT — {n_bad} critical/serious flag(s), {n_warn} warning(s)", theme.STATUS_CRITICAL
        elif n_warn:
            txt, col = f"△ {n_warn} warning(s)", theme.STATUS_WARNING
        else:
            txt, col = "✓ No flags", theme.STATUS_GOOD
        self.verdict.setText(txt)
        fg = "#0b0b0b" if col == theme.STATUS_WARNING else "#ffffff"
        self.verdict.setStyleSheet(f"background:{col}; color:{fg}; font-weight:bold; padding:6px; border-radius:4px;")
        self.tabs.setTabText(4, f"Flags ({len(flags)})")
        self.refresh_plots()

    def _checked_vars(self) -> list[str]:
        out = []
        for i in range(self.var_list.count()):
            it = self.var_list.item(i)
            if it.checkState() == QtCore.Qt.CheckState.Checked:
                out.append(it.data(QtCore.Qt.ItemDataRole.UserRole))
        return out

    def _vars_changed(self, *_):
        self.refresh_plots()

    def _groups(self) -> list[list[str]]:
        groups: dict[str, list[str]] = {}
        for c in self._checked_vars():
            unit = label_for(c)[1] or f"_{c}"
            groups.setdefault(unit, []).append(c)
        keys = sorted(groups, key=lambda u: (UNIT_ORDER.index(u) if u in UNIT_ORDER else 99, u))
        return [groups[k] for k in keys]

    def refresh_plots(self, *_):
        mode = self.x_combo.currentData()
        if mode == "auto":
            span = float(self.analysis.data.df["t"].iloc[-1]) if self.analysis is not None else 0.0
            mode = "s" if span < 600 else "min" if span < 3 * 3600 else "h"
        self.plot.x_mode = mode
        self.plot.show_shading = self.cb_shade.isChecked()
        self.plot.show_labels = self.cb_labels.isChecked()
        self.plot.set_analysis(self.analysis, self._groups() if self.analysis else [])

    # ------------------------------------------------------ interactions
    def _zoom_to_step(self, index: QtCore.QModelIndex):
        if self.analysis is None:
            return
        k = _source_row(self.steps_view, index)
        seg = self.analysis.segments.iloc[k]
        self.tabs.setCurrentIndex(0)
        self.plot.zoom_to_seconds(seg["t_start"], seg["t_close"], highlight=k)

    def _zoom_to_flag(self, index: QtCore.QModelIndex):
        if self.analysis is None:
            return
        f = self.flags_model.frame.iloc[_source_row(self.flags_view, index)]
        t0, t1 = f["Start (h)"] * 3600, f["End (h)"] * 3600
        pad = max(t1 - t0, 30)
        self.tabs.setCurrentIndex(0)
        self.plot.zoom_to_seconds(t0 - pad, t1 + pad)

    def _select_step_row(self, seg: int):
        model = self.steps_view.model()
        src = self.steps_model.index(seg, 0)
        idx = model.mapFromSource(src)
        self.steps_view.selectRow(idx.row())
        r = self.analysis.steps.iloc[seg]
        self.statusBar().showMessage(
            f"Step {r['Step']} ({r['Mode']}, {r['Type']}): {r['Duration (h:mm:ss)']}, "
            f"V {r['V start (V)']:.4f}→{r['V end (V)']:.4f} V, {r['Ah']:.5g} Ah, {r['Wh']:.5g} Wh, "
            f"end: {r['End reason']}  — double-click the row in the Steps tab to zoom")

    # ------------------------------------------------------------ export
    def _need_data(self) -> bool:
        if self.analysis is None:
            QtWidgets.QMessageBox.information(self, "No data", "Open a Digatron file first.")
            return False
        return True

    def _default_name(self, ext: str) -> str:
        base = str(self.analysis.data.metadata.get("CellID") or os.path.splitext(os.path.basename(self.paths[0]))[0])
        base = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in base)
        return os.path.join(self._last_dir(), f"{base}{ext}")

    def export_report(self):
        if not self._need_data():
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export report", self._default_name("_report.xlsx"),
                                                        "Excel (*.xlsx)")
        if not path:
            return
        include = QtWidgets.QMessageBox.question(
            self, "Include data?", "Also include the merged raw data in the report?\n(Large tests make big files.)",
            defaultButton=QtWidgets.QMessageBox.StandardButton.No) == QtWidgets.QMessageBox.StandardButton.Yes
        with tempfile.TemporaryDirectory() as tmp:
            img = os.path.join(tmp, "plot.png")
            try:
                self.plot.export_png(img)
            except Exception:  # noqa: BLE001 - the report is still useful without the image
                img = None
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
            try:
                export_excel(self.analysis, path, include_data=include, image_path=img)
            except PermissionError:
                QtWidgets.QMessageBox.warning(self, "Export failed", f"Cannot write {path}.\nIs it open in Excel?")
                return
            finally:
                QtWidgets.QApplication.restoreOverrideCursor()
        self.statusBar().showMessage(f"Report written to {path}")

    def export_png(self):
        if not self._need_data():
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save plot image", self._default_name("_plot.png"), "PNG (*.png)")
        if path:
            self.plot.export_png(path)
            self.statusBar().showMessage(f"Plot saved to {path}")

    def export_data(self):
        if not self._need_data():
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export merged data", self._default_name("_data.csv"), "CSV (*.csv)")
        if path:
            export_csv(self.analysis, path)
            self.statusBar().showMessage(f"Data written to {path}")

    # ------------------------------------------------------------- misc
    def edit_settings(self):
        dlg = SettingsDialog(self.settings, self)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self.settings = dlg.settings()
            self.qsettings.setValue("analysis", json.dumps(self.settings.to_dict()))
            if self.paths:
                self.load(self.paths)

    def about(self):
        QtWidgets.QMessageBox.about(
            self, "About Digatron Analyzer",
            f"<b>Digatron Analyzer {__version__}</b><br>Offline analysis of Digatron cycler exports.<br><br>"
            "• Mouse wheel: zoom · drag: pan · right-click: plot options<br>"
            "• Click a plot: select that step · double-click a step/flag row: zoom to it<br>"
            "• Home: reset zoom")

    def closeEvent(self, e):
        self.qsettings.setValue("geometry", self.saveGeometry())
        super().closeEvent(e)
