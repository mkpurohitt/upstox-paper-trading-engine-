"""Instrument masters: each broker's published format becomes the same canonical symbols."""

from __future__ import annotations

import gzip
import io
import json
import zipfile
from datetime import date, timedelta

import pytest

from broker_gateway.adapters import ADAPTERS
from broker_gateway.masters import INDEX, MasterRow, build_rows, index_code, parse_date, records_from

EXP = date.today() + timedelta(days=40)
EXP_S = EXP.strftime("%d%b%y").upper()
EXP_FUT = f"NFO:NIFTY{EXP_S}FUT"
EXP_CE = f"NFO:NIFTY{EXP_S}26000CE"
EXP_PE = f"NFO:NIFTY{EXP_S}26000PE"


def zipped(name: str, text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, text)
    return buf.getvalue()


def syms(rows: list[MasterRow]) -> dict[str, MasterRow]:
    return {r.symbol: r for r in rows}


def test_dates_and_index_names():
    assert parse_date("2026-12-29") == date(2026, 12, 29)
    assert parse_date("29-DEC-2026") == date(2026, 12, 29) == parse_date("29DEC2026") == parse_date("29Dec26")
    assert parse_date("29122026") == date(2026, 12, 29) == parse_date("20261229") == parse_date("29/DEC/26")
    assert parse_date("/Date(1798516800000+0530)/") == date(2026, 12, 29)
    assert parse_date("1798516800") == date(2026, 12, 29) and parse_date(1798516800000) == date(2026, 12, 29)
    assert parse_date("") is None and parse_date("XX") is None
    assert index_code("Nifty 50") == "NIFTY" and index_code("NIFTY BANK") == "BANKNIFTY" and index_code("India VIX") == "INDIAVIX"


def _adapter(name: str):
    return ADAPTERS[name]({})


def test_noren_master_zip():
    nse = "Exchange,Token,LotSize,Symbol,TradingSymbol,Instrument,TickSize\nNSE,3045,1,SBIN,SBIN-EQ,EQ,5\nNSE,26000,1,Nifty 50,Nifty 50,INDEX,5\n"
    nfo = ("Exchange,Token,LotSize,Symbol,TradingSymbol,Expiry,Instrument,OptionType,StrikePrice,TickSize\n"
           f"NFO,1001,65,NIFTY,NIFTY{EXP.strftime('%d%b%y').upper()}F,{EXP.strftime('%d-%b-%Y').upper()},FUTIDX,XX,0,0.05\n"
           f"NFO,1002,65,NIFTY,NIFTY{EXP.strftime('%d%b%y').upper()}C26000,{EXP.strftime('%d-%b-%Y').upper()},OPTIDX,CE,26000,0.05\n"
           f"NFO,1003,65,NIFTY,OLD,{(date.today() - timedelta(days=3)).strftime('%d-%b-%Y').upper()},OPTIDX,CE,26000,0.05\n")
    a = _adapter("shoonya")
    rows = syms(a.parse_master({"NSE": zipped("NSE_symbols.txt", nse), "NFO": zipped("NFO_symbols.txt", nfo)}))
    assert rows["NSE:SBIN"].brsymbol == "SBIN-EQ" and rows["NSE:SBIN"].tick_size == 0.05
    assert rows["NSE_INDEX:NIFTY"].instrument_type == "IDX"
    assert rows[EXP_FUT].token == "1001" and rows[EXP_FUT].lot_size == 65
    assert rows[EXP_CE].brsymbol.endswith("C26000") and rows[EXP_CE].strike == 26000
    assert len(rows) == 4  # the expired contract is dropped


def test_xts_pipe_master_layouts():
    eq = "NSECM|2885|8|RELIANCE|RELIANCE-EQ|EQ|RELIANCE-EQ|1100100002885|1500|1200|100000|0.1|1|1|RELIANCE|INE002A01018|1|1\n"
    exp = EXP.strftime("%Y-%m-%dT14:30:00")
    fo = (f"NSEFO|35001|2|NIFTY|NIFTY26FUT|FUTIDX|NIFTY-FUTIDX|2|30000|20000|1800|0.05|65|1|26000|NIFTY 50|{exp}|NIFTY FUT|1|1\n"
          f"NSEFO|40001|2|NIFTY|NIFTY26000CE|OPTIDX|NIFTY-OPTIDX|2|900|1|1800|0.05|65|1|26000|NIFTY 50|{exp}|26000|3|NIFTY CE\n"
          f"NSEFO|40002|2|NIFTY|NIFTY26000PE|OPTIDX|NIFTY-OPTIDX|2|900|1|1800|0.05|65|1|26000|NIFTY 50|{exp}|26000|4|NIFTY PE\n")
    rows = syms(_adapter("iifl").parse_master({"NSECM": eq.encode(), "NSEFO": fo.encode()}))
    assert rows["NSE:RELIANCE"].token == "2885" and rows["NSE:RELIANCE"].brexchange == "NSECM"
    assert rows[EXP_FUT].token == "35001" and rows[EXP_CE].token == "40001" and rows[EXP_PE].token == "40002"
    assert rows[EXP_CE].brexchange == "NSEFO"


def test_kite_csv_with_mcx_lots():
    exp = EXP.isoformat()
    csv = ("instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
           "779521,3045,SBIN,STATE BANK OF INDIA,0,,0,0.05,1,EQ,NSE,NSE\n"
           "256265,1001,NIFTY 50,NIFTY 50,0,,0,0,0,EQ,INDICES,NSE\n"
           f"1,2,NIFTY{EXP_S[5:]}26000CE,NIFTY,0,{exp},26000,0.05,65,CE,NFO-OPT,NFO\n"
           f"3,4,CRUDEOIL{EXP_S[5:]}FUT,CRUDEOIL,0,{exp},0,1,1,FUT,MCX-FUT,MCX\n")
    rows = syms(_adapter("zerodha").parse_master({"instruments.csv": csv.encode()}))
    assert rows["NSE:SBIN"].brsymbol == "SBIN" and "NSE_INDEX:NIFTY" in rows
    assert rows[EXP_CE].lot_size == 65
    crude = rows[f"MCX:CRUDEOIL{EXP_S}FUT"]
    assert crude.lot_size == 100  # Kite reports 1 (lots); corrected to the contract size in units


def test_upstox_angel_dhan_formats():
    ms = int((__import__("datetime").datetime.combine(EXP, __import__("datetime").time(14, 30))).timestamp() * 1000)
    up = [{"segment": "NSE_EQ", "instrument_key": "NSE_EQ|INE062A01020", "trading_symbol": "SBIN", "instrument_type": "EQ",
           "lot_size": 1, "tick_size": 5.0, "name": "STATE BANK OF INDIA", "exchange": "NSE"},
          {"segment": "NSE_FO", "instrument_key": "NSE_FO|1002", "trading_symbol": "NIFTY 26000 CE", "instrument_type": "CE",
           "underlying_symbol": "NIFTY", "expiry": ms, "strike_price": 26000.0, "lot_size": 65, "tick_size": 5.0, "exchange": "NSE"}]
    rows = syms(_adapter("upstox").parse_master({"complete.json.gz": gzip.compress(json.dumps(up).encode())}))
    assert rows["NSE:SBIN"].token == "NSE_EQ|INE062A01020" and rows["NSE:SBIN"].tick_size == 0.05
    assert rows[EXP_CE].token == "NSE_FO|1002"

    angel = [{"token": "3045", "symbol": "SBIN-EQ", "name": "SBIN", "expiry": "", "strike": "-1.000000", "lotsize": "1",
              "instrumenttype": "", "exch_seg": "NSE", "tick_size": "5.000000"},
             {"token": "99926000", "symbol": "Nifty 50", "name": "NIFTY", "expiry": "", "strike": "0", "lotsize": "1",
              "instrumenttype": "AMXIDX", "exch_seg": "NSE", "tick_size": "0"},
             {"token": "1002", "symbol": f"NIFTY{EXP.strftime('%d%b%y').upper()}26000CE", "name": "NIFTY",
              "expiry": EXP.strftime("%d%b%Y").upper(), "strike": "2600000.000000", "lotsize": "65", "instrumenttype": "OPTIDX",
              "exch_seg": "NFO", "tick_size": "5.000000"}]
    rows = syms(_adapter("angel").parse_master({"m.json": json.dumps(angel).encode()}))
    assert rows["NSE:SBIN"].token == "3045" and rows["NSE:SBIN"].tick_size == 0.05
    assert rows["NSE_INDEX:NIFTY"].token == "99926000"
    assert rows[EXP_CE].strike == 26000 and rows[EXP_CE].token == "1002"

    dhan = ("SEM_EXM_EXCH_ID,SEM_SEGMENT,SEM_SMST_SECURITY_ID,SEM_INSTRUMENT_NAME,SEM_TRADING_SYMBOL,SEM_LOT_UNITS,SEM_EXPIRY_DATE,"
            "SEM_STRIKE_PRICE,SEM_OPTION_TYPE,SEM_TICK_SIZE,SEM_SERIES,SM_SYMBOL_NAME\n"
            "NSE,E,3045,EQUITY,SBIN,1,,0,XX,5,EQ,STATE BANK\n"
            f"NSE,D,1002,OPTIDX,NIFTY-{EXP.strftime('%b%Y')}-26000-CE,65,{EXP.isoformat()} 14:30:00,26000,CE,5,,NIFTY\n")
    rows = syms(_adapter("dhan").parse_master({"d.csv": dhan.encode()}))
    assert rows["NSE:SBIN"].brexchange == "NSE_EQ" and rows[EXP_CE].brexchange == "NSE_FNO" and rows[EXP_CE].token == "1002"


def test_fyers_fivepaisa_groww_definedge():
    epoch = int(__import__("datetime").datetime.combine(EXP, __import__("datetime").time(15, 30)).timestamp())
    fy = (f"101000000003045,STATE BANK,0,1,0.05,INE062A01020,0915-1530,1,,NSE:SBIN-EQ,10,10,3045,SBIN,3045,-1,XX,\n"
          f"101126000,NIFTY CE,14,65,0.05,,0915-1530,1,{epoch},NSE:NIFTY{EXP_S[5:]}26000CE,10,11,1002,NIFTY,26000,26000,CE,\n")
    rows = syms(_adapter("fyers").parse_master({"NSE": fy.encode()}))
    assert rows["NSE:SBIN"].brsymbol == "NSE:SBIN-EQ" and rows[EXP_CE].token == "101126000"

    fp = ("Exch,ExchType,ScripCode,Name,Expiry,ScripType,StrikeRate,FullName,TickSize,LotSize,SymbolRoot,Series\n"
          "N,C,3045,SBIN,1980-01-01 00:00:00,EQ,0,SBIN,0.05,1,SBIN,EQ\n"
          f"N,D,1002,NIFTY {EXP.strftime('%d %b %Y')} CE 26000.00,{EXP.isoformat()} 14:30:00,CE,26000,NIFTY,0.05,65,NIFTY,\n")
    a = _adapter("fivepaisa")
    rows = syms(a.parse_master({"s.csv": fp.encode()}))
    assert rows["NSE:SBIN"].brexchange == "N|C" and rows[EXP_CE].brexchange == "N|D"

    gw = ("exchange,exchange_token,trading_symbol,groww_symbol,name,instrument_type,segment,series,underlying_symbol,expiry_date,"
          "strike_price,lot_size,tick_size\n"
          "NSE,3045,SBIN,NSE-SBIN,STATE BANK,EQ,CASH,EQ,,,,1,0.05\n"
          f"NSE,1002,NIFTY{EXP_S[5:]}26000CE,X,NIFTY,CE,FNO,,NIFTY,{EXP.isoformat()},26000,65,0.05\n")
    rows = syms(_adapter("groww").parse_master({"i.csv": gw.encode()}))
    assert rows["NSE:SBIN"].brexchange == "NSE|CASH" and rows[EXP_CE].brexchange == "NSE|FNO"

    de = (f"NSE,3045,SBIN,SBIN-EQ,EQ,,5,1,,0,1\nNFO,1002,NIFTY,NIFTY{EXP_S}C26000,OPTIDX,{EXP.strftime('%d%m%Y')},5,65,CE,2600000,1\n")
    rows = syms(_adapter("definedge").parse_master({"allmaster.zip": zipped("allmaster.csv", de)}))
    assert rows["NSE:SBIN"].tick_size == 0.05 and rows[EXP_CE].strike == 26000 and rows[EXP_CE].token == "1002"


def test_index_lookups_both_ways():
    INDEX.put("demo", [MasterRow("NSE:SBIN", "NSE", "SBIN-EQ", "NSE", "3045"),
                       MasterRow(EXP_CE, "NFO", "X26000CE", "NFO", "1002", lot_size=65)])
    assert INDEX.get("demo", "NSE:SBIN").token == "3045"
    assert INDEX.canonical("demo", token="1002") == EXP_CE
    assert INDEX.canonical("demo", brsymbol="sbin-eq", brexchange="NSE") == "NSE:SBIN"
    assert [r.symbol for r in INDEX.search("demo", "SBI")] == ["NSE:SBIN"]
    assert [r.symbol for r in INDEX.search("demo", "nifty 26000 ce")] == [EXP_CE]  # several words, any order/case
    assert [r.symbol for r in INDEX.search("demo", "1002")] == [EXP_CE]  # exact token
    assert INDEX.search("demo", "NIFTY 26000 PE") == [] and INDEX.search("demo", "  ") == []
    INDEX.clear("demo")
    assert INDEX.get("demo", "NSE:SBIN") is None


@pytest.mark.parametrize("name", sorted(n for n, c in ADAPTERS.items() if c.master_spec is not None))
def test_every_master_parser_tolerates_unknown_columns(name):
    a = ADAPTERS[name]({})
    junk = b"foo,bar\n1,2\n"
    try:
        rows = a.parse_master({"junk.csv": junk})
    except Exception as exc:  # parsers may reject garbage, but never with an unhandled crash type
        assert isinstance(exc, (ValueError, KeyError, IndexError, json.JSONDecodeError, UnicodeDecodeError)), exc
        return
    assert rows == []


def test_records_from_detects_formats():
    assert records_from("x.csv", b"a,b\n1,2\n") == [{"a": "1", "b": "2", "_file": "x.csv"}]
    assert records_from("x.json", b'[{"a": 1}]')[0]["a"] == 1
    assert records_from("x.gz", gzip.compress(b"a|b\n1|2\n"))[0]["b"] == "2"
    rows = build_rows(ADAPTERS["shoonya"].master_spec, [{"Token": "", "TradingSymbol": "X"}])
    assert rows == []
