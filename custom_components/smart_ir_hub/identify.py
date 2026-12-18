"""Find the codesets that contain what a remote just sent. Blocking.

Decoding the whole library takes far too long on a small computer, so an index
(built by tools/build_index.py) first narrows it down to the codesets that have
a frame of the same length that starts the same way.
"""

from __future__ import annotations

from functools import cache
import json

from . import library
from .matcher import Frame, frames, same

INDEX_FILE = library.CODES_DIR / "index.json"
# Header plus address bits: enough to tell protocols and brands apart.
PREFIX = 24


def prefixes(signals) -> list[list[int]]:
    """The distinct [length, first durations...] of the frames of many codes."""
    found: list[list[int]] = []
    for signal in signals:
        for frame in frames(signal):
            entry = [len(frame), *frame[:PREFIX]]
            if not any(_alike(entry, other) for other in found):
                found.append(entry)
    return found


def _alike(a: list[int], b: list[int]) -> bool:
    return a[0] == b[0] and same(tuple(a[1:]), tuple(b[1:]))


@cache
def _index() -> dict[str, dict[str, list[list[int]]]]:
    return json.loads(INDEX_FILE.read_text(encoding="utf-8"))


def search(platform: str, signal: list[int]) -> list[library.Model]:
    """Return the models of a platform that have a code matching the signal."""
    heard: list[Frame] = frames(signal)
    if not heard:
        return []
    wanted = [[len(f), *f[:PREFIX]] for f in heard]
    index = _index().get(platform, {})
    found = []
    for model in library.models(platform):
        entries = index.get(model.code, [])
        if not any(_alike(w, e) for w in wanted for e in entries):
            continue
        data = library.load(platform, model.code)
        for _, timings in library.timings_by_label(data):
            parts = frames(timings)
            if parts and len(parts) <= len(heard) and all(map(same, heard[-len(parts) :], parts)):
                found.append(model)
                break
    return found
