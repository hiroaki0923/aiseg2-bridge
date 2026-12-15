"""Data update coordinator for AiSEG2."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from functools import partial

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import AiSeg2AuthError, AiSeg2Client, AiSeg2Error, Circuit
from .const import CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)

TOTAL_ATTEMPTS = 3
CIRCUIT_ATTEMPTS = 2
RETRY_DELAY = 2.0

type AiSeg2ConfigEntry = ConfigEntry[AiSeg2Coordinator]


@dataclass
class AiSeg2Data:
    """Today's energy values in kWh."""

    totals: dict[str, float]
    # 回路 ID → kWh。取れなかった回路は含めない (0 を入れると実際の値と区別できない)
    circuits: dict[str, float] = field(default_factory=dict)


async def _with_retry[T](fetch: Callable[[], Awaitable[T]], attempts: int, delay: float) -> T:
    """Retry on connection or parse errors, but never on authentication errors."""
    for attempt in range(1, attempts + 1):
        try:
            return await fetch()
        except AiSeg2AuthError:
            raise
        except AiSeg2Error as err:
            if attempt == attempts:
                raise
            _LOGGER.debug("Attempt %d/%d failed, retrying in %.1fs: %s", attempt, attempts, delay, err)
            await asyncio.sleep(delay)
            delay *= 1.5
    raise AssertionError("unreachable")


class AiSeg2Coordinator(DataUpdateCoordinator[AiSeg2Data]):
    """Polls AiSEG2 for today's totals and per-circuit consumption."""

    config_entry: AiSeg2ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: AiSeg2ConfigEntry, client: AiSeg2Client) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
        )
        self.client = client
        self.circuits: list[Circuit] = []
        self.retry_delay = RETRY_DELAY

    async def _async_setup(self) -> None:
        """Read the circuit list once, before the first update."""
        try:
            self.circuits = await _with_retry(self.client.fetch_circuit_catalog, TOTAL_ATTEMPTS, self.retry_delay)
        except AiSeg2AuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except AiSeg2Error as err:
            raise UpdateFailed(f"Could not read the circuit list: {err}") from err
        if not self.circuits:
            _LOGGER.warning("No circuit list found on AiSEG2; only the totals will be available")

    async def _async_update_data(self) -> AiSeg2Data:
        try:
            totals = await _with_retry(self.client.fetch_totals, TOTAL_ATTEMPTS, self.retry_delay)
        except AiSeg2AuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except AiSeg2Error as err:
            raise UpdateFailed(str(err)) from err

        data = AiSeg2Data(totals=totals)
        for circuit in self.circuits:
            try:
                data.circuits[circuit.id] = await _with_retry(
                    partial(self.client.fetch_circuit_kwh, circuit.id), CIRCUIT_ATTEMPTS, self.retry_delay
                )
            except AiSeg2AuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except AiSeg2Error as err:
                _LOGGER.warning("Skipping circuit %s (%s) this time: %s", circuit.id, circuit.name, err)
        return data
