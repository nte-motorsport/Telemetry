"""Windows specifics, see system.py: the taskbar identity, restarting with administrator rights, Explorer."""
import ctypes
import os
import subprocess
import sys

APP_ID = "NTEMotorsport.Telemetry"
FILE_MANAGER = "Explorer"
ADMIN_BUTTON = "Relaunch as administrator"
ASK_ON_START = False  # the built app's manifest does already (build.py, --uac-admin)


def set_app_id():
    """Own taskbar icon and grouping instead of python.exe's."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (AttributeError, OSError):
        pass


def relaunch_as_admin():
    """Start this app again elevated (UAC prompt). True if the new instance was launched."""
    if getattr(sys, "frozen", False):
        exe, args = sys.executable, sys.argv[1:]
    else:
        exe, args = sys.executable, [os.path.abspath(sys.argv[0])] + sys.argv[1:]
    params = " ".join(f'"{a}"' for a in args)
    return ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, os.getcwd(), 1) > 32


def base_dir():
    return os.environ.get("APPDATA") or os.path.expanduser("~")


def cache_dir():
    return os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")


def open_folder(path):
    os.startfile(path)


def show_file(path):
    subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
