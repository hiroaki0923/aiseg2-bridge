"""Client for the AiSEG2 web interface."""

from __future__ import annotations

import asyncio
import base64
import json
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime
from math import ceil
from typing import Any
from urllib.parse import urljoin

import httpx
from lxml import html

from .const import JST

# 今日の積算値 (kWh) のページ
TOTAL_PAGES: dict[str, str] = {
    "total_use_kwh": "/page/graph/52111",
    "buy_kwh": "/page/graph/53111",
    "sell_kwh": "/page/graph/54111",
    "gen_kwh": "/page/graph/51111",
}
CIRCUIT_CATALOG_PAGE = "/page/setting/installation/734"
# 1回路の今日の電力量のページ
CIRCUIT_PAGE = "/page/graph/584"
# 回路ごとの電力量の一覧。10回路ずつのページで、続きのページへのリンクが付いている。日付とページ番号は data で渡す
CIRCUIT_LIST_PAGE = "/page/graph/583"
_LIST_PAGE_ID = re.compile(r"/page/graph/583\?id=([0-9]+)")
_LISTED_KWH = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*kWh", re.IGNORECASE)
# 今の電力。トップの「現在の電気」が5秒ごとに呼んでいる JSON
POWER_FLOW_PATH = "/data/electricflow/111/update"
# 回路ごとの今の電力。使用量の多い順に10回路ずつ並ぶ HTML で、続きのページへのリンクが付いている
CIRCUIT_POWER_PAGE = "/page/electricflow/1112"
CIRCUIT_POWER_MORE_PAGE = "/page/electricflow/1113"
_MORE_PAGE_ID = re.compile(r"/page/electricflow/1113\?id=([0-9]+)")
# 機器コントロールの画面。4台ずつのページに分かれ、宅配ボックスもここに出る
DEVICE_PAGE = "/page/devices/device/32"
DEVICES_PER_PAGE = 4
_DEVICE_INIT = re.compile(r"init\(\s*([0-9]+)\s*,")
_ARRIVAL_TIME = re.compile(r"([0-9]{4})/([0-9]{1,2})/([0-9]{1,2})\s+([0-9]{1,2}):([0-9]{2})")

USER_AGENT = "aiseg2/ha-integration"

# AiSEG2 のページは UTF-8 (HTTP ヘッダー、XML 宣言、meta のどれもそう言っている)。
# 宣言のないページでも名前が化けないよう固定する
_HTML_PARSER = html.HTMLParser(encoding="utf-8")
_NUM = re.compile(r"[0-9]+(?:\.[0-9]+)?")
_WATTS = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(k?)W", re.IGNORECASE)
# 1日で 999 MWh を超える値は読み取りの誤りとみなす
_MAX_DAILY_KWH = 999_999
# 全角の英数字・記号 (U+FF01–U+FF5E) と全角スペースを半角にする。丸数字やカタカナはそのまま残す
_FULLWIDTH_TO_ASCII = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)} | {0x3000: 0x20}


class AiSeg2Error(Exception):
    """Base error for AiSEG2 communication."""


class AiSeg2ConnectionError(AiSeg2Error):
    """AiSEG2 could not be reached or returned an HTTP error."""


class AiSeg2AuthError(AiSeg2Error):
    """AiSEG2 rejected the credentials."""


class AiSeg2ParseError(AiSeg2Error):
    """A page did not contain the expected value."""


@dataclass(frozen=True)
class Circuit:
    """A measured circuit."""

    id: str
    name: str


@dataclass(frozen=True)
class PowerFlow:
    """Power now in kW, for the whole house. None when AiSEG2 shows no value."""

    use_kw: float | None
    gen_kw: float | None


@dataclass(frozen=True)
class DeliveryBox:
    """A delivery box as shown on the device page."""

    # 荷物があれば True、なければ False。表示が読めなければ None
    occupied: bool | None
    # 画面の表示そのもの (「荷物なし」など)
    status: str
    # 着荷履歴のページ。URL には機器の識別番号が入るので、ログやエラーには出さない
    history_path: str | None
    # 機器の画面の何ページ目にあったか
    page: int = 1


@dataclass(frozen=True)
class CircuitPower:
    """Power now of one circuit, as shown on the power pages: by name, without the circuit ID."""

    name: str
    watts: float | None


def to_halfwidth(text: str) -> str:
    """Convert full-width ASCII such as "Ｗ．Ｉ．Ｃ（2）" to "W.I.C(2)", keeping other characters."""
    return text.translate(_FULLWIDTH_TO_ASCII)


def parse_kwh(text: str) -> float:
    """Parse an energy value such as "1,234.5" or "１２．３" into kWh."""
    normalized = to_halfwidth(text).replace(",", "")
    match = _NUM.search(normalized)
    if match is None:
        raise AiSeg2ParseError(f"No number in {text!r}")
    value = float(match.group(0))
    if value > _MAX_DAILY_KWH:
        raise AiSeg2ParseError(f"Implausible energy value {value} from {text!r}")
    return value


def parse_listed_kwh(text: str) -> float | None:
    """Parse a circuit's energy on the circuit list page, such as " 0.007kWh".

    AiSEG2 leaves the value empty for a circuit that has used nothing today (its own page shows 0.000),
    so empty is 0 kWh. Anything else that is not an energy value is None.
    """
    normalized = to_halfwidth(text).replace(",", "").strip()
    if not normalized:
        return 0.0
    match = _LISTED_KWH.fullmatch(normalized)
    if match is None:
        return None
    value = float(match.group(1))
    return value if value <= _MAX_DAILY_KWH else None


def parse_kw(value: Any) -> float | None:
    """Parse a power value from the JSON, such as "0.4". AiSEG2 sends "-" or "" when it has none."""
    if value is None:
        return None
    text = to_halfwidth(str(value)).strip()
    if text in ("", "-"):
        return None
    try:
        return float(text)
    except ValueError as err:
        raise AiSeg2ParseError(f"Unexpected power value {value!r}") from err


def parse_watts(text: str) -> float | None:
    """Parse a circuit's power such as " 120W" or "1.2kW".

    AiSEG2 leaves the value empty for a circuit that is not using power, so empty is 0 W.
    Anything else that is not a power value is None.
    """
    normalized = to_halfwidth(text).replace(",", "").strip()
    if not normalized:
        return 0.0
    match = _WATTS.fullmatch(normalized)
    if match is None:
        return None
    value = float(match.group(1))
    return value * 1000 if match.group(2) else value


def parse_occupied(text: str) -> bool | None:
    """Parse the delivery box status: "荷物なし" is empty, "荷物あり" has a parcel, anything else is unknown."""
    normalized = re.sub(r"\s", "", text)
    if any(word in normalized for word in ("なし", "無し")):
        return False
    if any(word in normalized for word in ("あり", "有り")):
        return True
    return None


def parse_last_arrival(root: html.HtmlElement) -> datetime | None:
    """Return the latest time in the arrival history (JST), or None when it is empty."""
    times = [
        datetime(*(int(part) for part in match.groups()), tzinfo=JST)
        for text in root.xpath("//td//text()")
        if (match := _ARRIVAL_TIME.search(text))
    ]
    return max(times, default=None)


def _parse_delivery_box(root: html.HtmlElement) -> DeliveryBox | None:
    markers = root.xpath('//div[@id="deliverybox"]')
    if not markers:
        return None
    panel = markers[0].getparent()
    values = panel.xpath('.//div[contains(concat(" ", normalize-space(@class), " "), " kiki_val ")]')
    links = panel.xpath('.//a[contains(@href, "32e?")]/@href')
    status = values[0].text_content().strip() if values else ""
    return DeliveryBox(
        occupied=parse_occupied(status),
        status=status,
        history_path=urljoin(DEVICE_PAGE, links[0]) if links else None,
    )


def circuit_match_key(name: str) -> str:
    """Normalize a circuit name, so the names on the power pages match those in the circuit list."""
    return re.sub(r"[\s・]", "", unicodedata.normalize("NFKC", name))


def match_circuit_power(circuits: list[Circuit], readings: list[CircuitPower]) -> dict[str, float | None]:
    """Give each circuit its power now, matched by name, since the power pages have no circuit IDs.

    Circuits with the same name (spare circuits, for example) can only be told apart
    when all of them show the same value. Otherwise, and for circuits missing from the pages, the value is None.
    """
    by_name: dict[str, list[float | None]] = defaultdict(list)
    for reading in readings:
        by_name[circuit_match_key(reading.name)].append(reading.watts)
    result: dict[str, float | None] = {}
    for circuit in circuits:
        values = by_name.get(circuit_match_key(circuit.name), [])
        result[circuit.id] = values[0] if values and len(set(values)) == 1 else None
    return result


def _parse_circuit_list_page(root: html.HtmlElement) -> dict[str, float | None]:
    values: dict[str, float | None] = {}
    for stage in root.xpath('//div[starts-with(@id, "stage_")]'):
        ids = stage.xpath('.//div[contains(concat(" ", normalize-space(@class), " "), " c_button ")]/@circuitid')
        kwh = stage.xpath('.//div[contains(concat(" ", normalize-space(@class), " "), " c_value ")]')
        if ids and kwh:
            values[str(ids[0])] = parse_listed_kwh(kwh[0].text_content())
    return values


def _circuit_list_path(day: date, page: int) -> str:
    """The circuit list page for a day, with the query the page's own links send."""
    query = {"day": [day.year, day.month, day.day], "term": day.strftime("%Y/%m/%d"), "termStr": "day", "id": str(page)}
    data = base64.b64encode(json.dumps(query, separators=(",", ":")).encode()).decode()
    return f"{CIRCUIT_LIST_PAGE}?data={data}"


def _device_page_path(page: int) -> str:
    # 2ページ目以降は、画面と同じく page と old_page を付けて読む
    return DEVICE_PAGE if page == 1 else f"{DEVICE_PAGE}?page={page}&old_page={page - 1}&request_by_form=1"


def _parse_circuit_power_page(root: html.HtmlElement) -> list[CircuitPower]:
    readings = []
    for stage in root.xpath('//div[starts-with(@id, "stage_")]'):
        names = stage.xpath('.//div[contains(concat(" ", normalize-space(@class), " "), " c_device ")]')
        values = stage.xpath('.//div[contains(concat(" ", normalize-space(@class), " "), " c_value ")]')
        if names and values:
            # 長い名前は <br /> で折り返されている。text_content() はそれをつないで返す
            readings.append(
                CircuitPower(name=names[0].text_content().strip(), watts=parse_watts(values[0].text_content()))
            )
    return readings


class AiSeg2Client:
    """Reads energy values from AiSEG2 pages using HTTP Digest authentication."""

    def __init__(
        self,
        session: httpx.AsyncClient,
        host: str,
        username: str,
        password: str,
        timeout: float = 10.0,
    ) -> None:
        """Initialize the client with a shared httpx session."""
        self._session = session
        self._base_url = f"http://{host}"
        self._auth = httpx.DigestAuth(username, password)
        self._timeout = timeout
        # 電力量と今の電力は別々に更新されるが、AiSEG2 には一度に1つずつしか問い合わせない
        self._lock = asyncio.Lock()

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        headers = {"User-Agent": USER_AGENT, **kwargs.pop("headers", {})}
        # エラーには ? より前だけを出す。着荷履歴の URL などには機器の識別番号が入る
        page = path.split("?", 1)[0]
        try:
            async with self._lock:
                response = await self._session.request(
                    method,
                    f"{self._base_url}{path}",
                    auth=self._auth,
                    timeout=self._timeout,
                    headers=headers,
                    **kwargs,
                )
        except httpx.TimeoutException as err:
            raise AiSeg2ConnectionError(f"Timeout reading {page}") from err
        except httpx.HTTPError as err:
            raise AiSeg2ConnectionError(f"Error reading {page}: {err}") from err
        if response.status_code == 401:
            raise AiSeg2AuthError("Authentication failed")
        if not response.is_success:
            raise AiSeg2ConnectionError(f"HTTP {response.status_code} from {page}")
        return response

    async def _get(self, path: str) -> html.HtmlElement:
        response = await self._request("GET", path)
        return html.fromstring(response.content, parser=_HTML_PARSER)

    async def _post_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Send a request the way AiSEG2's own pages do: a form with the JSON in "data"."""
        response = await self._request(
            "POST",
            path,
            data={"data": json.dumps(payload)},
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        try:
            data = response.json()
        except ValueError as err:
            raise AiSeg2ParseError(f"{path} did not return JSON") from err
        if not isinstance(data, dict):
            raise AiSeg2ParseError(f"{path} returned {type(data).__name__}, not an object")
        # 別の画面が AiSEG2 を使っているときは、値の代わりに移動先が返る
        try:
            busy = int(data.get("conflict") or 0) > 0
        except (TypeError, ValueError):
            busy = False
        if busy:
            raise AiSeg2ConnectionError(f"AiSEG2 is busy and did not answer {path}")
        return data

    async def _get_kwh(self, path: str) -> float:
        root = await self._get(path)
        values = root.xpath('//span[@id="val_kwh"]/text()')
        if not values:
            raise AiSeg2ParseError(f"No energy value in {path}")
        return parse_kwh(values[0])

    async def fetch_totals(self) -> dict[str, float]:
        """Fetch today's totals (kWh): usage, purchase, sale and generation."""
        return {key: await self._get_kwh(path) for key, path in TOTAL_PAGES.items()}

    async def fetch_circuit_catalog(self) -> list[Circuit]:
        """Fetch the list of measured circuits."""
        root = await self._get(CIRCUIT_CATALOG_PAGE)
        # 回路一覧が見つからないページなら、合計値だけで動けるよう空の一覧を返す
        scripts = root.xpath('//script[contains(text(), "window.onload")]')
        if not scripts:
            return []
        text = scripts[0].text or ""
        start, end = text.find("("), text.rfind(")")
        if start < 0 or end <= start:
            return []
        try:
            data = json.loads(text[start + 1 : end])
        except ValueError as err:
            raise AiSeg2ParseError("Circuit list is not valid JSON") from err
        return [
            Circuit(
                id=str(item.get("strId")),
                name=to_halfwidth(str(item.get("strCircuit") or f"Circuit {item.get('strId')}")).strip(),
            )
            for item in data.get("arrayCircuitNameList", [])
            if item.get("strBtnType") == "1"
        ]

    async def fetch_circuits_kwh(self, day: date) -> dict[str, float | None]:
        """Fetch the consumption (kWh) of every circuit on the circuit list pages for a day, 10 circuits per page.

        The keys are circuit IDs. A value that cannot be read is None.
        """
        root = await self._get(_circuit_list_path(day, 1))
        values = _parse_circuit_list_page(root)
        if not values:
            raise AiSeg2ParseError(f"No circuits in {CIRCUIT_LIST_PAGE}")
        links = {int(m.group(1)) for href in root.xpath("//@href") if (m := _LIST_PAGE_ID.search(href))}
        page_ids = sorted(links - {1})
        for page_id in page_ids:
            values.update(_parse_circuit_list_page(await self._get(_circuit_list_path(day, page_id))))
        return values

    async def fetch_circuit_kwh(self, circuit_id: str) -> float:
        """Fetch today's consumption (kWh) of one circuit."""
        query = base64.b64encode(json.dumps({"circuitid": str(circuit_id)}).encode()).decode()
        return await self._get_kwh(f"{CIRCUIT_PAGE}?data={query}")

    async def fetch_power_flow(self) -> PowerFlow:
        """Fetch the power now (kW) of the whole house: usage and generation."""
        data = await self._post_json(POWER_FLOW_PATH, {})
        if "u_capacity" not in data and "g_capacity" not in data:
            raise AiSeg2ParseError(f"No power values in {POWER_FLOW_PATH}")
        return PowerFlow(use_kw=parse_kw(data.get("u_capacity")), gen_kw=parse_kw(data.get("g_capacity")))

    async def fetch_circuit_power(self) -> list[CircuitPower]:
        """Fetch the power now (W) of every circuit, following the links to the further pages."""
        root = await self._get(CIRCUIT_POWER_PAGE)
        readings = _parse_circuit_power_page(root)
        if not readings:
            raise AiSeg2ParseError(f"No circuits in {CIRCUIT_POWER_PAGE}")
        page_ids = sorted({int(m.group(1)) for href in root.xpath("//@href") if (m := _MORE_PAGE_ID.search(href))})
        for page_id in page_ids:
            readings.extend(_parse_circuit_power_page(await self._get(f"{CIRCUIT_POWER_MORE_PAGE}?id={page_id}")))
        return readings

    async def fetch_delivery_box(self, page: int = 1) -> DeliveryBox | None:
        """Find the delivery box on the device pages. Return None when AiSEG2 has none.

        Give the page where the box was last time, and only that page is read while the box stays there.
        """
        if page > 1:
            try:
                box = _parse_delivery_box(await self._get(_device_page_path(page)))
            except (AiSeg2ConnectionError, AiSeg2ParseError):
                # 機器が減ってそのページがなくなったときなど。1ページ目から探し直す
                box = None
            if box is not None:
                return replace(box, page=page)
        root = await self._get(DEVICE_PAGE)
        if (box := _parse_delivery_box(root)) is not None:
            return box
        scripts = root.xpath('//script[contains(text(), "window.onload")]/text()')
        match = _DEVICE_INIT.search(scripts[0]) if scripts else None
        pages = ceil(int(match.group(1)) / DEVICES_PER_PAGE) if match else 1
        for number in range(2, pages + 1):
            if (box := _parse_delivery_box(await self._get(_device_page_path(number)))) is not None:
                return replace(box, page=number)
        return None

    async def fetch_last_arrival(self, history_path: str) -> datetime | None:
        """Fetch the time the latest parcel arrived, from the delivery box's arrival history."""
        return parse_last_arrival(await self._get(history_path))
