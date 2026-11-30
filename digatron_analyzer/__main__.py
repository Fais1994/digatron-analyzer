"""Start the GUI:  python -m digatron_analyzer [files...]

Hidden option used by CI to check a built executable end to end:
    DigatronAnalyzer.exe --self-test file1.xlsx [file2.xlsx ...]
loads + analyses the files, builds the main window, then exits with code 0 on
success (1 on failure) without waiting for user input.
"""
import sys


def _self_test(files: list[str]) -> int:
    import os
    import traceback

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from PySide6 import QtWidgets

        from .analysis import analyse
        from .gui.main_window import MainWindow
        from .loader import load_files

        app = QtWidgets.QApplication(sys.argv[:1])
        w = MainWindow()
        w.show()
        w.paths = list(files)
        w.set_analysis(analyse(load_files(files)))
        app.processEvents()
        ok = w.analysis is not None and len(w.analysis.segments) > 0
        msg = f"self-test {'OK' if ok else 'FAILED'}: {len(w.analysis.data.df)} samples, {len(w.analysis.segments)} steps"
        code = 0 if ok else 1
    except Exception:  # noqa: BLE001
        msg = "self-test FAILED:\n" + traceback.format_exc()
        code = 1
    try:
        print(msg)
    except Exception:  # noqa: BLE001 - windowed exe may have no console
        pass
    out = os.environ.get("DIGATRON_SELFTEST_LOG")
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(msg + "\n")
    try:
        sys.stdout.flush()
    except Exception:  # noqa: BLE001
        pass
    # Hard exit: skip Qt/Python teardown so a frozen, windowed build can never
    # hang on shutdown (e.g. a crash dialog nobody can click on a CI runner).
    os._exit(code)


def main() -> int:
    args = sys.argv[1:]
    if args and args[0] == "--self-test":
        return _self_test(args[1:])

    from PySide6 import QtWidgets

    from .gui.main_window import MainWindow

    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName("Digatron Analyzer")
    app.setStyle("Fusion")
    w = MainWindow()
    w.show()
    files = [a for a in args if not a.startswith("-")]
    if files:
        w.load(files)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
