"""Wait for one press of a remote."""

from __future__ import annotations

import asyncio

from homeassistant.core import HomeAssistant, callback

from . import irdata, receivers
from .matcher import BURST_WINDOW_S, frames

LISTEN_TIMEOUT_S = 30


# Assumed when a radio receiver does not tell the frequency it heard.
DEFAULT_RF_HZ = 433_920_000


async def async_capture_code(hass: HomeAssistant, receiver: str) -> str | None:
    """Return the next press as a code to store, or None if nothing was heard."""
    heard_at: list[int] = []
    if not (signal := await async_capture(hass, receiver, heard_at)):
        return None
    if receivers.is_radio(receiver):
        frequency = heard_at[-1] if heard_at else DEFAULT_RF_HZ
        return f"{irdata.RF_PREFIX}{frequency}:{','.join(map(str, signal))}"
    return irdata.to_pronto(signal)


async def async_capture(
    hass: HomeAssistant, receiver: str, frequencies: list[int] | None = None
) -> list[int] | None:
    """Return the timings of the next press, or None if nothing was heard."""
    queue: asyncio.Queue[list[int]] = asyncio.Queue()

    @callback
    def heard(signal) -> None:
        if frequencies is not None and (found := getattr(signal, "frequency", None)):
            frequencies.append(found)
        queue.put_nowait(list(signal.timings))

    unsubscribe = receivers.subscribe(hass, receiver, heard)
    try:
        async with asyncio.timeout(LISTEN_TIMEOUT_S):
            # Skip noise: a real command has at least one full frame.
            while not frames(signal := await queue.get()):
                pass
        # Collect the other pieces of the same press.
        while True:
            try:
                async with asyncio.timeout(BURST_WINDOW_S):
                    piece = await queue.get()
            except TimeoutError:
                return signal
            if len(signal) + len(piece) > 2000:
                return signal
            if signal[-1] > 0:
                signal.append(-20000)
            signal += piece[1:] if piece and piece[0] < 0 else piece
    except TimeoutError:
        return None
    finally:
        unsubscribe()
