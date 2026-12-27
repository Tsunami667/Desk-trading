"""Indicateurs techniques et quantitatifs, en JSON (chiffres factuels uniquement).

  python3 scripts/indicators.py AAPL MC.PA
  python3 scripts/indicators.py --watchlist

Les horizons sont en séances : 1M = 21, 3M = 63, 6M = 126, 12M / 52 semaines = 252.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import market

WATCHLIST = Path(__file__).resolve().parent.parent / "data" / "watchlist.json"


def sma(close: pd.Series, n: int) -> pd.Series:
    return close.rolling(n).mean()


def _wilder(s: pd.Series, n: int) -> pd.Series:
    """Lissage de Wilder, amorcé par la moyenne simple des n premières valeurs."""
    v = s.dropna()
    out = pd.Series(np.nan, index=s.index)
    if len(v) < n:
        return out
    seeded = pd.concat([pd.Series([v.iloc[:n].mean()], index=[v.index[n - 1]]), v.iloc[n:]])
    out.loc[seeded.index] = seeded.ewm(alpha=1 / n, adjust=False).mean()
    return out


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    delta = close.diff()
    gain = _wilder(delta.clip(lower=0), n)
    loss = _wilder(-delta.clip(upper=0), n)
    total = gain + loss
    # Cours parfaitement plat : 50 par convention.
    return (100 * gain / total.where(total != 0)).where(total != 0, 50).where(total.notna())


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    prev = df["Close"].shift()
    tr = pd.concat(
        [df["High"] - df["Low"], (df["High"] - prev).abs(), (df["Low"] - prev).abs()], axis=1
    ).max(axis=1)
    return _wilder(tr.where(prev.notna()), n)


def relative_volume(volume: pd.Series, n: int = 20) -> pd.Series:
    """Volume / MM20(Volume), séance courante incluse dans la moyenne."""
    mean = sma(volume, n)
    return volume / mean.where(mean > 0)


def macd_histogram(close: pd.Series, fast=12, slow=26, signal=9) -> pd.Series:
    ema = lambda x, n: x.ewm(span=n, adjust=False).mean()
    line = ema(close, fast) - ema(close, slow)
    return line - ema(line, signal)


def bollinger_width(close: pd.Series, n: int = 20, k: float = 2) -> pd.Series:
    """(bande haute - bande basse) / MM20, en %."""
    return 2 * k * close.rolling(n).std(ddof=0) / sma(close, n) * 100


def mansfield(close: pd.Series, bench: pd.Series, n: int = 252) -> float | None:
    """(ratio ticker/benchmark) / MM52sem(ratio) - 1, x 100. Positif = surperformance."""
    j = pd.concat([close, bench], axis=1, join="inner").dropna()
    ratio = j.iloc[:, 0] / j.iloc[:, 1]
    return float((ratio.iloc[-1] / ratio.tail(n).mean() - 1) * 100) if len(ratio) >= n else None


def performance(close: pd.Series, n: int) -> float | None:
    return float(close.iloc[-1] / close.iloc[-1 - n] - 1) if len(close) > n else None


def relative_strength(close: pd.Series, bench: pd.Series, n: int) -> float | None:
    """(1 + perf ticker) / (1 + perf benchmark) sur n séances communes ; > 1 = surperformance.

    On divise les facteurs de performance et non les pourcentages bruts : -10 % / -5 %
    donnerait 2, soit une fausse surperformance.
    """
    j = pd.concat([close, bench], axis=1, join="inner").dropna()
    a, b = performance(j.iloc[:, 0], n), performance(j.iloc[:, 1], n)
    return None if a is None else (1 + a) / (1 + b)


def trend_template(df: pd.DataFrame, rs_mansfield: float | None) -> dict:
    """Les 8 critères de tendance (Minervini / Stage 2 de Weinstein)."""
    c = df["Close"]
    if len(c) < 252 or rs_mansfield is None:
        return {"conforme": False, "score": None, "criteres": {}, "note": "moins de 252 séances d'historique"}
    p = c.iloc[-1]
    m50, m150, m200 = (sma(c, n) for n in (50, 150, 200))
    hi, lo = df["High"].tail(252).max(), df["Low"].tail(252).min()
    k = {
        "prix_sup_mm50": p > m50.iloc[-1],
        "prix_sup_mm150": p > m150.iloc[-1],
        "prix_sup_mm200": p > m200.iloc[-1],
        "mm150_sup_mm200": m150.iloc[-1] > m200.iloc[-1],
        "pente_mm200_positive_1m": m200.iloc[-1] > m200.iloc[-22],
        "distance_plus_haut_52s_max_25pct": p >= 0.75 * hi,
        "distance_plus_bas_52s_min_30pct": p >= 1.30 * lo,
        "force_relative_positive": rs_mansfield > 0,
    }
    k = {n: bool(v) for n, v in k.items()}
    return {"conforme": all(k.values()), "score": f"{sum(k.values())}/{len(k)}", "criteres": k,
            # Hors score : alignement MM50 > MM200, en complément des 8 critères.
            "mm50_sup_mm200": bool(m50.iloc[-1] > m200.iloc[-1])}


def compression(df: pd.DataFrame) -> dict:
    """Proxy de VCP : ATR court / ATR long, et squeeze des bandes de Bollinger.

    Seuils conventionnels : ratio < 0,80 ; largeur dans le quintile bas de ses 126 dernières séances.
    """
    a5, a20 = atr(df, 5).iloc[-1], atr(df, 20).iloc[-1]
    ratio = float(a5 / a20) if a20 > 0 else None
    w = bollinger_width(df["Close"]).dropna().tail(126)
    rank = float((w <= w.iloc[-1]).mean() * 100) if len(w) == 126 else None
    return {
        "ratio_atr5_atr20": _r(ratio, 3),
        "atr_comprime": ratio is not None and ratio < 0.80,
        "bollinger_largeur_pct": _r(w.iloc[-1]) if len(w) else None,
        "bollinger_percentile_126j": _r(rank, 1),
        "bollinger_squeeze": rank is not None and rank <= 20,
    }


def momentum(close: pd.Series) -> dict:
    """Time-series momentum : rendement absolu sur 6 et 12 mois."""
    m6, m12 = performance(close, 126), performance(close, 252)
    pct = lambda x: None if x is None else _r(x * 100)
    return {"tsmom_6m_pct": pct(m6), "tsmom_12m_pct": pct(m12),
            "tsmom_positif_6m_et_12m": None if None in (m6, m12) else m6 > 0 and m12 > 0}


def cross_section(closes: dict[str, pd.Series]) -> dict[str, dict]:
    """Classement par moyenne des rangs centiles 6M et 12M (rang 1 = meilleur), en devise locale."""
    t = pd.DataFrame({k: [performance(c, 126), performance(c, 252)] for k, c in closes.items()},
                     index=["6m", "12m"], dtype=float).T.dropna()
    score = t.rank(pct=True).mean(axis=1)
    rank = score.rank(ascending=False, method="min")
    return {k: {"rang": int(rank[k]), "sur": len(t), "score": _r(score[k] * 100, 1)} for k in t.index}


def correlation_matrix(closes: dict[str, pd.Series], n: int = 90, min_obs: int = 60) -> pd.DataFrame:
    """Corrélations des rendements quotidiens sur n séances communes (NaN si moins de min_obs)."""
    out = pd.DataFrame(np.nan, index=list(closes), columns=list(closes))
    for a in closes:
        for b in closes:
            j = pd.concat([closes[a], closes[b]], axis=1, join="inner").dropna().pct_change().dropna().tail(n)
            if len(j) >= min_obs:
                out.loc[a, b] = 1.0 if a == b else j.iloc[:, 0].corr(j.iloc[:, 1])
    return out


def _r(x, n=2):
    return None if x is None or x != x else round(float(x), n)


def closes_by_day(ticker: str) -> pd.Series:
    return market.by_day(market.load(ticker)["df"]["Close"])


def metrics(ticker: str) -> dict:
    m = market.load(ticker)
    df = m["df"]
    close, last = df["Close"], float(df["Close"].iloc[-1])
    atr14, rsi14, hist = atr(df).iloc[-1], rsi(close).iloc[-1], macd_histogram(close)
    out = {
        "ticker": ticker,
        "devise": m["devise"],
        "date_barre": df.index[-1].date().isoformat(),
        "age_jours": m["age_jours"],
        "seance_en_cours": m["seance_en_cours"],
        "dernier_prix": _r(m["dernier_prix"], 4),
        "horodatage_prix": m["horodatage_prix"],
        "cloture": _r(last, 4),
    }
    for n in (1, 5, 20):
        out[f"var_{n}j_pct"] = _r((last / close.iloc[-1 - n] - 1) * 100) if len(close) > n else None
    for n in (20, 50, 150, 200):
        v = sma(close, n).iloc[-1]
        out[f"mm{n}"] = _r(v, 4)
        out[f"ecart_mm{n}_pct"] = _r((last / v - 1) * 100)
    out |= {
        "rsi14": _r(rsi14),
        "rsi_sup_50": bool(rsi14 > 50),
        "macd_histogramme": _r(hist.iloc[-1], 4),
        "macd_histogramme_en_hausse": bool(hist.iloc[-1] > hist.iloc[-2]) if len(hist) > 1 else None,
        "atr14": _r(atr14, 4),
        "atr14_pct": _r(atr14 / last * 100),
        "volume_relatif_20j": _r(relative_volume(df["Volume"]).iloc[-1]),
        "volume_moyen_20j": _r(df["Volume"].tail(20).mean(), 0),
        "plus_haut_20j": _r(df["High"].tail(20).max(), 4),
        "plus_bas_20j": _r(df["Low"].tail(20).min(), 4),
        "plus_haut_52s": _r(df["High"].tail(252).max(), 4),
        "plus_bas_52s": _r(df["Low"].tail(252).min(), 4),
    }
    if ticker[0] != "^":
        b = market.benchmark(ticker)
        c, bc = closes_by_day(ticker), closes_by_day(b)
        mans = mansfield(c, bc)
        out |= {
            "benchmark": b,
            "rs_mansfield": _r(mans),
            **{f"rs_{k}": _r(relative_strength(c, bc, n), 3) for k, n in (("1m", 21), ("3m", 63), ("6m", 126))},
            "momentum": momentum(close),
            "template_tendance": trend_template(df, mans),
            "compression": compression(df),
        }
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("tickers", nargs="*")
    p.add_argument("--watchlist", action="store_true", help="ajoute les indices et tickers de data/watchlist.json")
    a = p.parse_args()
    w = json.loads(WATCHLIST.read_text())
    tickers = [t.upper() for t in a.tickers]
    if a.watchlist:
        tickers += w.get("indices", []) + w.get("tickers", [])
    if not tickers:
        p.error("indique au moins un ticker ou --watchlist")
    res, err, closes = [], {}, {}
    for t in dict.fromkeys(tickers):
        try:
            res.append(metrics(t))
        except Exception as e:
            err[t] = f"{type(e).__name__}: {e}"
    # Le classement se fait toujours face à la watchlist, même pour un seul ticker demandé.
    for t in dict.fromkeys(w.get("tickers", []) + [r["ticker"] for r in res if r["ticker"][0] != "^"]):
        try:
            closes[t] = market.load(t)["df"]["Close"]
        except Exception as e:
            err.setdefault(t, f"{type(e).__name__}: {e}")
    ranks = cross_section(closes) if closes else {}
    for r in res:
        if "momentum" in r:
            r["momentum"]["classement_watchlist"] = ranks.get(r["ticker"])
    print(json.dumps({"source": "Yahoo Finance", "releve_a": market.now_utc(), "resultats": res, "erreurs": err}, ensure_ascii=False, indent=1))
    return 0 if res else 1


if __name__ == "__main__":
    sys.exit(main())
