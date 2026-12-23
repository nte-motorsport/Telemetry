"""Live UDP capture without Wireshark/Npcap: a raw socket in SIO_RCVALL mode on Windows, a packet socket
(packet_socket.py) on Linux.

Needs administrator rights (on Linux only to open the socket). Sees IPv4 traffic of one local interface in both
directions; yields (src_port, dst_port, payload) for UDP datagrams, skipping DNS and QUIC (53, 443),
as they are never game traffic.
"""
import socket
import struct
import sys

LINUX = sys.platform.startswith("linux")
if LINUX:
    from capture import packet_socket

SKIP_PORTS = {53, 443}


def default_ip():
    """IPv4 address of the interface that holds the default route (no packet is sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def local_ips():
    """All local IPv4 addresses, the default-route one first."""
    ips = [default_ip()]
    if LINUX:  # the host name stands for 127.0.1.1 there
        return list(dict.fromkeys(ips + [ip for _, ip in packet_socket.interfaces() if not ip.startswith("127.")]))
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips and not ip.startswith("127."):
                ips.append(ip)
    except OSError:
        pass
    return ips


class RawCapture:
    def __init__(self, ip=None, ask=False, stop=lambda: False):
        """ask: on Linux, ask for the rights if they lack, and wait for that until stop() returns True."""
        self.ip = ip or default_ip()
        if LINUX:
            self.sock = packet_socket.open_socket(self.ip, ask, stop)
            self.sock.settimeout(0.5)
            return
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_IP)
        self.sock.bind((self.ip, 0))
        self.sock.setsockopt(socket.IPPROTO_IP, socket.IP_HDRINCL, 1)
        self.sock.ioctl(socket.SIO_RCVALL, socket.RCVALL_ON)
        self.sock.settimeout(0.5)

    def close(self):
        if not LINUX:
            try:
                self.sock.ioctl(socket.SIO_RCVALL, socket.RCVALL_OFF)
            except OSError:
                pass
        self.sock.close()

    def packets(self, stop=lambda: False, tap=lambda: None):
        """Yield (src_port, dst_port, payload) until stop() returns True. tap() may return a pcap.PcapWriter,
        which gets every packet as it came in, whatever it is (the raw traffic of a race)."""
        while not stop():
            try:
                pkt = packet_socket.receive(self.sock) if LINUX else self.sock.recv(65535)
            except socket.timeout:
                continue
            except OSError:
                if stop():
                    return
                raise
            if pkt is None:
                continue
            w = tap()
            if w is not None:
                w.write(pkt)
            if len(pkt) < 28 or pkt[0] >> 4 != 4 or pkt[9] != 17:  # IPv4 + UDP only
                continue
            ihl = (pkt[0] & 0x0F) * 4
            if struct.unpack_from("!H", pkt, 6)[0] & 0x1FFF:  # skip non-first fragments
                continue
            sport, dport, ulen = struct.unpack_from("!HHH", pkt, ihl)
            if sport in SKIP_PORTS or dport in SKIP_PORTS:
                continue
            yield sport, dport, pkt[ihl + 8:ihl + max(ulen, 8)]
