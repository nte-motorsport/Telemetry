"""The Linux side of the capture (raw_socket.py): a packet socket on one network interface, and how the app gets one
without running as root.

Only opening such a socket needs root (CAP_NET_RAW); listening on an interface with it, and moving it to another,
doesn't. So this file is also a tiny program that pkexec runs as root, after asking for the password: it opens a
socket that listens to nothing yet, hands it to the app over the Unix socket it has as its standard output, and is
done. The app itself stays the user's, and asks once a run at most: it keeps the socket.

Run as root by itself, so it imports nothing but the standard library."""
import array
import errno
import fcntl
import os
import socket
import struct
import subprocess
import sys
import time

HELPER_ARG = "--open-capture-socket"  # makes the built app be the program described above (app.py)
ETH_P_ALL = 0x0003  # ETH_P_IP alone would leave out what this computer sends
ETH_P_IP = 0x0800
SIOCGIFCONF = 0x8912
BUFFER = 8 * 1024 * 1024  # bytes of packets the kernel keeps while the app is busy (by default some 200 KB: a
                          # download beside the game overflows that in a moment)
SO_RCVBUFFORCE = 33  # SO_RCVBUF over the system's limit, which root may
DRAIN = 20000  # packets at most thrown away as a capture starts

granted = None  # the socket root opened for this run of the app


def interfaces():
    """[(interface name, its IPv4 address)] of the interfaces that are up."""
    size = struct.calcsize("16s24s") if struct.calcsize("P") == 8 else 32  # struct ifreq
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        buf = array.array("B", bytes(size * 256))
        res = fcntl.ioctl(s.fileno(), SIOCGIFCONF, struct.pack("iP", len(buf), buf.buffer_info()[0]))
    data = buf.tobytes()[:struct.unpack("iP", res)[0]]
    return [(data[i:i + 16].split(b"\0", 1)[0].decode(errors="replace").split(":")[0],  # "eth0:1": a second address
             socket.inet_ntoa(data[i + 20:i + 24])) for i in range(0, len(data), size)]


def new_socket():
    """A packet socket that listens to nothing until it is bound. It gives packets from their IP header on."""
    s = socket.socket(socket.AF_PACKET, socket.SOCK_DGRAM, 0)
    for opt in (SO_RCVBUFFORCE, socket.SO_RCVBUF):
        try:
            s.setsockopt(socket.SOL_SOCKET, opt, BUFFER)
            break
        except OSError:
            pass
    return s


def helper_command():
    if getattr(sys, "frozen", False):
        return [sys.executable, HELPER_ARG]
    return [sys.executable, "-I", os.path.abspath(__file__)]  # -I: nothing of the user's is imported as root


def ask_root(stop=lambda: False):
    """Have pkexec open the socket: the system asks for the password meanwhile. PermissionError if it was refused
    or stop() came true."""
    # PyInstaller's LD_LIBRARY_PATH needs no cleaning here: pkexec, being setuid, neither heeds it nor passes it on
    ours, theirs = socket.socketpair()
    with ours:
        with theirs:
            try:
                p = subprocess.Popen(["pkexec", *helper_command()], stdout=theirs)
            except FileNotFoundError:
                raise OSError("pkexec (polkit) is not installed; it asks for the rights to capture") from None
        ours.settimeout(0.2)
        while True:
            try:
                _, fds, _, _ = socket.recv_fds(ours, 16, 1)
                break
            except socket.timeout:
                if stop():
                    try:
                        p.terminate()  # takes the password dialog away
                    except OSError:
                        pass
                    raise PermissionError("Not waited for") from None
        p.wait()
    if not fds:  # it ended without sending one
        raise PermissionError("Refused")
    return socket.socket(fileno=fds[0])


def open_socket(ip, ask=False, stop=lambda: False):
    """A socket that gets the traffic of the interface with address ip. ask: ask for root's help if it takes that;
    else PermissionError."""
    global granted
    name = next((n for n, a in interfaces() if a == ip), None)
    if name is None:
        raise OSError(errno.ENODEV, "no network interface has this address")
    if granted is not None:
        s = granted.dup()
    else:
        try:
            s = new_socket()
        except PermissionError:
            if not ask:
                raise
            granted = ask_root(stop)
            s = granted.dup()
    try:
        s.bind((name, ETH_P_ALL))
        drain(s)
    except OSError:
        s.close()
        raise
    return s


def drain(s):
    """Throw away what came between two captures (the granted socket listens on), maybe on another interface."""
    s.setblocking(False)
    end = time.monotonic() + 1
    for _ in range(DRAIN):
        try:
            s.recv(1)
        except BlockingIOError:
            return
        except OSError as e:
            if e.errno != errno.ENETDOWN:  # see receive
                raise
        if time.monotonic() > end:
            return


def receive(s):
    """The next IPv4 packet; None for anything else, and while the interface is down (Wi-Fi that reconnects, a
    computer that slept): the socket goes on when it is up again."""
    try:
        pkt, addr = s.recvfrom(65535)
    except OSError as e:
        if e.errno == errno.ENETDOWN:
            return None
        raise
    return pkt if addr[1] == ETH_P_IP else None


def helper():
    """As root: the socket, to whoever is at the other end of the standard output."""
    with socket.socket(fileno=os.dup(1)) as out, new_socket() as s:
        socket.send_fds(out, [b"1"], [s.fileno()])


if __name__ == "__main__":
    helper()
