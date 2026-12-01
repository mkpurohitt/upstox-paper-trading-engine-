"""Broker adapter registry: every Indian broker with a public trading API (plus generic XTS / Noren hosts)."""

from __future__ import annotations

from broker_gateway.adapters.aliceblue import AliceBlueAdapter
from broker_gateway.adapters.angel import AngelAdapter
from broker_gateway.adapters.arrow import ArrowAdapter
from broker_gateway.adapters.definedge import DefinedgeAdapter
from broker_gateway.adapters.dhan import DhanAdapter, DhanSandboxAdapter
from broker_gateway.adapters.firstock import FirstockAdapter
from broker_gateway.adapters.fivepaisa import FivePaisaAdapter
from broker_gateway.adapters.fyers import FyersAdapter
from broker_gateway.adapters.groww import GrowwAdapter
from broker_gateway.adapters.icici import IciciBreezeAdapter
from broker_gateway.adapters.iiflcapital import IiflCapitalAdapter
from broker_gateway.adapters.indmoney import IndmoneyAdapter
from broker_gateway.adapters.kotak import KotakAdapter
from broker_gateway.adapters.motilal import MotilalAdapter
from broker_gateway.adapters.mstock import MstockAdapter
from broker_gateway.adapters.noren import (
    FlattradeAdapter,
    GenericNorenAdapter,
    ShoonyaAdapter,
    TradeSmartAdapter,
    ZebuAdapter,
)
from broker_gateway.adapters.nubra import NubraAdapter
from broker_gateway.adapters.nuvama import NuvamaAdapter
from broker_gateway.adapters.oapi import HdfcSecuritiesAdapter, HdfcSkyAdapter, PocketfulAdapter
from broker_gateway.adapters.paytm import PaytmAdapter
from broker_gateway.adapters.rupeezy import RupeezyAdapter
from broker_gateway.adapters.sahi import SahiAdapter
from broker_gateway.adapters.samco import SamcoAdapter
from broker_gateway.adapters.tradejini import TradejiniAdapter
from broker_gateway.adapters.upstox import UpstoxAdapter
from broker_gateway.adapters.xts import (
    CompositedgeXtsAdapter,
    FivePaisaXtsAdapter,
    GenericXtsAdapter,
    IbullsXtsAdapter,
    IiflXtsAdapter,
    JainamXtsAdapter,
    RmoneyXtsAdapter,
    WisdomXtsAdapter,
)
from broker_gateway.adapters.zerodha import ZerodhaAdapter
from broker_gateway.base import BrokerAdapter

_ALL: tuple[type[BrokerAdapter], ...] = (
    ZerodhaAdapter, UpstoxAdapter, AngelAdapter, DhanAdapter, FyersAdapter, GrowwAdapter, KotakAdapter, IciciBreezeAdapter,
    FivePaisaAdapter, AliceBlueAdapter, ShoonyaAdapter, FlattradeAdapter, ZebuAdapter, TradeSmartAdapter, FirstockAdapter,
    MotilalAdapter, PaytmAdapter, SamcoAdapter, MstockAdapter, DefinedgeAdapter, TradejiniAdapter, IndmoneyAdapter,
    IiflCapitalAdapter, NuvamaAdapter, HdfcSkyAdapter, HdfcSecuritiesAdapter, PocketfulAdapter, RupeezyAdapter, ArrowAdapter,
    SahiAdapter, NubraAdapter, IiflXtsAdapter, FivePaisaXtsAdapter, IbullsXtsAdapter, WisdomXtsAdapter, CompositedgeXtsAdapter,
    JainamXtsAdapter, RmoneyXtsAdapter, DhanSandboxAdapter, GenericXtsAdapter, GenericNorenAdapter,
)
ADAPTERS: dict[str, type[BrokerAdapter]] = {a.name: a for a in _ALL}


def adapter_class(broker: str) -> type[BrokerAdapter]:
    try:
        return ADAPTERS[broker]
    except KeyError as exc:
        raise KeyError(f"unknown broker {broker!r}") from exc


DEFAULT_STEPS: dict[str, tuple[str, ...]] = {
    "oauth": ("Create an app in {name}'s developer / API portal.",
              "Set the app's redirect (callback) URL to the one shown below, exactly.",
              "Paste the app's API key and secret here and save.",
              "Click Connect and log in on {name}'s page - you come straight back here. Repeat each trading morning."),
    "totp": ("Enable API access for your {name} account and note the API key / vendor code it gives you.",
             "Turn on authenticator-app (TOTP) 2FA at {name} and copy the secret shown under the QR code.",
             "Enter the details here. Connect logs in with a fresh TOTP code - no browser redirect needed."),
    "token": ("Generate an access token in {name}'s web portal.",
              "Paste it here and click Connect. Tokens usually expire daily - paste a fresh one each morning."),
    "api_key": ("Generate an API key and secret in {name}'s developer portal.",
                "Paste them here, save, and click Connect - a one-click login."),
    "otp": ("Enter your {name} API credentials here and save.",
            "Click Send OTP, then type the OTP you receive by SMS / e-mail to finish logging in."),
    "none": ("No credentials needed.",),
}


def setup_steps(a: type[BrokerAdapter]) -> list[str]:
    steps = a.setup_steps or DEFAULT_STEPS.get(a.auth_type, ())
    return [s.format(name=a.display_name.split(" (")[0]) for s in steps]


def catalog() -> list[dict[str, object]]:
    return [
        {"name": a.name, "display_name": a.display_name, "auth_type": a.auth_type, "docs_url": a.docs_url,
         "credential_fields": [f.model_dump() for f in a.credential_fields], "rate_limit_per_sec": a.rate_limit_per_sec,
         "family": a.family, "exchanges": list(a.exchanges), "setup_steps": setup_steps(a), "otp_login": a.otp_login,
         "has_master": a.master_spec is not None, "requires_master": a.requires_master,
         "generic": a.name in ("xts", "noren"), "sandbox": a.name.endswith("_sandbox")}
        for a in ADAPTERS.values()
    ]
