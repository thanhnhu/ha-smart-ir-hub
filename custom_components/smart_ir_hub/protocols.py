"""Air conditioners driven by their protocol instead of a file of recorded codes.

The encoders and decoders come from `infrared_protocols`, which ships with Home
Assistant. A state is (mode, fan[, swing], temperature), in Home Assistant words.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from importlib import import_module
from typing import Any

OFF = ("off",)
# Gap assumed between the pieces of a press that the receiver cut apart.
PIECE_GAP = 20000


@dataclass(frozen=True)
class Protocol:
    """What one protocol can express, and how to build and read it."""

    label: str
    module: str
    modes: tuple[str, ...]
    swings: tuple[str, ...]
    min_temp: int
    max_temp: int
    build: Callable[[Any, str, str, "str | None", int], Any]
    off: Callable[[Any], Any]
    read: Callable[[Any, list[int]], "tuple | None"]
    fans: tuple[str, ...] = ("auto", "low", "medium", "high")

    def library(self) -> Any:
        """The codec module, imported when first used."""
        return import_module(f"infrared_protocols.commands.{self.module}")

    def command(self, state: tuple) -> Any:
        """Build the command of ("off",) or (mode, fan[, swing], temperature)."""
        lib = self.library()
        if state == OFF:
            return self.off(lib)
        mode, fan, swing, temp = state if self.swings else (*state[:2], None, state[2])
        return self.build(lib, mode, fan, swing, int(float(temp)))

    def parse(self, timings: list[int]) -> tuple | None:
        """Return the state a signal holds, as a label path, or None."""
        try:
            found = self.read(self.library(), timings)
        except (ImportError, AttributeError, ValueError, KeyError, IndexError):
            return None
        if found is None or found == OFF:
            return found
        mode, fan, swing, temp = found
        if mode not in self.modes or fan not in self.fans:
            return None
        temp = min(max(int(temp or self.min_temp), self.min_temp), self.max_temp)
        return (mode, fan, *([swing or "off"] if self.swings else []), str(temp))


_MODES = ("cool", "heat", "dry", "auto", "fan_only")
_SWING = ("off", "vertical")


def _mode(member: Any) -> str | None:
    return member.name.lower() if member is not None else None


def _fan(member: Any) -> str:
    name = member.name.lower() if member is not None else "auto"
    return "auto" if name.startswith("auto") else name


# -- Gree -------------------------------------------------------------------
def _gree(lib, mode, fan, swing, temp, power=True):
    return lib.GreeAcCommand(
        power=power,
        mode=lib.GreeAcMode[mode.upper()],
        temperature=temp,
        fan=lib.GreeAcFanSpeed[fan.upper()],
        swing_v=swing == "vertical",
    )


def _gree_read(lib, timings):
    if (c := lib.GreeAcCommand.from_raw_timings(timings)) is None:
        return None
    if not c.power:
        return OFF
    return _mode(c.mode), _fan(c.fan), "vertical" if c.swing_v else "off", c.temperature


# -- Coolix -----------------------------------------------------------------
_COOLIX_OFF = 0xB27BE0


def _coolix(lib, mode, fan, swing, temp):
    speed = None if fan == "auto" else lib.CoolixFanSpeed[fan.upper()]
    return lib.CoolixCommand.climate(
        mode=lib.CoolixMode[mode.upper()], temperature=temp, fan=speed
    )


def _coolix_read(lib, timings):
    if (c := lib.CoolixCommand.from_raw_timings(timings)) is None or (s := c.state) is None:
        return None
    if s.power is False:
        return OFF
    return _mode(s.mode), _fan(s.fan), None, s.temperature


# -- Midea ------------------------------------------------------------------
def _midea(lib, mode, fan, swing, temp, power=True):
    return lib.MideaCommand.climate(
        mode=lib.MideaMode[mode.upper()],
        temperature=temp,
        power=power,
        fan=lib.MideaFanSpeed[fan.upper()],
    )


def _midea_read(lib, timings):
    if (c := lib.MideaCommand.from_raw_timings(timings)) is None or (s := c.state) is None:
        return None
    if s.power is False:
        return OFF
    return _mode(s.mode), _fan(s.fan), None, s.temperature


# -- LG ---------------------------------------------------------------------
def _lg(lib, mode, fan, swing, temp):
    return lib.LgAcCommand(
        mode=lib.LgAcMode[mode.upper()],
        temperature=temp if mode in ("cool", "heat") else None,
        fan=lib.LgAcFanSpeed[fan.upper()],
    )


def _lg_read(lib, timings):
    if (c := lib.LgAcCommand.from_raw_timings(timings)) is None:
        return None
    if c.mode == lib.LgAcMode.OFF:
        return OFF
    return _mode(c.mode), _fan(c.fan), None, c.temperature


# -- Samsung ----------------------------------------------------------------
def _samsung(lib, mode, fan, swing, temp):
    return lib.SamsungAC0292Command(
        hvac_mode=lib.SamsungAC0292HvacMode[mode.upper()],
        target_temperature=temp,
        fan_mode=lib.SamsungACFanMode[fan.upper()],
        swing_mode=lib.SamsungACSwingMode["VERTICAL" if swing == "vertical" else "OFF"],
    )


def _samsung_read(lib, timings):
    if (c := lib.SamsungAC0292Command.from_raw_timings(timings)) is None:
        return None
    if c.hvac_mode == lib.SamsungAC0292HvacMode.OFF:
        return OFF
    swing = "vertical" if _mode(c.swing_mode) == "vertical" else "off"
    return _mode(c.hvac_mode), _fan(c.fan_mode), swing, c.target_temperature


# -- Panasonic --------------------------------------------------------------
def _panasonic(lib, mode, fan, swing, temp, power=True):
    return lib.PanasonicAcCommand(
        mode=lib.PanasonicAcMode[mode.upper()],
        temperature=temp,
        fan=lib.PanasonicAcFanSpeed[fan.upper()],
        power=power,
    )


def _panasonic_read(lib, timings):
    if (c := lib.PanasonicAcCommand.from_raw_timings(timings)) is None:
        return None
    s = c.state
    if s.power is False:
        return OFF
    return _mode(s.mode), _fan(s.fan), None, s.temperature


# -- Fujitsu ----------------------------------------------------------------
_FUJITSU_OFF = 2


def _fujitsu(lib, mode, fan, swing, temp):
    return lib.FujitsuAcCommand(
        temperature=temp,
        power=True,
        mode=lib.FujitsuAcMode[mode.upper()],
        fan=lib.FujitsuAcFanSpeed[fan.upper()],
        swing=lib.FujitsuAcSwing["VERTICAL" if swing == "vertical" else "OFF"],
    )


def _fujitsu_read(lib, timings):
    if (c := lib.FujitsuAcCommand.from_raw_timings(timings)) is None:
        fixed = lib.FujitsuAcFixedCommand.from_raw_timings(timings)
        return OFF if fixed and fixed.code == _FUJITSU_OFF else None
    swing = "vertical" if c.swing.name in ("VERTICAL", "BOTH") else "off"
    return _mode(c.mode), _fan(c.fan), swing, c.temperature


PROTOCOLS: dict[str, Protocol] = {
    "coolix": Protocol(
        "Coolix (Midea, Beko, ...)", "coolix", _MODES, (), 17, 30, _coolix,
        lambda lib: lib.CoolixCommand(first=_COOLIX_OFF, second=_COOLIX_OFF), _coolix_read,
    ),
    "fujitsu": Protocol(
        "Fujitsu", "fujitsu_ac", _MODES, _SWING, 16, 30, _fujitsu,
        lambda lib: lib.FujitsuAcFixedCommand(code=_FUJITSU_OFF), _fujitsu_read,
    ),
    "gree": Protocol(
        "Gree", "gree_ac", _MODES, _SWING, 16, 30, _gree,
        lambda lib: _gree(lib, "cool", "auto", "off", 25, power=False), _gree_read,
    ),
    "lg": Protocol(
        "LG", "lg_ac", ("cool", "heat", "dry", "fan_only"), (), 18, 30, _lg,
        lambda lib: lib.LgAcCommand(mode=lib.LgAcMode.OFF), _lg_read,
    ),
    "midea": Protocol(
        "Midea", "midea", _MODES, (), 17, 30, _midea,
        lambda lib: _midea(lib, "cool", "auto", None, 25, power=False), _midea_read,
    ),
    "panasonic": Protocol(
        "Panasonic", "panasonic_ac", _MODES, (), 16, 30, _panasonic,
        lambda lib: _panasonic(lib, "cool", "auto", None, 25, power=False), _panasonic_read,
    ),
    "samsung": Protocol(
        "Samsung (0292)", "samsung_ac", _MODES, _SWING, 16, 30, _samsung,
        lambda lib: lib.SamsungAC0292Command(hvac_mode=lib.SamsungAC0292HvacMode.OFF),
        _samsung_read,
    ),
}


def recognise(timings: list[int]) -> str | None:
    """Return the protocol that reads this signal, or None."""
    return next((key for key, p in PROTOCOLS.items() if p.parse(timings)), None)


def codeset(key: str) -> dict[str, Any]:
    """The description of a protocol in the shape of a codeset."""
    protocol = PROTOCOLS[key]
    return {
        "protocol": key,
        "manufacturer": protocol.label,
        "commandsEncoding": "Raw",
        "operationModes": list(protocol.modes),
        "fanModes": list(protocol.fans),
        "swingModes": list(protocol.swings),
        "minTemperature": protocol.min_temp,
        "maxTemperature": protocol.max_temp,
        "precision": 1,
        "commands": {},
    }


class Matcher:
    """Same interface as matcher.Matcher, reading states instead of looking them up."""

    def __init__(self, key: str) -> None:
        """Remember the protocol."""
        self._protocol = PROTOCOLS[key]
        self._pieces: list[int] = []
        self._last = 0.0
        self._found: tuple = ()

    def feed(self, timings: list[int], now: float) -> list[tuple]:
        """Return [label] when the signal completes a new state."""
        if now - self._last > 0.5:
            self._pieces, self._found = [], ()
        self._last = now
        piece = list(timings)
        state = self._protocol.parse(piece)
        if state is None and self._pieces:
            gap = [-PIECE_GAP] if self._pieces[-1] > 0 else []
            piece = self._pieces + gap + piece
            state = self._protocol.parse(piece)
        self._pieces = [] if state else piece[-2000:]
        if state is None or state == self._found:
            return []
        self._found = state
        return [state]
