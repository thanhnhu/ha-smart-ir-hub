"""Read Flipper Zero .ir files and turn their commands into timings."""

from __future__ import annotations

# (header mark, header space) of the pulse distance protocols.
_NEC_HEADER = (9000, 4500)
_SAMSUNG_HEADER = (4500, 4500)


def _bits(value: int, count: int) -> list[int]:
    """Least significant bit first."""
    return [(value >> i) & 1 for i in range(count)]


def _distance(header: tuple[int, int], bits: list[int]) -> list[int]:
    out = [header[0], -header[1]]
    for bit in bits:
        out += [560, -1690 if bit else -560]
    return [*out, 560, -40000]


def _sirc(command: int, address: int, address_bits: int) -> list[int]:
    frame = [2400, -600]
    for bit in [*_bits(command, 7), *_bits(address, address_bits)]:
        frame += [1200 if bit else 600, -600]
    # Sony receivers want the frame three times, 45 ms apart.
    used = sum(map(abs, frame[:-1]))
    frame[-1] = -max(45000 - used, 10000)
    return frame * 3


def _manchester(levels: list[int], unit: int) -> list[int]:
    """Merge a list of half-bit levels (1 mark, 0 space) into timings."""
    out: list[int] = []
    for level in levels:
        value = unit if level else -unit
        if out and (out[-1] > 0) == (value > 0):
            out[-1] += value
        elif out or value > 0:
            out.append(value)
    if out[-1] > 0:
        out.append(-40000)
    else:
        out[-1] = -40000
    return out


def _rc5(address: int, command: int) -> list[int]:
    bits = [1, 0 if command & 0x40 else 1, 0]
    bits += [(address >> i) & 1 for i in range(4, -1, -1)]
    bits += [(command >> i) & 1 for i in range(5, -1, -1)]
    # RC5: a one is space then mark.
    return _manchester([level for bit in bits for level in ((0, 1) if bit else (1, 0))], 889)


def _rc6(address: int, command: int) -> list[int]:
    # RC6 mode 0: a one is mark then space; the toggle bit is twice as long.
    levels = [1] * 6 + [0] * 2
    for bit in (1, 0, 0, 0):
        levels += [1, 0] if bit else [0, 1]
    levels += [0, 0, 1, 1]
    for byte in (address, command):
        for i in range(7, -1, -1):
            levels += [1, 0] if (byte >> i) & 1 else [0, 1]
    return _manchester(levels, 444)


def encode(protocol: str, address: int, command: int) -> tuple[list[int], int] | None:
    """Return (timings, carrier) of a parsed command, or None if unsupported."""
    low, cmd = address & 0xFF, command & 0xFF
    if protocol == "NEC":
        bits = _bits(low, 8) + _bits(low ^ 0xFF, 8) + _bits(cmd, 8) + _bits(cmd ^ 0xFF, 8)
        return _distance(_NEC_HEADER, bits), 38000
    if protocol == "NECext":
        return _distance(_NEC_HEADER, _bits(address, 16) + _bits(command, 16)), 38000
    if protocol == "Samsung32":
        bits = _bits(low, 8) * 2 + _bits(cmd, 8) + _bits(cmd ^ 0xFF, 8)
        return _distance(_SAMSUNG_HEADER, bits), 38000
    if protocol in ("SIRC", "SIRC15", "SIRC20"):
        size = {"SIRC": 5, "SIRC15": 8, "SIRC20": 13}[protocol]
        return _sirc(command, address, size), 40000
    if protocol in ("RC5", "RC5X"):
        return _rc5(address, command), 36000
    if protocol == "RC6":
        return _rc6(low, cmd), 36000
    return None


def _number(text: str) -> int:
    """'07 00 00 00' is little endian."""
    return int.from_bytes(bytes.fromhex(text), "little")


def parse(text: str) -> tuple[dict[str, tuple[list[int], int]], list[str]]:
    """Return ({name: (timings, carrier)}, names that could not be converted)."""
    records: list[dict[str, str]] = []
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if not sep or line.startswith("#"):
            continue
        key, value = key.strip(), value.strip()
        if key == "name":
            records.append({"name": value})
        elif records:
            records[-1][key] = value

    found: dict[str, tuple[list[int], int]] = {}
    skipped: list[str] = []
    for record in records:
        name = base = record["name"]
        number = 1
        while name in found:
            number += 1
            name = f"{base} {number}"
        try:
            if record.get("type") == "raw":
                data = [int(v) for v in record["data"].split()]
                result = (
                    [v if i % 2 == 0 else -v for i, v in enumerate(data)],
                    int(record.get("frequency", 38000)),
                )
            else:
                result = encode(
                    record["protocol"], _number(record["address"]), _number(record["command"])
                )
        except (KeyError, ValueError):
            result = None
        if result and result[0]:
            found[name] = result
        else:
            skipped.append(name)
    return found, skipped
