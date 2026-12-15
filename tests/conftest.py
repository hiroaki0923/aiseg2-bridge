"""Fixtures: a fake AiSEG2 served through respx."""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass, field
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

TOTAL_PAGES = {
    "/page/graph/52111": "total_use_kwh",
    "/page/graph/53111": "buy_kwh",
    "/page/graph/54111": "sell_kwh",
    "/page/graph/51111": "gen_kwh",
}


def kwh_page(value: str) -> str:
    """Return a graph page like AiSEG2's: the first val_kwh span is the energy, a second one follows."""
    return (
        '<html><body><div><span id="val_kwh">'
        f"{value}"
        '</span></div><div><span id="val_kwh">99</span></div></body></html>'
    )


def catalog_page(circuits: dict[str, str]) -> str:
    """Return the installation page with the circuit list in its window.onload script."""
    items = [{"strLabel": "主幹", "strId": "-", "strCircuit": "主幹", "strBtn": "0", "strBtnType": "-"}]
    items += [
        {"strLabel": "分岐", "strId": cid, "strCircuit": name, "strBtn": "1", "strBtnType": "1"}
        for cid, name in circuits.items()
    ]
    payload = json.dumps({"popupmsg": {"msg1": "<div>(確認)</div>"}, "pageno": 1, "arrayCircuitNameList": items})
    return f'<html><head><script type="text/javascript">window.onload = init({payload});</script></head></html>'


@dataclass
class FakeAiSeg2:
    """State of the fake device. Tests change it to simulate failures."""

    totals: dict[str, str] = field(
        default_factory=lambda: {"total_use_kwh": "12.345", "buy_kwh": "7.25", "sell_kwh": "3.5", "gen_kwh": "12.0"}
    )
    circuits: dict[str, str] = field(default_factory=lambda: {"8": "回路A", "9": "回路B"})
    circuit_kwh: dict[str, str] = field(default_factory=lambda: {"8": "1.5", "9": "0.25"})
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
        self.requests.append(path)
        if path in TOTAL_PAGES:
            value = self.totals.get(TOTAL_PAGES[path])
            return httpx.Response(200, text=kwh_page(value) if value is not None else "<html></html>")
        if path == "/page/setting/installation/734":
            return httpx.Response(200, text=catalog_page(self.circuits))
        if path == "/page/graph/584":
            cid = json.loads(base64.b64decode(request.url.params["data"]))["circuitid"]
            value = self.circuit_kwh.get(cid)
            return httpx.Response(200, text=kwh_page(value) if value is not None else "<html></html>")
        return httpx.Response(404)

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
