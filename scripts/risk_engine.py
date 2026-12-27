"""Moteur de risque du desk.

  python3 scripts/risk_engine.py heat    # heat, expositions, corrélations 90 j des positions ouvertes
  python3 scripts/risk_engine.py secteurs AAPL MSFT  # corrélations 90 j par secteur (positions incluses), et limites
  python3 scripts/risk_engine.py perf    # winrate, expectancy, drawdown, Sharpe, Kelly
  python3 scripts/risk_engine.py plan --ticker AAPL --entry 200 --target 224 \\
      [--stop 191 | --support 193 | --stop-atr 1.5] [--tp1 214 --tp1-pct 50] [--sens short] \
      [--resultats 2027-01-28 --resultats-source https://site-investisseurs...]

`plan` rend un verdict GO, WATCHLIST ou VETO. Stop : --stop (niveau exact), --support (0,25 ATR au-delà du support structurel) ou
--stop-atr (multiple d'ATR14, `stop_atr_defaut` si rien n'est précisé).

VETO      : une règle de risque est violée.
WATCHLIST : le risque est conforme, mais une condition de marché ne l'est pas.
Code retour de `plan` : 0 GO, 3 WATCHLIST, 2 VETO, 1 erreur (aucun verdict : ne vaut jamais un GO).
"""
import argparse
import json
import math
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import numpy as np

import costs

CONFIG = Path(__file__).resolve().parent.parent / "data" / "portfolio.json"
EPS = 1e-9
# Sites qui recopient ou estiment des dates : jamais une source officielle.
AGREGATEURS = ("yahoo.", "investing.com", "marketbeat.", "nasdaq.com", "zacks.", "tipranks.", "boursorama.",
               "zonebourse.", "marketscreener.", "tradingview.", "earningswhispers.", "google.")


def load_config() -> dict:
    """Réglages. En mode Core-Satellite, `capital` devient celui de la poche active, base de tous les calculs."""
    return active_pocket(json.loads(CONFIG.read_text()))


def active_pocket(c: dict) -> dict:
    cs, total = c.get("core_satellite") or {}, c.get("capital")
    if not cs.get("actif") or not total:
        return c | {"capital_total": total}
    if not 0 < cs["core_pct"] < 100:
        raise ValueError("core_pct doit être entre 0 et 100")
    return c | {"capital_total": total, "capital": round(total * (1 - cs["core_pct"] / 100), 2)}


def drawdown_tier(now: float, worst: float, config: dict) -> dict:
    """Palier de risque. `now` : drawdown actuel en % ; `worst` : le pire depuis la dernière réinitialisation.

    OBSERVATION se verrouille sur `worst` : un rebond ne suffit pas, il faut une revue du trader.
    """
    d = config.get("drawdown_control") or {}
    name, factor = "NOMINAL", 1.0
    if d.get("actif"):
        if worst >= d["observation_pct"] - EPS:
            name, factor = "OBSERVATION", 0.0
        elif now >= d["reduit_pct"] - EPS:
            name, factor = "REDUIT", d["reduit_facteur"]
    return {"palier": name, "facteur": factor, "drawdown_pct": round(now, 2), "drawdown_max_pct": round(worst, 2),
            "risque_max_par_trade_pct": config["risque_max_par_trade_pct"] * factor, "controle_actif": bool(d.get("actif"))}


def current_tier(rows: list[dict], config: dict) -> dict:
    """Palier de la poche active, d'après le journal et les dernières clôtures (positions latentes comprises)."""
    d = config.get("drawdown_control") or {}
    if not d.get("actif") or not rows or not config.get("capital"):
        return drawdown_tier(0.0, 0.0, config)
    import portfolio

    view, reset = portfolio.live(rows, config), d.get("reinitialise_le")
    equity = view["equity"]
    if reset:
        day = date.fromisoformat(reset).isoformat()
        kept = equity[equity.index >= day]
        # Le sommet repart de la valeur au jour de la revue.
        dd = portfolio.drawdowns(kept if len(kept) else equity.tail(1))
    else:
        dd = portfolio.drawdowns(equity, config["capital"])
    return drawdown_tier(float(dd.iloc[-1]), float(dd.max()), config) | {"cours_manquants": view["manquants"]}


def exposure(positions: list[dict]) -> dict:
    """Exposition (au prix d'entrée) et risque jusqu'au stop actuel, en devise du compte."""
    zero = lambda: {"exposition": 0.0, "risque": 0.0}
    out = zero() | {"par_ticker": {}, "par_secteur": {}, "par_devise": {}}
    for p in positions:
        sign = 1 if p["sens"] == "long" else -1
        qty_fx = p["quantite_restante"] * p["fx"]
        expo = p["entree"] * qty_fx
        risk = max(0.0, (p["entree"] - p["stop_actuel"]) * sign) * qty_fx
        for d in (out, out["par_ticker"].setdefault(p["ticker"], zero()),
                  out["par_secteur"].setdefault(p["secteur"], zero()),
                  out["par_devise"].setdefault(p["devise"], zero())):
            d["exposition"] += expo
            d["risque"] += risk
    return out


def evaluate(*, ticker, sens, entree, stop, objectif, atr, fx, config, positions, quantite=None,
             tp1=None, tp1_pct=50, secteur=None, correlations=None, devise=None, palier=None) -> dict:
    """Fonction pure : règles de risque et taille. `quantite` None => taille maximale autorisée.

    `correlations` : {ticker en position: corrélation des rendements avec le candidat}.
    `devise` : devise de cotation (défaut : celle du compte), pour les frais. Le R/R minimum s'entend net de frais.
    `palier` : sortie de drawdown_tier ; réduit le risque par trade ou bloque l'entrée.
    """
    c = config
    vetos, reserves = [], []
    nums = [entree, stop, objectif, atr, fx] + ([tp1] if tp1 is not None else [])
    if not all(math.isfinite(x) and x > 0 for x in nums):
        raise ValueError("entrée, stop, objectifs, ATR et taux de change doivent être des nombres > 0")
    if sens not in ("long", "short"):
        raise ValueError("sens doit valoir long ou short")
    if quantite is not None and not (math.isfinite(quantite) and quantite > 0):
        raise ValueError("la quantité doit être > 0")
    if not 0 < tp1_pct < 100:
        raise ValueError("tp1-pct doit être entre 0 et 100")
    sign = 1 if sens == "long" else -1
    risk_ps, gain_ps = (entree - stop) * sign, (objectif - entree) * sign
    if risk_ps <= 0:
        vetos.append("stop du mauvais côté de l'entrée")
    if gain_ps <= 0:
        vetos.append("objectif du mauvais côté de l'entrée")
    # Avec une sortie partielle, le gain visé est la moyenne pondérée des deux objectifs.
    gain_avg = gain_ps
    if tp1 is not None:
        g1 = (tp1 - entree) * sign
        if not 0 < g1 < gain_ps:
            vetos.append("TP1 hors de l'intervalle entrée - objectif final")
        gain_avg = g1 * tp1_pct / 100 + gain_ps * (1 - tp1_pct / 100)

    rr = gain_avg / risk_ps if risk_ps > 0 else None
    stop_atr = risk_ps / atr
    if risk_ps > 0:
        if stop_atr < c["stop_atr_min"] - EPS:
            vetos.append(f"stop trop serré : {stop_atr:.2f} ATR (min {c['stop_atr_min']})")
        if stop_atr > c["stop_atr_max"] + EPS:
            vetos.append(f"stop trop large : {stop_atr:.2f} ATR (max {c['stop_atr_max']})")
        if gain_ps > 0 and rr < c["ratio_rr_min"] - EPS:
            vetos.append(f"R/R {rr:.2f} inférieur au minimum {c['ratio_rr_min']}")

    # Corrélation effective : positive si les deux lignes gagnent et perdent ensemble.
    sens_pos = {p["ticker"]: (1 if p["sens"] == "long" else -1) for p in positions}
    corr = {t: round(r * sign * sens_pos.get(t, 1), 2) for t, r in (correlations or {}).items()}
    for t, r in corr.items():
        if r >= c["correlation_veto"]:
            vetos.append(f"corrélation {r} avec {t} (veto à partir de {c['correlation_veto']})")
        elif r >= c["correlation_alerte"]:
            reserves.append(f"corrélation {r} avec {t} (alerte à partir de {c['correlation_alerte']})")

    out = {
        "ticker": ticker, "sens": sens, "secteur": secteur, "entree": entree, "stop": round(stop, 4),
        "tp1": tp1, "tp1_pct": tp1_pct if tp1 is not None else None, "objectif": objectif,
        "atr14": atr, "fx": round(fx, 6), "devise_compte": c["devise"], "stop_en_atr": round(stop_atr, 2),
        "ratio_rr": round(rr, 2) if rr is not None else None,
        "ratio_rr_objectif_final": round(gain_ps / risk_ps, 2) if risk_ps > 0 else None,
        "taux_reussite_equilibre_pct": round(100 / (1 + rr), 1) if rr and rr > 0 else None,
        "correlations": corr, "quantite": None,
    }
    if palier and palier["palier"] == "OBSERVATION":
        vetos.append(f"mode OBSERVATION : drawdown de {palier['drawdown_max_pct']} % atteint, nouvelles entrées bloquées "
                     "jusqu'à la revue du trader")
    risk_pct = c["risque_max_par_trade_pct"] * (palier["facteur"] if palier and palier["palier"] == "REDUIT" else 1)
    capital = c.get("capital")
    if not capital or capital <= 0:
        vetos.append("capital non renseigné dans data/portfolio.json : taille de position incalculable")
    elif risk_ps > 0:
        pct = lambda k: capital * c[k] / 100
        cur = exposure(positions)
        none = {"exposition": 0.0, "risque": 0.0}
        same, sect = cur["par_ticker"].get(ticker, none), cur["par_secteur"].get(secteur, none)
        # Marge restante, en devise du compte. Le risque max par trade s'entend par ticker.
        limits = {
            "risque par trade": (capital * risk_pct / 100 - same["risque"], risk_ps * fx),
            "portfolio heat": (pct("heat_max_pct") - cur["risque"], risk_ps * fx),
            "taille de la ligne": (pct("position_max_pct") - same["exposition"], entree * fx),
            "exposition totale": (pct("exposition_max_pct") - cur["exposition"], entree * fx),
        }
        if secteur:
            limits["concentration sectorielle"] = (pct("secteur_max_pct") - sect["exposition"], entree * fx)
            limits["risque sectoriel"] = (pct("secteur_risque_max_pct") - sect["risque"], risk_ps * fx)
            lines = {p["ticker"] for p in positions if p["secteur"] == secteur} | {ticker}
            if len(lines) > c["secteur_max_positions"]:
                vetos.append(f"{len(lines)} positions dans le secteur {secteur} (max {c['secteur_max_positions']})")
        else:
            reserves.append("secteur inconnu : concentration sectorielle non contrôlée")
        sizes = {k: max(0, math.floor(room / unit + EPS)) for k, (room, unit) in limits.items()}
        factor = min(sizes, key=sizes.get)
        qmax = sizes[factor]
        q = qmax if quantite is None else quantite
        if qmax == 0:
            vetos.append(f"aucune action possible : limite « {factor} » atteinte")
        elif q > qmax:
            vetos.append(f"quantité {q:g} supérieure au maximum {qmax} (limite « {factor} »)")
        share = lambda x: round(x / capital * 100, 2)
        amount, risk = q * entree * fx, q * risk_ps * fx
        sect_after = share(sect["exposition"] + amount)
        if secteur and sect["exposition"] > 0 and sect_after >= c["secteur_alerte_pct"]:
            reserves.append(f"secteur {secteur} à {sect_after} % du capital (alerte à {c['secteur_alerte_pct']} %)")
        out |= {
            "quantite": q, "quantite_max": qmax, "facteur_limitant": factor,
            "quantite_tp1": math.floor(q * tp1_pct / 100 + EPS) if tp1 is not None else None,
            "montant_position": round(amount, 2), "position_pct": share(amount),
            "risque_montant": round(risk, 2), "risque_pct": share(risk),
            "gain_vise": round(q * gain_avg * fx, 2),
            "heat_avant_pct": share(cur["risque"]), "heat_apres_pct": share(cur["risque"] + risk),
            "exposition_apres_pct": share(cur["exposition"] + amount),
            "secteur_apres_pct": sect_after if secteur else None,
            "secteur_risque_apres_pct": share(sect["risque"] + risk) if secteur else None,
            "positions_ouvertes": sorted(cur["par_ticker"]),
        }
    fees = out["frais_estimes"] = costs.plan_costs(out, devise or c["devise"], c)
    # Le R/R brut insuffisant est déjà un veto plus haut : inutile de le dire deux fois.
    if fees and fees["aller_retour_a_l_objectif"] > 0 and rr >= c["ratio_rr_min"] - EPS:
        rr_net = (out["gain_vise"] - fees["aller_retour_a_l_objectif"]) / fees["perte_au_stop_nette"]
        if rr_net < c["ratio_rr_min"] - EPS:
            vetos.append(f"R/R net de frais {rr_net:.2f} inférieur au minimum {c['ratio_rr_min']} (brut : {rr:.2f})")
    return {"verdict": verdict(vetos, reserves), "vetos": vetos, "reserves": reserves, **out}


def fx_impact(montant: float, risque: float, gain: float, capital: float, choc_pct: float) -> dict:
    """Effet, sur une ligne longue, d'une hausse de la devise du compte (EUR/USD qui monte)."""
    k = 1 + choc_pct / 100
    loss = montant - montant / k
    at_stop = montant - (montant - risque) / k
    return {"choc_pct": choc_pct, "perte_change_seul": round(loss, 2),
            "perte_change_seul_pct": round(loss / capital * 100, 2),
            "perte_au_stop_avec_choc": round(at_stop, 2),
            "perte_au_stop_avec_choc_pct": round(at_stop / capital * 100, 2),
            "hausse_paire_annulant_le_gain_vise_pct": round(gain / montant * 100, 1) if montant else None}


def fundamental_alert(f: dict, sens: str) -> str | None:
    """Alerte obligatoire pour l'achat d'une valeur Fragile. Elle ne change pas le verdict."""
    if sens != "long" or f.get("etiquette_fonda") != "Fragile":
        return None
    why = f["signaux_fragilite"] or [f"score {f['score_fonda']}/100, points faibles : " + ", ".join(f["criteres_faibles"])]
    return "FONDAMENTAUX FRAGILES, à citer dans l'avocat du diable : " + " ; ".join(why)


def verdict(vetos, reserves) -> str:
    return "VETO" if vetos else "WATCHLIST" if reserves else "GO"


def market_checks(sens: str, regime: str, m: dict, entree: float) -> tuple[list, list]:
    """Conditions de marché : (réserves => WATCHLIST, simples alertes)."""
    reserves, alertes = [], []
    if sens == "long":
        if regime == "DEFAVORABLE":
            reserves.append("régime de marché DEFAVORABLE : biais haussier non validé")
        t = m["template_tendance"]
        if not t["conforme"]:
            ko = [k for k, ok in t["criteres"].items() if not ok] or [t.get("note")]
            reserves.append("template de tendance non conforme : " + ", ".join(ko))
    elif regime == "FAVORABLE":
        reserves.append("vente à découvert dans un régime FAVORABLE")
    if regime == "NEUTRE":
        alertes.append("régime de marché NEUTRE")
    if m["age_jours"] > 5:
        reserves.append(f"cours anciens : dernière barre du {m['date_barre']}")
    if abs(entree - m["dernier_prix"]) > m["atr14"]:
        alertes.append(f"entrée à plus de 1 ATR du dernier prix ({m['dernier_prix']})")
    return reserves, alertes


def earnings_check(f: dict, today: date, limit: int, official: tuple | None = None) -> tuple[list, list, list]:
    """Règle stricte : aucun GO à `limit` jours calendaires ou moins d'une publication.

    `official` : (date, lien) lue sur une source officielle ; elle prime sur Yahoo et peut motiver un veto.
    Une date Yahoo, même « annoncée », ne donne qu'un WATCHLIST. Une date non vérifiée aussi : on ne peut pas
    exclure une publication imminente. Renvoie (vetos, réserves, alertes).
    """
    yahoo, statut = f["prochains_resultats"], f["resultats_statut"]
    if official:
        day, url = official
        days = (day - today).days
        if days < 0:
            raise ValueError(f"date officielle de résultats déjà passée : {day}")
        gap = [f"Yahoo donne une autre date de résultats ({yahoo}, {statut})"] if yahoo and yahoo != day.isoformat() else []
        if days <= limit:
            return [f"résultats dans {days} j ({day}, officiel : {url}), minimum {limit + 1} j"], [], gap
        return [], [], gap
    if statut == "sans objet":
        return [], [], []
    if yahoo and (days := (date.fromisoformat(yahoo) - today).days) <= limit:
        return [], [f"résultats dans {days} j ({yahoo}, {statut} selon Yahoo) : pas de GO avant la publication"], []
    if statut == "non vérifié":
        return [], [f"date de résultats non vérifiée ({f['resultats_detail']}) : fournir une date officielle"], []
    return [], [], [f"résultats le {yahoo} ({days} j), date {statut} selon Yahoo, non officielle"]


def official_date(day: str | None, url: str | None) -> tuple | None:
    if not day and not url:
        return None
    if not day or not url:
        raise ValueError("--resultats et --resultats-source vont ensemble")
    host = urlparse(url).hostname or ""
    if not url.startswith("https://") or any(x in host for x in AGREGATEURS):
        raise ValueError(f"source non officielle : {url}")
    return date.fromisoformat(day), url


def net(r: dict) -> float:
    """PnL après frais ; égal au PnL brut si aucun frais n'a été enregistré."""
    return r["pnl"] if r.get("pnl_net") is None else r["pnl_net"]


def kelly(rs: list[float], min_trades: int) -> dict | None:
    """f* = p - (1 - p) / b, en part du capital risquée par trade ; None sans gain ou sans perte."""
    wins, losses = [r for r in rs if r > 0], [-r for r in rs if r < 0]
    if not wins or not losses:
        return None
    p, b = len(wins) / len(rs), (sum(wins) / len(wins)) / (sum(losses) / len(losses))
    f = p - (1 - p) / b
    return {"f_etoile_pct": round(f * 100, 2), "kelly_025_pct": round(max(0, f) * 25, 2),
            "kelly_050_pct": round(max(0, f) * 50, 2), "ratio_gain_perte": round(b, 2),
            "fiable": len(rs) >= min_trades}


def performance(closed: list[dict], config: dict) -> dict:
    """Statistiques sur les trades entièrement clos."""
    done = sorted(closed, key=lambda r: (r["date_sortie"], r["id"]))
    n, need = len(done), config["trades_min_stats"]
    out = {"trades_clos": n, "avertissement": None if n >= need else
           f"échantillon de {n} trades, inférieur à {need} : statistiques et Kelly non significatifs"}
    if not n:
        return out
    rs, pnl = np.array([r["r_multiple"] for r in done]), np.array([r["pnl"] for r in done])
    after = np.array([net(r) for r in done])
    factor = lambda x: round(float(x[x > 0].sum() / -x[x < 0].sum()), 2) if (x < 0).any() else None
    # Le sommet de départ est 0 : une série qui commence par des pertes est déjà en drawdown.
    dd = lambda x: float((np.maximum.accumulate(np.r_[0, x.cumsum()]) - np.r_[0, x.cumsum()]).max())
    days = (date.fromisoformat(done[-1]["date_sortie"])
            - min(date.fromisoformat(r["date_entree"]) for r in done)).days
    sharpe = None
    if n >= 2 and days >= 90 and rs.std(ddof=1) > 1e-12:
        sharpe = round(float(rs.mean() / rs.std(ddof=1) * math.sqrt(n * 365.25 / days)), 2)
    setups = {}
    for r in done:
        s = setups.setdefault(r["setup"] or "non précisé", {"trades": 0, "total_r": 0.0})
        s["trades"] += 1
        s["total_r"] = round(s["total_r"] + r["r_multiple"], 2)
    capital = config.get("capital")
    return out | {
        "winrate_pct": round(float((rs > 0).mean() * 100), 1),
        "expectancy_r": round(float(rs.mean()), 2),
        "gain_moyen_r": round(float(rs[rs > 0].mean()), 2) if (rs > 0).any() else None,
        "perte_moyenne_r": round(float(rs[rs < 0].mean()), 2) if (rs < 0).any() else None,
        "winrate_pct_net": round(float((after > 0).mean() * 100), 1),
        "profit_factor": factor(pnl), "profit_factor_net": factor(after),
        "pnl_total": round(float(pnl.sum()), 2), "pnl_total_net": round(float(after.sum()), 2),
        "frais_total": round(float(pnl.sum() - after.sum()), 2),
        "expectancy_montant": round(float(pnl.mean()), 2), "expectancy_montant_net": round(float(after.mean()), 2),
        "max_drawdown_r": round(dd(rs), 2),
        "max_drawdown_montant": round(dd(pnl), 2),
        "max_drawdown_montant_net": round(dd(after), 2),
        "max_drawdown_pct_capital_reference": round(dd(pnl) / capital * 100, 2) if capital else None,
        "max_drawdown_pct_capital_reference_net": round(dd(after) / capital * 100, 2) if capital else None,
        # Par trade, annualisé par la fréquence des trades ; sans taux sans risque, trades supposés indépendants.
        "sharpe_estime": sharpe,
        "kelly": kelly(rs.tolist(), need),
        "trades_sous_derogation": sum(bool(r["derogation"]) for r in done),
        "par_setup": setups,
    }


def portfolio(positions: list[dict], config: dict, corr=None) -> dict:
    """Heat, expositions et corrélations des positions ouvertes."""
    cur, capital = exposure(positions), config.get("capital")
    share = lambda x: round(x / capital * 100, 2) if capital else None
    line = lambda d: {"exposition_pct": share(d["exposition"]), "risque_pct": share(d["risque"])}
    out = {
        "devise_compte": config["devise"], "capital_renseigne": bool(capital), "positions": len(positions),
        "heat_montant": round(cur["risque"], 2), "heat_pct": share(cur["risque"]), "heat_max_pct": config["heat_max_pct"],
        "heat_depasse": cur["risque"] > capital * config["heat_max_pct"] / 100 + EPS if capital else None,
        "exposition_pct": share(cur["exposition"]),
        "par_ticker": {k: line(v) for k, v in cur["par_ticker"].items()},
        "par_secteur": {k: line(v) for k, v in cur["par_secteur"].items()},
        "par_devise": {k: line(v) for k, v in cur["par_devise"].items()},
        "correlations_90j": {}, "paires_correlees": [],
    }
    if corr is not None:
        out["correlations_90j"] = {a: {b: None if v != v else round(float(v), 2) for b, v in row.items()}
                                   for a, row in corr.to_dict("index").items()}
        t = list(corr)
        out["paires_correlees"] = [
            {"paire": [a, b], "correlation": round(float(corr.loc[a, b]), 2)}
            for i, a in enumerate(t) for b in t[i + 1:] if corr.loc[a, b] >= config["correlation_alerte"]]
    return out


def cmd_heat() -> int:
    import indicators as ind
    import journal

    pos = journal.open_positions()
    t = list(dict.fromkeys(p["ticker"] for p in pos))
    corr = ind.correlation_matrix({k: ind.closes_by_day(k) for k in t}) if len(t) > 1 else None
    c = load_config()
    print(json.dumps({"palier_de_risque": current_tier(journal.read(), c)} | portfolio(pos, c, corr), ensure_ascii=False, indent=1))
    return 0


def sector_view(sectors: dict, positions: list[dict], corr, config: dict) -> list[dict]:
    """Par secteur : corrélations 90 j entre titres et marge restante face aux limites."""
    cur, capital, out = exposure(positions), config.get("capital"), []
    for s in sorted({v for v in sectors.values() if v}):
        t = [k for k, v in sectors.items() if v == s]
        used = cur["par_secteur"].get(s, {"risque": 0.0, "exposition": 0.0})
        share = lambda x: round(x / capital * 100, 2) if capital else None
        out.append({
            "secteur": s, "tickers": t,
            "correlations_90j": {f"{a}/{b}": None if corr.loc[a, b] != corr.loc[a, b] else round(float(corr.loc[a, b]), 2)
                                 for i, a in enumerate(t) for b in t[i + 1:]},
            "positions": len({p["ticker"] for p in positions if p["secteur"] == s}),
            "positions_max": config["secteur_max_positions"],
            "risque_pct": share(used["risque"]), "risque_max_pct": config["secteur_risque_max_pct"],
            "exposition_pct": share(used["exposition"]), "exposition_max_pct": config["secteur_max_pct"],
        })
    return out


def cmd_sectors(tickers: list[str]) -> int:
    import fundamentals
    import indicators as ind
    import journal
    import market

    pos = journal.open_positions()
    sectors, closes, err = {p["ticker"]: p["secteur"] for p in pos}, {}, {}
    for t in dict.fromkeys(tickers + list(sectors)):
        try:
            closes[t] = ind.closes_by_day(t)
            sectors.setdefault(t, fundamentals.fetch(t)["secteur"])
        except Exception as e:
            err[t] = f"{type(e).__name__}: {e}"
    sectors = {t: s for t, s in sectors.items() if t in closes}
    print(json.dumps({"releve_a": market.now_utc(),
                      "secteurs": sector_view(sectors, pos, ind.correlation_matrix(closes), load_config()),
                      "secteur_inconnu": [t for t, s in sectors.items() if not s], "erreurs": err},
                     ensure_ascii=False, indent=1))
    return 0


def cmd_perf() -> int:
    import journal

    done = [r for r in journal.read() if r["statut"].startswith("CLOSED")]
    print(json.dumps(performance(done, load_config()), ensure_ascii=False, indent=1))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("heat")
    sub.add_parser("secteurs").add_argument("tickers", nargs="*", type=str.upper)
    sub.add_parser("perf")
    p = sub.add_parser("plan")
    p.add_argument("--ticker", required=True, type=str.upper)
    p.add_argument("--sens", choices=["long", "short"], default="long")
    p.add_argument("--entry", required=True, type=float)
    p.add_argument("--target", required=True, type=float, help="objectif final")
    p.add_argument("--tp1", type=float, help="objectif partiel")
    p.add_argument("--tp1-pct", type=float, default=50, help="part soldée au TP1, en %%")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--stop", type=float)
    g.add_argument("--support", type=float, help="support (résistance pour un short) à protéger")
    g.add_argument("--stop-atr", type=float)
    p.add_argument("--quantite", type=float, help="taille à contrôler (défaut : taille max autorisée)")
    p.add_argument("--resultats", metavar="AAAA-MM-JJ", help="prochaine publication, lue sur une source officielle")
    p.add_argument("--resultats-source", metavar="URL", help="lien de cette source (société, SEC, AMF, Euronext)")
    a = parser.parse_args()
    return {"heat": cmd_heat, "secteurs": lambda: cmd_sectors(a.tickers), "perf": cmd_perf, "plan": lambda: cmd_plan(a)}[a.cmd]()


def cmd_plan(a) -> int:
    import fundamentals
    import indicators as ind
    import journal
    import market
    import regime

    official = official_date(a.resultats, a.resultats_source)
    c, rows = load_config(), journal.read()
    positions = [r for r in rows if r["statut"] == "OPEN"]
    m, f = ind.metrics(a.ticker), fundamentals.fetch(a.ticker)
    atr = m["atr14"]
    if not atr:
        raise ValueError("historique insuffisant pour calculer l'ATR14")
    sign = 1 if a.sens == "long" else -1
    if a.stop is not None:
        stop = a.stop
    elif a.support is not None:
        stop = a.support - sign * 0.25 * atr
    else:
        stop = a.entry - sign * (c["stop_atr_defaut"] if a.stop_atr is None else a.stop_atr) * atr

    others = list(dict.fromkeys(p["ticker"] for p in positions if p["ticker"] != a.ticker))
    quote = market.fx_quote(m["devise"], c["devise"])
    row = ind.correlation_matrix({t: ind.closes_by_day(t) for t in [a.ticker] + others}).loc[a.ticker]
    known = {t: float(row[t]) for t in others if row[t] == row[t]}
    r = evaluate(ticker=a.ticker, sens=a.sens, entree=a.entry, stop=stop, objectif=a.target, atr=atr,
                 fx=quote["fx"], config=c, positions=positions, quantite=a.quantite,
                 tp1=a.tp1, tp1_pct=a.tp1_pct, secteur=f["secteur"], correlations=known, devise=m["devise"],
                 palier=current_tier(rows, c))
    r["reserves"] += [f"corrélation avec {t} incalculable (historique commun trop court)"
                      for t in others if t not in known]
    reg = regime.compute()["regime"]
    reserves, alertes = market_checks(a.sens, reg, m, a.entry)
    vetos, res_dates, al_dates = earnings_check(f, date.today(), c["resultats_alerte_jours"], official)
    r["vetos"] += vetos
    r["reserves"] += reserves + res_dates
    alertes += al_dates
    r["palier_de_risque"] = current_tier(rows, c)
    r["resultats"] = {"date": official[0].isoformat() if official else f["prochains_resultats"],
                      "statut": "officielle" if official else f["resultats_statut"],
                      "source": official[1] if official else "Yahoo Finance"}
    fragile = fundamental_alert(f, a.sens)
    if fragile:
        alertes.insert(0, fragile)
    r["fondamentaux"] = {k: f[k] for k in ("score_fonda", "etiquette_fonda", "criteres_notes", "forward_pe", "peg")}

    perf = performance([x for x in rows if x["statut"].startswith("CLOSED")], c)
    k = perf.get("kelly")
    if k and k["fiable"] and k["kelly_025_pct"] < c["risque_max_par_trade_pct"]:
        r["reserves"].append(f"Kelly 0,25 ({k['kelly_025_pct']} %) inférieur au risque max par trade")
    ev = None
    if "winrate_pct" in perf and r["ratio_rr"] is not None:
        # Hypothèse : le winrate passé s'applique à ce plan, et une perte vaut 1 R.
        ev = round(perf["winrate_pct"] / 100 * (r["ratio_rr"] + 1) - 1, 2)
    change = None
    if quote["paire"]:
        change = {k: quote[k] for k in ("paire", "cours", "horodatage")}
        if r["quantite"] and a.sens == "long":
            change |= fx_impact(r["montant_position"], r["risque_montant"], r["gain_vise"], c["capital"],
                                c["choc_change_pct"])
    r |= {"source": "Yahoo Finance", "releve_a": market.now_utc(), "dernier_prix": m["dernier_prix"],
          "horodatage_prix": m["horodatage_prix"], "change": change}
    r |= {"verdict": verdict(r["vetos"], r["reserves"]), "devise": m["devise"], "regime": reg,
          "esperance_du_plan_r": ev, "kelly": k, "avertissement_stats": perf["avertissement"], "alertes": alertes}
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return {"GO": 0, "WATCHLIST": 3, "VETO": 2}[r["verdict"]]


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"ERREUR : {e}", file=sys.stderr)
        sys.exit(1)
