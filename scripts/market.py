"""Accès aux données de marché (yfinance)."""
import json
import logging
import re
import time
from functools import lru_cache
from pathlib import Path

import pandas as pd
import yfinance as yf

logging.getLogger("yfinance").setLevel(logging.CRITICAL)
DATA = Path(__file__).resolve().parent.parent / "data"
PRICES, WATCHLIST = DATA / "prices", DATA / "watchlist.json"
COLS = ["Open", "High", "Low", "Close", "Volume"]


# Suffixe Yahoo : (indice local, fuseau, heure de clôture, devise). Sans suffixe : États-Unis.
US = ("SPY", "America/New_York", "16:00", "USD")
PLACES = {
    ".PA": ("^FCHI", "Europe/Paris", "17:35", "EUR"),
    ".AS": ("^AEX", "Europe/Amsterdam", "17:35", "EUR"),
    ".DE": ("^GDAXI", "Europe/Berlin", "17:35", "EUR"),
    ".MI": ("FTSEMIB.MI", "Europe/Rome", "17:35", "EUR"),
    ".SW": ("^SSMI", "Europe/Zurich", "17:30", "CHF"),
    ".L": ("^FTSE", "Europe/London", "16:35", "GBp"),
}
INDICES_EUROPE = {"^FCHI": ".PA", "^STOXX50E": ".DE", "^AEX": ".AS", "^GDAXI": ".DE", "^SSMI": ".SW", "^FTSE": ".L"}
_BATCH: dict[str, dict] = {}


def place(ticker: str) -> tuple:
    suffix = INDICES_EUROPE.get(ticker) or next((s for s in PLACES if ticker.endswith(s)), None)
    return PLACES.get(suffix, US)


def is_index(ticker: str) -> bool:
    """Indices, taux et changes : ni force relative, ni template, ni fondamentaux."""
    return ticker.startswith("^") or ticker.endswith("=X")


def benchmarks(ticker: str) -> list[str]:
    """Indice local d'abord (il sert au template), puis indices de comparaison."""
    local = place(ticker)[0]
    return [local, "QQQ", "IWM"] if local == "SPY" else [local, "^STOXX50E"]


def watchlist() -> dict:
    w = json.loads(WATCHLIST.read_text())
    groups = w.get("groupes", {})
    return {"indices": w.get("indices", []), "groupes": groups, "filtre": w.get("filtre", {}),
            "tickers": list(dict.fromkeys(t for g in groups.values() for t in g))}


def preload(tickers: list[str], chunk: int = 50, tries: int = 3) -> list[str]:
    """Télécharge en lots les tickers et leurs benchmarks ; `load` les sert ensuite sans réseau.

    Renvoie les tickers restés sans données après `tries` passages.
    """
    todo = {b for t in tickers if not is_index(t) for b in benchmarks(t)} | set(tickers)
    todo = sorted(todo - _BATCH.keys())
    for attempt in range(tries):
        if not todo:
            break
        if attempt:
            time.sleep(5 * attempt)
        for i in range(0, len(todo), chunk):
            part = todo[i:i + chunk]
            d = yf.download(part, period="2y", auto_adjust=False, group_by="ticker", threads=4, progress=False)
            for t in part:
                if t not in d.columns.get_level_values(0):
                    continue
                df = d[t][COLS].dropna()
                if not df.empty:
                    _BATCH[t] = _batch_entry(t, df)
        todo = [t for t in todo if t not in _BATCH]
    return todo


def _batch_entry(ticker: str, df: pd.DataFrame) -> dict:
    _, tz, close, devise = place(ticker)
    df = df.set_axis(df.index.tz_localize(tz) if df.index.tz is None else df.index.tz_convert(tz))
    now, last = pd.Timestamp.now(tz=tz), float(df["Close"].iloc[-1])
    in_session = df.index[-1].date() == now.date() and now < pd.Timestamp(f"{now.date()} {close}", tz=tz)
    if in_session and len(df) > 1:
        df = df.iloc[:-1]
    return {"df": df, "dernier_prix": last, "horodatage_prix": None, "seance_en_cours": in_session,
            "devise": None if is_index(ticker) else devise, "age_jours": (now.date() - df.index[-1].date()).days,
            "handle": yf.Ticker(ticker)}


def quote_time(ticker: str) -> str | None:
    """Horodatage du dernier cours, absent des téléchargements en lot."""
    try:
        t = yf.Ticker(ticker)
        t.history(period="5d")
        return _stamp((t.history_metadata or {}).get("regularMarketTime"))
    except Exception:
        return None


def by_day(close: pd.Series) -> pd.Series:
    """Index par date simple, pour aligner des places de fuseaux différents."""
    return close.set_axis(close.index.date)


def fx_on(devise: str, compte: str, day: str) -> float:
    """Taux de conversion à la clôture du jour donné (ou de la dernière cotation qui précède)."""
    factor = 1.0
    if devise in ("GBp", "GBX"):
        devise, factor = "GBP", 0.01
    if devise == compte:
        return factor
    c = by_day(load(f"{compte}{devise}=X")["df"]["Close"])
    c = c[[d.isoformat() <= day for d in c.index]]
    if c.empty:
        raise ValueError(f"taux {compte}/{devise} indisponible au {day}")
    return factor / float(c.iloc[-1])


def split_since(handle, day: str) -> str | None:
    """Date du premier split postérieur à `day` : Yahoo ajuste alors tout l'historique, pas le journal."""
    s = handle.splits
    after = [d.date().isoformat() for d in s.index if d.date().isoformat() > day]
    return after[0] if after else None


def _stamp(x) -> str | None:
    """Horodatage Yahoo (epoch ou Timestamp) en ISO 8601 UTC."""
    if x is None:
        return None
    t = pd.Timestamp(x, unit="s", tz="UTC") if isinstance(x, (int, float)) else pd.Timestamp(x)
    return (t.tz_localize("UTC") if t.tz is None else t.tz_convert("UTC")).isoformat(timespec="minutes")


def now_utc() -> str:
    return pd.Timestamp.now(tz="UTC").isoformat(timespec="minutes")


@lru_cache(maxsize=None)
def load(ticker: str) -> dict:
    """Barres journalières terminées + dernier prix.

    Les cours sont ajustés des splits mais pas des dividendes, pour que les
    niveaux correspondent à ceux affichés par un broker. La barre de la séance
    en cours est exclue : son volume et son range partiels fausseraient tout.
    """
    if ticker in _BATCH:
        return _BATCH[ticker]
    if not re.fullmatch(r"[A-Z0-9.^=-]+", ticker):
        raise ValueError(f"ticker invalide : {ticker!r}")
    t = yf.Ticker(ticker)
    df = t.history(period="2y", auto_adjust=False)
    if df.empty or "Close" not in df:
        raise ValueError(f"aucune donnée pour {ticker}")
    df = df[COLS].dropna()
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
        "horodatage_prix": _stamp(meta.get("regularMarketTime")),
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


def fx_quote(devise: str, compte: str) -> dict:
    """Taux de conversion et cotation d'origine.

    `fx` = valeur, en devise du compte, d'une unité de la devise de cotation. La paire est lue dans
    le sens usuel (EURUSD pour un compte en EUR et un titre en USD), puis inversée.
    """
    if not devise:
        raise ValueError("devise de cotation inconnue")
    factor = 1.0
    if devise in ("GBp", "GBX"):  # Londres cote en pence
        devise, factor = "GBP", 0.01
    if devise == compte:
        return {"fx": factor, "paire": None, "cours": None, "horodatage": None}
    t = yf.Ticker(f"{compte}{devise}=X")
    h = t.history(period="5d")
    if h.empty or h["Close"].dropna().empty:
        raise ValueError(f"taux de change {compte}/{devise} indisponible")
    rate = float(h["Close"].dropna().iloc[-1])
    return {"fx": factor / rate, "paire": f"{compte}/{devise}", "cours": round(rate, 4),
            "horodatage": _stamp((t.history_metadata or {}).get("regularMarketTime"))}
