"""Alertes du scan quotidien, transmises par Issue GitHub. Appelé par `scan.py --alertes DOSSIER`.

Trois événements, signalés une seule fois :
  - un trade fictif clôturé au stop ou à l'objectif (CLOSED_SL, CLOSED_TP) ;
  - un titre éligible qui passe à 8/8 au template de tendance ;
  - un titre du Top qui approche de sa cassure (à 0,5 ATR ou moins du plus haut des 20 séances
    précédentes) ou qui clôture au-dessus.
« Nouveau » = pas vu dans cet état depuis MEMOIRE_JOURS : un titre qui oscille autour d'un seuil ne
déclenche pas une alerte par soir. La mémoire est dans data/alert_state.json ; au tout premier
passage, elle est remplie en silence pour les titres (pas pour les trades clôturés).
"""
import json
from datetime import date, timedelta
from pathlib import Path

import market

STATE = market.DATA / "alert_state.json"
MEMOIRE_JOURS = 10
MAX_TITRE = 3


def breakout(df, atr: float) -> tuple[str | None, float]:
    """(« cassure » | « proche » | None, niveau) face au plus haut des 20 séances précédentes."""
    level, close = float(df["High"].iloc[-21:-1].max()), float(df["Close"].iloc[-1])
    if close > level:
        return "cassure", level
    return ("proche" if level - close <= 0.5 * atr else None), level


def detect(rows: list[dict], breakouts: dict, trades: list[dict], state: dict | None) -> tuple[list[dict], dict]:
    """Fonction pure. `breakouts` : {ticker du Top: (état, niveau)}. Renvoie (événements, nouvel état)."""
    first, old = state is None, state or {}
    events, new = [], {"soldes": [], "template": {}, "cassure": {}, "proche": {}}
    for t in trades:
        if t["statut"] not in ("CLOSED_SL", "CLOSED_TP"):
            continue
        key = f"{t['id']}:{t['ticker']}:{t['date_sortie']}"
        new["soldes"].append(key)
        if key not in old.get("soldes", []):
            events.append({"titre": f"{t['ticker']} {t['statut'][-2:]} touché",
                           "detail": f"trade {t['id']} clôturé le {t['date_sortie']} à {t['sortie']} : "
                                     f"{t['pnl']:+.2f} €, {t['r_multiple']:+.2f} R (simulé)"})

    def seen(kind: str, ticker: str, day: str) -> bool:
        last = old.get(kind, {}).get(ticker)
        new[kind][ticker] = day
        return first or (last is not None and _age(last, day) <= MEMOIRE_JOURS)

    dates = {m["ticker"]: m["date_barre"] for m in rows}
    for ticker, (kind, level) in breakouts.items():
        if kind is None:
            continue
        known = seen(kind, ticker, dates[ticker])
        # Un titre qui a cassé puis revient sous son niveau n'est pas une nouvelle approche.
        broke = old.get("cassure", {}).get(ticker)
        if kind == "proche" and broke and _age(broke, dates[ticker]) <= MEMOIRE_JOURS:
            known = True
        if not known:
            m = next(m for m in rows if m["ticker"] == ticker)
            verb = "clôture au-dessus de" if kind == "cassure" else "à moins de 0,5 ATR de"
            events.append({"titre": f"{ticker} {'cassure' if kind == 'cassure' else 'proche cassure'}",
                           "detail": f"{m['cloture']}, {verb} {level:.2f} (plus haut 20 j), "
                                     f"volume {m['volume_relatif_20j']} fois la moyenne"})
    for m in rows:
        if m["exclu"] is None and m["template_tendance"]["conforme"] and not seen("template", m["ticker"], m["date_barre"]):
            events.append({"titre": f"{m['ticker']} 8/8", "detail": f"passe à 8/8 au template, score {m['score']}"})

    latest = max(dates.values(), default=None)
    for kind in ("template", "cassure", "proche"):  # un titre absent ce soir reste en mémoire quelques jours
        for t, day in old.get(kind, {}).items():
            if t not in new[kind] and latest and _age(day, latest) <= MEMOIRE_JOURS:
                new[kind][t] = day
    return events, new


def _age(day: str, today: str) -> int:
    return (date.fromisoformat(today) - date.fromisoformat(day)).days


def title(events: list[dict], day: date) -> str:
    names = [e["titre"] for e in events]
    more = f" / +{len(names) - MAX_TITRE}" if len(names) > MAX_TITRE else ""
    return f"[Alerte Desk] {day:%d/%m} — " + " / ".join(names[:MAX_TITRE]) + more


def body(events: list[dict], summary: str) -> str:
    lines = "\n".join(f"- **{e['titre']}** : {e['detail']}" for e in events)
    summary = "\n".join(x for x in summary.splitlines() if not x.startswith(("<!--", "# ")))
    return (f"## Nouveautés\n\n{lines}\n\nPaper trading : trades simulés. Une alerte n'est pas un signal d'achat ; "
            f"tout candidat passe par le `risk-manager`.\n\n---\n{summary.strip()}\n\nTableau complet : `data/last_scan.md`\n")


def prepare(out: Path, rows: list[dict], top: list[dict], trades: list[dict], summary: str, day: date) -> list[dict]:
    """Met la mémoire à jour ; écrit titre.txt et corps.md dans `out` seulement s'il y a du nouveau."""
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else None
    levels = {m["ticker"]: breakout(market.load(m["ticker"])["df"], m["atr14"]) for m in top}
    events, new = detect(rows, levels, trades, state)
    STATE.write_text(json.dumps(new, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    if events:
        out.mkdir(parents=True, exist_ok=True)
        (out / "titre.txt").write_text(title(events, day), encoding="utf-8")
        (out / "corps.md").write_text(body(events, summary), encoding="utf-8")
    return events
