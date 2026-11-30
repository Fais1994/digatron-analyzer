"""Load Digatron Excel / CSV exports into a single, time-ordered DataFrame.

A Digatron export (e.g. from the formation / BTS software) looks like::

    row 0   CircuitFormationID | DateRequestFormation | ... | CellID | Note     <- metadata header
    row 1   1001               | 2026-01-05T08:00... | ... | CELL_A | ...      <- metadata values
    row 2   (blank)
    row 3   CircuitFormationID | Timestamp | ... | StepNumber | ReadCurrent ...  <- data header
    row 4+  data, one row per sample

Long tests that exceed the Excel row limit are split into several files (or
several sheets). Every file/sheet is parsed, then everything is concatenated,
sorted by timestamp and de-duplicated.

The header is located by searching for a row containing ``Timestamp`` (or a
time column) and ``StepNumber`` (or a step column), so small layout changes
between software versions do not break loading.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable, Iterable

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Canonical column names used everywhere else in the app.
# Each canonical name maps to a list of accepted source column names
# (case-insensitive, spaces/underscores ignored).
# ---------------------------------------------------------------------------
CANONICAL_ALIASES: dict[str, list[str]] = {
    "timestamp": ["Timestamp", "DateTime", "Date Time", "Time Stamp", "AbsTime"],
    "step": ["StepNumber", "Step", "Step No", "StepNo", "Prog Step"],
    "cycle": ["CycleNumber", "Cycle", "Cycle No", "CycleNo", "Cyc Count"],
    "mode": ["CircuitModeName", "Mode", "Step Type", "StepType", "Command", "State"],
    "status": ["CircuitStatusName", "Status"],
    "current": ["ReadCurrent", "Current", "Current [A]", "I", "Amps"],
    "voltage": ["ReadVoltage", "Voltage", "Voltage [V]", "U", "Volts"],
    "power": ["ReadPower", "Power", "Power [W]"],
    "temp1": ["ReadTemperature1", "Temperature1", "Temp1", "T1", "Temperature"],
    "temp2": ["ReadTemperature2", "Temperature2", "Temp2", "T2"],
    "chamber_temp1": ["ChamberTemperature1", "Chamber Temp 1", "ChamberTemp1"],
    "chamber_temp2": ["ChamberTemperature2", "Chamber Temp 2", "ChamberTemp2"],
    "dcir": ["ReadDCIR", "DCIR", "Ri"],
    "step_time": ["ProgStepTime", "Step Time", "StepTime"],
    "total_time": ["ProgTotalTime", "Prog Time", "Total Time", "TestTime"],
    "ah_step": ["AhStep", "Ah Step", "AhStp"],
    "ah_total": ["AhTotal", "AhAccu", "Ah Total"],
    "wh_step": ["WhStep", "Wh Step"],
    "set_current": ["SetCurrent", "Set Current"],
    "set_voltage": ["SetVoltage", "Set Voltage"],
    "flag_limit_current": ["FlagLimitCurrent"],
}

#: Human-friendly labels and units for canonical / derived columns.
VARIABLE_INFO: dict[str, tuple[str, str]] = {
    "voltage": ("Voltage", "V"),
    "current": ("Current", "A"),
    "power": ("Power", "W"),
    "temp1": ("Temperature 1", "°C"),
    "temp2": ("Temperature 2", "°C"),
    "chamber_temp1": ("Chamber temp. 1", "°C"),
    "chamber_temp2": ("Chamber temp. 2", "°C"),
    "dcir": ("DCIR (instrument)", "mΩ"),
    "ah_calc": ("Capacity (cumulative)", "Ah"),
    "wh_calc": ("Energy (cumulative)", "Wh"),
    "ah_step_calc": ("Capacity (step)", "Ah"),
    "wh_step_calc": ("Energy (step)", "Wh"),
    "ah_total": ("AhTotal (instrument)", "Ah"),
    "ah_step": ("AhStep (instrument)", "Ah"),
    "set_current": ("Set current", "A"),
    "set_voltage": ("Set voltage", "V"),
    "dTdt_temp1": ("dT/dt Temperature 1", "°C/min"),
    "dTdt_temp2": ("dT/dt Temperature 2", "°C/min"),
    "dTdt_chamber_temp1": ("dT/dt Chamber temp. 1", "°C/min"),
    "dTdt_chamber_temp2": ("dT/dt Chamber temp. 2", "°C/min"),
}

TEMPERATURE_COLUMNS = ["temp1", "temp2", "chamber_temp1", "chamber_temp2"]


def _norm(name: object) -> str:
    return str(name).strip().lower().replace(" ", "").replace("_", "").replace("[", "").replace("]", "")


_ALIAS_LOOKUP = {_norm(a): canon for canon, aliases in CANONICAL_ALIASES.items() for a in aliases}


@dataclass
class TestData:
    """Container for a loaded test (possibly built from several files)."""

    df: pd.DataFrame
    metadata: dict[str, object] = field(default_factory=dict)
    files: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def numeric_columns(self) -> list[str]:
        cols = []
        for c in self.df.columns:
            if c in ("t", "seg") or not pd.api.types.is_numeric_dtype(self.df[c]):
                continue
            s = self.df[c]
            if s.notna().any() and (s.max() != s.min() or c in VARIABLE_INFO):
                cols.append(c)
        return cols


def label_for(col: str) -> tuple[str, str]:
    """Return (label, unit) for a column (canonical, derived or raw)."""
    if col in VARIABLE_INFO:
        return VARIABLE_INFO[col]
    return col, ""


# ---------------------------------------------------------------------------
# Raw reading
# ---------------------------------------------------------------------------
def _read_raw_sheets(path: str) -> dict[str, pd.DataFrame]:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".csv", ".txt"):
        # Sniff separator; Digatron CSVs are often ; separated with , decimals.
        with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
            head = fh.read(4096)
        sep = ";" if head.count(";") > head.count(",") else ","
        decimal = "," if sep == ";" and head.count(",") > 0 else "."
        raw = pd.read_csv(path, sep=sep, decimal=decimal, header=None, dtype=object,
                          encoding="utf-8-sig", skip_blank_lines=False, engine="python")
        return {"csv": raw}
    engine = None
    try:  # calamine (Rust) is ~10x faster than openpyxl on large files
        import python_calamine  # noqa: F401
        engine = "calamine"
    except ImportError:
        engine = None
    return pd.read_excel(path, sheet_name=None, header=None, dtype=object, engine=engine)


def _find_row(raw: pd.DataFrame, required: Iterable[str], max_rows: int = 200) -> int | None:
    required = [set(_norm(a) for a in CANONICAL_ALIASES[r]) for r in required]
    for i in range(min(len(raw), max_rows)):
        cells = {_norm(v) for v in raw.iloc[i].tolist() if v is not None and not (isinstance(v, float) and np.isnan(v))}
        if all(cells & req for req in required):
            return i
    return None


def _parse_metadata(raw: pd.DataFrame, data_header_row: int) -> dict[str, object]:
    """Header/value pairs found above the data table."""
    meta: dict[str, object] = {}
    i = 0
    while i < data_header_row - 1:
        keys = raw.iloc[i].tolist()
        vals = raw.iloc[i + 1].tolist()
        str_keys = [k for k in keys if isinstance(k, str) and k.strip()]
        if len(str_keys) >= 2:
            for k, v in zip(keys, vals):
                if isinstance(k, str) and k.strip() and v is not None and not (isinstance(v, float) and np.isnan(v)):
                    if str(v).strip() != "":
                        meta[k.strip()] = v
            i += 2
        else:
            i += 1
    return meta


def _parse_sheet(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict] | None:
    hdr = _find_row(raw, ["step", "voltage"])
    if hdr is None:
        return None
    meta = _parse_metadata(raw, hdr)
    header = [str(h).strip() if h is not None and not (isinstance(h, float) and np.isnan(h)) else f"col{j}"
              for j, h in enumerate(raw.iloc[hdr].tolist())]
    data = raw.iloc[hdr + 1:].copy()
    data.columns = header
    data = data.loc[:, [c for c in data.columns if not c.startswith("col")]]
    data = data.dropna(how="all")
    # Drop repeated header rows (can happen when sheets are appended)
    first = data.columns[0]
    data = data[data[first].astype(str) != first]
    return data, meta


def _parse_time(s: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(s):
        ts = pd.to_datetime(s)
        return ts.dt.tz_localize("UTC") if ts.dt.tz is None else ts.dt.tz_convert("UTC")
    try:  # fast path: uniform ISO-8601 strings (Digatron default)
        return pd.to_datetime(s, utc=True, format="ISO8601")
    except (ValueError, TypeError):
        return pd.to_datetime(s, utc=True, errors="coerce", format="mixed", dayfirst=False)


def _to_numeric_frame(data: pd.DataFrame) -> pd.DataFrame:
    out = {}
    rename = {}
    for c in data.columns:
        canon = _ALIAS_LOOKUP.get(_norm(c))
        if canon and canon not in rename.values():
            rename[c] = canon
    for c in data.columns:
        name = rename.get(c, c)
        s = data[c]
        if name in ("mode", "status"):
            out[name] = s.astype(str).str.strip()
            continue
        if name == "timestamp":
            out[name] = _parse_time(s)
            continue
        num = pd.to_numeric(s, errors="coerce")
        if num.notna().sum() >= max(1, 0.5 * s.notna().sum()):
            out[name] = num.astype(float)
        else:
            out[name] = s.astype(str)
    return pd.DataFrame(out)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def load_files(paths: list[str], progress: Callable[[int, str], None] | None = None) -> TestData:
    """Load and merge one or more Digatron export files."""
    frames: list[pd.DataFrame] = []
    metadata: dict[str, object] = {}
    warnings: list[str] = []
    n = len(paths)
    for k, path in enumerate(paths):
        if progress:
            progress(int(100 * k / max(n, 1)), f"Reading {os.path.basename(path)}")
        sheets = _read_raw_sheets(path)
        found = False
        for sheet_name, raw in sheets.items():
            parsed = _parse_sheet(raw)
            if parsed is None:
                continue
            data, meta = parsed
            found = True
            for key, val in meta.items():
                metadata.setdefault(key, val)
            df = _to_numeric_frame(data)
            df["source"] = f"{os.path.basename(path)}" + (f" [{sheet_name}]" if len(sheets) > 1 else "")
            frames.append(df)
        if not found:
            warnings.append(f"{os.path.basename(path)}: no Digatron data table found (needs Step and Voltage columns)")
    if not frames:
        raise ValueError("No data found in the selected file(s).\n" + "\n".join(warnings))
    if progress:
        progress(90, "Merging and sorting")
    df = pd.concat(frames, ignore_index=True, sort=False)
    df = _finalise(df, warnings)
    if progress:
        progress(100, "Done")
    return TestData(df=df, metadata=metadata, files=list(paths), warnings=warnings)


def _finalise(df: pd.DataFrame, warnings: list[str]) -> pd.DataFrame:
    for col in ("voltage", "current"):
        if col not in df:
            raise ValueError(f"Required column '{col}' not found.")
    if "timestamp" in df and df["timestamp"].notna().any():
        df = df[df["timestamp"].notna()]
        before = len(df)
        df = df.sort_values("timestamp", kind="stable").drop_duplicates(subset=["timestamp"], keep="first")
        if before - len(df):
            warnings.append(f"Removed {before - len(df)} duplicated samples (overlapping files).")
        df = df.reset_index(drop=True)
        df["t"] = (df["timestamp"] - df["timestamp"].iloc[0]).dt.total_seconds()
    elif "total_time" in df:
        # No absolute timestamp: build a monotonic time from the programme time.
        tt = df["total_time"].to_numpy(dtype=float)
        dt = np.diff(tt, prepend=tt[0])
        dt[dt < 0] = np.nanmedian(dt[dt > 0]) if (dt > 0).any() else 1.0
        df["t"] = np.cumsum(dt)
    else:
        df["t"] = np.arange(len(df), dtype=float)
        warnings.append("No time column found: sample index is used as time (s).")
    for col, default in (("step", 0.0), ("cycle", 0.0)):
        if col not in df:
            df[col] = default
        df[col] = df[col].ffill().fillna(default)
    if "mode" not in df:
        df["mode"] = ""
    df["mode"] = df["mode"].fillna("").replace({"nan": ""})
    if "power" not in df:
        df["power"] = df["voltage"] * df["current"]
    df["current"] = df["current"].fillna(0.0)
    df["voltage"] = df["voltage"].interpolate(limit_direction="both")
    return df
