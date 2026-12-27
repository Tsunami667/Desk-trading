"""Exécution simulée des stops et objectifs sur les positions ouvertes du journal.

  python3 scripts/check_exits.py       # aussi lancé à chaque scan quotidien

Toutes les séances terminées depuis la dernière vérification sont rejouées : un scan manqué est
rattrapé. Pour un achat (miroir pour une vente à découvert) :
  - stop touché (Low <= stop)       : sortie au stop, ou à l'Open s'il a ouvert dessous ;
  - objectif touché (High >= TP)    : sortie à l'objectif, ou à l'Open s'il a ouvert dessus ;
  - les deux le même jour           : le stop est réputé touché en premier, dans tous les cas ;
  - TP1 touché                      : la part prévue est soldée, la position reste ouverte.
Le jour de l'entrée, on ignore si High et Low ont précédé l'achat : seul le Close compte. Même
prudence le jour où un stop est déplacé : l'ancien stop vaut pour la séance, le nouveau pour le Close.
Deux règles facultatives, réglées par `gestion` dans data/portfolio.json :
  - breakeven : au contact de +`breakeven_r` R, le stop passe au prix d'entrée dès la séance SUIVANTE
    (frais non compris : une sortie à ce niveau perd les frais) ;
  - trailing  : une position en gain qui clôture sous sa MM20 ou MM50 est signalée, jamais soldée.
Après un split, rien n'est exécuté : les niveaux du journal sont à ajuster d'abord.
"""
import json
import math
import sys

import journal
import market
import risk_engine


def exits_on_bar(p: dict, day: str, bar: dict) -> list[tuple[str, float, float]]:
    """Sorties d'une position sur une bougie : [(« stop » | « tp1 » | « objectif », prix, quantité)]."""
    sign = 1 if p["sens"] == "long" else -1
    o, close = bar["Open"], bar["Close"]
    adverse, favorable = (bar["Low"], bar["High"]) if sign == 1 else (bar["High"], bar["Low"])
    under = lambda x, stop: (x - stop) * sign <= 0
    over = lambda x, goal: (x - goal) * sign >= 0
    left, stop = p["quantite_restante"], p["stop_actuel"]
    entry_day = day == p["date_entree"]

    if entry_day:
        if under(close, stop):
            return [("stop", stop, left)]
    else:
        old = p["stop_precedent"] if p["stop_date"] and day <= p["stop_date"] and p["stop_precedent"] else stop
        if under(adverse, old):
            return [("stop", o if under(o, old) else old, left)]
        if day == p["stop_date"] and under(close, stop):
            return [("stop", stop, left)]

    reached = close if entry_day else favorable
    fill = lambda goal: o if not entry_day and over(o, goal) else goal
    out = []
    if p["tp1"] and not p["tp1_date"] and over(reached, p["tp1"]):
        q = min(math.floor(p["quantite"] * p["tp1_pct"] / 100 + 1e-9), left)
        out.append(("tp1", fill(p["tp1"]), q))
        left -= q
    if left > 0 and over(reached, p["objectif"]):
        out.append(("objectif", fill(p["objectif"]), left))
    return out


def breakeven(p: dict, day: str, bar: dict, g: dict) -> bool:
    """Remonte le stop au prix d'entrée si +breakeven_r R a été touché. Vrai si le stop vient de bouger."""
    if not g.get("breakeven_actif") or p["statut"] != "OPEN":
        return False
    sign = 1 if p["sens"] == "long" else -1
    best = bar["Close"] if day == p["date_entree"] else bar["High"] if sign == 1 else bar["Low"]
    if not p["breakeven_date"] and (best - p["entree"]) * sign >= g["breakeven_r"] * abs(p["entree"] - p["stop_initial"]) - 1e-9:
        p["breakeven_date"] = day
    # Un déplacement manuel daté de plus tard attend encore son tour : ne pas écraser l'ancien stop.
    pending = p["stop_date"] and day < p["stop_date"]
    if not p["breakeven_date"] or pending or (p["entree"] - p["stop_actuel"]) * sign <= 0:
        return False
    p["stop_precedent"], p["stop_date"], p["stop_actuel"] = p["stop_actuel"], day, p["entree"]
    return True


def trailing(p: dict, closes, g: dict) -> list[dict]:
    """Moyennes mobiles perdues en clôture par une position en gain. Simple signal, aucune exécution."""
    price, sign = float(closes.iloc[-1]), 1 if p["sens"] == "long" else -1
    if not g.get("trailing_actif") or (price - p["entree"]) * sign <= 0:
        return []
    means = {n: float(closes.tail(n).mean()) for n in g["trailing_mm"] if len(closes) >= n}
    return [{"id": p["id"], "ticker": p["ticker"], "mm": f"MM{n}", "niveau": round(x, 2), "cloture": round(price, 2),
             "date": closes.index[-1].date().isoformat(),
             "r_latent": round((price - p["entree"]) * sign / abs(p["entree"] - p["stop_initial"]), 2)}
            for n, x in means.items() if (price - x) * sign < 0]


def replay(p: dict, bars: list[tuple[str, dict]], fx_on, config: dict) -> list[str]:
    """Applique les séances non encore vérifiées à la ligne `p` (modifiée sur place)."""
    events = []
    for day, bar in bars:
        if day < p["date_entree"] or (p["derniere_verif"] and day <= p["derniere_verif"]):
            continue
        for kind, price, q in exits_on_bar(p, day, bar):
            if kind == "tp1":
                p["tp1_date"] = day
            if q > 0:
                journal.apply_exit(p, price, q, day, fx_on(p["devise"], day), kind, config)
                events.append(f"{p['ticker']} (id {p['id']}) : {kind} le {day} à {price:g}, {q:g} titres")
        if breakeven(p, day, bar, config.get("gestion") or {}):
            events.append(f"{p['ticker']} (id {p['id']}) : stop remonté au prix d'entrée {p['entree']:g} après le {day}")
        p["derniere_verif"] = day
        if p["statut"] != "OPEN":
            break
    return events


def run() -> dict:
    """Vérifie toutes les positions ouvertes et met le journal à jour."""
    rows, events, alerts, closed, splits, mm = journal.read(), [], [], [], [], []
    config = risk_engine.load_config()
    compte = config["devise"]
    for p in (r for r in rows if r["statut"] == "OPEN"):
        try:
            m = market.load(p["ticker"])
            split = market.split_since(m["handle"], max(p["date_entree"], p["split_date"] or ""))
            if split:
                splits.append(p["id"])
                alerts.append(f"{p['ticker']} (id {p['id']}) : split du {split}, SL/TP non vérifiés, "
                              "niveaux à ajuster avec journal.py split")
                continue
            bars = [(d.date().isoformat(), b) for d, b in zip(m["df"].index, m["df"].to_dict("records"))]
            # On travaille sur une copie : une erreur en cours de route ne laisse pas de ligne à moitié mise à jour.
            q = dict(p)
            events += replay(q, bars, lambda devise, day: market.fx_on(devise, compte, day), config)
            p.update(q)
            if p["statut"] != "OPEN":
                closed.append(p["id"])
            else:
                mm += trailing(p, m["df"]["Close"], config.get("gestion") or {})
        except Exception as e:
            alerts.append(f"{p['ticker']} (id {p['id']}) : SL/TP non vérifiés ({type(e).__name__}: {e})")
    if rows:
        journal.write(rows)
    return {"mouvements": events, "alertes": alerts, "ids_soldes": closed, "ids_split": splits, "trailing": mm}


if __name__ == "__main__":
    try:
        print(json.dumps(run(), ensure_ascii=False, indent=1))
    except Exception as e:
        print(f"ERREUR : {e}", file=sys.stderr)
        sys.exit(1)
