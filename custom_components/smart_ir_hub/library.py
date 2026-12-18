"""The bundled code library (SmartIR file format)."""

from __future__ import annotations

from collections.abc import Iterator
from functools import cache
import json
from pathlib import Path
from typing import Any, NamedTuple

from . import irdata

CODES_DIR = Path(__file__).parent / "codes"
PLATFORMS = ("climate", "fan", "media_player", "light")


class Model(NamedTuple):
    """One entry of the library."""

    code: str
    brand: str
    models: str


@cache
def models(platform: str) -> tuple[Model, ...]:
    """List the usable files of a platform. Blocking: run in an executor."""
    found = []
    for path in (CODES_DIR / platform).glob("*.json"):
        try:
            data = load(platform, path.stem)
        except (OSError, ValueError):
            continue
        if data.get("commandsEncoding") not in irdata.SUPPORTED_ENCODINGS:
            continue
        # Xiaomi "Raw" is a proprietary blob, not a list of timings.
        if data.get("supportedController") == "Xiaomi":
            continue
        # Some files hold radio codes, which an infrared emitter cannot send.
        if next(timings_by_label(data), None) is None:
            continue
        found.append(
            Model(
                path.stem,
                str(data.get("manufacturer", "?")),
                ", ".join(data.get("supportedModels", [])),
            )
        )
    return tuple(sorted(found, key=lambda m: (m.brand.lower(), int(m.code))))


def load(platform: str, code: str) -> dict[str, Any]:
    """Read one codeset. Blocking: run in an executor."""
    path = CODES_DIR / platform / f"{code}.json"
    return json.loads(path.read_text(encoding="utf-8-sig"))


def walk(node: Any, labels: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], Any]]:
    """Yield (path of keys, code) for every code under `commands`."""
    if isinstance(node, dict):
        for key, child in node.items():
            yield from walk(child, (*labels, key))
    elif node:
        yield labels, node


def timings_by_label(data: dict[str, Any]) -> Iterator[tuple[tuple[str, ...], list[int]]]:
    """Yield every decodable code of a codeset, for matching received signals."""
    encoding = data["commandsEncoding"]
    for labels, code in walk(data["commands"]):
        # A list is a sequence of presses; each of them can be heard.
        items = code if isinstance(code, list) and encoding != "Raw" else [code]
        for item in items:
            try:
                yield labels, irdata.decode(item, encoding)[0]
            except irdata.CodeError:
                continue
