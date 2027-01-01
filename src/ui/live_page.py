"""The Live page: telemetry tiles and the last minute on charts."""
import html
import time

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

import system
from capture.live_source import LiveSource
from capture.pcap import RawTap
from capture.raw_socket import default_ip, local_ips
from ui import charts, theme, units
from ui.world_map import MapPicker, all_maps
from ui.widgets import Button, ChartGrid, Tile, card, label, legend_dot

LIVE_KEEP = 120  # seconds of live history kept in memory
LIVE_WINDOW = 60  # seconds shown on the live charts
LAT_COLOR, Z_COLOR, YAW_COLOR = "#3d8eff", "#3ad164", "#ff8c42"
# the game map under the trajectory is the one the drive is on, see world_map.MapPicker
MAP_WINDOW = 60  # s of the drive the map is told from, while the world isn't known
MAP_EVERY = 2.0  # s between looks at which map it is


def signed(v):
    return f"{v:+.2f}"


class History:
    """The live samples as numpy columns, appended in place; the oldest are dropped by moving the start, so a
    frame takes slices instead of rebuilding lists from every sample's dict. Times ("w") only grow."""
    KEYS = ("w", "x", "y", "z", "speed_kmh", "g_long", "g_lat", "yaw_rate")

    def __init__(self, size=4096):
        self.col = {k: i for i, k in enumerate(self.KEYS)}
        self.a = np.empty((len(self.KEYS), size))
        self.lo = self.hi = 0  # the samples kept are a[:, lo:hi]

    def __len__(self):
        return self.hi - self.lo

    def __getitem__(self, key):
        return self.a[self.col[key], self.lo:self.hi]

    def append(self, d):
        if self.hi == self.a.shape[1]:
            n = len(self)
            # always a new array: the charts may still hold slices of the old one until they repaint
            a = np.empty((len(self.KEYS), max(self.a.shape[1], 2 * n)))
            a[:, :n] = self.a[:, self.lo:self.hi]
            self.a, self.lo, self.hi = a, 0, n
        self.a[:, self.hi] = [d[k] for k in self.KEYS]
        self.hi += 1

    def since(self, now, span):
        """Index (from the oldest kept) of the first sample at most span seconds before now. Times only grow,
        so the older ones are the ones before it."""
        return int(np.count_nonzero(now - self["w"] > span))

    def drop_older(self, now, span):
        """Forget the samples more than span seconds before now."""
        self.lo += self.since(now, span)

    def clear(self):
        self.lo = self.hi = 0


class LivePage(QWidget):
    driving = Signal(dict)   # each own sample while in a car, as the charts take it
    rivals = Signal(object)  # the other racers, passed on from the capture
    jumped = Signal()        # teleported: what came before is another place
    world = Signal(str)      # the game world (UE level path), "" while not known
    field = Signal(object)   # the race's entrants, passed on from the capture (capture/roster.py)
    track = Signal(str)      # the race's track (a DT_RaceTrack row), passed on from the capture; "" while not known
    names = Signal(object)   # {rival number: name}, passed on from the capture (capture/identity.py)
    plates = Signal(object)  # {entrant's name: number plate}, passed on from the capture (capture/identity.py)
    player = Signal(str, str)  # the player's own name and account id, passed on from the capture
    standings = Signal(object)  # how far along everyone is, passed on from the capture (capture/progress.py)
    rank = Signal(str, int)     # the player's rank and points, passed on from the capture (capture/ranking.py)
    lobby = Signal(object)      # the latest lobby's players, passed on from the capture (capture/ranking.py)
    checkpoints = Signal(object)  # the race's checkpoints, passed on from the capture (capture/checkpoints.py)
    CHARTS = [("speed", "Speed"), ("g", "G-forces"), ("map", "Trajectory"), ("gg", "G-G diagram"),
              ("z", "Altitude"), ("yaw", "Yaw rate")]

    def __init__(self):
        super().__init__()
        self.live = History()
        self.me = ""
        self.last = None  # the latest sample, for the tiles
        self.live_max = 0.0
        self.shown = {k for k, _ in self.CHARTS}  # charts on the page; the others are not drawn
        self.source = None
        self.source_desc = ""
        self.ip = ""  # the network chosen in Settings
        self.hide_ip = False  # the status bar leaves the IP address out
        self.error = None
        self.last_msg = -1e9
        self.in_car = False
        self.dirty = True

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(theme.GAP)
        self.statusbar = self.build_statusbar()  # placed by the main window, below every page

        tiles = QWidget()
        g = QGridLayout(tiles)
        g.setContentsMargins(0, 0, 0, 0)
        g.setSpacing(theme.GAP)
        self.tiles = {}
        spec = [("speed", "Speed", "km/h", True), ("gl", "Longitudinal G", "g", False),
                ("ga", "Lateral G", "g", False), ("yaw", "Yaw rate", "°/s", False), ("slope", "Slope", "°", False),
                ("z", "Altitude", "m", False), ("hdg", "Heading", "°", False), ("odo", "Odometer", "km", False),
                ("max", "Top speed", "km/h", False)]
        for i, (k, name, unit, big) in enumerate(spec):
            self.tiles[k] = Tile(name, unit, big)
            g.addWidget(self.tiles[k], 0, i)
            g.setColumnStretch(i, 1)

        xfmt = lambda s: f"{s:.0f} s"
        self.c_speed = charts.LineChart(xfmt, zero=True)
        self.c_g = charts.LineChart(xfmt, sym=1)
        self.c_map = charts.MapChart()
        self.maps = MapPicker(all_maps())
        self.map_at = -1e9  # when the map was last looked at
        self.level = ""  # the game world, as the server names it
        self.raw = None  # a pcap.RawTap the capture gives every packet to while raw traffic is wanted, see set_raw
        self.c_gg = charts.GGChart()
        self.c_z = charts.LineChart(xfmt)
        self.c_yaw = charts.LineChart(xfmt, sym=10)
        t = dict(self.CHARTS)
        self.grid = ChartGrid({
            "speed": card(t["speed"], self.c_speed),
            "g": card(t["g"], self.c_g, f"{legend_dot(theme.ACCENT)} longitudinal &nbsp; {legend_dot(LAT_COLOR)} lateral"),
            "map": card(t["map"], self.c_map),
            "gg": card(t["gg"], self.c_gg),
            "z": card(t["z"], self.c_z),
            "yaw": card(t["yaw"], self.c_yaw),
        })
        v.addWidget(tiles)
        v.addWidget(self.grid, 1)

    def build_statusbar(self):
        """The bar along the bottom of the window: whether data is coming in, and or, while a race is being
        recorded, that instead (the dot blinking), in one line of text."""
        bar = QFrame()
        bar.setObjectName("statusBar")
        bar.setFixedHeight(theme.CONTROL_HEIGHT + theme.GAP)
        h = QHBoxLayout(bar)
        h.setContentsMargins(theme.GAP, 0, theme.GAP, 0)
        h.setSpacing(theme.GAP)
        self.dot = QLabel()
        self.dot.setFixedSize(10, 10)
        h.addWidget(self.dot)
        self.status = label("", "muted")
        self.status.setTextFormat(Qt.RichText)
        h.addWidget(self.status, 1)
        self.recording = False  # an online race is being recorded (it will be on the Replays page once it ends)
        self.admin_btn = Button(system.ADMIN_BUTTON, "shield-lock")
        self.admin_btn.set_flag("primary", True)
        self.admin_btn.clicked.connect(self.get_rights)
        self.admin_btn.hide()
        h.addWidget(self.admin_btn)
        return bar

    # ----- capture -----

    def get_rights(self):
        """The administrator rights the capture lacks."""
        if system.relaunch_as_admin is None:
            self.start(ask=True)
        elif system.relaunch_as_admin():
            QApplication.quit()

    def start(self, ip=None, ask=False):
        """Capture on ip (a local address), or on the one chosen before; one that no longer exists, or none
        chosen, means the interface that holds the default route. ask: ask for the rights to, if they lack."""
        if ip is not None:
            self.ip = ip
        ip = self.ip if self.ip in local_ips() else default_ip()
        self.stop()
        self.error = None
        self.admin_btn.hide()
        self.source, self.source_desc = LiveSource(ip, ask), ip
        self.source.sample.connect(self.on_sample)
        self.source.rivals.connect(self.rivals)
        self.source.failed.connect(self.on_failed)
        self.source.level.connect(self.on_level)
        self.source.field.connect(self.field)
        self.source.track.connect(self.track)
        self.source.names.connect(self.names)
        self.source.plates.connect(self.plates)
        self.source.player.connect(self.player)
        self.source.standings.connect(self.standings)
        self.source.rank.connect(self.rank)
        self.source.lobby.connect(self.lobby)
        self.source.checkpoints.connect(self.checkpoints)
        self.source.me = self.me
        self.source.tap = self.raw
        self.source.start()
        self.tick()

    def stop(self):
        if self.source:
            self.source.sample.disconnect()
            self.source.rivals.disconnect()
            self.source.level.disconnect()
            self.source.field.disconnect()
            self.source.track.disconnect()
            self.source.names.disconnect()
            self.source.plates.disconnect()
            self.source.player.disconnect()
            self.source.standings.disconnect()
            self.source.rank.disconnect()
            self.source.lobby.disconnect()
            self.source.checkpoints.disconnect()
            self.on_level("")
            self.field.emit([])
            self.track.emit("")
            self.names.emit({})
            self.plates.emit({})
            self.standings.emit(None)
            self.checkpoints.emit(None)
            self.source.stop()
            self.source = None

    def on_failed(self, kind, msg):
        self.error = msg
        self.admin_btn.setVisible(kind == "admin")
        self.tick()

    def on_sample(self, d, wall=None):
        self.last_msg = time.monotonic()
        if d.get("jump"):  # teleported (e.g. into a test drive): start over, so two places aren't joined
            self.clear()
            self.jumped.emit()
        self.in_car = d.get("in_car", True)
        if not self.in_car:  # running and jumping are not telemetry: keep them off the charts
            return
        d["w"] = time.monotonic() if wall is None else wall
        self.live.append(d)
        self.live.drop_older(d["w"], LIVE_KEEP)
        self.last = d
        self.live_max = max(self.live_max, d["speed_kmh"])
        self.dirty = True
        self.driving.emit(d)

    def set_raw(self, on):
        """Keep the last RawTap.SPAN s of raw traffic in memory, for a race's recording to start with, or not
        (and forget what was kept). A capture started again (another network chosen) carries on with it."""
        if on and self.raw is None:
            self.raw = RawTap()
        elif not on:
            self.raw = None
        if self.source:
            self.source.tap = self.raw

    def set_me(self, name):
        """The player's name: the capture leaves it out when matching names to cars it can't find the player's
        own among."""
        self.me = name or ""
        if self.source:
            self.source.me = self.me

    def set_tap(self, writer):
        """Write the raw traffic into writer (a pcap.PcapWriter), the kept seconds first; None: stop."""
        if writer is not None:
            self.set_raw(True)
            self.raw.attach(writer)
        elif self.raw is not None:
            self.raw.detach()

    def on_level(self, level):
        self.level = level
        self.maps.set_level(level)
        self.map_at = -1e9  # look at the map again at the next frame
        self.dirty = True
        self.world.emit(level)
        self.tick()

    def set_units(self):
        """Speeds, heights and distances in the units now chosen (ui/units.py)."""
        for k in ("speed", "max"):
            self.tiles[k].set_unit(units.speed_unit())
        self.tiles["z"].set_unit(units.height_unit())
        self.tiles["odo"].set_unit(units.distance_unit())
        self.dirty = True

    def set_hide_ip(self, on):
        self.hide_ip = on
        self.tick()

    def set_recording(self, on):
        self.recording = on
        self.tick()

    def set_charts(self, keys):
        self.grid.set_order(keys)
        self.shown = set(keys)
        self.dirty = True

    def clear(self):
        self.live.clear()
        self.last = None
        self.live_max = 0.0
        self.maps.reset()  # another place: its map is told again
        self.c_map.set_backdrop(None)
        self.dirty = True

    def tick(self):
        now = time.monotonic()
        ok = now - self.last_msg < 3
        color = (theme.ACCENT if not self.in_car else "#3ad164") if ok else theme.DANGER
        ip = "" if self.hide_ip else self.source_desc
        where = ", ".join(s for s in (ip, self.level.rsplit("/", 1)[-1]) if s)
        where = f" ({where})" if where else ""
        if self.recording:  # in place of the rest, the dot blinking red: on half a second, off half a second
            color = theme.DANGER if int(now * 2) % 2 == 0 else "transparent"
            text = f"Recording race{where}"
        elif ok and not self.in_car:
            text = f"On foot: paused until you get in a car{where}"
        elif ok:
            text = f"In a car, receiving data{where}"
        elif self.error:
            text = self.error
            if self.hide_ip and self.source_desc:
                text = text.replace(self.source_desc, "the chosen network interface")
        else:
            text = "No data: not in a car or no game traffic" + (f" ({ip})" if ip else "")
        self.dot.setStyleSheet(f"background:{color}; border-radius:5px;")
        self.status.setText(html.escape(text))
        self.dirty = True  # the charts' time axis moves even without new data

    # ----- rendering -----

    def render(self):
        if not self.dirty:
            return
        self.dirty = False
        d = self.last
        T = self.tiles
        if d:
            T["speed"].set(units.speed_text(d["speed_kmh"]))
            T["gl"].set(signed(d["g_long"]))
            T["ga"].set(signed(d["g_lat"]))
            T["yaw"].set(f"{d['yaw_rate']:.1f}")
            T["slope"].set(f"{d['slope_deg']:.1f}")
            T["z"].set(f"{units.height(d['z']):.1f}")
            T["hdg"].set(f"{d['heading']:.0f}")
            T["odo"].set(f"{units.distance(d['odo_km'] * 1000):.2f}")
            T["max"].set(units.speed_text(self.live_max))
        else:
            for t in T.values():
                t.set("–")
        now = time.monotonic()
        L = self.live
        i = L.since(now, LIVE_WINDOW)
        col = lambda k: L[k][i:]
        tx = col("w") - now
        xr = (-LIVE_WINDOW, 0)
        shown = self.shown
        if "speed" in shown:
            self.c_speed.set_series([(tx, units.speed(col("speed_kmh")), theme.ACCENT, 2.2)], xr)
        if "g" in shown:
            self.c_g.set_series([(tx, col("g_long"), theme.ACCENT, 1.8), (tx, col("g_lat"), LAT_COLOR, 1.8)], xr)
        if "z" in shown:
            self.c_z.set_series([(tx, units.height(col("z")), Z_COLOR, 1.8)], xr)
        if "yaw" in shown:
            self.c_yaw.set_series([(tx, col("yaw_rate"), YAW_COLOR, 1.8)], xr)
        if "map" in shown:
            if now - self.map_at >= MAP_EVERY:
                self.map_at = now
                j = L.since(now, MAP_WINDOW)
                self.c_map.set_backdrop(self.maps.update(L["x"][j:], L["y"][j:]))
            self.c_map.set_tracks([dict(x=L["x"], y=L["y"], speeds=L["speed_kmh"])],
                                  [(d["x"], d["y"], theme.TEXT)] if d else [])
        if "gg" in shown:
            tail = max(i, len(L) - 150)
            self.c_gg.set_sets([dict(ga=L["g_lat"][tail:], gl=L["g_long"][tail:], color=theme.ACCENT, fade=True)])
