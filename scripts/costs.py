"""Frais estimés du paper trading. Fonctions pures, réglées par `frais` dans data/portfolio.json.

  courtage : `courtage_pct` du montant de chaque ordre, avec un minimum de `courtage_min` (forfait :
             mettre courtage_pct à 0 et le forfait dans courtage_min) ;
  change   : `change_pct` à chaque conversion, donc à l'achat et à la vente d'un titre hors devise du compte ;
  TTF      : `ttf_pct` à l'achat seulement, pour les sociétés de data/ttf.json (liste officielle BOFiP).

Montants en devise du compte. Sans bloc `frais`, ou avec "actif": false, tout vaut 0.
"""
import json
from functools import lru_cache
from pathlib import Path

TTF = Path(__file__).resolve().parent.parent / "data" / "ttf.json"


@lru_cache(maxsize=None)
def ttf_tickers() -> frozenset:
    return frozenset(json.loads(TTF.read_text(encoding="utf-8"))["tickers"])


def order_cost(montant: float, devise: str, config: dict, ticker: str | None = None, achat: bool = False) -> float:
    """Frais d'un ordre. `achat` : ouverture d'une position longue, seul cas où la TTF est comptée."""
    f = config.get("frais") or {}
    if not f.get("actif") or montant <= 0:
        return 0.0
    cost = max(montant * f["courtage_pct"] / 100, f["courtage_min"])
    if devise != config["devise"]:
        cost += montant * f["change_pct"] / 100
    if achat and f["ttf_active"] and ticker in ttf_tickers():
        cost += montant * f["ttf_pct"] / 100
    return round(cost, 2)


def plan_costs(r: dict, devise: str, config: dict) -> dict | None:
    """Frais d'un plan sorti de risk_engine.evaluate, et R/R une fois les frais déduits."""
    q = r.get("quantite")
    if not q or not r["ratio_rr"] or r["ratio_rr"] <= 0:
        return None
    unit = lambda price, n: price * n * r["fx"]
    entree = order_cost(unit(r["entree"], q), devise, config, r["ticker"], r["sens"] == "long")
    stop = order_cost(unit(r["stop"], q), devise, config)
    q1 = r.get("quantite_tp1") or 0
    gain = order_cost(unit(r["tp1"], q1), devise, config) if q1 else 0.0
    gain += order_cost(unit(r["objectif"], q - q1), devise, config)
    capital = config["capital"]
    return {"entree": entree, "aller_retour_au_stop": round(entree + stop, 2),
            "aller_retour_a_l_objectif": round(entree + gain, 2),
            "perte_au_stop_nette": round(r["risque_montant"] + entree + stop, 2),
            "perte_au_stop_nette_pct": round((r["risque_montant"] + entree + stop) / capital * 100, 2),
            "ratio_rr_net": round((r["gain_vise"] - entree - gain) / (r["risque_montant"] + entree + stop), 2)}
