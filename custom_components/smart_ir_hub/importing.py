"""Turn pasted text into keys or a codeset.

Accepted: a single code (Pronto, Broadlink base64 or raw timings), a Flipper
.ir file, a Flipper .sub RAW file (radio, send only), a SmartIR .json file, or an export of this integration.
"""

from __future__ import annotations

import json
import re
from typing import Any, NamedTuple

from . import flipper, irdata, library, protocols

EXPORT_MARK = "smart_ir_hub"


class Imported(NamedTuple):
    """What a text turned out to hold."""

    # Entity platform; None means the keys are only offered as buttons.
    platform: str | None
    codeset: dict[str, Any] | None
    # {key name: Pronto}; a single code has the empty name.
    keys: dict[str, str]


def single_code(text: str) -> str:
    """Return one code as Pronto, or raise irdata.CodeError."""
    text = text.strip()
    if re.fullmatch(r"0000(\s+[0-9a-fA-F]{4})+", text):
        encoding = "Pronto"
    elif re.fullmatch(r"\[?[\s,+-]*\d[\d\s,+-]*\]?", text):
        encoding, text = "Raw", text.strip("[]").replace("+", " ")
    else:
        encoding, text = "Base64", text.removeprefix("b64:")
    timings, carrier = irdata.decode(text, encoding)
    # A real command has a header and some data.
    if len(timings) < 6:
        raise irdata.CodeError("too short to be a code")
    return irdata.to_pronto(timings, carrier)


def _platform(data: dict[str, Any]) -> str:
    """Guess what a SmartIR file describes."""
    if "operationModes" in data:
        return "climate"
    if "speed" in data:
        return "fan"
    commands = data["commands"]
    if {"volumeUp", "sources", "nextChannel"} & set(commands):
        return "media_player"
    if {"brighten", "dim", "night", "colder"} & set(commands):
        return "light"
    return "switch" if {"on", "off"} <= set(commands) else ""


def _json(data: Any) -> Imported:
    if not isinstance(data, dict):
        raise irdata.CodeError("not a code file")
    if data.get(EXPORT_MARK):
        codeset, platform = data.get("codeset"), data.get("platform")
        if codeset and codeset.get("protocol") not in (None, *protocols.PROTOCOLS):
            raise irdata.CodeError("unknown protocol")
        return Imported(platform if codeset else None, codeset, data.get("keys") or {})
    if data.get("commandsEncoding") not in irdata.SUPPORTED_ENCODINGS:
        raise irdata.CodeError("unsupported encoding")
    if not isinstance(data.get("commands"), dict):
        raise irdata.CodeError("no commands")
    if next(library.timings_by_label(data), None) is None:
        raise irdata.CodeError("no usable infrared code")
    platform = _platform(data)
    if platform == "climate":
        missing = {"operationModes", "fanModes", "minTemperature", "maxTemperature"} - set(data)
        if missing:
            raise irdata.CodeError(f"missing {', '.join(missing)}")
    if platform:
        return Imported(platform, data, {})
    keys = {
        "/".join(label): irdata.to_pronto(*irdata.decode(code, data["commandsEncoding"]))
        for label, code in library.walk(data["commands"])
        if isinstance(code, str)
    }
    return Imported(None, None, keys)


def parse(text: str) -> Imported:
    """Recognise the text, or raise irdata.CodeError."""
    text = text.strip()
    if text.startswith("{"):
        try:
            return _json(json.loads(text))
        except (ValueError, KeyError, TypeError, AttributeError) as err:
            raise irdata.CodeError(str(err)) from err
    if "RAW_Data:" in text:
        return Imported(None, None, {"": irdata.sub_file(text)})
    if "name:" in text:
        parsed, _ = flipper.parse(text)
        if not parsed:
            raise irdata.CodeError("no key of this file uses a supported protocol")
        keys = {n: irdata.to_pronto(t, c) for n, (t, c) in parsed.items()}
        return Imported(None, None, keys)
    return Imported(None, None, {"": single_code(text)})
