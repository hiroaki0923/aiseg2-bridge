"""Fixtures: a fake AiSEG2 served through respx."""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs
from urllib.request import parse_http_list, parse_keqv_list

import httpx
import pytest
import respx
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.aiseg2_bridge.const import DOMAIN

# RFC 5737 の文書用アドレス
HOST = "192.0.2.10"
NEW_HOST = "192.0.2.20"
ENTRY_DATA = {CONF_HOST: HOST, CONF_USERNAME: "aiseg", CONF_PASSWORD: "secret"}

REALM = "AiSEG2"
NONCE = "dGVzdG5vbmNl"

POWER_FLOW_PATH = "/data/electricflow/111/update"
CIRCUIT_LIST_PAGE = "/page/graph/583"
CIRCUIT_POWER_PAGE = "/page/electricflow/1112"
CIRCUIT_POWER_MORE_PAGE = "/page/electricflow/1113"
DEVICE_PAGE = "/page/devices/device/32"
ARRIVAL_HISTORY_PAGE = "/page/devices/device/32e"

TOTAL_PAGES = {
    "/page/graph/52111": "total_use_kwh",
    "/page/graph/53111": "buy_kwh",
    "/page/graph/54111": "sell_kwh",
    "/page/graph/51111": "gen_kwh",
}


def kwh_page(value: str) -> str:
    """Return a graph page like AiSEG2's: the first val_kwh span is the energy, a second one follows."""
    return (
        f'<html><body><div><span id="val_kwh">{value}</span></div><div><span id="val_kwh">99</span></div></body></html>'
    )


def circuit_list_page(rows: list[tuple[str, str, str]], page_count: int) -> str:
    """Return the circuit list page like AiSEG2's: a stage per circuit (ID, name, value), links to the other pages."""
    links = "".join(
        f'<div class="tab-desc-{n} button hit" href="/page/graph/583?id={n}"></div>' for n in range(2, page_count + 1)
    )
    stages = "".join(
        f'<div id="stage_{i}" class="column c-{i}"><div class="c_bar"></div><div class="c_value">{value}</div>'
        f'<div class="c_button button w124 h53" href="/page/graph/584?id=1" circuitid="{cid}">'
        f'<div class="button_text line2">{name}<br /></div><a class="hit" href="javascript:void(0);">{name}</a></div>'
        '<div></div><div class="c_bar_connect"></div></div>'
        for i, (cid, name, value) in enumerate(rows, 1)
    )
    return f'<html><body><div id="tab-area">{links}</div><div id="main">{stages}</div></body></html>'


def catalog_page(circuits: dict[str, str]) -> str:
    """Return the installation page with the circuit list in its window.onload script."""
    items = [{"strLabel": "主幹", "strId": "-", "strCircuit": "主幹", "strBtn": "0", "strBtnType": "-"}]
    items += [
        {"strLabel": "分岐", "strId": cid, "strCircuit": name, "strBtn": "1", "strBtnType": "1"}
        for cid, name in circuits.items()
    ]
    payload = json.dumps({"popupmsg": {"msg1": "<div>(確認)</div>"}, "pageno": 1, "arrayCircuitNameList": items})
    return f'<html><head><script type="text/javascript">window.onload = init({payload});</script></head></html>'


def power_page(readings: list[tuple[str, str]], page_count: int) -> str:
    """Return a circuit power page like AiSEG2's: one stage per circuit and tabs linking to the other pages."""
    tabs = '<div class="tab-desc-1 button hit" href="/page/electricflow/1112?track="></div>'
    tabs += "".join(
        f'<div class="tab-desc-{n} button hit" href="/page/electricflow/1113?id={n}&track="></div>'
        for n in range(2, page_count + 1)
    )
    stages = "".join(
        f'<div id="stage_{i}" class="column c-{i}"><div class="c_bar"></div><div class="c_value">{value}</div>'
        f'<div class="c_device">{name}</div><div class="c_bar_connect"></div></div>'
        for i, (name, value) in enumerate(readings, 1)
    )
    return f'<html><body><div id="tab-area">{tabs}</div><div id="main">{stages}</div></body></html>'


def device_page(panels: list[str], total: int, page: int) -> str:
    """Return the device page: 4 panels per page, and init() with the total number of panels."""
    body = "".join(f'<div id="panel_{n}" class="panel">{panel}</div>' for n, panel in enumerate(panels, 1))
    script = f"window.onload = init({total}, {page}, {max(page - 1, 1)}, 12345, []);"
    return f'<html><head><script>{script}</script></head><body><div id="main">{body}</div></body></html>'


def other_device_panel(n: int) -> str:
    return (
        f'<div id="aircon"></div><div class="kiki_title"> エアコン{n}</div>'
        '<div class="kiki_val"><div><span>停止中</span></div></div>'
    )


def delivery_box_panel(status: str) -> str:
    """The delivery box panel as AiSEG2 renders it. The history link carries the box's IDs (made up here)."""
    return (
        '<div id="deliverybox"></div><div class="icon on"><div class="icon_img icon_img_takuhai">&nbsp;</div></div>'
        '<div class="kiki_title"> 宅配ボックス</div>'
        f'<div class="kiki_val"><div><span class="color_gray">{status}</span></div></div>'
        '<div class="battery_val"></div>'
        '<div class="kiki_button"><div class="button w154 h46"><div class="button_text">着荷履歴</div>'
        '<a href="32e?page=1&nodeId=100&eoj=0x002901&devType=0x12&nodeIdentNum=0xfe0000000000" class="hit">&nbsp;</a>'
        "</div></div>"
    )


def arrival_history_page(arrivals: list[str]) -> str:
    """The arrival history: numbers and times in two columns, 1-5 on the left and 6-10 on the right."""
    cells = [(n + 1, arrivals[n] if n < len(arrivals) else "") for n in range(10)]
    rows = "".join(
        f'<tr id="row{i + 1}"><th><span>{left[0]}</span></th><td class="border2px"><span>{left[1]}</span></td>'
        f"<th><span>{right[0]}</span></th><td><span>{right[1]}</span></td></tr>"
        for i, (left, right) in enumerate(zip(cells[:5], cells[5:], strict=True))
    )
    return (
        '<html><body><table class="table_object"><tr class="table_title"><th><span>番号</span></th>'
        f"<th><span>日時</span></th><th><span>番号</span></th><th><span>日時</span></th></tr>{rows}</table></body></html>"
    )


@dataclass
class FakeAiSeg2:
    """State of the fake device. Tests change it to simulate failures."""

    totals: dict[str, str] = field(
        default_factory=lambda: {"total_use_kwh": "12.345", "buy_kwh": "7.25", "sell_kwh": "3.5", "gen_kwh": "12.0"}
    )
    circuits: dict[str, str] = field(default_factory=lambda: {"8": "回路A", "9": "回路B"})
    circuit_kwh: dict[str, str] = field(default_factory=lambda: {"8": "1.5", "9": "0.25"})
    # 回路一覧のページ (583) に出す値。None なら circuit_kwh から作る (" 1.5kWh"、0 は空欄、None の回路は出さない)
    listed_kwh: dict[str, str] | None = None
    list_page_size: int = 10
    # 回路一覧のページを頼まれた日
    listed_days: list[str] = field(default_factory=list)
    power_flow: dict[str, Any] = field(
        default_factory=lambda: {"g_capacity": "0.5", "u_capacity": "1.2", "lo_buy_sell": 0, "measReg": 1}
    )
    # 回路ごとの今の電力のページに並ぶ (名前の HTML, 値)。長い名前は <br /> で折り返され、使っていない回路は値が空
    circuit_power: list[tuple[str, str]] = field(default_factory=lambda: [("回路<br />A", " 120W"), ("回路B", "")])
    power_page_size: int = 10
    # 宅配ボックスの表示 ("荷物なし" など)。None なら宅配ボックスはない
    delivery_box: str | None = None
    # 機器のページで宅配ボックスより前に並ぶ機器の数。4台ずつのページに分かれる
    other_devices: int = 3
    # 着荷履歴の日時 (新しい順)
    arrivals: list[str] = field(default_factory=list)
    username: str = "aiseg"
    password: str = "secret"
    # パス → 返すステータスコード / 例外
    fail: dict[str, int | Exception] = field(default_factory=dict)
    # 認証を通ったリクエストのパス
    requests: list[str] = field(default_factory=list)

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path in self.fail:
            failure = self.fail[path]
            if isinstance(failure, Exception):
                raise failure
            return httpx.Response(failure)
        if not self._authorized(request):
            challenge = f'Digest realm="{REALM}", nonce="{NONCE}", qop="auth", algorithm=MD5'
            return httpx.Response(401, headers={"WWW-Authenticate": challenge})
        self.requests.append(path if not request.url.query else f"{path}?{request.url.query.decode()}")
        if path in TOTAL_PAGES:
            value = self.totals.get(TOTAL_PAGES[path])
            return httpx.Response(200, text=kwh_page(value) if value is not None else "<html></html>")
        if path == "/page/setting/installation/734":
            return httpx.Response(200, text=catalog_page(self.circuits))
        if path == "/page/graph/584":
            cid = json.loads(base64.b64decode(request.url.params["data"]))["circuitid"]
            value = self.circuit_kwh.get(cid)
            return httpx.Response(200, text=kwh_page(value) if value is not None else "<html></html>")
        if path == CIRCUIT_LIST_PAGE:
            return self._circuit_list(request)
        if path == POWER_FLOW_PATH and request.method == "POST":
            # AiSEG2 の画面と同じく、フォームの data に JSON を入れて送ってくること
            form = parse_qs(request.content.decode())
            if json.loads(form["data"][0]) != {} or request.headers.get("X-Requested-With") != "XMLHttpRequest":
                return httpx.Response(400)
            return httpx.Response(200, json=self.power_flow)
        if path in (CIRCUIT_POWER_PAGE, CIRCUIT_POWER_MORE_PAGE):
            size = self.power_page_size
            pages = [self.circuit_power[i : i + size] for i in range(0, len(self.circuit_power), size)] or [[]]
            number = int(request.url.params.get("id", "1")) if path == CIRCUIT_POWER_MORE_PAGE else 1
            if not 1 <= number <= len(pages):
                return httpx.Response(302, headers={"Location": "/page/top"})
            return httpx.Response(200, text=power_page(pages[number - 1], len(pages)))
        if path == DEVICE_PAGE:
            panels = [other_device_panel(n) for n in range(1, self.other_devices + 1)]
            if self.delivery_box is not None:
                panels.append(delivery_box_panel(self.delivery_box))
            if "page" in request.url.params and request.url.params.get("request_by_form") != "1":
                return httpx.Response(400)
            page = int(request.url.params.get("page", "1"))
            shown = panels[(page - 1) * 4 : page * 4]
            return httpx.Response(200, text=device_page(shown, len(panels), page))
        if path == ARRIVAL_HISTORY_PAGE:
            if "nodeIdentNum" not in request.url.params:
                return httpx.Response(400)
            return httpx.Response(200, text=arrival_history_page(self.arrivals))
        return httpx.Response(404)

    def _circuit_list(self, request: httpx.Request) -> httpx.Response:
        """Like AiSEG2: the day and the page number go in data, and without them the page fails."""
        try:
            query = json.loads(base64.b64decode(request.url.params["data"]))
            year, month, day = query["day"]
            assert query["term"] == f"{year:04d}/{month:02d}/{day:02d}"
            assert query["termStr"] == "day"
            number = int(query["id"])
        except (KeyError, ValueError, TypeError, AssertionError):
            return httpx.Response(500)
        self.listed_days.append(query["term"])
        if self.listed_kwh is not None:
            listed = self.listed_kwh
        else:
            listed = {
                cid: "" if float(value) == 0 else f" {value}kWh"
                for cid, value in self.circuit_kwh.items()
                if value is not None
            }
        rows = [(cid, name, listed[cid]) for cid, name in self.circuits.items() if cid in listed]
        size = self.list_page_size
        pages = [rows[i : i + size] for i in range(0, len(rows), size)] or [[]]
        # 最後より先のページを頼むと、最後のページが返る
        return httpx.Response(200, text=circuit_list_page(pages[min(number, len(pages)) - 1], len(pages)))

    def _authorized(self, request: httpx.Request) -> bool:
        """Check an RFC 7616 Digest (MD5, qop=auth) Authorization header."""
        header = request.headers.get("Authorization", "")
        if not header.startswith("Digest "):
            return False
        params = parse_keqv_list(parse_http_list(header.removeprefix("Digest ")))

        def md5(text: str) -> str:
            return hashlib.md5(text.encode()).hexdigest()

        ha1 = md5(f"{params['username']}:{REALM}:{self.password}")
        ha2 = md5(f"{request.method}:{params['uri']}")
        expected = md5(f"{ha1}:{params['nonce']}:{params['nc']}:{params['cnonce']}:{params['qop']}:{ha2}")
        return params["username"] == self.username and params["response"] == expected


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load the integration from custom_components."""


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not sleep between retries."""
    monkeypatch.setattr("custom_components.aiseg2_bridge.coordinator.RETRY_DELAY", 0)


@pytest.fixture
def aiseg2() -> Iterator[FakeAiSeg2]:
    """Serve a fake AiSEG2 at HOST and NEW_HOST."""
    fake = FakeAiSeg2()
    with respx.mock(assert_all_called=False) as mock:
        mock.route(host=HOST).mock(side_effect=fake.handle)
        mock.route(host=NEW_HOST).mock(side_effect=fake.handle)
        yield fake


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """A current (version 2) config entry."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=f"AiSEG2 ({HOST})",
        data=ENTRY_DATA,
        version=2,
        minor_version=1,
        entry_id="01TESTENTRY",
    )
