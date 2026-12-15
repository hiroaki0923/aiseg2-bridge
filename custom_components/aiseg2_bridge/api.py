"""Client for the AiSEG2 web interface."""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass

import httpx
from lxml import html

# 今日の積算値 (kWh) のページ
TOTAL_PAGES: dict[str, str] = {
    "total_use_kwh": "/page/graph/52111",
    "buy_kwh": "/page/graph/53111",
    "sell_kwh": "/page/graph/54111",
    "gen_kwh": "/page/graph/51111",
}
CIRCUIT_CATALOG_PAGE = "/page/setting/installation/734"
CIRCUIT_PAGE = "/page/graph/584"

USER_AGENT = "aiseg2/ha-integration"

_NUM = re.compile(r"[0-9]+(?:\.[0-9]+)?")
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

    async def _get(self, path: str) -> html.HtmlElement:
        try:
            response = await self._session.get(
                f"{self._base_url}{path}",
                auth=self._auth,
                timeout=self._timeout,
                headers={"User-Agent": USER_AGENT},
            )
        except httpx.TimeoutException as err:
            raise AiSeg2ConnectionError(f"Timeout reading {path}") from err
        except httpx.HTTPError as err:
            raise AiSeg2ConnectionError(f"Error reading {path}: {err}") from err
        if response.status_code == 401:
            raise AiSeg2AuthError("Authentication failed")
        if not response.is_success:
            raise AiSeg2ConnectionError(f"HTTP {response.status_code} from {path}")
        return html.fromstring(response.content)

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

    async def fetch_circuit_kwh(self, circuit_id: str) -> float:
        """Fetch today's consumption (kWh) of one circuit."""
        query = base64.b64encode(json.dumps({"circuitid": str(circuit_id)}).encode()).decode()
        return await self._get_kwh(f"{CIRCUIT_PAGE}?data={query}")
