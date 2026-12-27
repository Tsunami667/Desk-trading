"""Scan quotidien : stops et objectifs des positions, puis entonnoir sur toute la watchlist.

  python3 scripts/scan.py                # scanne, écrit data/last_scan.md, affiche le Top
  python3 scripts/scan.py --reutiliser   # réaffiche le dernier scan s'il est encore à jour
  python3 scripts/scan.py --alertes DOSSIER   # réservé au workflow GitHub : prépare une Issue s'il y a du nouveau

La sortie standard s'arrête avant le tableau complet, qui reste dans data/last_scan.md.

Éligibilité : 252 séances d'historique, template >= template_min, prix > MM200, liquidité suffisante.
Score sur 100 (pondération conventionnelle, non optimisée ni backtestée) :
  40 template · 25 rang RS Mansfield · 15 rang momentum 6M/12M · 10 compression · 10 timing
Le score sert à trier ce qu'on regarde en premier. Ce n'est pas un signal d'achat.
"""
import argparse
import hashlib
import re
import sys
import time
from datetime import timedelta

import pandas as pd

import alerts
import check_exits
import costs
import fundamentals
import indicators as ind
import journal
import market
import regime
import risk_engine
import stats

OUT = market.DATA / "last_scan.md"
FULL = "## Tableau complet"


def setup(m: dict) -> str:
    """Étiquette descriptive, premier cas qui s'applique."""
    price, c = m["cloture"], m["compression"]
    if price >= 0.99 * m["plus_haut_20j"] and (m["volume_relatif_20j"] or 0) >= 1.5:
        return "cassure"
    if (c["atr_comprime"] or c["bollinger_squeeze"]) and price >= 0.90 * m["plus_haut_52s"]:
        return "base serrée"
    if m["atr14"] and any(m[k] and abs(price - m[k]) <= m["atr14"] for k in ("mm20", "mm50")):  # None si coté depuis peu
        return "sur moyenne"
    return "tendance"


def illiquid(cloture: float, volume_moyen: float, f: dict, age: int = 0) -> str | None:
    """Filtre de liquidité, commun au scan et au backtest : motif du rejet, ou None si le titre est retenu."""
    if age > 7:
        return "suspendu"
    if cloture <= f.get("prix_min", 0):
        return "cours"
    return "volume" if not cloture * (volume_moyen or 0) >= f["liquidite_min_millions"] * 1e6 else None


def exclusion(m: dict, f: dict) -> str | None:
    t = m["template_tendance"]
    if t["score"] is None:
        return "historique"
    if int(t["score"][0]) < f["template_min"]:
        return "template"
    if not t["criteres"]["prix_sup_mm200"]:
        return "sous MM200"
    return f"liquidité ({m['filtre_liquidite']})" if m["filtre_liquidite"] else None


def score(m: dict, rs_rank: float, mom_rank: float) -> float:
    c = m["compression"]
    timing = 5 * (50 < m["rsi14"] <= 70) + 5 * bool(m["macd_histogramme_en_hausse"])
    return round(40 * int(m["template_tendance"]["score"][0]) / 8 + 25 * rs_rank + 15 * mom_rank
                 + 5 * c["atr_comprime"] + 5 * c["bollinger_squeeze"] + timing, 1)


def rank(rows: list[dict], f: dict) -> tuple[list[dict], list[dict]]:
    """Ajoute score, motif d'exclusion et setup ; renvoie (top, tous les titres triés)."""
    rs = pd.Series({m["ticker"]: m["rs_mansfield"] for m in rows}, dtype=float).rank(pct=True)
    cs = {m["ticker"]: m["momentum"]["classement_watchlist"] for m in rows}
    for m in rows:
        t = m["ticker"]
        m["filtre_liquidite"] = illiquid(m["cloture"] / (100 if m["devise"] == "GBp" else 1), m["volume_moyen_20j"], f, m.get("age_jours") or 0)
        m["exclu"] = exclusion(m, f)
        complete = m["template_tendance"]["score"] is not None and cs[t] is not None
        m["score"] = score(m, rs[t], cs[t]["score"] / 100) if complete else None
        if not complete:
            m["exclu"] = "historique"
        m["setup"] = setup(m)
    rows = sorted(rows, key=lambda m: (m["exclu"] is not None, -(m["score"] or 0), m["ticker"]))
    ok = [m for m in rows if m["exclu"] is None]
    top = ok[:f["top_min"]] + [m for m in ok[f["top_min"]:f["top_max"]]
                               if m["score"] >= f["score_min_au_dela_du_top_min"]]
    return top, rows


def fingerprint() -> str:
    """Change si la watchlist, le journal ou un script change : un vieux scan n'est alors plus valable."""
    h = hashlib.sha256()
    for p in (market.WATCHLIST, journal.JOURNAL, risk_engine.CONFIG, costs.TTF, *sorted(market.Path(__file__).parent.glob("*.py"))):
        h.update(p.read_bytes())
    return h.hexdigest()[:12]


def close_between(start: pd.Timestamp, end: pd.Timestamp) -> bool:
    """Une clôture (Paris ou New York) a-t-elle eu lieu entre les deux ? Jours fériés ignorés."""
    for suffix in (".PA", ""):
        _, tz, close, _ = market.place("X" + suffix)
        day = start.tz_convert(tz).date()
        while day <= end.tz_convert(tz).date():
            if day.weekday() < 5 and start < pd.Timestamp(f"{day} {close}", tz=tz) + timedelta(minutes=15) <= end:
                return True
            day += timedelta(days=1)
    return False


def reusable(now: pd.Timestamp) -> str | None:
    if not OUT.exists():
        return None
    text = OUT.read_text(encoding="utf-8")
    m = re.match(r"<!-- releve=(\S+) empreinte=(\S+) -->", text)
    if not m or m[2] != fingerprint() or close_between(pd.Timestamp(m[1]), now):
        return None
    return text


def _t(headers: list[str], rows: list[list]) -> str:
    cell = lambda x: "N/A" if x is None else "oui" if x is True else "non" if x is False else str(x)
    line = lambda r: "|" + "|".join(cell(x) for x in r) + "|"
    return "\n".join([line(headers), "|" + "---|" * len(headers), *map(line, rows)])


def quality_cell(fd: dict) -> str | None:
    if not fd or fd["etiquette_fonda"] is None:
        return None
    note = "" if fd["score_fonda"] is None else f"{fd['score_fonda']} "
    return f"{note}{fd['etiquette_fonda']} ({fd['criteres_notes']})"


def earnings_cell(fd: dict, today: str, limit: int) -> str:
    """« 2027-01-28 (annoncée, 32 j) », ou « non vérifié ». En gras si la publication interdit un GO."""
    day, statut = fd.get("prochains_resultats"), fd.get("resultats_statut") or "non vérifié"
    if not day:
        return statut
    days = (pd.Timestamp(day) - pd.Timestamp(today)).days
    text = f"{day} ({statut}, {days} j)"
    return f"**{text} : PAS DE GO**" if days <= limit else text


def fonda_cells(fd: dict) -> list:
    v = lambda k: "N/A" if fd.get(k) is None else fd[k]
    return [fd.get("forward_pe"), fd.get("peg"), f"{v('croissance_ca_yoy_pct')} / {v('croissance_bpa_yoy_pct')}",
            f"{v('marge_operationnelle_pct')} / {v('roe_pct')}", fd.get("dette_sur_fonds_propres"),
            fd.get("free_cash_flow")]


def tier_line(t: dict, config: dict) -> str:
    if not t["controle_actif"]:
        return "**Palier de risque** : contrôle du drawdown désactivé.\n"
    risk = t["risque_max_par_trade_pct"]
    end = {"NOMINAL": "", "REDUIT": " Risque par trade réduit tant que le drawdown n'est pas repassé sous "
           f"{config['drawdown_control']['reduit_pct']:g} %.",
           "OBSERVATION": " **Nouvelles entrées bloquées** jusqu'à ta revue (`reinitialise_le` dans data/portfolio.json)."}[t["palier"]]
    return (f"**Palier de risque : {t['palier']}** · drawdown de la poche active {t['drawdown_pct']:g} % (max {t['drawdown_max_pct']:g} %) · "
            f"risque max par trade {risk:g} %, soit {config['capital'] * risk / 100:g} € · heat max {config['heat_max_pct']:g} %.{end}"
            + (f" Cours introuvables, estimés au prix de revient : {', '.join(t['cours_manquants'])}." if t.get("cours_manquants") else "") + "\n")


def positions_section(rows: list[dict], checked: dict, today: str) -> str:
    """Trades soldés par ce scan ou depuis 7 jours, puis positions ouvertes avec leur distance au stop et à l'objectif."""
    out = ["## Positions & Alertes SL/TP (simulées)\n"]
    since = (pd.Timestamp(today) - timedelta(days=7)).date().isoformat()
    closed = [r for r in rows if r["statut"].startswith("CLOSED") and (r["date_sortie"] >= since or r["id"] in checked["ids_soldes"])]
    if closed:
        out += ["**Trades clôturés récemment**\n",
                _t(["id", "Ticker", "Statut", "Sortie le", "Entrée", "Sortie (moy.)", "PnL brut €", "Frais €", "PnL net €", "R brut"],
                   [[r["id"], r["ticker"], f"**{r['statut']}**", r["date_sortie"], r["entree"], r["sortie"], r["pnl"], r["frais"], r["pnl_net"],
                     round(r["r_multiple"], 2)] for r in closed]) + "\n"]
    table = []
    for p in (r for r in rows if r["statut"] == "OPEN"):
        blank = [p["id"], p["ticker"], p["sens"], None, p["entree"], p["stop_actuel"], p["objectif"]] + [None] * 3
        if p["id"] in checked["ids_split"]:
            table.append(blank + ["**SPLIT : niveaux à ajuster**"])
            continue
        try:
            df = market.load(p["ticker"])["df"]
        except Exception:
            table.append(blank + ["**cours indisponible**"])
            continue
        price, atr, sign = float(df["Close"].iloc[-1]), float(ind.atr(df).iloc[-1]), 1 if p["sens"] == "long" else -1
        to_stop, to_goal = (price - p["stop_actuel"]) * sign / atr, (p["objectif"] - price) * sign / atr
        note = [x for ok, x in ((to_stop <= 1, "**PROCHE DU STOP**"), (to_goal <= 1, "**PROCHE DE L'OBJECTIF**"),
                                (p["tp1_date"], f"TP1 soldé le {p['tp1_date']}"),
                                (p["breakeven_date"], f"breakeven actif depuis le {p['breakeven_date']}")) if ok]
        note += [f"**CLÔTURE SOUS {x['mm']}** ({x['niveau']}) : sortie à décider" if sign == 1 else
                 f"**CLÔTURE AU-DESSUS DE {x['mm']}** ({x['niveau']}) : sortie à décider"
                 for x in checked["trailing"] if x["id"] == p["id"]]
        latent = (price - p["entree"]) * sign / abs(p["entree"] - p["stop_initial"])
        table.append([p["id"], p["ticker"], p["sens"], round(price, 2), p["entree"], p["stop_actuel"], p["objectif"],
                      round(to_stop, 1), round(to_goal, 1), round(latent, 2), ", ".join(note) or "RAS"])
    if table:
        out += ["**Positions ouvertes** (proche = à 1 ATR ou moins)\n",
                _t(["id", "Ticker", "Sens", "Clôture", "Entrée", "Stop", "Objectif", "ATR au stop", "ATR à l'objectif",
                    "R latent", "Alerte"], table) + "\n"]
    elif not closed:
        out += ["Aucune position ouverte.\n"]
    out += [f"**À VÉRIFIER** : {a}\n" for a in checked["alertes"]]
    return "\n".join(out)


def render(reg: dict, top: list[dict], rows: list[dict], funds: dict, positions: str, performance: str, errors: list[str],
           stamps: dict, f: dict) -> str:
    c = reg["contexte"]
    b = lambda x: f"{x['cloture']} ({'>' if x['sup_mm50'] else '<'} MM50, {'>' if x['sup_mm200'] else '<'} MM200)" if x else "N/A"
    ok = sum(m["exclu"] is None for m in rows)
    dates = sorted({m["date_barre"] for m in rows})
    out = [
        f"<!-- releve={stamps['releve']} empreinte={fingerprint()} -->",
        "# Dernier scan du desk\n",
        f"**Données** : Yahoo Finance, relevé le {stamps['releve']} · cours US du {stamps['us'] or 'N/A'}, "
        f"Paris du {stamps['paris'] or 'N/A'} · EUR/USD {c['EURUSD=X']['cloture'] if c['EURUSD=X'] else 'N/A'} "
        f"({stamps['fx'] or 'N/A'})  ",
        f"Barres du {dates[0]}" + (f" au {dates[-1]}" if len(dates) > 1 else "") + ". Scan automatique, sans avis : "
        "le score trie les titres à regarder, il ne recommande rien.  ",
        f"Collecte : {len(rows)}/{stamps['demandes']} titres en {stamps['duree_s']} s.\n",
        positions,
        performance,
        f"## Régime : {reg['regime']}\n",
        f"SPY {b(reg['SPY'])} · QQQ {b(reg['QQQ'])} · IWM {b(c['IWM'])} · VIX {reg['VIX']['niveau']}  ",
        f"CAC 40 {b(c['^FCHI'])} · Euro Stoxx 50 {b(c['^STOXX50E'])} · 10 ans US {c['^TNX']['cloture'] if c['^TNX'] else 'N/A'} %\n",
    ]
    why = [m.get("filtre_liquidite") for m in rows]
    out += [f"**Filtre de liquidité** (au moins {f['liquidite_min_millions'] * 1e3:g} k€ échangés par jour en moyenne sur 20 séances, "
            f"cours > {f.get('prix_min', 0):g} €) : **{why.count(None)} titres retenus, {len(why) - why.count(None)} écartés** "
            f"(volume : {why.count('volume')}, cours : {why.count('cours')}, sans cours depuis 7 jours : {why.count('suspendu')}).\n"]
    out += [f"## Top {len(top)} sur {len(rows)} titres scannés ({ok} éligibles)\n"]
    if top:
        head = ["Ticker", "Secteur", "Score", "Score Fonda", "Valo (Fwd P/E)", "PEG", "CA / BPA YoY %",
                "Marge op / ROE %", "Dette/FP", "FCF", "Setup", "Clôture", "ATR14", "Template", "RS indice local", "RS autres",
                "Mom 6M/12M %", "RSI", "MACD hausse", "ATR5/20", "Squeeze", "Vol rel", "MM20", "MM50", "MM200",
                "Haut 20j", "Bas 20j", "Haut 52s", "Résultats"]
        body = []
        for m in top:
            fd = funds.get(m["ticker"], {})
            body.append([m["ticker"], fd.get("secteur"), m["score"], quality_cell(fd), *fonda_cells(fd), m["setup"], m["cloture"], m["atr14"],
                         m["template_tendance"]["score"], f"{m['rs_mansfield']} ({m['benchmark']})",
                         " ".join(f"{k} {v}" for k, v in m["rs_mansfield_autres"].items()),
                         f"{m['momentum']['tsmom_6m_pct']} / {m['momentum']['tsmom_12m_pct']}", m["rsi14"],
                         m["macd_histogramme_en_hausse"], m["compression"]["ratio_atr5_atr20"],
                         m["compression"]["bollinger_squeeze"], m["volume_relatif_20j"], m["mm20"], m["mm50"], m["mm200"],
                         m["plus_haut_20j"], m["plus_bas_20j"], m["plus_haut_52s"], earnings_cell(fd, stamps["releve"][:10], stamps["resultats_jours"])])
        # Une colonne par titre : plus lisible et plus court qu'une ligne de 22 cellules.
        out += [_t(["Métrique"] + [r[0] for r in body], [[h] + [r[i] for r in body] for i, h in enumerate(head) if i]) + "\n"]
        weak = [f"{t} : " + ", ".join(d["signaux_fragilite"] or d["criteres_faibles"])
                for t, d in funds.items() if d["etiquette_fonda"] == "Fragile"]
        out += ["**Fragiles (à citer dans l'avocat du diable)** : " + (" · ".join(weak) or "aucun") + "\n"]
        missing = [f"{m['ticker']} : " + ", ".join(k for k, v in m["template_tendance"]["criteres"].items() if not v)
                   for m in top if not m["template_tendance"]["conforme"]]
        out += ["**Critères de template manquants** : " + (" · ".join(missing) or "aucun") + "\n"]
        corr = ind.correlation_matrix({m["ticker"]: ind.closes_by_day(m["ticker"]) for m in top})
        sec = lambda t: funds.get(t, {}).get("secteur")
        pairs = [(a, b_, corr.loc[a, b_]) for i, a in enumerate(corr) for b_ in list(corr)[i + 1:]]
        shown = [f"{a}/{b_} {r:.2f}" for a, b_, r in pairs if r == r and (r >= 0.70 or (sec(a) and sec(a) == sec(b_)))]
        out += ["**Corrélations 90 j (même secteur, ou ≥ 0,70)** : " + (" · ".join(shown) or "aucune paire") + "\n"]
    else:
        out += ["Aucun titre éligible.\n"]
    if errors:
        out += [f"**Sans données ({len(errors)})** : " + ", ".join(errors) + "\n"]
    out += [FULL + "\n",
            f"Exclusions : template < {f['template_min']}/8, prix sous MM200, filtre de liquidité, "
            "historique < 252 séances.\n",
            _t(["Ticker", "Clôture", "5j %", "Tpl", "RS", "Mom", "RSI", "ATR5/20", "Vol", "Setup", "Score", "Exclu"],
               [[m["ticker"], round(m["cloture"], 2), m["var_5j_pct"], m["template_tendance"]["score"], m["rs_mansfield"],
                 (m["momentum"]["classement_watchlist"] or {}).get("rang"), round(m["rsi14"]) if m["rsi14"] is not None else None,
                 m["compression"]["ratio_atr5_atr20"], m["volume_relatif_20j"], m["setup"], m["score"], m["exclu"] or ""]
                for m in rows]), ""]
    return "\n".join(out)


def run(alert_dir=None) -> str:
    # Avant le lot : la vérification lit chaque position seule, avec ses splits.
    start = time.monotonic()
    w, checked = market.watchlist(), check_exits.run()
    f = {"template_min": 6, "liquidite_min_millions": 10, "top_min": 5, "top_max": 8,
         "score_min_au_dela_du_top_min": 70} | w["filtre"]
    tickers = w["tickers"]
    if not tickers:
        raise ValueError("aucun ticker dans data/watchlist.json")
    market.preload(tickers + w["indices"])
    rows, errors = [], []
    for t in tickers:
        # Hors lot, on n'insiste pas ticker par ticker : c'est ce qui déclenche les blocages Yahoo.
        try:
            rows.append(ind.metrics(t)) if t in market._BATCH else errors.append(t)
        except Exception as e:
            errors.append(f"{t} ({type(e).__name__})")
    if len(rows) < 0.8 * len(tickers):
        raise ValueError(f"scan incomplet : {len(rows)}/{len(tickers)} titres reçus, last_scan.md inchangé. "
                         f"Dernière erreur : {(market.FETCH_ERRORS or ['aucune'])[-1]}")
    ranks = ind.cross_section({m["ticker"]: market.load(m["ticker"])["df"]["Close"] for m in rows})
    for m in rows:
        m["momentum"]["classement_watchlist"] = ranks.get(m["ticker"])
    reg = regime.compute()
    top, rows = rank(rows, f)
    funds = {}
    for m in top:
        try:
            funds[m["ticker"]] = fundamentals.fetch(m["ticker"])
        except Exception as e:
            errors.append(f"fondamentaux {m['ticker']} ({type(e).__name__})")
    stamps = {"releve": market.now_utc(), "us": market.quote_time("SPY"), "paris": market.quote_time("^FCHI"),
              "fx": market.quote_time("EURUSD=X"), "demandes": len(tickers), "duree_s": round(time.monotonic() - start),
              "resultats_jours": risk_engine.load_config()["resultats_alerte_jours"]}
    section = positions_section(journal.read(), checked, stamps["releve"][:10])
    held, config = journal.read(), risk_engine.load_config()
    perf = stats.render(stats.summary(held, config, stats.live(held, config)))
    try:
        tier = tier_line(risk_engine.current_tier(held, config), config)
    except Exception as e:
        tier = f"**Palier de risque : INCONNU** ({type(e).__name__}: {e}). Aucune entrée tant que le drawdown n'est pas calculable.\n"
    text = render(reg, top, rows, funds, tier + "\n" + section, perf, errors, stamps, f)
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(OUT)
    if alert_dir:
        alerts.prepare(market.Path(alert_dir), rows, top, journal.read(), text.split(FULL)[0],
                       pd.Timestamp.now(tz="Europe/Paris").date(), checked["trailing"])
    return text


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--reutiliser", action="store_true", help="évite un nouveau scan si aucune clôture n'a eu lieu depuis")
    p.add_argument("--alertes", metavar="DOSSIER")
    a = p.parse_args()
    text = (reusable(pd.Timestamp.now(tz="UTC")) if a.reutiliser and not a.alertes else None) or run(a.alertes)
    print(text.split(FULL)[0] + "Tableau complet : data/last_scan.md")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"ERREUR : {e}", file=sys.stderr)
        sys.exit(1)
