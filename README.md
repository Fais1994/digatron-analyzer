# Digatron Analyzer

Offline desktop app for plotting and analysing data exported from **Digatron** battery cyclers / formation systems.
It needs no internet, no cloud, and no AI/LLM: everything runs locally with Python, pandas and Qt.

![screenshot](docs/screenshot.png)

*Screenshot: the synthetic demo test in [`examples/`](examples/). Open both `demo_random_cycles_part*.xlsx` files together to try the app. They contain no real measurement data.*

## Features

- **Loads Digatron Excel exports** (`.xlsx`, also `.csv`), including the metadata block (CellID, program, circuit, note …).
- **Long tests split over several files** (or sheets): select them all and they are merged, sorted by timestamp, and stripped of overlapping samples. *Add files…* appends more files to the current test.
- **Stacked, x-linked plots** with one panel per physical unit (V, A, °C, Ah, Wh, W, °C/min …). You can pick any variable in the file, including raw instrument columns.
- **Step shading**: every step is shaded by type (Charge, Discharge, Rest/OCV, Interrupt, Other) and labelled with its step number. This stays fast with thousands of steps.
- **Crosshair read-out**: time, date, step, mode and every plotted value under the mouse.
- **Navigation**: click a plot to select that step; double-click a step or flag row to zoom to it; press *Home* to reset.
- **Key metrics**
  - *Full profile*: duration, charge/discharge Ah and Wh, coulombic and energy efficiency, V min/max, max currents, min/max of each temperature with when it occurred, max dT/dt, median DCIR, number of interrupts, and a FAULT/OK verdict.
  - *Per step*: duration, V start/end/min/max, mean and max current, Ah, Wh (plus the instrument Ah for comparison), and the start, max, rise and max dT/dt of each temperature. Also DCIR, end reason (voltage limit, CV current cut-off, interrupted …) and the flags raised during the step.
  - *Per cycle*: charge/discharge Ah and Wh, coulombic and energy efficiency, temperatures, and capacity retention against the first cycle.
  - *DCIR*: ΔV/ΔI at every current step, evaluated at two configurable times (default 1 s and 10 s).
  - *Safety / fault flags*: cell over-temperature (warning and critical), fast temperature rise (dT/dt), over-/under-voltage, interrupt/fault states, current-limit flag, and data gaps. All thresholds are set in **Settings**.
- **Export**: an Excel report (Summary, Steps, Cycles, DCIR, Flags, Metadata, plot image, and optionally the raw data), a PNG of the plots, and the merged data as CSV.
- **Command-line / batch mode** for scripted reports.

Capacity and energy are **re-integrated from current and voltage**, so the totals stay correct even when the instrument counters reset between files. Sign convention: charge > 0, discharge < 0 (Digatron default).

## Install & run

### Option A: download for Windows (nothing to install)

Get the files from the **[Releases page](https://github.com/Fais1994/digatron-analyzer/releases/latest)**. They need 64-bit Windows 10/11 and work fully offline, with no Python, compiler or admin rights.

| File | How to use |
|---|---|
| **`DigatronAnalyzer.exe`** | A single file: just double-click it. The first start takes ~10–20 s while it unpacks. |
| **`DigatronAnalyzer-portable-win64.zip`** | Unzip it and double-click `Digatron Analyzer.bat`. Starts fastest. To get a batch report, drag files onto `Analyze to Excel (drop files here).bat`. |
| **`DigatronAnalyzer-windows-folder.zip`** | Unzip it and run `DigatronAnalyzer.exe` inside the folder. |

The files are not code-signed. If SmartScreen warns about them, click **More info → Run anyway**.

Every release is built by GitHub Actions and tested by running the actual executables on Windows. To publish a new release, open **Releases → Draft a new release** on GitHub, type a new tag such as `v0.2.0`, and click **Publish release**. About 5 minutes later the workflow attaches the `.exe` and zips. Pushing a `v*` tag from git does the same.

To rebuild the portable zip yourself, run `python packaging/make_portable.py` (it works from Windows, Linux or macOS). For the `.exe`, run `packaging\build_windows.bat` on Windows.

### Option B: from source

```bash
pip install -r requirements.txt
python -m digatron_analyzer            # GUI
python -m digatron_analyzer file1.xlsx file2.xlsx   # GUI, opening files directly
```

Installing Python from python.org and running `pip install` needs **no compiler**: every dependency ships pre-built Windows wheels. On Windows you can then double-click `run_windows.bat`. For a fully offline PC, first download the wheels on a connected machine with `pip download -r requirements.txt -d wheels`, then install them on the offline PC with `pip install --no-index --find-links wheels -r requirements.txt`.

### Command line

```bash
python -m digatron_analyzer.cli part1.xlsx part2.xlsx -o report.xlsx [--include-data] [--settings settings.json]
```

`settings.json` can override any field of `Settings` in `digatron_analyzer/analysis.py`, for example:

```json
{"temp_warn_c": 45, "temp_crit_c": 60, "dtdt_max_c_per_min": 1.0, "v_max": 4.25, "v_min": 2.5,
 "dcir_dt_short_s": 1, "dcir_dt_long_s": 10, "cell_temp_columns": ["temp1", "temp2"]}
```

## How steps are detected

A new step (segment) starts whenever `StepNumber`, `CycleNumber` or `CircuitModeName` changes, or when there is a data gap. A gap is longer than `gap_factor` × the median sample interval and longer than 60 s. The step type comes from the mode name (Charge / Discharge / OCV / Pause / Interrupt …), with the sign of the current as a fallback. The column names come from the Digatron formation export; common alternative names (`Voltage`, `Current`, `Step`, `Cycle`, `Temp1` …) are also recognised, see `CANONICAL_ALIASES` in `digatron_analyzer/loader.py`.

## Project layout

```
digatron_analyzer/
  loader.py        Excel/CSV parsing, metadata, multi-file merge
  analysis.py      step segmentation, metrics, cycles, DCIR, flags, Settings
  report.py        Excel / CSV export
  cli.py           batch mode
  gui/             PySide6 + pyqtgraph user interface
tests/             pytest suite + synthetic Digatron-format data generator
examples/          fully synthetic demo exports (random cycles, an interrupt, a thermal event)
packaging/         PyInstaller build for Windows
```

## Development

```bash
pip install -r requirements.txt pytest
pytest -q
python tests/make_sample.py demo_data --cycles 5 --split 2 --hot-cycle 4   # synthetic demo files
```

## License

MIT © 2026 Faissal El Idrissi, see [LICENSE](LICENSE).

The portable Windows bundle redistributes Python (PSF License) and Qt for Python / PySide6 (LGPL-3.0), unmodified, together with pandas, numpy, pyqtgraph, openpyxl, python-calamine and XlsxWriter under their own open-source licenses.
