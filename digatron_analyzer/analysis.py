"""Step segmentation and key metrics (full profile, per step, per cycle),
DCIR from current steps and safety / fault flags.

All capacities and energies are re-integrated from current and voltage so
they stay correct when several files are merged (the instrument counters may
reset between files). Instrument counters are kept for comparison.

Sign convention (Digatron): charge current > 0, discharge current < 0.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from .loader import TEMPERATURE_COLUMNS, TestData

CATEGORIES = ["Charge", "Discharge", "Rest", "Interrupt", "Other"]

FAULT_WORDS = ("interrupt", "error", "fault", "alarm", "emergency", "abort", "stop")
REST_WORDS = ("ocv", "pause", "rest", "wait", "idle")


@dataclass
class Settings:
    """User-tunable analysis parameters (persisted by the GUI)."""

    rest_current_a: float = 0.01          # |I| below this is treated as rest
    gap_factor: float = 10.0              # gap > factor * median dt (and > 60 s) splits steps
    dcir_dt_short_s: float = 1.0          # ΔV/ΔI evaluated this long after the current step
    dcir_dt_long_s: float = 10.0
    dcir_min_delta_a: float = 0.1         # minimum current change for a DCIR point
    temp_warn_c: float = 45.0             # cell temperature warning
    temp_crit_c: float = 60.0             # cell temperature critical
    dtdt_window_s: float = 60.0           # window for dT/dt
    dtdt_max_c_per_min: float = 1.0       # dT/dt alarm
    v_max: float = 4.25                   # over-voltage flag
    v_min: float = 2.5                    # under-voltage flag
    cell_temp_columns: list[str] = field(default_factory=lambda: ["temp1", "temp2"])

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "Settings":
        s = cls()
        for k, v in (d or {}).items():
            if hasattr(s, k):
                default = getattr(s, k)
                try:
                    setattr(s, k, type(default)(v) if not isinstance(default, list) else list(v))
                except (TypeError, ValueError):
                    pass
        return s


@dataclass
class Analysis:
    data: TestData
    settings: Settings
    steps: pd.DataFrame          # one row per segment (display-ready)
    segments: pd.DataFrame       # numeric per-segment info used for plotting
    cycles: pd.DataFrame
    summary: pd.DataFrame        # Metric / Value / Unit
    dcir: pd.DataFrame
    flags: pd.DataFrame


# ---------------------------------------------------------------------------
def categorise(mode: str, mean_current: float, rest_current: float) -> str:
    m = (mode or "").lower()
    if any(w in m for w in FAULT_WORDS):
        return "Interrupt"
    if "discharg" in m:
        return "Discharge"
    if "charg" in m:
        return "Charge"
    if any(w in m for w in REST_WORDS):
        return "Rest"
    if mean_current > rest_current:
        return "Charge"
    if mean_current < -rest_current:
        return "Discharge"
    return "Rest" if m in ("", "nan") or abs(mean_current) <= rest_current else "Other"


def _segment(df: pd.DataFrame, s: Settings) -> np.ndarray:
    t = df["t"].to_numpy()
    dt = np.diff(t, prepend=t[0])
    med = np.median(dt[dt > 0]) if (dt > 0).any() else 1.0
    gap = (dt > max(s.gap_factor * med, 60.0))
    change = (
        (df["step"].ne(df["step"].shift()))
        | (df["cycle"].ne(df["cycle"].shift()))
        | (df["mode"].ne(df["mode"].shift()))
        | pd.Series(gap, index=df.index)
    )
    change.iloc[0] = True
    return np.cumsum(change.to_numpy()) - 1


def _integrate(df: pd.DataFrame, s: Settings) -> None:
    t = df["t"].to_numpy()
    i = df["current"].to_numpy(dtype=float)
    v = df["voltage"].to_numpy(dtype=float)
    dt = np.diff(t, prepend=t[0])
    med = np.median(dt[dt > 0]) if (dt > 0).any() else 1.0
    dt[dt > max(s.gap_factor * med, 60.0)] = 0.0   # never integrate across data gaps
    i_prev = np.concatenate(([i[0]], i[:-1]))
    p = v * i
    p_prev = np.concatenate(([p[0]], p[:-1]))
    # An interval that crosses a step boundary is held at the PREVIOUS
    # sample's current (the new set-point is not active until it is logged)
    # and is booked to the previous segment.
    seg = df["seg"].to_numpy()
    boundary = np.concatenate(([True], seg[1:] != seg[:-1]))
    dah = np.where(boundary, i_prev, 0.5 * (i + i_prev)) * dt / 3600.0
    dwh = np.where(boundary, p_prev, 0.5 * (p + p_prev)) * dt / 3600.0
    owner = np.where(boundary, np.concatenate(([seg[0]], seg[:-1])), seg)
    df["dah"] = dah
    df["dwh"] = dwh
    df["owner"] = owner
    df["ah_calc"] = np.cumsum(dah)
    df["wh_calc"] = np.cumsum(dwh)
    own = owner == seg
    df["ah_step_calc"] = pd.Series(np.where(own, dah, 0.0)).groupby(seg).cumsum().to_numpy()
    df["wh_step_calc"] = pd.Series(np.where(own, dwh, 0.0)).groupby(seg).cumsum().to_numpy()


def _dtdt(df: pd.DataFrame, s: Settings) -> None:
    t = df["t"].to_numpy()
    for col in TEMPERATURE_COLUMNS:
        if col not in df:
            continue
        T = df[col].to_numpy(dtype=float)
        ok = ~np.isnan(T)
        if ok.sum() < 3:
            continue
        lag_t = t - s.dtdt_window_s
        T_lag = np.interp(lag_t, t[ok], T[ok])
        span = np.minimum(s.dtdt_window_s, t - t[0])
        with np.errstate(invalid="ignore", divide="ignore"):
            rate = (T - T_lag) / span * 60.0
        rate[span < s.dtdt_window_s / 2] = np.nan
        df[f"dTdt_{col}"] = rate


def _events(mask: np.ndarray, t: np.ndarray | None = None, merge_s: float = 0.0) -> list[tuple[int, int]]:
    """Contiguous True runs as (start_idx, end_idx) inclusive.

    Runs separated by less than ``merge_s`` seconds are merged so that a
    signal flickering around a threshold gives one event, not dozens.
    """
    if not mask.any():
        return []
    m = np.concatenate(([False], mask, [False])).astype(int)
    d = np.diff(m)
    starts = np.where(d == 1)[0]
    ends = np.where(d == -1)[0] - 1
    runs = list(zip(starts, ends))
    if t is None or merge_s <= 0 or len(runs) < 2:
        return runs
    merged = [runs[0]]
    for a, b in runs[1:]:
        if t[a] - t[merged[-1][1]] <= merge_s:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    return merged


def _first(series: pd.Series):
    s = series.dropna()
    return s.iloc[0] if len(s) else np.nan


def _last(series: pd.Series):
    s = series.dropna()
    return s.iloc[-1] if len(s) else np.nan


def _fmt_dur(sec: float) -> str:
    if sec is None or np.isnan(sec):
        return ""
    sec = int(round(sec))
    h, rem = divmod(sec, 3600)
    m, s_ = divmod(rem, 60)
    return f"{h:d}:{m:02d}:{s_:02d}"


# ---------------------------------------------------------------------------
def analyse(data: TestData, settings: Settings | None = None) -> Analysis:
    s = settings or Settings()
    df = data.df
    df["seg"] = _segment(df, s)
    _integrate(df, s)
    _dtdt(df, s)
    temps = [c for c in TEMPERATURE_COLUMNS if c in df and df[c].notna().any()]
    cell_temps = [c for c in s.cell_temp_columns if c in temps]
    has_ts = "timestamp" in df

    # ---------------- per-segment numeric table ----------------
    g = df.groupby("seg", sort=True)
    by_owner = df.groupby("owner")
    o_ah, o_wh = by_owner["dah"], by_owner["dwh"]
    sums = pd.DataFrame({
        "ah": o_ah.sum(), "wh": o_wh.sum(),
        "ah_chg": o_ah.apply(lambda x: x.clip(lower=0).sum()),
        "ah_dis": o_ah.apply(lambda x: -x.clip(upper=0).sum()),
        "wh_chg": o_wh.apply(lambda x: x.clip(lower=0).sum()),
        "wh_dis": o_wh.apply(lambda x: -x.clip(upper=0).sum()),
    })
    seg_rows = []
    for seg_id, d in g:
        I = d["current"]
        mean_i = float(I.mean())
        cat = categorise(str(d["mode"].iloc[0]), mean_i, s.rest_current_a)
        active = I.abs() > s.rest_current_a
        row = {
            "seg": seg_id,
            "step": int(d["step"].iloc[0]),
            "cycle": int(d["cycle"].iloc[0]),
            "mode": str(d["mode"].iloc[0]),
            "category": cat,
            "i0": d.index[0],
            "i1": d.index[-1],
            "t_start": float(d["t"].iloc[0]),
            "t_end": float(d["t"].iloc[-1]),
            "start": d["timestamp"].iloc[0] if has_ts else pd.NaT,
            "n": len(d),
            "v_start": float(d["voltage"].iloc[0]),
            "v_end": float(d["voltage"].iloc[-1]),
            "v_min": float(d["voltage"].min()),
            "v_max": float(d["voltage"].max()),
            "i_mean": float(I[active].mean()) if active.any() else 0.0,
            "i_max_abs": float(I.abs().max()),
            "i_end": float(I.iloc[-1]),
            **{k: float(sums.at[seg_id, k]) if seg_id in sums.index else 0.0
               for k in ("ah", "wh", "ah_chg", "ah_dis", "wh_chg", "wh_dis")},
            "set_v": float(d["set_voltage"].median()) if "set_voltage" in d else np.nan,
            "set_i": float(d["set_current"].median()) if "set_current" in d else np.nan,
            "ah_instr": float(_last(d["ah_step"])) if "ah_step" in d else np.nan,
            "dcir_instr": float(d["dcir"][d["dcir"] > 0].mean()) if "dcir" in d and (d["dcir"] > 0).any() else np.nan,
        }
        # duration: include the interval up to the next sample (sample-and-hold)
        nxt = d.index[-1] + 1
        row["t_close"] = float(df["t"].iloc[nxt]) if nxt < len(df) else row["t_end"]
        row["duration"] = row["t_close"] - row["t_start"]
        for c in temps:
            row[f"{c}_start"] = float(_first(d[c]))
            row[f"{c}_end"] = float(_last(d[c]))
            row[f"{c}_max"] = float(d[c].max())
            row[f"{c}_rise"] = row[f"{c}_max"] - row[f"{c}_start"]
            if f"dTdt_{c}" in d:
                row[f"{c}_dtdt_max"] = float(d[f"dTdt_{c}"].max())
        seg_rows.append(row)
    seg = pd.DataFrame(seg_rows)

    # end-of-step reason
    reasons = []
    for k, r in seg.iterrows():
        nxt_cat = seg["category"].iloc[k + 1] if k + 1 < len(seg) else None
        if r["category"] == "Interrupt":
            reasons.append("Interrupt / fault state")
        elif nxt_cat == "Interrupt":
            reasons.append("Interrupted")
        elif k + 1 == len(seg):
            reasons.append("End of data")
        elif r["category"] in ("Charge", "Discharge"):
            sv = r["set_v"]
            if r["i_max_abs"] > 0 and abs(r["i_end"]) < 0.5 * r["i_max_abs"]:
                reasons.append("Current cut-off (CV taper)")
            elif sv and not np.isnan(sv) and sv > 0 and abs(r["v_end"] - sv) <= max(0.01, 0.005 * sv):
                reasons.append("Voltage limit")
            else:
                reasons.append("Time / other")
        else:
            reasons.append("Time / other")
    seg["end_reason"] = reasons

    # ---------------- DCIR ----------------
    t = df["t"].to_numpy()
    V = df["voltage"].to_numpy(dtype=float)
    Ia = df["current"].to_numpy(dtype=float)
    dcir_rows = []
    for k in range(1, len(seg)):
        prev, cur = seg.iloc[k - 1], seg.iloc[k]
        i_before = Ia[int(prev["i1"])]
        v_before = V[int(prev["i1"])]
        i0 = int(cur["i0"])
        i1 = int(cur["i1"])
        res = {"_k": k, "Step": cur["step"], "Cycle": cur["cycle"], "Mode": cur["mode"],
               "Time (h)": cur["t_start"] / 3600.0, "I before (A)": i_before, "V before (V)": v_before}
        valid = False
        for tag, dt_ in (("short", s.dcir_dt_short_s), ("long", s.dcir_dt_long_s)):
            j = np.searchsorted(t[i0:i1 + 1], t[i0] + dt_ - 1e-6) + i0
            label = f"R @{dt_:g}s (mΩ)"
            if j > i1:
                res[label] = np.nan
                continue
            dI = Ia[j] - i_before
            if abs(dI) < s.dcir_min_delta_a:
                res[label] = np.nan
                continue
            res[label] = (V[j] - v_before) / dI * 1000.0
            if tag == "short":
                res["I after (A)"] = Ia[j]
                res["V after (V)"] = V[j]
            valid = True
        if valid:
            dcir_rows.append(res)
    dcir = pd.DataFrame(dcir_rows)
    seg["dcir_short"] = np.nan
    seg["dcir_long"] = np.nan
    if len(dcir):
        lab_s, lab_l = f"R @{s.dcir_dt_short_s:g}s (mΩ)", f"R @{s.dcir_dt_long_s:g}s (mΩ)"
        for _, r in dcir.iterrows():
            seg.loc[int(r["_k"]), "dcir_short"] = r.get(lab_s, np.nan)
            seg.loc[int(r["_k"]), "dcir_long"] = r.get(lab_l, np.nan)
        cols = ["Step", "Cycle", "Mode", "Time (h)", "I before (A)", "I after (A)", "V before (V)", "V after (V)", lab_s, lab_l]
        dcir = dcir[[c for c in cols if c in dcir]]

    # ---------------- flags ----------------
    flags = []

    def add(sev, kind, i_from, i_to, msg, value=np.nan):
        flags.append({
            "Severity": sev, "Type": kind,
            "Start (h)": t[i_from] / 3600.0, "End (h)": t[i_to] / 3600.0,
            "Start time": df["timestamp"].iloc[i_from].tz_convert(None) if has_ts else "",
            "Step": int(df["step"].iloc[i_from]), "Value": value, "Message": msg,
        })

    for c in cell_temps:
        T = df[c].to_numpy(dtype=float)
        lab = c.replace("temp", "T")
        for a, b in _events(T >= s.temp_crit_c, t, s.dtdt_window_s):
            add("Critical", "Over-temperature", a, b, f"{lab} ≥ {s.temp_crit_c:g} °C (peak {np.nanmax(T[a:b+1]):.1f} °C)", np.nanmax(T[a:b + 1]))
        for a, b in _events(T >= s.temp_warn_c, t, s.dtdt_window_s):
            if np.nanmax(T[a:b + 1]) >= s.temp_crit_c:
                continue  # already reported as critical
            add("Warning", "High temperature", a, b, f"{lab} ≥ {s.temp_warn_c:g} °C (peak {np.nanmax(T[a:b+1]):.1f} °C)", np.nanmax(T[a:b + 1]))
        if f"dTdt_{c}" in df:
            R = df[f"dTdt_{c}"].to_numpy(dtype=float)
            for a, b in _events(np.nan_to_num(R) > s.dtdt_max_c_per_min, t, s.dtdt_window_s):
                add("Critical", "Fast temperature rise", a, b,
                    f"{lab} dT/dt > {s.dtdt_max_c_per_min:g} °C/min (peak {np.nanmax(R[a:b+1]):.2f} °C/min)", np.nanmax(R[a:b + 1]))
    for a, b in _events(V > s.v_max, t, 10.0):
        add("Critical", "Over-voltage", a, b, f"V > {s.v_max:g} V (peak {V[a:b+1].max():.3f} V)", V[a:b + 1].max())
    for a, b in _events(V < s.v_min, t, 10.0):
        add("Critical", "Under-voltage", a, b, f"V < {s.v_min:g} V (min {V[a:b+1].min():.3f} V)", V[a:b + 1].min())
    for _, r in seg[seg["category"] == "Interrupt"].iterrows():
        add("Serious", "Interrupt", int(r["i0"]), int(r["i1"]), f"Circuit entered '{r['mode']}' state at step {r['step']}")
    if "flag_limit_current" in df:
        for a, b in _events(df["flag_limit_current"].fillna(0).to_numpy() > 0):
            add("Warning", "Current limit", a, b, "Instrument current-limit flag active")
    dt = np.diff(t, prepend=t[0])
    med = np.median(dt[dt > 0]) if (dt > 0).any() else 1.0
    for idx in np.where(dt > max(s.gap_factor * med, 60.0))[0]:
        add("Info", "Data gap", idx - 1, idx, f"No data for {_fmt_dur(dt[idx])} (h:mm:ss)", dt[idx])
    sev_order = {"Critical": 0, "Serious": 1, "Warning": 2, "Info": 3}
    flags_df = pd.DataFrame(flags, columns=["Severity", "Type", "Start (h)", "End (h)", "Start time", "Step", "Value", "Message"])
    if len(flags_df):
        flags_df = flags_df.sort_values(["Start (h)", "Severity"], key=lambda c: c.map(sev_order) if c.name == "Severity" else c).reset_index(drop=True)

    # ---------------- cycles ----------------
    cyc_rows = []
    for cyc, d in seg.groupby("cycle"):
        ah_c, ah_d = d["ah_chg"].sum(), d["ah_dis"].sum()
        wh_c, wh_d = d["wh_chg"].sum(), d["wh_dis"].sum()
        row = {"Cycle": int(cyc), "Duration (h:mm:ss)": _fmt_dur(d["duration"].sum()),
               "Charge (Ah)": ah_c, "Discharge (Ah)": ah_d,
               "Charge (Wh)": wh_c, "Discharge (Wh)": wh_d,
               "Coulombic eff. (%)": 100 * ah_d / ah_c if ah_c > 1e-9 and ah_d > 1e-9 else np.nan,
               "Energy eff. (%)": 100 * wh_d / wh_c if wh_c > 1e-9 and wh_d > 1e-9 else np.nan,
               "V min (V)": d["v_min"].min(), "V max (V)": d["v_max"].max()}
        for c in cell_temps:
            row[f"{c.replace('temp', 'T')} max (°C)"] = d[f"{c}_max"].max()
        row["Steps"] = len(d)
        cyc_rows.append(row)
    cycles = pd.DataFrame(cyc_rows)
    if len(cycles):
        ref = cycles.loc[cycles["Discharge (Ah)"] > 1e-6, "Discharge (Ah)"]
        cycles["Capacity retention (%)"] = 100 * cycles["Discharge (Ah)"] / ref.iloc[0] if len(ref) else np.nan

    # ---------------- display step table ----------------
    steps = pd.DataFrame({
        "#": seg["seg"] + 1,
        "Step": seg["step"],
        "Cycle": seg["cycle"],
        "Mode": seg["mode"],
        "Type": seg["category"],
        "Start (h)": seg["t_start"] / 3600.0,
        "Duration (h:mm:ss)": seg["duration"].map(_fmt_dur),
        "V start (V)": seg["v_start"],
        "V end (V)": seg["v_end"],
        "V min (V)": seg["v_min"],
        "V max (V)": seg["v_max"],
        "I mean (A)": seg["i_mean"],
        "|I| max (A)": seg["i_max_abs"],
        "Ah": seg["ah"],
        "Wh": seg["wh"],
    })
    if seg["ah_instr"].notna().any():
        steps["Ah (instrument)"] = seg["ah_instr"]
    for c in temps:
        lab = c.replace("chamber_temp", "Chamber T").replace("temp", "T")
        steps[f"{lab} start (°C)"] = seg[f"{c}_start"]
        steps[f"{lab} max (°C)"] = seg[f"{c}_max"]
        steps[f"{lab} rise (°C)"] = seg[f"{c}_rise"]
        if c in cell_temps and f"{c}_dtdt_max" in seg:
            steps[f"{lab} dT/dt max (°C/min)"] = seg[f"{c}_dtdt_max"]
    steps[f"R @{s.dcir_dt_short_s:g}s (mΩ)"] = seg["dcir_short"]
    steps[f"R @{s.dcir_dt_long_s:g}s (mΩ)"] = seg["dcir_long"]
    if seg["dcir_instr"].notna().any():
        steps["DCIR instrument (mΩ)"] = seg["dcir_instr"]
    steps["End reason"] = seg["end_reason"]
    n_flags = []
    for _, r in seg.iterrows():
        if len(flags_df):
            m = (flags_df["Start (h)"] * 3600 <= r["t_end"]) & (flags_df["End (h)"] * 3600 >= r["t_start"]) & (flags_df["Severity"] != "Info")
            n_flags.append(", ".join(sorted(set(flags_df.loc[m, "Type"]))))
        else:
            n_flags.append("")
    steps["Flags"] = n_flags

    # ---------------- full-profile summary ----------------
    ah_c, ah_d = seg["ah_chg"].sum(), seg["ah_dis"].sum()
    wh_c, wh_d = seg["wh_chg"].sum(), seg["wh_dis"].sum()
    meta = data.metadata
    summ: list[tuple[str, object, str]] = []

    def put(name, value, unit=""):
        summ.append((name, value, unit))

    for key in ("CellID", "LotID", "CircuitName", "CircuitProgramID", "ChargerID", "ChamberID", "UserID", "Note"):
        if key in meta:
            put(key, str(meta[key]).replace("\n", " "))
    if has_ts:
        put("Start", str(df["timestamp"].iloc[0].tz_convert(None)), "UTC")
        put("End", str(df["timestamp"].iloc[-1].tz_convert(None)), "UTC")
    put("Duration", _fmt_dur(t[-1] - t[0]), "h:mm:ss")
    put("Samples", len(df))
    put("Files", len(data.files))
    put("Steps (segments)", len(seg))
    put("Cycles", df["cycle"].nunique())
    put("Charge capacity", round(ah_c, 6), "Ah")
    put("Discharge capacity", round(ah_d, 6), "Ah")
    put("Charge energy", round(wh_c, 6), "Wh")
    put("Discharge energy", round(wh_d, 6), "Wh")
    put("Coulombic efficiency", round(100 * ah_d / ah_c, 3) if ah_c > 1e-9 and ah_d > 1e-9 else "n/a", "%")
    put("Energy efficiency", round(100 * wh_d / wh_c, 3) if wh_c > 1e-9 and wh_d > 1e-9 else "n/a", "%")
    put("Voltage min", round(float(df["voltage"].min()), 4), "V")
    put("Voltage max", round(float(df["voltage"].max()), 4), "V")
    put("Max charge current", round(float(df["current"].clip(lower=0).max()), 4), "A")
    put("Max discharge current", round(float(-df["current"].clip(upper=0).min()), 4), "A")
    for c in temps:
        i_max = int(df[c].idxmax())
        lab = c.replace("chamber_temp", "Chamber T").replace("temp", "T")
        put(f"{lab} min / max", f"{df[c].min():.1f} / {df[c].max():.1f}", "°C")
        put(f"{lab} max at", f"{t[i_max]/3600:.4f} h (step {int(df['step'].iloc[i_max])})")
        if c in cell_temps and f"dTdt_{c}" in df and df[f"dTdt_{c}"].notna().any():
            put(f"{lab} max dT/dt", round(float(df[f"dTdt_{c}"].max()), 3), "°C/min")
    if len(dcir):
        lab_s = f"R @{s.dcir_dt_short_s:g}s (mΩ)"
        if lab_s in dcir and dcir[lab_s].notna().any():
            put(f"DCIR @{s.dcir_dt_short_s:g}s (median)", round(float(dcir[lab_s].median()), 3), "mΩ")
    put("Interrupts", int((seg["category"] == "Interrupt").sum()))
    for sev in ("Critical", "Serious", "Warning"):
        put(f"{sev} flags", int((flags_df["Severity"] == sev).sum()) if len(flags_df) else 0)
    put("Verdict", "FAULT" if len(flags_df) and flags_df["Severity"].isin(["Critical", "Serious"]).any() else "OK")
    summary = pd.DataFrame(summ, columns=["Metric", "Value", "Unit"])

    return Analysis(data=data, settings=s, steps=steps, segments=seg, cycles=cycles,
                    summary=summary, dcir=dcir, flags=flags_df)
