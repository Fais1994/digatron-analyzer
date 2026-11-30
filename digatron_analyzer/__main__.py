"""Start the GUI:  python -m digatron_analyzer [files...]"""
import sys


def main() -> int:
    from PySide6 import QtWidgets

    from .gui.main_window import MainWindow

    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName("Digatron Analyzer")
    app.setStyle("Fusion")
    w = MainWindow()
    w.show()
    files = [a for a in sys.argv[1:] if not a.startswith("-")]
    if files:
        w.load(files)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
