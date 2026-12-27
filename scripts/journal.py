"""Journal de trades (data/journal.csv).

  journal.py add --ticker AAPL --entry 200 --stop 192 --target 220 --quantite 10 \\
                 --atr 4 --fx 0.9 --devise USD --secteur Technology --setup pullback --these "..." \\
                 [--tp1 212 --tp1-pct 50]
  journal.py stop  --id 1 --stop 198            # déplace le stop
  journal.py close --id 1 --exit 218 --raison objectif [--quantite 5] [--lecons "..."]
  journal.py split --id 1 --ratio 10 --date 2026-06-10   # après une alerte de split
  journal.py note  --id 1 --lecons "..." --respect-plan oui --cause tp_atteint   # bilan d'un trade clos
  journal.py list [--ouverts | --id 1]

`add` recontrôle stop, R/R, taille, heat et secteur, et refuse un ordre en VETO (la corrélation,
qui demande le réseau, relève de risk_engine.py). --derogation "motif" sert uniquement à consigner un ordre
que le trader a malgré tout exécuté : sans cela, le heat calculé ensuite serait faux.
Statuts : OPEN, CLOSED_SL (stop), CLOSED_TP (objectif), CLOSED (autre motif). Les stops et objectifs
touchés sont soldés par check_exits.py ; `close` sert aux sorties décidées par le trader.
`close --quantite` solde une partie de la ligne ; pnl, R et prix de sortie moyen se cumulent.
"""
import argparse
import csv
import json
import os
import sys
from datetime import date
from pathlib import Path

import costs
import risk_engine

JOURNAL = Path(__file__).resolve().parent.parent / "data" / "journal.csv"
FIELDS = ["id", "date_entree", "ticker", "secteur", "sens", "quantite", "quantite_restante", "entree", "stop_initial", "stop_actuel",
          "stop_date", "stop_precedent", "tp1", "tp1_pct", "objectif", "atr14", "devise", "fx", "ratio_rr", "risque_montant", "setup", "these", "derogation",
          "statut", "derniere_verif", "split_date", "breakeven_date", "tp1_date", "date_sortie", "fx_sortie", "sortie", "raison_sortie", "pnl",
          "frais_entree", "frais", "pnl_net", "r_multiple", "respect_plan", "cause_sortie_categorie", "lecons"]
CAUSES = ["signal_faible", "gap_resultats", "effet_change", "hors_zone", "marche_global", "tp_atteint"]
NUM = ["frais_entree", "frais", "pnl_net", "stop_precedent", "fx_sortie", "quantite", "quantite_restante", "tp1", "tp1_pct", "entree", "stop_initial", "stop_actuel", "objectif", "atr14", "fx", "ratio_rr",
       "risque_montant", "sortie", "pnl", "r_multiple"]


def read() -> list[dict]:
    if not JOURNAL.exists():
        return []
    with JOURNAL.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["id"] = int(r["id"])
        for k in NUM:
            r[k] = float(r[k]) if r[k] else None
    return rows


def write(rows: list[dict]) -> None:
    tmp = JOURNAL.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, JOURNAL)


def open_positions() -> list[dict]:
    return [r for r in read() if r["statut"] == "OPEN"]


def _find_open(rows, id_):
    for r in rows:
        if r["id"] == id_:
            if r["statut"] != "OPEN":
                raise ValueError(f"trade {id_} déjà clos")
            return r
    raise ValueError(f"trade {id_} introuvable")


def add(a) -> dict:
    rows, config = read(), risk_engine.load_config()
    try:
        tier = risk_engine.current_tier(rows, config)
    except Exception as e:
        # Un ordre déjà exécuté doit rester enregistrable même si Yahoo est muet.
        if not a.derogation:
            raise ValueError(f"palier de risque incalculable, rien n'a été enregistré : {e}")
        tier = None
    v = risk_engine.evaluate(ticker=a.ticker, sens=a.sens, entree=a.entry, stop=a.stop, objectif=a.target,
                      atr=a.atr, fx=a.fx, tp1=a.tp1, tp1_pct=a.tp1_pct, secteur=a.secteur, devise=a.devise, palier=tier, config=config, quantite=a.quantite,
                      positions=[r for r in rows if r["statut"] == "OPEN"])
    if (a.stop - a.entry) * (1 if a.sens == "long" else -1) >= 0:
        raise ValueError("stop du mauvais côté de l'entrée")
    if v["vetos"] and not a.derogation:
        raise ValueError("VETO, rien n'a été enregistré : " + " ; ".join(v["vetos"]))
    row = dict.fromkeys(FIELDS) | {
        "id": max((r["id"] for r in rows), default=0) + 1,
        "date_entree": a.date, "ticker": a.ticker, "sens": a.sens, "quantite": a.quantite,
        "secteur": a.secteur, "quantite_restante": a.quantite, "tp1": a.tp1,
        "tp1_pct": a.tp1_pct if a.tp1 else None,
        "entree": a.entry, "stop_initial": a.stop, "stop_actuel": a.stop, "objectif": a.target,
        "atr14": a.atr, "devise": a.devise, "fx": a.fx, "ratio_rr": v["ratio_rr"],
        "risque_montant": round(abs(a.entry - a.stop) * a.quantite * a.fx, 2),
        "frais_entree": costs.order_cost(a.entry * a.quantite * a.fx, a.devise, config, a.ticker, a.sens == "long"),
        "setup": a.setup, "these": a.these, "statut": "OPEN",
        "derogation": f"{a.derogation} [{' ; '.join(v['vetos'])}]" if v["vetos"] else None,
    }
    write(rows + [row])
    return row


def move_stop(a) -> dict:
    rows = read()
    r = _find_open(rows, a.id)
    if a.stop <= 0:
        raise ValueError("stop invalide")
    if (a.stop - r["stop_actuel"]) * (1 if r["sens"] == "long" else -1) < 0:
        raise ValueError("refusé : ce déplacement élargit le stop et augmente le risque")
    r["stop_precedent"], r["stop_date"], r["stop_actuel"] = r["stop_actuel"], a.date, a.stop
    write(rows)
    return r


def apply_exit(r: dict, price: float, q: float, day: str, fx: float, raison: str, config: dict) -> None:
    """Solde `q` titres de la ligne `r`, sur place. PnL, frais, R et prix de sortie moyen se cumulent.

    `pnl` et `r_multiple` sont bruts ; `pnl_net` retire les frais estimés, ceux d'entrée au prorata.
    """
    sign = 1 if r["sens"] == "long" else -1
    done = r["quantite"] - r["quantite_restante"]
    move = (price - r["entree"]) * sign
    r |= {"quantite_restante": r["quantite_restante"] - q, "date_sortie": day, "raison_sortie": raison,
          "fx_sortie": round(fx, 6),
          "sortie": round(((r["sortie"] or 0) * done + price * q) / (done + q), 4),
          # En devise du compte, variation du change comprise. Le R, lui, se mesure en prix.
          "pnl": round((r["pnl"] or 0) + (price * fx - r["entree"] * r["fx"]) * sign * q, 2),
          "r_multiple": round((r["r_multiple"] or 0)
                              + move / abs(r["entree"] - r["stop_initial"]) * q / r["quantite"], 4)}
    r["frais"] = round((r["frais"] or 0) + (r["frais_entree"] or 0) * q / r["quantite"]
                       + costs.order_cost(price * fx * q, r["devise"], config), 2)
    r["pnl_net"] = round(r["pnl"] - r["frais"], 2)
    if r["quantite_restante"] == 0:
        r["statut"] = {"stop": "CLOSED_SL", "objectif": "CLOSED_TP"}.get(raison, "CLOSED")


def close(a) -> dict:
    rows = read()
    r = _find_open(rows, a.id)
    if a.exit <= 0:
        raise ValueError("prix de sortie invalide")
    if a.date < r["date_entree"]:
        raise ValueError("date de sortie antérieure à l'entrée")
    q = r["quantite_restante"] if a.quantite is None else a.quantite
    if not 0 < q <= r["quantite_restante"]:
        raise ValueError(f"quantité à solder invalide (reste {r['quantite_restante']:g})")
    apply_exit(r, a.exit, q, a.date, a.fx or r["fx"], a.raison, risk_engine.load_config())
    r["lecons"] = a.lecons or r["lecons"]
    _review(r, a)
    write(rows)
    return r


def _review(r: dict, a) -> None:
    """Post-mortem structuré : facultatif, réservé aux trades clos."""
    new = {k: v for k, v in (("respect_plan", getattr(a, "respect_plan", None)),
                             ("cause_sortie_categorie", getattr(a, "cause", None))) if v}
    if new and r["statut"] == "OPEN":
        raise ValueError("respect_plan et cause ne se renseignent que sur un trade clos")
    if new.get("respect_plan", "oui") not in ("oui", "non") or new.get("cause_sortie_categorie", CAUSES[0]) not in CAUSES:
        raise ValueError(f"respect_plan : oui ou non ; cause : {', '.join(CAUSES)}")
    r |= new


def split(a) -> dict:
    """Ajuste une position ouverte après un split : quantités x ratio, prix / ratio."""
    rows = read()
    r = _find_open(rows, a.id)
    if a.ratio <= 0:
        raise ValueError("ratio invalide")
    for k in ("quantite", "quantite_restante"):
        r[k] = round(r[k] * a.ratio, 6)
    for k in ("entree", "stop_initial", "stop_actuel", "stop_precedent", "tp1", "objectif", "atr14", "sortie"):
        r[k] = round(r[k] / a.ratio, 6) if r[k] else r[k]
    r["split_date"] = a.date
    write(rows)
    return r


def note(a) -> dict:
    rows = read()
    r = next((r for r in rows if r["id"] == a.id), None)
    if r is None:
        raise ValueError(f"trade {a.id} introuvable")
    if not (a.lecons or getattr(a, "respect_plan", None) or getattr(a, "cause", None)):
        raise ValueError("rien à noter : donne --lecons, --respect-plan ou --cause")
    r["lecons"] = a.lecons or r["lecons"]
    _review(r, a)
    write(rows)
    return r


def _date(s):
    return date.fromisoformat(s).isoformat()


def _review_args(s) -> None:
    s.add_argument("--respect-plan", choices=["oui", "non"], help="le plan a-t-il été suivi ?")
    s.add_argument("--cause", choices=CAUSES, help="cause principale de la sortie")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("add")
    s.add_argument("--ticker", required=True, type=str.upper)
    s.add_argument("--sens", choices=["long", "short"], default="long")
    for k in ("entry", "stop", "target", "quantite", "atr", "fx"):
        s.add_argument(f"--{k}", required=True, type=float)
    s.add_argument("--devise", required=True)
    s.add_argument("--secteur", required=True)
    s.add_argument("--tp1", type=float, help="objectif partiel")
    s.add_argument("--tp1-pct", type=float, default=50, help="part soldée au TP1, en %%")
    s.add_argument("--setup", required=True)
    s.add_argument("--these", required=True)
    s.add_argument("--derogation", help="motif du trader pour passer outre un veto")
    s.add_argument("--date", type=_date, default=date.today().isoformat())
    s = sub.add_parser("stop")
    s.add_argument("--id", required=True, type=int)
    s.add_argument("--stop", required=True, type=float)
    s.add_argument("--date", type=_date, default=date.today().isoformat())
    s = sub.add_parser("split")
    s.add_argument("--id", required=True, type=int)
    s.add_argument("--ratio", required=True, type=float, help="10 pour un split 10 pour 1, 0.1 pour un regroupement")
    s.add_argument("--date", required=True, type=_date, help="date du split donnée par l'alerte")
    s = sub.add_parser("note")
    s.add_argument("--id", required=True, type=int)
    s.add_argument("--lecons")
    _review_args(s)
    s = sub.add_parser("close")
    s.add_argument("--id", required=True, type=int)
    s.add_argument("--exit", required=True, type=float)
    s.add_argument("--quantite", type=float, help="sortie partielle (défaut : tout le reste)")
    s.add_argument("--raison", required=True, choices=["objectif", "stop", "temps", "these_invalidee", "discretion"])
    s.add_argument("--fx", type=float, help="taux à la sortie (défaut : taux d'entrée)")
    s.add_argument("--lecons")
    _review_args(s)
    s.add_argument("--date", type=_date, default=date.today().isoformat())
    s = sub.add_parser("list")
    s.add_argument("--ouverts", action="store_true")
    s.add_argument("--id", type=int)
    a = p.parse_args()
    if a.cmd == "list":
        out = [r for r in read() if (not a.ouverts or r["statut"] == "OPEN") and a.id in (None, r["id"])]
    else:
        out = {"add": add, "stop": move_stop, "close": close, "note": note, "split": split}[a.cmd](a)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"ERREUR : {e}", file=sys.stderr)
        sys.exit(1)
