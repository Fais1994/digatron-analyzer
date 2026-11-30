"""Command-line / batch mode: digatron-analyzer-cli file1.xlsx [file2.xlsx ...] -o report.xlsx"""
from __future__ import annotations

import argparse
import json
import sys

import pandas as pd

from .analysis import Settings, analyse
from .loader import load_files
from .report import export_excel


def _utf8_console() -> None:
    """Windows consoles default to cp1252, which cannot print °/Ω; never crash on output."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    p = argparse.ArgumentParser(description="Analyse Digatron export files offline (no GUI).")
    p.add_argument("files", nargs="+", help="Excel/CSV export(s) of ONE test; several files are merged in time order")
    p.add_argument("-o", "--output", help="Excel report to write")
    p.add_argument("--settings", help="JSON file with analysis settings (see Settings in analysis.py)")
    p.add_argument("--include-data", action="store_true", help="Also write the merged raw data to the report")
    args = p.parse_args(argv)

    settings = Settings.from_dict(json.load(open(args.settings)) if args.settings else None)
    data = load_files(args.files)
    a = analyse(data, settings)
    with pd.option_context("display.max_columns", None, "display.width", 200, "display.max_colwidth", 80):
        for w in data.warnings:
            print("WARNING:", w)
        print("\n=== Summary ===\n", a.summary.to_string(index=False))
        print("\n=== Steps ===\n", a.steps.to_string(index=False, float_format=lambda x: f"{x:.4g}"))
        print("\n=== Cycles ===\n", a.cycles.to_string(index=False, float_format=lambda x: f"{x:.4g}"))
        if len(a.dcir):
            print("\n=== DCIR ===\n", a.dcir.to_string(index=False, float_format=lambda x: f"{x:.4g}"))
        print("\n=== Flags ===\n", a.flags.to_string(index=False) if len(a.flags) else "none")
    if args.output:
        export_excel(a, args.output, include_data=args.include_data)
        print(f"\nReport written to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
