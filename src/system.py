"""What differs between the operating systems, under the same names for each: windows.py or linux.py, whichever
this is. (The capture's own differences are in capture/raw_socket.py and capture/packet_socket.py.)

set_app_id()         the app's identity to the taskbar, before the QApplication is made
base_dir()           where apps keep their data; ui/prefs.py makes the app's folder in it
cache_dir()          the same for what can be made anew
open_folder(path)    a folder in the file manager
show_file(path)      a file selected in its folder in the file manager
FILE_MANAGER         what the file manager is called
ADMIN_BUTTON         the button shown when the capture lacks rights
relaunch_as_admin()  start the app again with them, True if it was; None where the capture asks for them itself
                     (LiveSource's ask), with the app left running as it is
ASK_ON_START         ask for them as the app starts, without waiting for the button"""
import sys

if sys.platform == "win32":
    from windows import (ADMIN_BUTTON, ASK_ON_START, FILE_MANAGER, base_dir, cache_dir, open_folder,  # noqa: F401
                         relaunch_as_admin, set_app_id, show_file)
else:
    from linux import (ADMIN_BUTTON, ASK_ON_START, FILE_MANAGER, base_dir, cache_dir, open_folder,  # noqa: F401
                       relaunch_as_admin, set_app_id, show_file)
