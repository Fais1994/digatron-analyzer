"""Stacked, x-linked plots (one panel per physical unit) with step shading,
step labels, flag markers and a crosshair read-out."""
from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from ..analysis import Analysis
from ..loader import label_for
from . import theme


class StepShading(pg.GraphicsObject):
    """Draws one translucent band per step, spanning the full visible y-range.

    A single item paints all bands, so tests with thousands of steps stay fast.
    Optionally writes the step number at the top of each band when wide enough.
    """

    def __init__(self, x0: np.ndarray, x1: np.ndarray, colors: list[QtGui.QColor],
                 labels: list[str] | None = None):
        super().__init__()
        self.x0 = np.asarray(x0, dtype=float)
        self.x1 = np.asarray(x1, dtype=float)
        self.brushes = [QtGui.QBrush(c) for c in colors]
        self.labels = labels
        self.highlight: int | None = None
        self.setZValue(-100)

    def set_highlight(self, idx: int | None) -> None:
        self.highlight = idx
        self.update()

    def boundingRect(self) -> QtCore.QRectF:
        vb = self.getViewBox()
        if vb is None or len(self.x0) == 0:
            return QtCore.QRectF()
        r = vb.viewRect()
        return QtCore.QRectF(self.x0[0], r.top(), self.x1[-1] - self.x0[0], r.height())

    def viewRangeChanged(self):
        self.prepareGeometryChange()
        self.update()

    def paint(self, p: QtGui.QPainter, *args):
        vb = self.getViewBox()
        if vb is None or len(self.x0) == 0:
            return
        r = vb.viewRect()
        lo = max(0, int(np.searchsorted(self.x1, r.left())))
        hi = min(len(self.x0), int(np.searchsorted(self.x0, r.right())) + 1)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        for k in range(lo, hi):
            p.fillRect(QtCore.QRectF(self.x0[k], r.top(), self.x1[k] - self.x0[k], r.height()), self.brushes[k])
        if self.highlight is not None and lo <= self.highlight < hi:
            k = self.highlight
            pen = QtGui.QPen(QtGui.QColor(theme.TEXT_PRIMARY), 0)
            pen.setCosmetic(True)
            pen.setWidthF(1.5)
            pen.setStyle(QtCore.Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.drawRect(QtCore.QRectF(self.x0[k], r.top(), self.x1[k] - self.x0[k], r.height()))
        if not self.labels:
            return
        # Labels in device coordinates so they do not scale with zoom.
        tr = p.transform()
        p.save()
        p.resetTransform()
        font = p.font()
        font.setPointSizeF(8)
        p.setFont(font)
        fm = QtGui.QFontMetrics(font)
        p.setPen(QtGui.QColor(theme.TEXT_SECONDARY))
        last_right = -1e9
        for k in range(lo, hi):
            a = tr.map(QtCore.QPointF(self.x0[k], r.bottom()))
            b = tr.map(QtCore.QPointF(self.x1[k], r.bottom()))
            width = b.x() - a.x()
            text = self.labels[k]
            tw = fm.horizontalAdvance(text)
            if width < tw + 4 or a.x() < last_right:
                continue
            p.drawText(QtCore.QPointF(a.x() + (width - tw) / 2, a.y() + fm.ascent() + 2), text)
            last_right = a.x() + width
        p.restore()


class PlotPanel(QtWidgets.QWidget):
    stepClicked = QtCore.Signal(int)   # segment index

    def __init__(self, parent=None):
        super().__init__(parent)
        pg.setConfigOptions(antialias=False, background=theme.SURFACE, foreground=theme.TEXT_SECONDARY)
        self.glw = pg.GraphicsLayoutWidget()
        self.readout = QtWidgets.QLabel(" ")
        self.readout.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.readout.setStyleSheet(f"padding:4px 8px; color:{theme.TEXT_PRIMARY}; font-family:monospace;")
        self.readout.setWordWrap(True)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.readout)
        lay.addWidget(self.glw, 1)
        self.analysis: Analysis | None = None
        self.plots: list[pg.PlotItem] = []
        self.shades: list[StepShading] = []
        self.vlines: list[pg.InfiniteLine] = []
        self.series: list[tuple[str, np.ndarray]] = []
        self.x = np.array([])
        self.x_mode = "h"
        self.show_shading = True
        self.show_labels = True
        self._proxy = pg.SignalProxy(self.glw.scene().sigMouseMoved, rateLimit=30, slot=self._mouse_moved)
        self.glw.scene().sigMouseClicked.connect(self._mouse_clicked)

    # ------------------------------------------------------------------
    def x_values(self, t_seconds: np.ndarray) -> np.ndarray:
        if self.x_mode == "datetime" and self.analysis is not None and "timestamp" in self.analysis.data.df:
            t0 = self.analysis.data.df["timestamp"].iloc[0].timestamp()
            return t_seconds + t0
        return t_seconds / {"s": 1.0, "min": 60.0, "h": 3600.0}[self.x_mode]

    def x_label(self) -> str:
        return {"s": "Elapsed time (s)", "min": "Elapsed time (min)", "h": "Elapsed time (h)",
                "datetime": "Date / time (local)"}[self.x_mode]

    def set_analysis(self, a: Analysis | None, groups: list[list[str]]) -> None:
        self.analysis = a
        self.glw.clear()
        self.plots, self.shades, self.vlines, self.series = [], [], [], []
        if a is None or not groups:
            return
        df = a.data.df
        self.x = self.x_values(df["t"].to_numpy())
        seg = a.segments
        sx0 = self.x_values(seg["t_start"].to_numpy())
        sx1 = self.x_values(seg["t_close"].to_numpy())
        # a 1-sample step still gets a visible sliver
        sx1 = np.maximum(sx1, sx0 + 1e-9)
        colors = [theme.category_color(c) for c in seg["category"]]
        labels = [f"S{s}" for s in seg["step"]]
        first = None
        for gi, cols in enumerate(groups):
            axis = {"bottom": pg.DateAxisItem()} if self.x_mode == "datetime" else {}
            p = self.glw.addPlot(row=gi, col=0, axisItems=axis)
            p.showGrid(x=True, y=True, alpha=0.15)
            p.setDownsampling(auto=True, mode="peak")
            p.setClipToView(True)
            p.getAxis("left").setWidth(64)
            unit = label_for(cols[0])[1]
            title = label_for(cols[0])[0] if len(cols) == 1 else {
                "°C": "Temperature", "V": "Voltage", "A": "Current", "Ah": "Capacity",
                "Wh": "Energy", "W": "Power", "°C/min": "dT/dt", "mΩ": "Resistance"}.get(unit, unit)
            p.setLabel("left", title, units=None if not unit else unit)
            if len(cols) > 1:
                legend = p.addLegend(offset=(-10, 5), labelTextColor=theme.TEXT_PRIMARY,
                                     brush=pg.mkBrush(theme.SURFACE_ALPHA))
                legend.setZValue(50)
            if self.show_shading:
                sh = StepShading(sx0, sx1, colors, labels if (gi == 0 and self.show_labels) else None)
                p.addItem(sh, ignoreBounds=True)
                self.shades.append(sh)
            for ci, col in enumerate(cols):
                y = df[col].to_numpy(dtype=float)
                pen = pg.mkPen(theme.series_color(col, ci), width=1.6)
                p.plot(self.x, y, pen=pen, name=label_for(col)[0], connect="finite")
                self.series.append((col, y))
            vl = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen(theme.TEXT_SECONDARY, width=1, style=QtCore.Qt.PenStyle.DotLine))
            p.addItem(vl, ignoreBounds=True)
            self.vlines.append(vl)
            if first is None:
                first = p
            else:
                p.setXLink(first)
            if gi < len(groups) - 1:
                p.getAxis("bottom").setStyle(showValues=False)
            else:
                p.setLabel("bottom", self.x_label())
            self.plots.append(p)
        self._add_flag_markers()

    def _add_flag_markers(self):
        a = self.analysis
        if a is None or not len(a.flags) or not self.plots:
            return
        sev_color = {"Critical": theme.STATUS_CRITICAL, "Serious": theme.STATUS_SERIOUS,
                     "Warning": theme.STATUS_WARNING}
        for _, f in a.flags.iterrows():
            c = sev_color.get(f["Severity"])
            if c is None:
                continue
            x0 = self.x_values(np.array([f["Start (h)"] * 3600.0]))[0]
            line = pg.InfiniteLine(pos=x0, angle=90, movable=False,
                                   pen=pg.mkPen(c, width=1.2, style=QtCore.Qt.PenStyle.DashLine))
            line.setToolTip(f"{f['Severity']}: {f['Message']}")
            self.plots[0].addItem(line, ignoreBounds=True)

    # ------------------------------------------------------------------
    def zoom_to_seconds(self, t0: float, t1: float, highlight: int | None = None) -> None:
        if not self.plots:
            return
        x0, x1 = self.x_values(np.array([t0, t1]))
        pad = max((x1 - x0) * 0.05, 1e-9)
        self.plots[0].setXRange(x0 - pad, x1 + pad, padding=0)
        for p in self.plots:
            p.enableAutoRange(axis="y")
            p.setAutoVisible(y=True)
        for sh in self.shades:
            sh.set_highlight(highlight)

    def reset_zoom(self) -> None:
        for p in self.plots:
            p.enableAutoRange()
        for sh in self.shades:
            sh.set_highlight(None)

    def _segment_at(self, xv: float) -> int | None:
        a = self.analysis
        if a is None or not len(self.x):
            return None
        i = int(np.clip(np.searchsorted(self.x, xv), 0, len(self.x) - 1))
        if i > 0 and abs(self.x[i - 1] - xv) < abs(self.x[i] - xv):
            i -= 1
        return i

    def _mouse_moved(self, evt):
        pos = evt[0]
        if not self.plots or self.analysis is None:
            return
        for p in self.plots:
            if p.sceneBoundingRect().contains(pos):
                xv = p.vb.mapSceneToView(pos).x()
                i = self._segment_at(xv)
                if i is None:
                    return
                for vl in self.vlines:
                    vl.setPos(self.x[i])
                self._update_readout(i)
                return

    def _update_readout(self, i: int) -> None:
        df = self.analysis.data.df
        r = df.iloc[i]
        t = r["t"]
        h, rem = divmod(int(t), 3600)
        m, s = divmod(rem, 60)
        parts = [f"<b>t</b> {h}:{m:02d}:{s:02d}"]
        if "timestamp" in df:
            parts.append(r["timestamp"].tz_convert(None).strftime("%Y-%m-%d %H:%M:%S") + " UTC")
        seg_row = self.analysis.segments.iloc[int(r["seg"])]
        parts.append(f"<b>step</b> {int(r['step'])} · cycle {int(r['cycle'])} · "
                     f"<span style='color:{theme.category_color(seg_row['category'], alpha=255).name()}'>■</span> {r['mode']}")
        for col, y in self.series:
            lab, unit = label_for(col)
            v = y[i]
            if not np.isnan(v):
                parts.append(f"<b>{lab}</b> {v:.4g} {unit}")
        self.readout.setText(" &nbsp;| ".join(parts))

    def _mouse_clicked(self, evt):
        if evt.double() or not self.plots or self.analysis is None:
            return
        if evt.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        for p in self.plots:
            if p.sceneBoundingRect().contains(evt.scenePos()):
                i = self._segment_at(p.vb.mapSceneToView(evt.scenePos()).x())
                if i is not None:
                    seg = int(self.analysis.data.df["seg"].iloc[i])
                    for sh in self.shades:
                        sh.set_highlight(seg)
                    self.stepClicked.emit(seg)
                return

    def export_png(self, path: str, width: int = 1800) -> None:
        from pyqtgraph.exporters import ImageExporter
        exp = ImageExporter(self.glw.scene())
        exp.parameters()["width"] = width
        exp.export(path)
