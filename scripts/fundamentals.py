"""Métriques fondamentales via yfinance, en JSON. Un champ absent chez Yahoo vaut null.

  python3 scripts/fundamentals.py AAPL MC.PA
  python3 scripts/fundamentals.py --watchlist
"""
import argparse
import json
import math
import sys

import market

# nom : (champ Yahoo, facteur). Yahoo donne la dette/fonds propres en % : 150 => 1,5.
FIELDS = {
    "croissance_bpa_yoy_pct": ("earningsGrowth", 100),
    "croissance_ca_yoy_pct": ("revenueGrowth", 100),
    "roe_pct": ("returnOnEquity", 100),
    "marge_operationnelle_pct": ("operatingMargins", 100),
    "dette_sur_fonds_propres": ("debtToEquity", 0.01),
    "part_institutionnelle_pct": ("heldPercentInstitutions", 100),
}


def extract(info: dict) -> dict:
    out = {}
    for name, (key, factor) in FIELDS.items():
        v = info.get(key)
        ok = isinstance(v, (int, float)) and math.isfinite(v)
        out[name] = round(v * factor, 2) if ok else None
    return out | {"champs_manquants": [k for k, v in out.items() if v is None]}


def fetch(ticker: str) -> dict:
    h = market.load(ticker)["handle"]
    info = h.info or {}
    return {"ticker": ticker, "nom": info.get("shortName"), "type": info.get("quoteType"),
            "secteur": info.get("sector") or info.get("category"), "industrie": info.get("industry"),
            **extract(info), "prochains_resultats": market.next_earnings(h)}


def main() -> int:
    from indicators import WATCHLIST

    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("tickers", nargs="*")
    p.add_argument("--watchlist", action="store_true")
    a = p.parse_args()
    tickers = [t.upper() for t in a.tickers]
    if a.watchlist:
        tickers += json.loads(WATCHLIST.read_text()).get("tickers", [])
    if not tickers:
        p.error("indique au moins un ticker ou --watchlist")
    res, err = [], {}
    for t in dict.fromkeys(tickers):
        try:
            res.append(fetch(t))
        except Exception as e:
            err[t] = f"{type(e).__name__}: {e}"
    print(json.dumps({"resultats": res, "erreurs": err}, ensure_ascii=False, indent=1))
    return 0 if res else 1


if __name__ == "__main__":
    sys.exit(main())
