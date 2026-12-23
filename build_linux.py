"""Build the Linux packages: builds the app (build.py), then packs it (with what is in installer/linux) as
dist/nte-telemetry-<version>-linux-<machine>.tar.gz   the app's folder, to unpack and run on any distribution
dist/nte-telemetry_<version>_<arch>.deb               for Debian, Ubuntu, Mint and the like, with a menu entry and its
                                                      own text in the password dialog; left out without dpkg-deb
Run with the project venv:  .venv/bin/python build_linux.py [version]   (as build_msi.py). They run on systems with the
glibc of the one they were built on or a newer one, so releases are built on an old one (.github/workflows/release.yml)."""
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile

from build_msi import app_version

HERE = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(HERE, "dist")
WORK = os.path.join(HERE, "build", "deb")
FILES = os.path.join(HERE, "installer", "linux")
NAME = "nte-telemetry"
GLIBC = os.confstr("CS_GNU_LIBC_VERSION").split()[-1]
# what PyInstaller leaves to the system or may not find on the one that builds, and the programs src/linux.py and
# src/capture/packet_socket.py run
DEPENDS = ["libc6 (>= {glibc})", "libdbus-1-3", "libegl1", "libfontconfig1", "libgl1", "libx11-6", "libx11-xcb1",
           "libxcb1", "libxcb-cursor0", "libxkbcommon0", "libxkbcommon-x11-0", "pkexec | policykit-1", "dbus-bin | dbus",
           "xdg-utils"]


def icon(path):
    """The app's icon as a PNG: its .ico holds one picture, 256 px."""
    from PySide6.QtGui import QImage

    if not QImage(os.path.join(HERE, "src", "assets", "app.ico")).save(path, "PNG"):
        sys.exit(f"could not write {path}")


def build_tar(version):
    name = f"{NAME}-{version}-linux-{platform.machine()}"
    readme = os.path.join(HERE, "build", "README.txt")
    with open(os.path.join(FILES, "README.txt"), encoding="utf-8") as f:
        text = f.read().format(glibc=GLIBC)
    with open(readme, "w", encoding="utf-8") as f:
        f.write(text)

    def plain(info):  # nobody's in particular, and not writable by others whatever the umask
        info.uid = info.gid = 0
        info.uname = info.gname = "root"
        info.mode &= 0o755
        return info

    out = os.path.join(DIST, f"{name}.tar.gz")
    with tarfile.open(out, "w:gz", compresslevel=6) as t:
        t.add(os.path.join(DIST, NAME), name, filter=plain)
        t.add(readme, f"{name}/README.txt", filter=plain)
        t.add(os.path.join(HERE, "LICENSE"), f"{name}/LICENSE", filter=plain)
    print("built", out)


def build_deb(version):
    shutil.rmtree(WORK, ignore_errors=True)

    def place(*parts):
        path = os.path.join(WORK, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        return path

    shutil.copytree(os.path.join(DIST, NAME), place("usr", "lib", NAME), symlinks=True)
    os.symlink(f"../lib/{NAME}/{NAME}", place("usr", "bin", NAME))
    shutil.copy(os.path.join(FILES, f"{NAME}.desktop"), place("usr", "share", "applications", f"{NAME}.desktop"))
    shutil.copy(os.path.join(FILES, "org.ntemotorsport.telemetry.policy"),
                place("usr", "share", "polkit-1", "actions", "org.ntemotorsport.telemetry.policy"))
    shutil.copy(os.path.join(HERE, "LICENSE"), place("usr", "share", "doc", NAME, "copyright"))
    icon(place("usr", "share", "icons", "hicolor", "256x256", "apps", f"{NAME}.png"))

    arch = subprocess.run(["dpkg", "--print-architecture"], check=True, capture_output=True, text=True).stdout.strip()
    size = sum(os.lstat(os.path.join(d, f)).st_size for d, _, files in os.walk(WORK) for f in files) // 1024
    with open(place("DEBIAN", "control"), "w", encoding="utf-8") as f:
        f.write(f"Package: {NAME}\n"
                f"Version: {version}\n"
                f"Architecture: {arch}\n"
                "Maintainer: liubquanti <dev@liubquanti.click>\n"
                f"Installed-Size: {size}\n"
                f"Depends: {', '.join(DEPENDS).format(glibc=GLIBC)}\n"
                "Section: games\n"
                "Priority: optional\n"
                "Homepage: https://telemetry.ntemotorsport.com\n"
                "Description: Car telemetry for Neverness to Everness\n"
                " Your car's telemetry while you drive, everyone in an online race live, and\n"
                " recorded races to watch again, decoded from the game's own network traffic.\n")
    # nothing in it may be writable by others, whatever the umask: a part of it runs as root
    subprocess.run(["chmod", "-R", "u=rwX,go=rX", WORK], check=True)
    deb = os.path.join(DIST, f"{NAME}_{version}_{arch}.deb")
    subprocess.run(["dpkg-deb", "--root-owner-group", "-Zxz", "--build", WORK, deb], check=True)
    print("built", deb)


def main():
    version = sys.argv[1] if len(sys.argv) > 1 else app_version()
    if not re.fullmatch(r"\d{1,3}\.\d{1,3}\.\d{1,5}", version):
        sys.exit(f"version must look like 1.2.3, not {version!r}")

    subprocess.run([sys.executable, os.path.join(HERE, "build.py")], check=True)
    build_tar(version)
    if shutil.which("dpkg-deb"):
        build_deb(version)
    else:
        print("no dpkg-deb here: the .deb is left out")


if __name__ == "__main__":
    main()
