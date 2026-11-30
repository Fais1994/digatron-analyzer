"""Generate synthetic Digatron-format exports (for tests and demos).

    python tests/make_sample.py out_dir [--cycles 3] [--split 2]
"""
from __future__ import annotations

import argparse
import os

import numpy as np
import pandas as pd

META_COLS = ["CircuitFormationID", "DateRequestFormation", "DateStartFormation", "DateEndFormation",
             "CircuitProgramID", "StartStep", "CircuitID", "CircuitName", "ChargerID", "ChamberID",
             "UserID", "LotID", "CellID", "TrayID", "Master", "ParallelCircuitsNumber", "Note"]
DATA_COLS = ["CircuitFormationID", "Timestamp", "CircuitStatusID", "CircuitStatusName", "CircuitModeID",
             "CircuitModeName", "StepNumber", "CycleNumber", "ReadCurrent", "ReadVoltage", "ReadPower",
             "ReadTemperature1", "ReadTemperature2", "ReadVout", "ReadDCIR", "ProgStepTime", "ProgTotalTime",
             "AhStep", "AhTotal", "AhTotalCharge", "AhTotalDischarge", "WhStep", "WhTotal", "WhTotalCharge",
             "WhTotalDischarge", "SetCurrent", "SetVoltage", "SetTemperature", "SetPower", "FlagChangeStep",
             "FlagLimitCurrent", "ChamberTemperature1", "ChamberTemperature2", "ChamberVacuum"]

CAP_AH = 2.0     # cell capacity
R_OHM = 0.030    # ohmic resistance


def ocv(soc):
    soc = np.clip(soc, 0, 1)
    return 3.0 + 1.2 * soc - 0.25 * np.exp(-12 * soc) + 0.05 * np.tanh(8 * (soc - 0.9))


def simulate(cycles: int = 3, dt: float = 1.0, fade: float = 0.01, hot_cycle: int | None = None) -> pd.DataFrame:
    rows = []
    t = 0.0
    soc = 0.0
    T = 25.0
    ah_total = 0.0
    step = 0

    def emit(mode, mode_id, i, v, set_i, set_v, step_t, ah_step, cycle):
        rows.append(dict(t=t, mode=mode, mode_id=mode_id, I=i, V=v, step=step, cycle=cycle, T1=T, T2=T + 0.5,
                         set_i=set_i, set_v=set_v, step_t=step_t, ah_step=ah_step, ah_total=ah_total))

    for cyc in range(cycles):
        cap = CAP_AH * (1 - fade * cyc)
        # 1: rest 10 min
        step = 1
        for k in range(int(600 / dt)):
            emit("OCV", 512, 0.0, ocv(soc), 0, 0, k * dt, 0.0, cyc)
            t += dt
            T += (25 - T) * 0.002
        # 2: CC-CV charge 1 A to 4.2 V, cut 0.1 A
        step = 2
        ah = 0.0
        k = 0
        i = 1.0
        while True:
            v = ocv(soc) + R_OHM * i
            if v > 4.2:
                i = max((4.2 - ocv(soc)) / R_OHM, 0.0)
                v = 4.2
            if i < 0.1 or k > 20000:
                break
            emit("Charge", 1, i, v, 1.0, 4.2, k * dt, ah, cyc)
            dq = i * dt / 3600
            soc += dq / cap
            ah += dq
            ah_total += dq
            T += (i ** 2 * 0.002) - (T - 25) * 0.002
            t += dt
            k += 1
        # 3: rest 10 min
        step = 3
        for k in range(int(600 / dt)):
            emit("OCV", 512, 0.0, ocv(soc), 0, 0, k * dt, 0.0, cyc)
            t += dt
            T += (25 - T) * 0.002
        # 4: CC discharge 2 A to 3.0 V
        step = 4
        ah = 0.0
        k = 0
        while True:
            i = -2.0
            v = ocv(soc) + R_OHM * i
            if v < 3.0 or k > 20000:
                break
            emit("Discharge", 2, i, v, -2.0, 3.0, k * dt, ah, cyc)
            dq = i * dt / 3600
            soc += dq / cap
            ah += dq
            ah_total += dq
            heat = 0.008 if cyc != hot_cycle else 0.05
            T += heat - (T - 25) * 0.002
            t += dt
            k += 1
    df = pd.DataFrame(rows)
    return df


def to_digatron(df: pd.DataFrame, start="2026-01-05T08:00:00Z", cell="SYNTH_CELL_1") -> pd.DataFrame:
    t0 = pd.Timestamp(start)
    ts = (t0 + pd.to_timedelta(df["t"], unit="s")).dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    out = pd.DataFrame({c: 0.0 for c in DATA_COLS}, index=df.index)
    out["CircuitFormationID"] = 1
    out["Timestamp"] = ts
    out["CircuitStatusID"] = 11
    out["CircuitStatusName"] = "Formation"
    out["CircuitModeID"] = df["mode_id"]
    out["CircuitModeName"] = df["mode"]
    out["StepNumber"] = df["step"]
    out["CycleNumber"] = df["cycle"]
    out["ReadCurrent"] = df["I"].round(4)
    out["ReadVoltage"] = df["V"].round(4)
    out["ReadPower"] = (df["I"] * df["V"]).round(4)
    out["ReadTemperature1"] = df["T1"].round(1)
    out["ReadTemperature2"] = df["T2"].round(1)
    out["ProgStepTime"] = df["step_t"]
    out["ProgTotalTime"] = df["t"]
    out["AhStep"] = df["ah_step"]
    out["AhTotal"] = df["ah_total"]
    out["SetCurrent"] = df["set_i"]
    out["SetVoltage"] = df["set_v"]
    out["ChamberTemperature1"] = 25.0
    out["ChamberTemperature2"] = 25.2
    return out, cell


def write_xlsx(path: str, data: pd.DataFrame, cell: str) -> None:
    meta = pd.DataFrame([[1, "", "", "", 1, 1, 1, "1", 1, 1, "test", "", cell, "", 0, 0, "synthetic"]], columns=META_COLS)
    with pd.ExcelWriter(path, engine="xlsxwriter") as xw:
        meta.to_excel(xw, sheet_name="CircuitFormation", index=False, startrow=0)
        data.to_excel(xw, sheet_name="CircuitFormation", index=False, startrow=3)


def make(out_dir: str, cycles: int = 3, split: int = 2, overlap: int = 50, hot_cycle: int | None = None) -> list[str]:
    os.makedirs(out_dir, exist_ok=True)
    data, cell = to_digatron(simulate(cycles, hot_cycle=hot_cycle))
    n = len(data)
    bounds = np.linspace(0, n, split + 1).astype(int)
    paths = []
    for k in range(split):
        a = max(0, bounds[k] - (overlap if k else 0))
        part = data.iloc[a:bounds[k + 1]]
        p = os.path.join(out_dir, f"synthetic_part{k + 1}.xlsx")
        write_xlsx(p, part, cell)
        paths.append(p)
    return paths


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir")
    ap.add_argument("--cycles", type=int, default=3)
    ap.add_argument("--split", type=int, default=2)
    ap.add_argument("--hot-cycle", type=int, default=None)
    a = ap.parse_args()
    print("\n".join(make(a.out_dir, a.cycles, a.split, hot_cycle=a.hot_cycle)))
