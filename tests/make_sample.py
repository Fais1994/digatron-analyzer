"""Generate synthetic Digatron-format exports (for tests and demos).
All data is simulated - no real measurement data is used.

    python tests/make_sample.py out_dir [--cycles 3] [--split 2]          # deterministic test profile
    python tests/make_sample.py out_dir --random --seed 7 --cycles 6      # randomised demo profile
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


def simulate_random(cycles: int = 6, seed: int = 0, dt: float = 5.0, interrupt: bool = True,
                    thermal_event: bool = True) -> pd.DataFrame:
    """Randomised profile: per cycle random C-rates, rest times and cut-offs,
    sensor noise, slow capacity fade, an optional mid-discharge interrupt and an
    optional thermal run-up on one sensor in the last cycle."""
    rng = np.random.default_rng(seed)
    rows = []
    st = dict(t=0.0, soc=0.02, T=25.0, ah_total=0.0)
    cap0 = rng.uniform(1.8, 3.2)
    r_ohm = rng.uniform(0.02, 0.05)
    v_max = float(rng.choice([4.1, 4.15, 4.2]))   # voltage window fixed for the whole test
    v_min = float(rng.choice([2.8, 3.0, 3.2]))
    grid = np.linspace(0, 1, 2001)
    st["soc"] = float(grid[np.argmin(np.abs(ocv(grid) - v_min - 0.05))])   # start near the discharge cut-off
    int_cycle = int(rng.integers(1, cycles)) if interrupt and cycles > 1 else -1
    hot_cycle = cycles - 1 if thermal_event else -1

    def emit(mode, mode_id, i, v, step, cycle, set_i, set_v, step_t, ah_step, t2_extra=0.0):
        ch = 25.0 + 0.3 * np.sin(st["t"] / 5400.0)
        rows.append(dict(t=st["t"], mode=mode, mode_id=mode_id, I=i + rng.normal(0, 0.002) * (i != 0),
                         V=v + rng.normal(0, 0.0008), step=step, cycle=cycle,
                         T1=st["T"] + rng.normal(0, 0.05), T2=st["T"] + 0.4 + t2_extra + rng.normal(0, 0.05),
                         CH1=ch + rng.normal(0, 0.03), CH2=ch + 0.2 + rng.normal(0, 0.03),
                         set_i=set_i, set_v=set_v, step_t=step_t, ah_step=ah_step, ah_total=st["ah_total"]))

    def rest(step, cycle, minutes):
        for k in range(int(minutes * 60 / dt)):
            emit("OCV", 512, 0.0, ocv(st["soc"]), step, cycle, 0, 0, k * dt, 0.0)
            st["t"] += dt
            st["T"] += (25 - st["T"]) * 0.01 * dt / 5

    for cyc in range(cycles):
        cap = cap0 * (1 - rng.uniform(0.003, 0.012) * cyc)
        rest(1, cyc, rng.uniform(5, 30))
        # CC-CV charge
        i_set = round(rng.uniform(0.3, 0.7) * cap0, 2)
        i_cut = round(0.05 * cap0, 3)
        ah, k, i = 0.0, 0, i_set
        while k < 40000:
            v = ocv(st["soc"]) + r_ohm * i
            if v > v_max:
                i = max((v_max - ocv(st["soc"])) / r_ohm, 0.0)
                v = v_max
            if i < i_cut:
                break
            emit("Charge", 1, i, v, 2, cyc, i_set, v_max, k * dt, ah)
            dq = i * dt / 3600
            st["soc"] += dq / cap
            ah += dq
            st["ah_total"] += dq
            st["T"] += (i ** 2 * r_ohm * 0.05 - (st["T"] - 25) * 0.01) * dt / 5
            st["t"] += dt
            k += 1
        rest(3, cyc, rng.uniform(5, 30))
        # CC discharge
        i_dis = round(rng.uniform(0.5, 1.0) * cap0, 2)
        ah, k, extra = 0.0, 0, 0.0
        stop_at = rng.uniform(0.2, 0.4) * cap if cyc == int_cycle else None
        while k < 40000:
            v = ocv(st["soc"]) - r_ohm * i_dis
            if v < v_min:
                break
            if stop_at is not None and -ah >= stop_at:
                for j in range(int(rng.uniform(60, 300) / dt)):   # circuit interrupted
                    emit("Interrupt", 16, 0.0, ocv(st["soc"]), 4, cyc, 0, 0, j * dt, ah)
                    st["t"] += dt
                stop_at = None
            if cyc == hot_cycle and -ah > 0.5 * cap:
                extra += 0.12 * dt / 5   # simulated sensor/thermal run-up on T2
            emit("Discharge", 2, -i_dis, v, 4, cyc, -i_dis, v_min, k * dt, ah, extra)
            dq = -i_dis * dt / 3600
            st["soc"] += dq / cap
            ah += dq
            st["ah_total"] += dq
            st["T"] += (i_dis ** 2 * r_ohm * 0.05 - (st["T"] - 25) * 0.01) * dt / 5
            st["t"] += dt
            k += 1
    rest(5, cycles - 1, 15)
    return pd.DataFrame(rows)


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
    out["ChamberTemperature1"] = df["CH1"].round(2) if "CH1" in df else 25.0
    out["ChamberTemperature2"] = df["CH2"].round(2) if "CH2" in df else 25.2
    return out, cell


def write_xlsx(path: str, data: pd.DataFrame, cell: str) -> None:
    meta = pd.DataFrame([[1, "", "", "", 1, 1, 1, "1", 1, 1, "test", "", cell, "", 0, 0, "synthetic"]], columns=META_COLS)
    with pd.ExcelWriter(path, engine="xlsxwriter") as xw:
        meta.to_excel(xw, sheet_name="CircuitFormation", index=False, startrow=0)
        data.to_excel(xw, sheet_name="CircuitFormation", index=False, startrow=3)


def make(out_dir: str, cycles: int = 3, split: int = 2, overlap: int = 50, hot_cycle: int | None = None,
         random: bool = False, seed: int = 0, name: str = "synthetic") -> list[str]:
    os.makedirs(out_dir, exist_ok=True)
    sim = simulate_random(cycles, seed=seed) if random else simulate(cycles, hot_cycle=hot_cycle)
    data, cell = to_digatron(sim, cell="DEMO_CELL_RANDOM" if random else "SYNTH_CELL_1")
    n = len(data)
    bounds = np.linspace(0, n, split + 1).astype(int)
    paths = []
    for k in range(split):
        a = max(0, bounds[k] - (overlap if k else 0))
        part = data.iloc[a:bounds[k + 1]]
        p = os.path.join(out_dir, f"{name}_part{k + 1}.xlsx" if split > 1 else f"{name}.xlsx")
        write_xlsx(p, part, cell)
        paths.append(p)
    return paths


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir")
    ap.add_argument("--cycles", type=int, default=3)
    ap.add_argument("--split", type=int, default=2)
    ap.add_argument("--hot-cycle", type=int, default=None)
    ap.add_argument("--random", action="store_true", help="randomised cycles (demo data)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--name", default="synthetic")
    a = ap.parse_args()
    print("\n".join(make(a.out_dir, a.cycles, a.split, hot_cycle=a.hot_cycle,
                         random=a.random, seed=a.seed, name=a.name)))
