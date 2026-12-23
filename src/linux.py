"""Linux specifics, see system.py: the desktop entry the window belongs to, the XDG folders, the file manager."""
import os
import subprocess
import sys
import threading
from urllib.parse import quote

from PySide6.QtGui import QGuiApplication

APP_ID = "nte-telemetry"  # the name of the .desktop file build_linux.py installs
FILE_MANAGER = "the file manager"
ADMIN_BUTTON = "Allow capture"
ASK_ON_START = bool(getattr(sys, "frozen", False))  # the built app does, as the Windows one (UAC)
relaunch_as_admin = None  # only the capture's socket needs root, see capture/packet_socket.py


def set_app_id():
    """The window's icon and grouping in the taskbar come from the desktop entry of this name."""
    QGuiApplication.setDesktopFileName(APP_ID)


def xdg(name, default):
    """An XDG base folder; a relative one is to be ignored, says the specification."""
    d = os.environ.get(name, "")
    return d if os.path.isabs(d) else os.path.join(os.path.expanduser("~"), *default)


def base_dir():
    return xdg("XDG_DATA_HOME", (".local", "share"))


def cache_dir():
    return xdg("XDG_CACHE_HOME", (".cache",))


def clean_env():
    """The environment for other programs: PyInstaller points LD_LIBRARY_PATH at the app's own libraries, which
    theirs may not get along with; it keeps what was there before in LD_LIBRARY_PATH_ORIG."""
    env = dict(os.environ)
    if getattr(sys, "frozen", False):
        env.pop("LD_LIBRARY_PATH", None)
        if "LD_LIBRARY_PATH_ORIG" in env:
            env["LD_LIBRARY_PATH"] = env.pop("LD_LIBRARY_PATH_ORIG")
    return env


def run(*cmd):
    """True if the program ran and succeeded."""
    try:
        return subprocess.run(cmd, env=clean_env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def open_folder(path):
    # on a thread: xdg-open may stay until the file manager is closed
    threading.Thread(target=run, args=("xdg-open", path), daemon=True).start()


def show_file(path):
    """Over D-Bus, as most file managers can; else just its folder."""
    path = os.path.abspath(path)

    def show():
        if not run("dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.FileManager1",
                   "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1.ShowItems",
                   "array:string:file://" + quote(path), "string:"):
            run("xdg-open", os.path.dirname(path))
    threading.Thread(target=show, daemon=True).start()
