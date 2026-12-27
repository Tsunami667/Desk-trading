"""Régime de marché : SPY et QQQ vs MM50/MM200, et niveau du VIX.

  python3 scripts/regime.py

FAVORABLE   : SPY et QQQ au-dessus de leurs MM50 et MM200, et VIX < 20
DEFAVORABLE : SPY sous sa MM200, ou VIX >= 30
NEUTRE      : tout le reste

`contexte` décrit IWM, les indices européens, le 10 ans US et l'EUR/USD ; il ne change pas le régime.
"""
import json
import sys

import indicators as ind
import market

VIX_CALME, VIX_STRESS = 20, 30


def classify(spy: dict, qqq: dict, vix: float) -> str:
    if not spy["sup_mm200"] or vix >= VIX_STRESS:
        return "DEFAVORABLE"
    if all(b["sup_mm50"] and b["sup_mm200"] for b in (spy, qqq)) and vix < VIX_CALME:
        return "FAVORABLE"
    return "NEUTRE"


def context() -> dict:
    out = {}
    for t in ("IWM", "^FCHI", "^STOXX50E", "^TNX", "EURUSD=X"):
        try:
            c = market.load(t)["df"]["Close"]
        except Exception:
            out[t] = None  # information secondaire : son absence ne bloque pas le régime
            continue
        p = float(c.iloc[-1])
        out[t] = {"cloture": round(p, 4 if t.endswith("=X") else 2), "var_5j_pct": round((p / float(c.iloc[-6]) - 1) * 100, 2),
                  "sup_mm50": bool(p > ind.sma(c, 50).iloc[-1]), "sup_mm200": bool(p > ind.sma(c, 200).iloc[-1])}
    return out


def compute() -> dict:
    b = {}
    for t in ("SPY", "QQQ"):
        m = market.load(t)
        c = m["df"]["Close"]
        p, m50, m200 = (float(x) for x in (c.iloc[-1], ind.sma(c, 50).iloc[-1], ind.sma(c, 200).iloc[-1]))
        b[t] = {"date_barre": c.index[-1].date().isoformat(), "horodatage_prix": m["horodatage_prix"], "cloture": round(p, 2),
                "mm50": round(m50, 2), "mm200": round(m200, 2),
                "sup_mm50": p > m50, "sup_mm200": p > m200, "mm50_sup_mm200": m50 > m200}
    v = market.load("^VIX")["df"]["Close"]
    vix = float(v.iloc[-1])
    r = classify(b["SPY"], b["QQQ"], vix)
    return {"source": "Yahoo Finance", "releve_a": market.now_utc(), "regime": r, "biais_haussier_valide": r != "DEFAVORABLE", **b,
            "VIX": {"date_barre": v.index[-1].date().isoformat(), "niveau": round(vix, 2),
                    "var_5j_pct": round((vix / float(v.iloc[-6]) - 1) * 100, 2)},
            "contexte": context()}


if __name__ == "__main__":
    try:
        print(json.dumps(compute(), ensure_ascii=False, indent=1))
    except Exception as e:
        print(f"ERREUR : {e}", file=sys.stderr)
        sys.exit(1)
