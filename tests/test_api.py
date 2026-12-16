"""Tests for the AiSEG2 page client."""

from __future__ import annotations

from datetime import date

import httpx
import pytest

from custom_components.aiseg2_bridge.api import (
    AiSeg2AuthError,
    AiSeg2Client,
    AiSeg2ConnectionError,
    AiSeg2ParseError,
    Circuit,
    CircuitPower,
    circuit_match_key,
    match_circuit_power,
    parse_kw,
    parse_kwh,
    parse_last_arrival,
    parse_listed_kwh,
    parse_occupied,
    parse_watts,
)

from .conftest import ARRIVAL_HISTORY_PAGE, HOST, FakeAiSeg2, arrival_history_page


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


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (" 0.007kWh", 0.007),
        ("12.5kWh", 12.5),
        ("1,234.5kWh", 1234.5),
        ("１２．５ｋＷｈ", 12.5),
        # 使っていない回路は空欄。1回路ずつのページでは 0.000 と出る
        ("", 0.0),
        ("  ", 0.0),
    ],
)
def test_parse_listed_kwh(text: str, expected: float) -> None:
    assert parse_listed_kwh(text) == expected


@pytest.mark.parametrize("text", ["-", "---kWh", "12W", "abc"])
def test_parse_listed_kwh_unknown(text: str) -> None:
    assert parse_listed_kwh(text) is None


async def test_fetch_circuits_kwh_reads_every_page(client: AiSeg2Client, aiseg2: FakeAiSeg2) -> None:
    """The circuit list shows 10 circuits per page, so 23 circuits take 3 requests instead of 23."""
    aiseg2.circuits = {str(n): f"回路{n}" for n in range(1, 24)}
    aiseg2.circuit_kwh = {str(n): f"{n}.5" for n in range(1, 24)}

    values = await client.fetch_circuits_kwh(date(2026, 1, 9))

    assert values == {str(n): n + 0.5 for n in range(1, 24)}
    assert len(aiseg2.requests) == 3
    assert all(path.startswith("/page/graph/583?data=") for path in aiseg2.requests)
    assert aiseg2.listed_days == ["2026/01/09"] * 3


async def test_fetch_circuits_kwh_unused_and_unreadable(client: AiSeg2Client, aiseg2: FakeAiSeg2) -> None:
    aiseg2.listed_kwh = {"8": "", "9": "-"}

    assert await client.fetch_circuits_kwh(date(2026, 1, 9)) == {"8": 0.0, "9": None}


async def test_fetch_circuits_kwh_without_circuits(client: AiSeg2Client, aiseg2: FakeAiSeg2) -> None:
    aiseg2.listed_kwh = {}

    with pytest.raises(AiSeg2ParseError):
        await client.fetch_circuits_kwh(date(2026, 1, 9))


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


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (" 120W", 120.0),
        ("1850W", 1850.0),
        ("1.2kW", 1200.0),
        ("１２Ｗ", 12.0),
        ("1,234W", 1234.0),
        ("", 0.0),
        (" ", 0.0),
    ],
)
def test_parse_watts(text: str, expected: float) -> None:
    assert parse_watts(text) == expected


@pytest.mark.parametrize("text", ["---", "120", "W"])
def test_parse_watts_unknown(text: str) -> None:
    assert parse_watts(text) is None


@pytest.mark.parametrize(
    ("value", "expected"), [("0.7", 0.7), (1.2, 1.2), ("0", 0.0), ("-", None), ("", None), (None, None)]
)
def test_parse_kw(value: object, expected: float | None) -> None:
    assert parse_kw(value) == expected


def test_parse_kw_rejects_text() -> None:
    with pytest.raises(AiSeg2ParseError):
        parse_kw("abc")


def test_circuit_match_key() -> None:
    """Full-width characters, spaces, line breaks and middle dots do not matter when matching names."""
    assert circuit_match_key("Ｗ．Ｉ．Ｃ（2）") == circuit_match_key("W.I.C(2)")
    assert circuit_match_key("北側の\n回路") == circuit_match_key("北側の回路")
    assert circuit_match_key("回路・南") == circuit_match_key("回路 南")


def test_match_circuit_power() -> None:
    circuits = [Circuit("8", "回路A"), Circuit("9", "予備"), Circuit("10", "予備"), Circuit("11", "回路D")]
    readings = [CircuitPower("回路A", 120.0), CircuitPower("予備", 0.0), CircuitPower("予備", 0.0)]

    assert match_circuit_power(circuits, readings) == {"8": 120.0, "9": 0.0, "10": 0.0, "11": None}

    readings[2] = CircuitPower("予備", 15.0)
    assert match_circuit_power(circuits, readings) == {"8": 120.0, "9": None, "10": None, "11": None}


async def test_fetch_power_flow(client: AiSeg2Client) -> None:
    flow = await client.fetch_power_flow()

    assert (flow.use_kw, flow.gen_kw) == (1.2, 0.5)


async def test_fetch_power_flow_without_values(client: AiSeg2Client, aiseg2: FakeAiSeg2) -> None:
    aiseg2.power_flow = {"other": 1}

    with pytest.raises(AiSeg2ParseError):
        await client.fetch_power_flow()


async def test_fetch_circuit_power_reads_every_page(client: AiSeg2Client, aiseg2: FakeAiSeg2) -> None:
    aiseg2.circuit_power = [(f"回路{n}", f" {n}W") for n in range(1, 24)]

    readings = await client.fetch_circuit_power()

    assert [r.name for r in readings] == [f"回路{n}" for n in range(1, 24)]
    assert readings[22].watts == 23.0
    assert [path for path in aiseg2.requests if "electricflow" in path] == [
        "/page/electricflow/1112",
        "/page/electricflow/1113?id=2",
        "/page/electricflow/1113?id=3",
    ]


async def test_fetch_circuit_power_joins_wrapped_names(client: AiSeg2Client) -> None:
    readings = await client.fetch_circuit_power()

    assert readings == [CircuitPower("回路A", 120.0), CircuitPower("回路B", 0.0)]


async def test_fetch_circuit_power_without_circuits(client: AiSeg2Client, aiseg2: FakeAiSeg2) -> None:
    aiseg2.circuit_power = []

    with pytest.raises(AiSeg2ParseError):
        await client.fetch_circuit_power()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("荷物なし", False),
        (" 荷物 なし ", False),
        ("荷物無し", False),
        ("荷物あり", True),
        ("荷物有り", True),
        ("", None),
        ("通信エラー", None),
    ],
)
def test_parse_occupied(text: str, expected: bool | None) -> None:
    assert parse_occupied(text) is expected


def test_parse_last_arrival_takes_the_latest() -> None:
    from lxml import html

    page = arrival_history_page(["2026/01/09 18:05", "2026/01/10 09:30", "2025/12/31 23:59"])
    latest = parse_last_arrival(html.fromstring(page))

    assert latest is not None
    assert latest.isoformat() == "2026-01-10T09:30:00+09:00"
    assert parse_last_arrival(html.fromstring(arrival_history_page([]))) is None


async def test_errors_do_not_show_the_query(client: AiSeg2Client, aiseg2: FakeAiSeg2) -> None:
    """The arrival history URL carries the box's identification number. Errors must not repeat it."""
    aiseg2.fail[ARRIVAL_HISTORY_PAGE] = 500

    with pytest.raises(AiSeg2ConnectionError) as err:
        await client.fetch_last_arrival(f"{ARRIVAL_HISTORY_PAGE}?nodeIdentNum=0xfe0000000000")

    assert "nodeIdentNum" not in str(err.value)
    assert ARRIVAL_HISTORY_PAGE in str(err.value)
