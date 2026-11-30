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

### Option A: portable Windows zip (recommended, nothing to install)

No installer, no compiler, no admin rights and no internet are needed.

1. Get `DigatronAnalyzer-portable-win64.zip` (from **Releases**, or the `DigatronAnalyzer-portable-win64` artifact of the latest **Actions** run).
2. Unzip it anywhere: Desktop, USB stick, or network drive.
3. Double-click **`Digatron Analyzer.bat`**.

To get a batch report, drag export files onto `Analyze to Excel (drop files here).bat`. To update the app later, replace only the `app` folder.

The zip contains the official CPython for Windows (from its NuGet package), the pre-built Windows wheels of the dependencies, and this app. Nothing is compiled. To rebuild it (works from Windows, Linux or macOS):

```bash
python packaging/make_portable.py      # -> dist/DigatronAnalyzer-portable-win64.zip
```

### Option A2: single-folder .exe (PyInstaller)

The `windows-exe` CI job, or `packaging\build_windows.bat`, produces `dist\DigatronAnalyzer\DigatronAnalyzer.exe`.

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
