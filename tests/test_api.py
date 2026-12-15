"""Tests for the AiSEG2 page client."""

from __future__ import annotations

import httpx
import pytest

from custom_components.aiseg2_bridge.api import (
    AiSeg2AuthError,
    AiSeg2Client,
    AiSeg2ConnectionError,
    AiSeg2ParseError,
    Circuit,
    parse_kwh,
)

from .conftest import HOST, FakeAiSeg2


@pytest.mark.parametrize(
    ("text", "expected"),
    [("12.345", 12.345), ("0", 0.0), ("1,234.5", 1234.5), ("１２．５", 12.5), (" 3.25 kWh", 3.25)],
)
def test_parse_kwh(text: str, expected: float) -> None:
    assert parse_kwh(text) == expected


@pytest.mark.parametrize("text", ["", "---", "1000000"])
def test_parse_kwh_rejects(text: str) -> None:
    with pytest.raises(AiSeg2ParseError):
        parse_kwh(text)


@pytest.fixture
async def client(aiseg2: FakeAiSeg2) -> AiSeg2Client:
    session = httpx.AsyncClient()
    yield AiSeg2Client(session, HOST, "aiseg", "secret")
    await session.aclose()


async def test_fetch_totals_reads_each_page_once(client: AiSeg2Client, aiseg2: FakeAiSeg2) -> None:
    totals = await client.fetch_totals()

    assert totals == {"total_use_kwh": 12.345, "buy_kwh": 7.25, "sell_kwh": 3.5, "gen_kwh": 12.0}
    assert sorted(aiseg2.requests) == sorted(
        ["/page/graph/52111", "/page/graph/53111", "/page/graph/54111", "/page/graph/51111"]
    )


async def test_fetch_totals_without_value_is_an_error(client: AiSeg2Client, aiseg2: FakeAiSeg2) -> None:
    # 以前は 0.0 として扱い、統計に偽の落ち込みを作り得た
    aiseg2.totals["buy_kwh"] = None

    with pytest.raises(AiSeg2ParseError):
        await client.fetch_totals()


async def test_fetch_circuit_catalog(client: AiSeg2Client) -> None:
    assert await client.fetch_circuit_catalog() == [Circuit("8", "回路A"), Circuit("9", "回路B")]


async def test_fetch_circuit_kwh(client: AiSeg2Client) -> None:
    assert await client.fetch_circuit_kwh("9") == 0.25


async def test_wrong_password(aiseg2: FakeAiSeg2) -> None:
    async with httpx.AsyncClient() as session:
        client = AiSeg2Client(session, HOST, "aiseg", "wrong")
        with pytest.raises(AiSeg2AuthError):
            await client.fetch_totals()


@pytest.mark.parametrize(
    "failure",
    [500, 302, httpx.ConnectError("refused"), httpx.ReadTimeout("slow")],
)
async def test_connection_errors(client: AiSeg2Client, aiseg2: FakeAiSeg2, failure: int | Exception) -> None:
    aiseg2.fail["/page/graph/52111"] = failure

    with pytest.raises(AiSeg2ConnectionError):
        await client.fetch_totals()


async def test_circuit_names_are_converted_to_halfwidth(client: AiSeg2Client, aiseg2: FakeAiSeg2) -> None:
    # AiSEG2 は回路名を全角の英数字で返す。丸数字やカタカナはそのまま
    aiseg2.circuits = {"8": "Ｗ．Ｉ．Ｃトイレ（2）", "9": "家電用①", "10": "　予備　"}

    names = [circuit.name for circuit in await client.fetch_circuit_catalog()]

    assert names == ["W.I.Cトイレ(2)", "家電用①", "予備"]
