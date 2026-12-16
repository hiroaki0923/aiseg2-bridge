"""Data update coordinator for AiSEG2."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import partial

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import AiSeg2AuthError, AiSeg2Client, AiSeg2Error, Circuit, DeliveryBox, PowerFlow, match_circuit_power
from .const import (
    CONF_POWER_SCAN_INTERVAL,
    CONF_SCAN_INTERVAL,
    DEFAULT_POWER_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

TOTAL_ATTEMPTS = 3
CIRCUIT_ATTEMPTS = 2
POWER_ATTEMPTS = 2
RETRY_DELAY = 2.0
# 着荷履歴は、荷物の有無が変わったとき以外はこの間隔でだけ読み直す
ARRIVAL_HISTORY_INTERVAL = timedelta(minutes=5)

type AiSeg2ConfigEntry = ConfigEntry[AiSeg2RuntimeData]


@dataclass
class AiSeg2Data:
    """Today's energy values in kWh."""

    totals: dict[str, float]
    # 回路 ID → kWh。取れなかった回路は含めない (0 を入れると実際の値と区別できない)
    circuits: dict[str, float] = field(default_factory=dict)


@dataclass
class AiSeg2PowerData:
    """Power now: the whole house in kW and each circuit in W."""

    flow: PowerFlow
    # 回路 ID → W。回路ごとのページで見つからない、または同じ名前の回路と区別できないものは None
    circuits: dict[str, float | None] = field(default_factory=dict)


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


class AiSeg2PowerCoordinator(DataUpdateCoordinator[AiSeg2PowerData]):
    """Polls AiSEG2 for the power now, more often than the energy totals.

    It is separate from the energy coordinator, so a failure here never makes the energy sensors unavailable.
    """

    config_entry: AiSeg2ConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: AiSeg2ConfigEntry, client: AiSeg2Client, circuits: list[Circuit]
    ) -> None:
        """Initialize the coordinator with the circuit list the energy coordinator has read."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} power",
            update_interval=timedelta(seconds=entry.options.get(CONF_POWER_SCAN_INTERVAL, DEFAULT_POWER_SCAN_INTERVAL)),
        )
        self.client = client
        self.circuits = circuits
        self.retry_delay = RETRY_DELAY

    async def _async_update_data(self) -> AiSeg2PowerData:
        try:
            flow = await _with_retry(self.client.fetch_power_flow, POWER_ATTEMPTS, self.retry_delay)
            readings = (
                await _with_retry(self.client.fetch_circuit_power, POWER_ATTEMPTS, self.retry_delay)
                if self.circuits
                else []
            )
        except AiSeg2AuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except AiSeg2Error as err:
            raise UpdateFailed(str(err)) from err
        return AiSeg2PowerData(flow=flow, circuits=match_circuit_power(self.circuits, readings))


@dataclass
class AiSeg2DeliveryBoxData:
    """The delivery box: whether a parcel is in it, and when the latest one arrived."""

    occupied: bool | None
    last_arrival: datetime | None


class AiSeg2DeliveryBoxCoordinator(DataUpdateCoordinator[AiSeg2DeliveryBoxData]):
    """Polls the delivery box on AiSEG2's device page, as often as the power now.

    Only created when AiSEG2 shows a delivery box. A failure here affects only the delivery box entities.
    """

    config_entry: AiSeg2ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: AiSeg2ConfigEntry, client: AiSeg2Client) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} delivery box",
            update_interval=timedelta(seconds=entry.options.get(CONF_POWER_SCAN_INTERVAL, DEFAULT_POWER_SCAN_INTERVAL)),
        )
        self.client = client
        self.retry_delay = RETRY_DELAY
        self._history_read_at: datetime | None = None
        self._unknown_statuses: set[str] = set()

    async def _async_update_data(self) -> AiSeg2DeliveryBoxData:
        try:
            box: DeliveryBox | None = await _with_retry(
                self.client.fetch_delivery_box, POWER_ATTEMPTS, self.retry_delay
            )
        except AiSeg2AuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except AiSeg2Error as err:
            raise UpdateFailed(str(err)) from err
        if box is None:
            raise UpdateFailed("The delivery box is no longer shown on AiSEG2")
        if box.occupied is None and box.status not in self._unknown_statuses:
            # 知らない表示は、報告してもらえるように一度だけ出す
            self._unknown_statuses.add(box.status)
            _LOGGER.warning("Unknown delivery box status on AiSEG2: %r", box.status)

        previous = self.data
        last_arrival = previous.last_arrival if previous else None
        now = dt_util.utcnow()
        changed = previous is None or previous.occupied != box.occupied
        due = self._history_read_at is None or now - self._history_read_at >= ARRIVAL_HISTORY_INTERVAL
        if box.history_path and (changed or due):
            try:
                last_arrival = await self.client.fetch_last_arrival(box.history_path)
                self._history_read_at = now
            except AiSeg2AuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except AiSeg2Error as err:
                # 着荷時刻が読めなくても、荷物の有無は使えるようにする。履歴は次の更新で読み直す
                _LOGGER.debug("Could not read the arrival history: %s", err)
                self._history_read_at = None
        return AiSeg2DeliveryBoxData(occupied=box.occupied, last_arrival=last_arrival)


@dataclass
class AiSeg2RuntimeData:
    """The coordinators of one AiSEG2."""

    energy: AiSeg2Coordinator
    power: AiSeg2PowerCoordinator
    # 宅配ボックスがない AiSEG2 では None
    delivery_box: AiSeg2DeliveryBoxCoordinator | None = None
