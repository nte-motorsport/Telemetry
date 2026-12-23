"""NTE Telemetry: car telemetry for Neverness to Everness, decoded from the game's own network traffic.

Entry point: python src/app.py (also the PyInstaller script)."""
import sys

if sys.platform.startswith("linux"):
    from capture import packet_socket
    if sys.argv[1:] == [packet_socket.HELPER_ARG]:  # run as root to open the capture's socket: nothing else is loaded
        packet_socket.helper()
        sys.exit()

from PySide6.QtWidgets import QApplication

import system
from ui import theme
from ui.main_window import MainWindow


def main():
    system.set_app_id()
    app = QApplication(sys.argv)
    app.setStyleSheet(theme.STYLE)
    app.setFont(theme.load_fonts())  # after the style sheet: setting that brings back the desktop's font on GTK desktops
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
