"""Accès aux données de marché (yfinance)."""
import logging
import re
from functools import lru_cache
from pathlib import Path

import pandas as pd
import yfinance as yf

logging.getLogger("yfinance").setLevel(logging.CRITICAL)
PRICES = Path(__file__).resolve().parent.parent / "data" / "prices"


# Benchmark de force relative selon la place de cotation (suffixe Yahoo).
BENCHMARKS = {".PA": "^FCHI", ".DE": "^GDAXI", ".AS": "^AEX", ".L": "^FTSE", ".MI": "FTSEMIB.MI", ".SW": "^SSMI"}


def benchmark(ticker: str) -> str:
    return next((b for s, b in BENCHMARKS.items() if ticker.endswith(s)), "SPY")


def by_day(close: pd.Series) -> pd.Series:
    """Index par date simple, pour aligner des places de fuseaux différents."""
    return close.set_axis(close.index.date)


@lru_cache(maxsize=None)
def load(ticker: str) -> dict:
    """Barres journalières terminées + dernier prix.

    Les cours sont ajustés des splits mais pas des dividendes, pour que les
    niveaux correspondent à ceux affichés par un broker. La barre de la séance
    en cours est exclue : son volume et son range partiels fausseraient tout.
    """
    if not re.fullmatch(r"[A-Z0-9.^=-]+", ticker):
        raise ValueError(f"ticker invalide : {ticker!r}")
    t = yf.Ticker(ticker)
    df = t.history(period="2y", auto_adjust=False)
    if df.empty or "Close" not in df:
        raise ValueError(f"aucune donnée pour {ticker}")
    df = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
    meta = t.history_metadata or {}
    last_price = float(df["Close"].iloc[-1])

    now = pd.Timestamp.now(tz=df.index.tz)
    end = ((meta.get("currentTradingPeriod") or {}).get("regular") or {}).get("end")
    if end is None:
        closed = False  # heure de clôture inconnue : on suppose la barre du jour incomplète
    else:
        end = pd.Timestamp(end, unit="s", tz="UTC") if isinstance(end, (int, float)) else pd.Timestamp(end)
        closed = now >= end
    in_session = df.index[-1].date() == now.date() and not closed
    if in_session:
        df = df.iloc[:-1]
    if df.empty:
        raise ValueError(f"aucune séance terminée pour {ticker}")

    PRICES.mkdir(parents=True, exist_ok=True)
    df.to_csv(PRICES / f"{ticker}.csv")
    return {
        "df": df,
        "dernier_prix": last_price,
        "seance_en_cours": in_session,
        "devise": meta.get("currency"),
        "age_jours": (now.date() - df.index[-1].date()).days,
        "handle": t,
    }


def next_earnings(handle) -> str | None:
    """Prochaine date de résultats selon Yahoo (souvent estimée), sinon None."""
    try:
        dates = (handle.calendar or {}).get("Earnings Date") or []
    except Exception:
        return None
    today = pd.Timestamp.now().date()
    future = sorted(d for d in dates if d >= today)
    return future[0].isoformat() if future else None


def fx_rate(devise: str, compte: str) -> float:
    """Valeur, en devise du compte, d'une unité de la devise de cotation."""
    if not devise:
        raise ValueError("devise de cotation inconnue")
    factor = 1.0
    if devise in ("GBp", "GBX"):  # Londres cote en pence
        devise, factor = "GBP", 0.01
    if devise == compte:
        return factor
    h = yf.Ticker(f"{devise}{compte}=X").history(period="5d")
    if h.empty or h["Close"].dropna().empty:
        raise ValueError(f"taux de change {devise}/{compte} indisponible")
    return factor * float(h["Close"].dropna().iloc[-1])
