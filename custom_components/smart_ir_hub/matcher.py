"""Recognise which code of a codeset a received signal is.

Signals are compared frame by frame. A frame ends at any long space, so a
receiver that cuts one button press into several captures (ESPHome's default
10 ms idle does that to air conditioner remotes) still matches once the pieces
are put back in order.
"""

from __future__ import annotations

from collections.abc import Hashable, Iterable

# Spaces longer than this separate frames.
FRAME_GAP_US = 6000
# Shorter runs are header blips or noise and carry no information.
MIN_FRAME_LEN = 8
# Fragments closer together than this belong to the same button press.
BURST_WINDOW_S = 0.4

Frame = tuple[int, ...]


def frames(timings: list[int]) -> list[Frame]:
    """Split timings into frames of absolute durations, without repeats."""
    found: list[Frame] = []
    current: list[int] = []

    def close() -> None:
        # A frame ends on a mark; drop a trailing space.
        if len(current) % 2 == 0:
            del current[-1:]
        if len(current) >= MIN_FRAME_LEN:
            frame = tuple(current)
            if not found or not same(frame, found[-1]):
                found.append(frame)
        current.clear()

    for value in timings:
        if value < 0 and -value > FRAME_GAP_US:
            close()
        elif current or value > 0:
            current.append(abs(value))
    close()
    return found


def same(received: Frame, reference: Frame) -> bool:
    if len(received) != len(reference):
        return False
    return all(
        abs(got - want) <= max(200, want * 0.3)
        for got, want in zip(received, reference)
    )


class Matcher:
    """Match received signals against the known codes of one appliance."""

    def __init__(self, codes: Iterable[tuple[Hashable, list[int]]]) -> None:
        """Index (label, timings) pairs."""
        self._by_tail: dict[int, list[tuple[Hashable, list[Frame]]]] = {}
        for label, timings in codes:
            if parts := frames(timings):
                self._by_tail.setdefault(len(parts[-1]), []).append((label, parts))
        self._heard: list[Frame] = []
        self._last = 0.0

    def feed(self, timings: list[int], now: float) -> list[Hashable]:
        """Add one capture; return the labels of the codes it completes.

        `now` is a monotonic clock in seconds. Several labels come back when the
        file uses the same code for several states.
        """
        if now - self._last > BURST_WINDOW_S:
            self._heard.clear()
        self._last = now
        new = False
        for frame in frames(timings):
            if not self._heard or not same(frame, self._heard[-1]):
                self._heard.append(frame)
                new = True
        del self._heard[:-8]
        # A repeat of the frame just heard is the same press, not a new one.
        if not new:
            return []

        best_length = 0
        labels: list[Hashable] = []
        for label, parts in self._by_tail.get(len(self._heard[-1]), []):
            size = len(parts)
            if size < best_length or size > len(self._heard):
                continue
            if all(map(same, self._heard[-size:], parts)):
                if size > best_length:
                    best_length, labels = size, []
                labels.append(label)
        if labels:
            self._heard.clear()
        return labels
