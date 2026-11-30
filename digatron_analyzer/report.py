"""Export analysis results to Excel / CSV."""
from __future__ import annotations

import pandas as pd

from .analysis import Analysis


def _strip_tz(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for c in out.columns:
        if isinstance(out[c].dtype, pd.DatetimeTZDtype):
            out[c] = out[c].dt.tz_convert(None)
    return out


def export_excel(a: Analysis, path: str, include_data: bool = False, image_path: str | None = None) -> None:
    """Write Summary / Steps / Cycles / DCIR / Flags / Metadata (+ optional data and plot image)."""
    with pd.ExcelWriter(path, engine="xlsxwriter") as xw:
        a.summary.to_excel(xw, sheet_name="Summary", index=False)
        a.steps.to_excel(xw, sheet_name="Steps", index=False)
        a.cycles.to_excel(xw, sheet_name="Cycles", index=False)
        (a.dcir if len(a.dcir) else pd.DataFrame({"Info": ["No current steps above the DCIR threshold"]})).to_excel(
            xw, sheet_name="DCIR", index=False)
        (a.flags if len(a.flags) else pd.DataFrame({"Info": ["No flags"]})).to_excel(xw, sheet_name="Flags", index=False)
        meta = pd.DataFrame(
            [(k, str(v)) for k, v in a.data.metadata.items()]
            + [("Source file", f) for f in a.data.files]
            + [("Warning", w) for w in a.data.warnings]
            + [(f"Setting: {k}", str(v)) for k, v in a.settings.to_dict().items()],
            columns=["Key", "Value"])
        meta.to_excel(xw, sheet_name="Metadata", index=False)
        if include_data:
            cols = [c for c in a.data.df.columns if c not in ("dah", "dwh", "owner")]
            data = _strip_tz(a.data.df[cols])
            max_rows = 1_048_575
            for k in range(0, len(data), max_rows):
                data.iloc[k:k + max_rows].to_excel(xw, sheet_name=f"Data{k // max_rows + 1}", index=False)
        for name, df in (("Summary", a.summary), ("Steps", a.steps), ("Cycles", a.cycles),
                         ("DCIR", a.dcir), ("Flags", a.flags), ("Metadata", meta)):
            ws = xw.sheets[name]
            ws.freeze_panes(1, 0)
            for j, col in enumerate(df.columns):
                longest = df[col].astype(str).str.len().max() if len(df) else 0
                longest = int(longest) if pd.notna(longest) else 0
                width = min(60, max(10, len(str(col)) + 2, longest + 2))
                ws.set_column(j, j, width)
        if image_path:
            ws = xw.book.add_worksheet("Plot")
            ws.insert_image("A1", image_path, {"x_scale": 0.8, "y_scale": 0.8})


def export_csv(a: Analysis, path: str) -> None:
    cols = [c for c in a.data.df.columns if c not in ("dah", "dwh", "owner")]
    _strip_tz(a.data.df[cols]).to_csv(path, index=False)
