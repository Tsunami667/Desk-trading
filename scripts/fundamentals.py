"""Couche Quality / Value via yfinance (.info), en JSON. Un champ absent chez Yahoo vaut N/A.

  python3 scripts/fundamentals.py AAPL MC.PA

À réserver au Top du scan et aux titres analysés : chaque ticker coûte plusieurs appels à Yahoo.

Score Quality sur 100 : moyenne des critères disponibles, chacun noté 0, 0,5 ou 1. Un champ absent
sort du calcul au lieu de compter zéro ; sous 4 critères, pas de score. Seuils conventionnels, non
backtestés. La valorisation (forward P/E, PEG) est affichée à part et n'entre pas dans le score.

  Leader Quality : score >= 75   ·   Correct : 50 à 74   ·   Fragile : < 50, ou un signal d'alerte
"""
import argparse
import json
import math
import sys
from datetime import date

import market

# nom : (champs Yahoo par ordre de préférence, facteur). Yahoo donne la dette/fonds propres en % : 150 => 1,5.
FIELDS = {
    "croissance_ca_yoy_pct": (("revenueGrowth",), 100),
    "croissance_bpa_yoy_pct": (("earningsGrowth", "earningsQuarterlyGrowth"), 100),
    "marge_operationnelle_pct": (("operatingMargins",), 100),
    "roe_pct": (("returnOnEquity",), 100),
    "dette_sur_fonds_propres": (("debtToEquity",), 0.01),
    "free_cash_flow_millions": (("freeCashflow",), 1e-6),
    "forward_pe": (("forwardPE",), 1),
    "peg": (("pegRatio", "trailingPegRatio"), 1),
    "part_institutionnelle_pct": (("heldPercentInstitutions",), 100),
}
# critère : (seuil pour 1 point, seuil pour 0,5 point) ; la dette se lit à l'envers.
CRITERES = {
    "croissance_ca_yoy_pct": (10, 0),
    "croissance_bpa_yoy_pct": (10, 0),
    "marge_operationnelle_pct": (15, 5),
    "roe_pct": (15, 8),
    "dette_sur_fonds_propres": (1, 2),
    "free_cash_flow_millions": (0, 0),
}
MIN_CRITERES = 4
# Pour ces métiers, dette et free cash flow n'ont pas le sens qu'ils ont dans l'industrie.
SANS_BILAN_CLASSIQUE = ("Banks", "Insurance")


def _number(info: dict, keys: tuple) -> float | None:
    for k in keys:
        v = info.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
            return v
    return None


def extract(info: dict) -> dict:
    out = {}
    for name, (keys, factor) in FIELDS.items():
        v = _number(info, keys)
        out[name] = None if v is None else round(v * factor, 2)
    fcf = out["free_cash_flow_millions"]
    debt = _number(info, ("totalDebt",))
    out["dette_en_annees_de_fcf"] = round(debt / 1e6 / fcf, 1) if debt is not None and fcf and fcf > 0 else None
    out["free_cash_flow"] = None if fcf is None else "positif" if fcf > 0 else "négatif"
    return out | {"champs_manquants": [k for k in FIELDS if out[k] is None]}


def quality(f: dict, industrie: str | None = None) -> dict:
    skip = ("dette_sur_fonds_propres", "free_cash_flow_millions") \
        if (industrie or "").startswith(SANS_BILAN_CLASSIQUE) else ()
    v = {k: f.get(k) for k in CRITERES if k not in skip and f.get(k) is not None}
    points = {}
    for k, x in v.items():
        full, half = CRITERES[k]
        if k == "dette_sur_fonds_propres":
            points[k] = 1 if x <= full else 0.5 if x <= half else 0
        elif k == "free_cash_flow_millions":
            points[k] = 1 if x > 0 else 0
        else:
            points[k] = 1 if x >= full else 0.5 if x >= half else 0

    flags = []
    # Des rachats d'actions massifs réduisent les fonds propres et gonflent le ratio (Mastercard...) :
    # la dette n'est un signal que si 5 ans de free cash flow ne la remboursent pas.
    years = f.get("dette_en_annees_de_fcf")
    if v.get("dette_sur_fonds_propres", 0) > 3 and (years is None or years > 5):
        flags.append(f"dette très élevée ({v['dette_sur_fonds_propres']} fois les fonds propres)")
    if v.get("croissance_bpa_yoy_pct", 0) <= -25:
        flags.append(f"bénéfices en chute ({v['croissance_bpa_yoy_pct']} %)")
    if v.get("marge_operationnelle_pct", 0) < 0:
        flags.append(f"marge opérationnelle négative ({v['marge_operationnelle_pct']} %)")

    score = round(100 * sum(points.values()) / len(points)) if len(points) >= MIN_CRITERES else None
    if flags or (score is not None and score < 50):
        label = "Fragile"
    elif score is None:
        label = None
    else:
        label = "Leader Quality" if score >= 75 else "Correct"
    return {"score_fonda": score, "etiquette_fonda": label, "signaux_fragilite": flags,
            "criteres_notes": f"{len(points)}/{len(CRITERES)}",
            "criteres_faibles": [k for k, p in points.items() if p == 0]}


def fetch(ticker: str) -> dict:
    h = market.load(ticker)["handle"]
    info = h.info or {}
    f = extract(info)
    return {"ticker": ticker, "nom": info.get("shortName"), "type": info.get("quoteType"),
            "secteur": info.get("sector") or info.get("category"), "industrie": info.get("industry"),
            **f, **quality(f, info.get("industry")), **market.next_earnings(market.earnings_calendar(h), info, date.today())}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("tickers", nargs="+")
    a = p.parse_args()
    res, err = [], {}
    for t in dict.fromkeys(t.upper() for t in a.tickers):
        try:
            res.append({k: "N/A" if v is None else v for k, v in fetch(t).items()})
        except Exception as e:
            err[t] = f"{type(e).__name__}: {e}"
    print(json.dumps({"resultats": res, "erreurs": err}, ensure_ascii=False, indent=1))
    return 0 if res else 1


if __name__ == "__main__":
    sys.exit(main())
