NTE Telemetry for Linux
=======================

Unpack the folder anywhere and run nte-telemetry in it, as yourself, not with sudo. It asks for your password
(through pkexec) to read the game's network traffic.

It needs glibc {glibc} or newer, polkit (pkexec) with your desktop's password dialog, and xdg-utils. If the window
doesn't open, start it from a terminal to see which library is missing; most often it is xcb-cursor:

  Fedora      sudo dnf install xcb-util-cursor
  Arch        sudo pacman -S xcb-util-cursor
  openSUSE    sudo zypper install libxcb-cursor0

On Debian, Ubuntu, Mint and the like, install the .deb package instead.

Settings and replays are kept in ~/.local/share/NTE Telemetry.
