"""Journal de trades (data/journal.csv).

  journal.py add --ticker AAPL --entry 200 --stop 192 --target 220 --quantite 10 \\
                 --atr 4 --fx 0.9 --devise USD --secteur Technology --setup pullback --these "..." \\
                 [--tp1 212 --tp1-pct 50]
  journal.py stop  --id 1 --stop 198            # déplace le stop
  journal.py close --id 1 --exit 218 --raison objectif [--quantite 5] [--lecons "..."]
  journal.py list [--ouverts | --id 1]

`add` recontrôle stop, R/R, taille, heat et secteur, et refuse un ordre en VETO (la corrélation,
qui demande le réseau, relève de risk_engine.py). --derogation "motif" sert uniquement à consigner un ordre
que le trader a malgré tout exécuté : sans cela, le heat calculé ensuite serait faux.
`close --quantite` solde une partie de la ligne ; pnl, R et prix de sortie moyen se cumulent.
"""
import argparse
import csv
import json
import os
import sys
from datetime import date
from pathlib import Path

import risk_engine

JOURNAL = Path(__file__).resolve().parent.parent / "data" / "journal.csv"
FIELDS = ["id", "date_entree", "ticker", "secteur", "sens", "quantite", "quantite_restante", "entree", "stop_initial", "stop_actuel",
          "tp1", "tp1_pct", "objectif", "atr14", "devise", "fx", "ratio_rr", "risque_montant", "setup", "these", "derogation",
          "statut", "date_sortie", "sortie", "raison_sortie", "pnl", "r_multiple", "lecons"]
NUM = ["quantite", "quantite_restante", "tp1", "tp1_pct", "entree", "stop_initial", "stop_actuel", "objectif", "atr14", "fx", "ratio_rr",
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
    return [r for r in read() if r["statut"] == "OUVERT"]


def _find_open(rows, id_):
    for r in rows:
        if r["id"] == id_:
            if r["statut"] != "OUVERT":
                raise ValueError(f"trade {id_} déjà clos")
            return r
    raise ValueError(f"trade {id_} introuvable")


def add(a) -> dict:
    rows = read()
    v = risk_engine.evaluate(ticker=a.ticker, sens=a.sens, entree=a.entry, stop=a.stop, objectif=a.target,
                      atr=a.atr, fx=a.fx, tp1=a.tp1, tp1_pct=a.tp1_pct, secteur=a.secteur, config=risk_engine.load_config(), quantite=a.quantite,
                      positions=[r for r in rows if r["statut"] == "OUVERT"])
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
        "setup": a.setup, "these": a.these, "statut": "OUVERT",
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
    r["stop_actuel"] = a.stop
    write(rows)
    return r


def close(a) -> dict:
    rows = read()
    r = _find_open(rows, a.id)
    if a.exit <= 0:
        raise ValueError("prix de sortie invalide")
    if a.date < r["date_entree"]:
        raise ValueError("date de sortie antérieure à l'entrée")
    move = (a.exit - r["entree"]) * (1 if r["sens"] == "long" else -1)
    fx = a.fx or r["fx"]
    q = r["quantite_restante"] if a.quantite is None else a.quantite
    if not 0 < q <= r["quantite_restante"]:
        raise ValueError(f"quantité à solder invalide (reste {r['quantite_restante']:g})")
    done = r["quantite"] - r["quantite_restante"]
    r |= {"quantite_restante": r["quantite_restante"] - q, "date_sortie": a.date, "raison_sortie": a.raison,
          "sortie": round(((r["sortie"] or 0) * done + a.exit * q) / (done + q), 4),
          "pnl": round((r["pnl"] or 0) + move * q * fx, 2),
          "r_multiple": round((r["r_multiple"] or 0)
                              + move / abs(r["entree"] - r["stop_initial"]) * q / r["quantite"], 4),
          "lecons": a.lecons or r["lecons"]}
    if r["quantite_restante"] == 0:
        r["statut"] = "CLOS"
    write(rows)
    return r


def _date(s):
    return date.fromisoformat(s).isoformat()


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
    s = sub.add_parser("close")
    s.add_argument("--id", required=True, type=int)
    s.add_argument("--exit", required=True, type=float)
    s.add_argument("--quantite", type=float, help="sortie partielle (défaut : tout le reste)")
    s.add_argument("--raison", required=True, choices=["objectif", "stop", "temps", "these_invalidee", "discretion"])
    s.add_argument("--fx", type=float, help="taux à la sortie (défaut : taux d'entrée)")
    s.add_argument("--lecons")
    s.add_argument("--date", type=_date, default=date.today().isoformat())
    s = sub.add_parser("list")
    s.add_argument("--ouverts", action="store_true")
    s.add_argument("--id", type=int)
    a = p.parse_args()
    if a.cmd == "list":
        out = [r for r in read() if (not a.ouverts or r["statut"] == "OUVERT") and a.id in (None, r["id"])]
    else:
        out = {"add": add, "stop": move_stop, "close": close}[a.cmd](a)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"ERREUR : {e}", file=sys.stderr)
        sys.exit(1)
