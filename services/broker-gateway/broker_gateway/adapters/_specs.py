"""Instrument-master specs for the original ten adapters (column names as each broker publishes them)."""

from __future__ import annotations

from typing import Any

from broker_gateway.masters import MasterRow, MasterSpec, option_from_suffix

#: MCX physical contract sizes (units per lot). Kite quotes MCX quantity in lots and its dump says lot_size = 1, so its
#: rows are corrected from this table (exchange contract specifications).
MCX_LOTS: dict[str, int] = {
    "ALUMINI": 1, "ALUMINIUM": 5, "CARDAMOM": 100, "COPPER": 2500, "COTTON": 25, "COTTONOIL": 5, "CRUDEOIL": 100,
    "CRUDEOILM": 10, "ELECDMBL": 50, "GOLD": 1, "GOLDGUINEA": 8, "GOLDM": 100, "GOLDPETAL": 1, "GOLDTEN": 10, "KAPAS": 4,
    "LEAD": 5, "LEADMINI": 1, "MCXBULLDEX": 30, "MCXMETLDEX": 40, "MENTHAOIL": 360, "NATGASMINI": 250, "NATURALGAS": 1250,
    "NICKEL": 250, "SILVER": 30, "SILVER100": 100, "SILVERM": 5, "SILVERMIC": 1, "STEELREBAR": 5, "ZINC": 5, "ZINCMINI": 1,
}


def _paise_tick(row: MasterRow, rec: dict[str, Any]) -> MasterRow:
    if row.tick_size >= 1 and row.exchange not in ("MCX",):
        row.tick_size = round(row.tick_size / 100, 4)
    return row


# ---------------------------------------------------------------- Zerodha (api.kite.trade/instruments CSV)
def _kite_post(row: MasterRow, rec: dict[str, Any]) -> MasterRow:
    if row.exchange == "MCX":
        und = str(rec.get("name", "")).upper()
        row.lot_size = MCX_LOTS.get(und, row.lot_size)
    return row


KITE_SPEC = MasterSpec(
    token=("instrument_token",), brsymbol=("tradingsymbol",), exchange=("exchange",), underlying=("name",), expiry=("expiry",),
    strike=("strike",), option=("instrument_type",), instrument=("segment",), lot=("lot_size",), tick=("tick_size",), name=("name",),
    underlying_fn=lambda rec, v: str(rec.get("tradingsymbol") if str(rec.get("instrument_type")) == "EQ" else rec.get("name") or ""),
    post=_kite_post,
)

# ---------------------------------------------------------------- Upstox (complete.json.gz)
UPSTOX_SPEC = MasterSpec(
    token=("instrument_key",), brsymbol=("trading_symbol",), exchange=("segment",), underlying=("underlying_symbol", "asset_symbol"),
    expiry=("expiry",), strike=("strike_price",), option=("instrument_type",), instrument=("instrument_type",), lot=("lot_size",),
    tick=("tick_size",), name=("name",),
    underlying_fn=lambda rec, v: str(rec.get("trading_symbol") if str(rec.get("instrument_type")) in ("EQ", "BE") else
                                     rec.get("underlying_symbol") or rec.get("asset_symbol") or ""),
    post=_paise_tick,
)

# ---------------------------------------------------------------- Angel One (OpenAPIScripMaster.json)
ANGEL_SPEC = MasterSpec(
    token=("token",), brsymbol=("symbol",), exchange=("exch_seg",), underlying=("name",), expiry=("expiry",), strike=("strike",),
    instrument=("instrumenttype",), lot=("lotsize",), tick=("tick_size",), name=("name",), strike_scale=0.01, tick_scale=0.01,
    exchange_fn=option_from_suffix(("symbol",), ("exch_seg",)),
)


# ---------------------------------------------------------------- Dhan (api-scrip-master.csv)
def _dhan_exchange(rec: dict[str, Any], vals: dict[str, Any]) -> str | None:
    ex, seg = str(rec.get("SEM_EXM_EXCH_ID", "")).upper(), str(rec.get("SEM_SEGMENT", "")).upper()
    return {("NSE", "E"): "NSE", ("BSE", "E"): "BSE", ("NSE", "D"): "NFO", ("BSE", "D"): "BFO", ("MCX", "M"): "MCX",
            ("NSE", "C"): "CDS", ("NSE", "I"): "NSE_INDEX", ("BSE", "I"): "BSE_INDEX"}.get((ex, seg))


def _dhan_brexchange(rec: dict[str, Any], vals: dict[str, Any]) -> str:
    ex, seg = str(rec.get("SEM_EXM_EXCH_ID", "")).upper(), str(rec.get("SEM_SEGMENT", "")).upper()
    return {"E": f"{ex}_EQ", "D": f"{ex}_FNO", "M": "MCX_COMM", "C": f"{ex}_CURRENCY", "I": "IDX_I"}.get(seg, ex)


DHAN_SPEC = MasterSpec(
    token=("SEM_SMST_SECURITY_ID",), brsymbol=("SEM_TRADING_SYMBOL",), exchange=("SEM_EXM_EXCH_ID",),
    underlying=("SEM_TRADING_SYMBOL",), expiry=("SEM_EXPIRY_DATE",), strike=("SEM_STRIKE_PRICE",), option=("SEM_OPTION_TYPE",),
    instrument=("SEM_INSTRUMENT_NAME",), lot=("SEM_LOT_UNITS",), tick=("SEM_TICK_SIZE",), name=("SM_SYMBOL_NAME",),
    series=("SEM_SERIES",), exchange_fn=_dhan_exchange, brexchange_fn=_dhan_brexchange,
    underlying_fn=lambda rec, v: str(rec.get("SEM_TRADING_SYMBOL", "")).split("-")[0],
    post=_paise_tick,
)

# ---------------------------------------------------------------- Fyers (public sym_details CSVs, no header row)
FYERS_HEADER = ["Fytoken", "Symbol Details", "Exchange Instrument type", "Minimum lot size", "Tick size", "ISIN",
                "Trading Session", "Last update date", "Expiry date", "Symbol ticker", "Exchange", "Segment", "Scrip code",
                "Underlying symbol", "Underlying scrip code", "Strike price", "Option type", "Underlying FyToken"]


def _fyers_exchange(rec: dict[str, Any], vals: dict[str, Any]) -> str | None:
    ex, seg = str(rec.get("Exchange", "")).strip(), str(rec.get("Segment", "")).strip()
    ticker = str(rec.get("Symbol ticker", ""))
    if seg == "10":  # cash
        if not ticker.endswith(("-EQ", "-BE", "-INDEX")):
            return None
        if ticker.endswith("-INDEX"):
            return {"10": "NSE_INDEX", "12": "BSE_INDEX"}.get(ex)
        return {"10": "NSE", "12": "BSE"}.get(ex)
    if seg == "11":
        return {"10": "NFO", "12": "BFO"}.get(ex)
    if seg == "20":
        return "MCX"
    return None


FYERS_SPEC = MasterSpec(
    token=("Fytoken",), brsymbol=("Symbol ticker",), exchange=("Exchange",), underlying=("Underlying symbol",),
    expiry=("Expiry date",), strike=("Strike price",), option=("Option type",), lot=("Minimum lot size",), tick=("Tick size",),
    name=("Symbol Details",), exchange_fn=_fyers_exchange,
    brexchange_fn=lambda rec, v: {"10": "NSE", "12": "BSE", "11": "MCX"}.get(str(rec.get("Exchange", "")).strip(), "NSE"),
)
FYERS_URLS = {f: f"https://public.fyers.in/sym_details/{f}.csv" for f in ("NSE_CM", "NSE_FO", "BSE_CM", "BSE_FO", "MCX_COM")}


# ---------------------------------------------------------------- 5paisa (ScripMaster CSV)
def _fivepaisa_exchange(rec: dict[str, Any], vals: dict[str, Any]) -> str | None:
    ex, t = str(rec.get("Exch", "")).upper(), str(rec.get("ExchType", "")).upper()
    return {("N", "C"): "NSE", ("B", "C"): "BSE", ("N", "D"): "NFO", ("B", "D"): "BFO", ("M", "D"): "MCX",
            ("N", "U"): "CDS"}.get((ex, t))


FIVEPAISA_SPEC = MasterSpec(
    token=("ScripCode",), brsymbol=("Name",), exchange=("Exch",), underlying=("SymbolRoot",), expiry=("Expiry",),
    strike=("StrikeRate",), option=("ScripType",), lot=("LotSize",), tick=("TickSize",), name=("FullName",), series=("Series",),
    exchange_fn=_fivepaisa_exchange,
    brexchange_fn=lambda rec, v: f"{str(rec.get('Exch', '')).upper()}|{str(rec.get('ExchType', '')).upper()}",
)

# ---------------------------------------------------------------- Alice Blue (V2 contract master CSVs)
ALICEBLUE_SPEC = MasterSpec(
    token=("Token",), brsymbol=("Trading Symbol",), exchange=("Exch",), underlying=("Symbol",), expiry=("Expiry Date",),
    strike=("Strike Price",), option=("Option Type",), instrument=("Instrument Type",), lot=("Lot Size",), tick=("Tick Size",),
    name=("Instrument Name",),
)
ALICEBLUE_URLS = {e: f"https://v2api.aliceblueonline.com/restpy/static/contract_master/V2/{e}.csv"
                  for e in ("NSE", "BSE", "NFO", "BFO", "MCX")}
