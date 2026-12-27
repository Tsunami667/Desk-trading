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


def replay(p: dict, bars: list[tuple[str, dict]], fx_on) -> list[str]:
    """Applique les séances non encore vérifiées à la ligne `p` (modifiée sur place)."""
    events = []
    for day, bar in bars:
        if day < p["date_entree"] or (p["derniere_verif"] and day <= p["derniere_verif"]):
            continue
        for kind, price, q in exits_on_bar(p, day, bar):
            if kind == "tp1":
                p["tp1_date"] = day
            if q > 0:
                journal.apply_exit(p, price, q, day, fx_on(p["devise"], day), kind)
                events.append(f"{p['ticker']} (id {p['id']}) : {kind} le {day} à {price:g}, {q:g} titres")
        p["derniere_verif"] = day
        if p["statut"] != "OPEN":
            break
    return events


def run() -> dict:
    """Vérifie toutes les positions ouvertes et met le journal à jour."""
    rows, events, alerts, closed, splits = journal.read(), [], [], [], []
    compte = risk_engine.load_config()["devise"]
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
            events += replay(q, bars, lambda devise, day: market.fx_on(devise, compte, day))
            p.update(q)
            if p["statut"] != "OPEN":
                closed.append(p["id"])
        except Exception as e:
            alerts.append(f"{p['ticker']} (id {p['id']}) : SL/TP non vérifiés ({type(e).__name__}: {e})")
    if rows:
        journal.write(rows)
    return {"sorties": events, "alertes": alerts, "ids_soldes": closed, "ids_split": splits}


if __name__ == "__main__":
    try:
        print(json.dumps(run(), ensure_ascii=False, indent=1))
    except Exception as e:
        print(f"ERREUR : {e}", file=sys.stderr)
        sys.exit(1)
