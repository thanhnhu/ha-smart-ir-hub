"""Turn the codes found in SmartIR-style files into raw IR timings.

Timings are signed microseconds: positive is a mark, negative is a space.
"""

from __future__ import annotations

import base64
import binascii
import json

DEFAULT_MODULATION = 38000
SUPPORTED_ENCODINGS = ("Base64", "Pronto", "Raw")


class CodeError(ValueError):
    """A code cannot be turned into timings."""


def decode(code: str | list, encoding: str) -> tuple[list[int], int]:
    """Return (timings, carrier frequency in Hz) for one code."""
    if isinstance(code, str) and code.startswith(RF_PREFIX):
        frequency, values = code.removeprefix(RF_PREFIX).split(":")
        return [int(v) for v in values.split(",")], int(frequency)
    try:
        if encoding == "Base64":
            timings, modulation = _broadlink(code), DEFAULT_MODULATION
        elif encoding == "Pronto":
            timings, modulation = _pronto(code)
        elif encoding == "Raw":
            timings, modulation = _raw(code), DEFAULT_MODULATION
        else:
            raise CodeError(f"unsupported encoding: {encoding}")
    except (ValueError, TypeError, IndexError, binascii.Error) as err:
        raise CodeError(f"bad {encoding} code: {err}") from err
    if not timings:
        raise CodeError("code holds no timings")
    return timings, modulation


def _signed(durations: list[int]) -> list[int]:
    return [d if i % 2 == 0 else -d for i, d in enumerate(durations)]


def _broadlink(code: str) -> list[int]:
    # Some files drop the padding; extra padding is ignored.
    data = base64.b64decode(code + "==")
    if data[0] != 0x26:
        raise CodeError("not a Broadlink infrared packet")
    end = 4 + int.from_bytes(data[2:4], "little")
    durations: list[int] = []
    i = 4
    while i < min(end, len(data)):
        value = data[i]
        i += 1
        if value == 0:
            value = int.from_bytes(data[i : i + 2], "big")
            i += 2
        # A Broadlink tick is 8192/269 microseconds.
        durations.append(round(value * 8192 / 269))
    # Byte 1 is the number of extra repeats.
    return _signed(durations) * (data[1] + 1)


def _pronto(code: str) -> tuple[list[int], int]:
    words = [int(word, 16) for word in code.split()]
    if words[0] != 0 or words[1] == 0:
        raise CodeError("only learned (0000) Pronto codes are supported")
    period = words[1] * 0.241246
    once, repeat = words[2] * 2, words[3] * 2
    body = words[4 : 4 + once] if once else words[4 : 4 + repeat]
    return _signed([round(w * period) for w in body]), round(1_000_000 / period)


def _raw(code: str | list) -> list[int]:
    if isinstance(code, str):
        text = code.strip()
        code = json.loads(text) if text.startswith("[") else text.replace(",", " ").split()
    return _signed([abs(int(value)) for value in code])


RF_PREFIX = "rf:"


def sub_file(text: str) -> str:
    """Turn a Flipper .sub RAW file into an "rf:<hertz>:<timings>" code."""
    fields: dict[str, list[str]] = {}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields.setdefault(key.strip(), []).append(value.strip())
    try:
        frequency = int(fields["Frequency"][0])
        timings = [int(v) for line in fields["RAW_Data"] for v in line.split()]
    except (KeyError, ValueError, IndexError) as err:
        raise CodeError(f"not a RAW .sub file: {err}") from err
    if not timings or not 1_000_000 <= frequency <= 1_000_000_000:
        raise CodeError("no usable RF signal")
    return f"{RF_PREFIX}{frequency}:{','.join(map(str, timings[:4000]))}"


def to_broadlink(timings: list[int]) -> str:
    """Encode timings as the base64 packet of a Broadlink blaster."""
    body = bytearray()
    for value in timings:
        ticks = max(1, round(abs(value) * 269 / 8192))
        if ticks > 255:
            body += b"\x00" + min(ticks, 0xFFFF).to_bytes(2, "big")
        else:
            body.append(ticks)
    packet = b"\x26\x00" + len(body).to_bytes(2, "little") + bytes(body)
    return base64.b64encode(packet).decode()


def to_tuya(timings: list[int]) -> str:
    """Encode timings for a Tuya/Moes IR blaster (Zigbee2MQTT).

    The device expects FastLZ-compressed little-endian 16 bit durations; a
    stream made only of literal blocks is valid FastLZ.
    """
    raw = b"".join(min(abs(v), 0xFFFF).to_bytes(2, "little") for v in timings)
    packed = bytearray()
    for start in range(0, len(raw), 32):
        block = raw[start : start + 32]
        packed += bytes([len(block) - 1]) + block
    return base64.b64encode(bytes(packed)).decode()


def to_pronto(timings: list[int], modulation: int = DEFAULT_MODULATION) -> str:
    """Store captured or converted timings as learned (0000) Pronto text."""
    frequency = round(1_000_000 / (modulation * 0.241246))
    period = frequency * 0.241246
    words = [max(1, min(0xFFFF, round(abs(v) / period))) for v in timings]
    # Pronto holds mark and space pairs.
    if len(words) % 2:
        words.append(round(40000 / period))
    head = [0, frequency, len(words) // 2, 0]
    return " ".join(f"{w:04X}" for w in (*head, *words))
