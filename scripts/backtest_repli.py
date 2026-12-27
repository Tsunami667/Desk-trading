"""Laboratoire PEA-PME : achat sur repli en tendance haussière longue. Une seule hypothèse, sans variante de réglage.

  python3 scripts/backtest_repli.py     # écrit data/backtest_pea_pme_repli.md et data/backtest_pea_pme_repli_trades.csv

RÈGLES FIGÉES AVANT LE PREMIER RÉSULTAT (voir l'historique git).

Signal, à la clôture de J, avec les seules données connues à J :
  - clôture > MM200, et MM200 plus haute que 20 séances plus tôt ;
  - liquidité du filtre de data/watchlist.json (150 000 € par jour sur 20 séances, cours réellement coté > 2 €) ;
  - repli : RSI(2) de Wilder < 10, OU clôture sous la MM5 pour la 3e séance de suite au moins. L'un des deux suffit.
Entrée : Open de J+1 (séance suivante du titre, 7 jours au plus). Slippage compris dans le prix payé.
Stop : prix payé - 2,5 ATR(14) de J. Actif dès le jour d'entrée ; un gap sous le stop est exécuté à l'Open.
Sortie normale : première clôture > MM5 à partir du jour d'entrée, vente à l'Open suivant.
Sortie temporelle : à la 10e clôture en position (le jour d'entrée compte pour 1), vente à l'Open suivant.
Un titre détenu la veille au soir n'est pas racheté à l'Open. Ni breakeven, ni objectif de prix.

Priorité si plusieurs signaux le même jour : RSI(2) le plus bas, puis ordre alphabétique.
Risque : 1 % au plus par trade et limites du desk, comme pour la cassure (heat 5 %, ligne 20 %, secteurs, corrélations,
pas d'entrée à 10 jours ou moins d'une publication connue). Le R/R minimum de 2 ne s'applique pas : il n'y a pas d'objectif de prix.
Le régime de marché n'est pas filtré, car l'hypothèse ne le prévoit pas. Référence : sans paliers de drawdown, comme le -17,9 % de la cassure.

Verdict : « avantage démontré » seulement si l'intervalle à 95 % du R moyen net dépasse zéro par tirage de trades ET par
tirage de semaines entières, car les replis arrivent souvent groupés.
"""
import argparse
import csv
import sys
from collections import Counter

import numpy as np
import pandas as pd

import backtest as bt
import costs
import indicators as ind
import market
import portfolio
import risk_engine

REPORT, TRADES = market.DATA / "backtest_pea_pme_repli.md", market.DATA / "backtest_pea_pme_repli_trades.csv"
TREND, SLOPE, FAST, RSI_N, RSI_MAX, BELOW, ATR_K, MAX_DAYS = 200, 20, 5, 2, 10, 3, 2.5, 10
SLIPPAGES = (0.0, 0.05, 0.20, 0.40)
_n = portfolio.num


def indicators(x: pd.DataFrame) -> pd.DataFrame:
    """`x` : ligne de backtest.features. La ligne J n'utilise que les séances <= J."""
    c, out = x["Close"], x[["Open", "High", "Low", "Close", "atr", "echanges", "reel"]].copy()
    trend, out["mm5"], out["rsi2"] = ind.sma(c, TREND), ind.sma(c, FAST), ind.rsi(c, RSI_N)
    out["tendance"] = (c > trend) & (trend > trend.shift(SLOPE))
    out["repli"] = (out["rsi2"] < RSI_MAX) | ((c < out["mm5"]).rolling(BELOW).sum() == BELOW)
    return out


def signals(d: dict, table: dict, f: dict, start: pd.Timestamp) -> list[dict]:
    out = []
    for t, x in table.items():
        ok = x["tendance"] & x["repli"] & x["atr"].gt(0) & bt.tradable(x, f) & (x.index >= start)
        for i in np.flatnonzero(ok):
            if i + 1 >= len(x) or (x.index[i + 1] - x.index[i]).days > 7:
                continue
            r = x.iloc[i]
            out.append({"ticker": t, "signal": x.index[i], "jour": x.index[i + 1], "atr": float(r["atr"]), "rsi2": float(r["rsi2"]), "echanges": float(r["echanges"])})
    return sorted(out, key=lambda s: (s["jour"], s["rsi2"], s["ticker"]))


def simulate(d: dict, table: dict, sigs: list[dict], config: dict, sector: dict, start: pd.Timestamp, slippage: float = bt.SLIPPAGE) -> dict:
    slip, base, realised = slippage / 100, config["capital"], 0.0
    cfg = config | {"ratio_rr_min": 0}
    orders, pos, closed, curve, invested, ignored = {}, [], [], {}, {}, Counter()
    peak, worst, tier, locked = base, 0.0, risk_engine.drawdown_tier(0.0, 0.0, config), None
    for s in sigs:
        orders.setdefault(s["jour"], []).append(s)

    def close(p, day, level, why):
        nonlocal realised
        price, q = level * (1 - slip), p["quantite_restante"]
        fee = costs.order_cost(price * q, "EUR", config)
        gross, risk = (price - p["entree"]) * q, (p["entree"] - p["stop_initial"]) * q
        realised += gross - fee
        pos.remove(p)
        closed.append({"id": len(closed) + 1, "ticker": p["ticker"], "secteur": p["secteur"], "devise": "EUR", "signal": p["signal"].date().isoformat(),
                       "date_entree": p["date_entree"].date().isoformat(), "date_sortie": day.date().isoformat(), "seances": p["seances"], "quantite": q,
                       "ouverture": p["ouverture"], "entree": p["entree"], "stop_initial": p["stop_initial"], "niveau_sortie": level, "sortie": price,
                       "raison": why, "part_volume": p["part_volume"], "fx_entree": 1.0, "fx_sortie": 1.0, "publication": p["publication"],
                       "pnl": gross, "frais": p["frais"] + fee, "pnl_net": gross - p["frais"] - fee, "r_multiple": gross / risk,
                       "r_net": (gross - p["frais"] - fee) / risk, "setup": "repli", "derogation": ""})

    for day in d["days"][d["days"] >= start]:
        held = {p["ticker"] for p in pos}
        # 1. Ventes décidées la veille au soir ou avant, à l'Open. Elles libèrent la place des achats du même Open.
        for p in list(pos):
            if p["vendre"] and day in table[p["ticker"]].index:
                close(p, day, float(table[p["ticker"]].at[day, "Open"]), p["vendre"])
        # 2. Achats à l'Open.
        for s in orders.get(day, []):
            t = s["ticker"]
            if t in held:
                ignored["titre déjà en portefeuille"] += 1
                continue
            o = float(table[t].at[day, "Open"])
            fill, stop = o * (1 + slip), o * (1 + slip) - ATR_K * s["atr"]
            if stop <= 0:
                ignored["stop sous zéro"] += 1
                continue
            corr = {p["ticker"]: bt.correlation(d, t, p["ticker"], s["signal"]) for p in pos}
            # Objectif fictif lointain : le moteur en exige un, la stratégie n'en a pas.
            r = risk_engine.evaluate(ticker=t, sens="long", entree=fill, stop=stop, objectif=fill * 10, atr=s["atr"], fx=1.0, devise="EUR",
                                     config=cfg | {"capital": min(base, base + realised)}, positions=pos, secteur=sector.get(t),
                                     correlations={k: v for k, v in corr.items() if v == v}, palier=tier)
            if r["verdict"] != "GO" or any(v != v for v in corr.values()):
                ignored[bt._reason(r) or "corrélation incalculable"] += 1
                continue
            due = bt.next_known(d["resultats"].get(t), day.date())
            if due and (due - day.date()).days <= config["resultats_alerte_jours"]:
                ignored[f"résultats à {config['resultats_alerte_jours']} jours ou moins"] += 1
                continue
            q = r["quantite"]
            fee = costs.order_cost(fill * q, "EUR", config, t, achat=True)
            realised -= fee
            pos.append({"ticker": t, "secteur": sector.get(t), "sens": "long", "devise": "EUR", "fx": 1.0, "quantite_restante": q, "entree": fill,
                        "stop_actuel": stop, "stop_initial": stop, "signal": s["signal"], "date_entree": day, "ouverture": o, "frais": fee, "vendre": None,
                        "seances": 0, "part_volume": fill * q / s["echanges"] * 100, "publication": due.isoformat() if due else ""})
        # 3. Stop en séance, puis décision de vente à la clôture.
        for p in list(pos):
            x = table[p["ticker"]]
            if day not in x.index:
                continue
            b = x.loc[day]
            p["seances"] += 1
            if b["Low"] <= p["stop_actuel"]:
                close(p, day, float(min(b["Open"], p["stop_actuel"])), "stop")
            elif b["Close"] > b["mm5"]:
                p["vendre"] = "retour MM5"
            elif p["seances"] >= MAX_DAYS:
                p["vendre"] = "10 séances"
        value = sum(p["quantite_restante"] * d["close"].at[day, p["ticker"]] for p in pos)
        curve[day] = base + realised + value - sum(p["quantite_restante"] * p["entree"] for p in pos)
        invested[day] = value
        if tier["palier"] == "OBSERVATION":
            locked = locked or day.date().isoformat()
        peak = max(peak, curve[day])
        now = (peak - curve[day]) / peak * 100
        worst = max(worst, now)
        tier = risk_engine.drawdown_tier(now, worst, config)
    equity = pd.Series(curve)
    return {"trades": closed, "ouverts": pos, "equity": equity, "investi_pct": float((pd.Series(invested) / equity).mean() * 100), "ignores": ignored,
            "observation_depuis": locked, "latent": float(equity.iloc[-1] - base - realised)}


def week_ci(trades: list[dict], n: int = 5000) -> tuple[float, float] | None:
    """Intervalle à 95 % du R moyen net, par tirage de semaines d'entrée entières."""
    weeks = {}
    for t in trades:
        weeks.setdefault(pd.Timestamp(t["date_entree"]).isocalendar()[:2], []).append(t["r_net"])
    if len(weeks) < 20:
        return None
    s, k = np.array([sum(v) for v in weeks.values()]), np.array([len(v) for v in weeks.values()])
    pick = np.random.default_rng(0).integers(0, len(s), (n, len(s)))
    m = s[pick].sum(axis=1) / k[pick].sum(axis=1)
    return float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5))


def verdict(ic, weeks) -> str:
    if ic is None or weeks is None:
        return "échantillon insuffisant"
    if min(ic[0], weeks[0]) > 0:
        return "avantage démontré sur la période"
    return "rejetée, perdante de façon démontrée" if max(ic[1], weeks[1]) < 0 else "rejetée, aucun avantage démontré"


# --- Rapport

pct = lambda x, s=False: "N/A" if x is None else _n(x, 1, " %", s)
eur = lambda x: _n(x, 0, " €", True)


def render(m: dict) -> str:
    s, k, res, brk = m["repli"], m["cassure"], m["res"], m["res_cassure"]
    row = lambda name, z, inv: (f"|{name}|{z['trades_clos']}|{pct(z['winrate_pct_net'])}|{_n(z.get('profit_factor_net'))}|{bt._ci(z['r_net'], z['ic'])}|{pct(z['dd_pct'])}|"
                                f"{eur(z['resultat'])}|{pct(z['resultat_pct'], True)}|{_n(inv, 0)} %|")
    passive = lambda name, x: f"|{name}|-|-|-|-|{pct(bt.drawdown(x, x.iloc[0])[1])}|{eur(x.iloc[-1] - m['capital'])}|{pct((x.iloc[-1] / m['capital'] - 1) * 100, True)}|100 %|"
    b = m["bench"]
    out = ["# Backtest PEA-PME : achat sur repli en tendance haussière (simulé, branche lab/pea-pme)\n",
           f"**Données** : Yahoo Finance, relevé le {m['releve']} · signaux du {m['debut']} au {m['fin']} · {m['titres']} titres · {_n(m['capital'], 0)} € fictifs · slippage 0,20 % par ordre\n",
           "## Verdict\n",
           f"- **Hypothèse {verdict(s['ic'], m['semaines'])}.** R moyen net {bt._ci(s['r_net'], s['ic'])} ; par semaines entières : "
           + ("N/A" if m["semaines"] is None else f"[{_n(m['semaines'][0], 2, '', True)} ; {_n(m['semaines'][1], 2, '', True)}]") + ".",
           f"- Résultat net : {eur(s['resultat'])} ({pct(s['resultat_pct'], True)}) en 3 ans, {s['trades_clos']} trades, {_n(res['investi_pct'], 0)} % du capital investi en moyenne.",
           f"- Écart de R moyen avec la cassure (repli moins cassure) : {_n(s['r_net'] - k['r_net'], 2, ' R', True)} [{_n(m['ecart'][0], 2, '', True)} ; {_n(m['ecart'][1], 2, '', True)}]. "
           + ("L'intervalle contient zéro : la différence n'est pas démontrée." if m["ecart"][0] <= 0 <= m["ecart"][1] else "L'intervalle exclut zéro.")
           + " Le stop n'est pas le même (2,5 ATR contre 2) : 1 R n'a pas tout à fait la même taille.",
           "\n## Comparaison\n", "|Stratégie ou référence|Trades|Win rate net|Profit factor net|R moyen net [95 %]|Drawdown max|Résultat net|En %|Exposition moyenne|", "|" + "---|" * 9,
           row("**Repli PEA-PME**", s, res["investi_pct"]), row("Cassure PEA-PME, sans paliers", k, brk["investi_pct"]),
           passive("MSCI Europe Small Cap (ETF SMC.PA, dividendes réinvestis)", b[bt.SMALL_CAP]), passive("CAC 40, hors dividendes", b["CAC 40"]),
           passive("SPY en euros, hors dividendes", b["SPY"]), passive("Titres PEA-PME liquides au départ, à parts égales (biais du survivant)", b["watchlist"]),
           "\nMêmes données, même capital, mêmes frais et mêmes limites de risque pour les deux stratégies, sans paliers de drawdown ni intérêts du cash. Références sans frais.\n"]
    t = m["avec_paliers"]
    out += [f"Avec les paliers de drawdown du desk : {eur(t[1]['resultat'])} ({pct(t[1]['resultat_pct'], True)}), {t[1]['trades_clos']} trades"
            + (f", arrêt le {t[0]['observation_depuis']} (mode OBSERVATION)." if t[0]["observation_depuis"] else ", sans arrêt."),
            "\n## Règles testées\n", "Règles écrites et committées avant le premier résultat, sans aucune variante de réglage.\n",
            "- **Tendance** : clôture > MM200, et MM200 plus haute que 20 séances plus tôt.",
            "- **Liquidité** : au moins 150 000 € échangés par jour sur 20 séances, cours réellement coté > 2 €, à la date du signal.",
            "- **Repli** : RSI(2) < 10, ou 3 clôtures de suite sous la MM5. Achat à l'Open suivant.",
            "- **Sortie** : première clôture au-dessus de la MM5, ou 10e séance, vente à l'Open suivant. Stop à 2,5 ATR(14) sous le prix payé.",
            "- **Risque** : 1 % par trade, limites du desk (heat 5 %, ligne 20 %, 2 titres par secteur, corrélations, 10 jours avant résultats connus).",
            "- **Écart avec le desk** : ni R/R minimum de 2 (pas d'objectif de prix), ni filtre de régime (l'hypothèse n'en prévoit pas). "
            f"{m['defavorable']} achats ont eu lieu en régime DEFAVORABLE.\n",
            "## Détail des trades\n", "|Sortie|Trades|Part|R moyen net|PnL net|Séances en position|", "|" + "---|" * 6]
    for why in ("retour MM5", "10 séances", "stop"):
        z = [x for x in res["trades"] if x["raison"] == why]
        if z:
            out.append(f"|{why}|{len(z)}|{pct(100 * len(z) / len(res['trades']))}|{_n(np.mean([x['r_net'] for x in z]), 2, ' R', True)}|{eur(sum(x['pnl_net'] for x in z))}|{_n(np.mean([x['seances'] for x in z]), 1)}|")
    r = np.array([x["r_net"] for x in res["trades"]])
    top = sum(sorted((x["pnl_net"] for x in res["trades"]), reverse=True)[:5])
    out += [f"\nGain moyen {_n(r[r > 0].mean(), 2, ' R', True)}, perte moyenne {_n(r[r < 0].mean(), 2, ' R', True)}, pire trade {_n(r.min(), 2, ' R', True)}. "
            f"Avant frais (slippage compris) : R moyen {_n(np.mean([x['r_multiple'] for x in res['trades']]), 2, ' R', True)}. Frais : {_n(sum(x['frais'] for x in res['trades']), 0)} €. "
            f"Les 5 meilleurs trades apportent {eur(top)}. Positions encore ouvertes à la fin : {len(res['ouverts'])} ({eur(res['latent'])} latents).",
            f"\n**Où part l'argent** : avant tout coût, les mêmes trades font {eur(m['brut'][1])}, soit {bt._ci(np.mean(m['brut'][0]), bt.confidence(m['brut'][0]))}. "
            f"Slippage et frais coûtent {_n(m['brut'][1] - sum(x['pnl_net'] for x in res['trades']), 0)} €.\n",
            f"Taille des achats : {_n(np.median([x['part_volume'] for x in res['trades']]), 2)} % du volume quotidien moyen en médiane, {_n(max(x['part_volume'] for x in res['trades']), 2)} % au maximum.\n",
            "|Année de sortie|Trades|R moyen net|Résultat net (latent compris)|", "|---|---|---|---|"]
    prev = m["capital"]
    for y, e in res["equity"].groupby(res["equity"].index.year):
        z = [x["r_net"] for x in res["trades"] if x["date_sortie"][:4] == str(y)]
        out.append(f"|{y}|{len(z)}|{_n(np.mean(z), 2, ' R', True) if z else 'N/A'}|{eur(e.iloc[-1] - prev)}|")
        prev = e.iloc[-1]
    out += ["\n## Sensibilité au slippage\n", "|Slippage par ordre|Trades|R moyen net [95 %]|Profit factor net|Résultat net|Mêmes trades que la référence, prix recalculés|", "|" + "---|" * 6]
    out += [f"|{'**' if x == bt.SLIPPAGE else ''}{_n(x)} %{'** (référence)' if x == bt.SLIPPAGE else ''}|{z['trades_clos']}|{bt._ci(z['r_net'], z['ic'])}|{_n(z['profit_factor_net'])}|{eur(z['resultat'])} ({pct(z['resultat_pct'], True)})|{eur(p)}|"
            for x, z, p in m["slippage"]]
    out += ["\nLe résultat net rejoue tout le portefeuille : d'autres trades peuvent être pris. La dernière colonne isole le coût du slippage, sur les trades clos.\n",
            "## Signaux\n", f"{m['signaux']} signaux, {len(res['trades']) + len(res['ouverts'])} achats. Motifs d'abandon (un seul par signal) :\n"]
    out += [f"- {a} : {n}" for a, n in res["ignores"].most_common()]
    out += ["\n## Limites\n",
            "- **Biais du survivant, non corrigé** : l'univers est la liste PEA-PME de décembre 2026. Les sociétés en faillite, radiées ou rachetées depuis 2023 manquent. "
            "Il touche plus encore cette stratégie que la cassure : acheter un titre qui baisse est justement ce qui coûte cher quand la société ne se relève pas. **Les résultats sont donc probablement surestimés.**",
            f"- **Dates de résultats à Paris** : Yahoo n'en donne presque aucune. {m['sans_date']} achats sur {len(res['trades']) + len(res['ouverts'])} n'ont aucune date connue. Une partie des replis suit sans doute une mauvaise publication, sans que le test le voie.",
            "- **Liquidité** : fourchettes larges, exécution partielle et suspensions ne sont pas simulées. Le slippage réel est sans doute plus élevé les jours de forte baisse, justement ceux des achats et des stops.",
            "- **Ouverture** : Yahoo peut donner un prix d'Open différent du fixing réellement accessible, surtout sur Euronext Growth.",
            "- **Une seule période de trois ans**, sans long marché baissier. Dividendes ignorés pour la stratégie. Listes TTF, secteurs et éligibilité actuels appliqués au passé.",
            "- **Deuxième hypothèse testée sur les mêmes données** : plus on en essaie, plus l'une d'elles peut paraître bonne par hasard.\n",
            "Résultats simulés, sans garantie pour l'avenir. Relancer : `python3 scripts/backtest_repli.py`.\n"]
    return "\n".join(out)


def main() -> int:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    w, config = market.watchlist(), risk_engine.load_config()
    core, f = (config.get("core_satellite") or {}).get("core_ticker") or "SPY", w["filtre"]
    raw = bt.collect(w["tickers"], [core, bt.SMALL_CAP], f)
    tickers = [t for t in w["tickers"] if t in raw["bars"]]
    if len(tickers) < 0.8 * len(w["tickers"]):
        raise ValueError(f"données incomplètes : {len(tickers)}/{len(w['tickers'])} titres")
    if any(raw["devise"][t] != "EUR" for t in tickers):
        raise ValueError("univers PEA-PME attendu : titres en euros seulement")
    d = bt.prepare(raw, tickers)
    end = d["days"][-1]
    start = end - pd.DateOffset(years=bt.YEARS)
    table = {t: indicators(x) for t, x in d["feats"].items()}
    sigs, old = signals(d, table, f, start), bt.signals(d, f, start)
    known = bt.sectors(sorted({x["ticker"] for x in sigs + old}))
    sector = {t: known.get(t) for t in tickers}
    free = config | {"drawdown_control": {"actif": False}}
    runs = {x: simulate(d, table, sigs, free, sector, start, x) for x in SLIPPAGES}
    res, tiers = runs[bt.SLIPPAGE], simulate(d, table, sigs, config, sector, start)
    brk = bt.simulate(d, old, free, sector, start)
    s, k = bt.stats(res, free), bt.stats(brk, free)
    bought = res["trades"] + [{"signal": p["signal"], "publication": p["publication"]} for p in res["ouverts"]]
    gross = ([(t["niveau_sortie"] - t["ouverture"]) / (t["entree"] - t["stop_initial"]) for t in res["trades"]],
             sum((t["niveau_sortie"] - t["ouverture"]) * t["quantite"] for t in res["trades"]))
    text = render({"brut": gross, "releve": market.now_utc(), "debut": start.date(), "fin": end.date(), "titres": len(tickers), "capital": config["capital"], "signaux": len(sigs),
                   "repli": s, "cassure": k, "res": res, "res_cassure": brk, "semaines": week_ci(res["trades"]), "bench": bt.benchmarks(d, raw, start, config["capital"], f),
                   "ecart": bt.gap_ci([t["r_net"] for t in res["trades"]], [t["r_net"] for t in brk["trades"]]), "avec_paliers": (tiers, bt.stats(tiers, config)),
                   "defavorable": sum(d["regime"][pd.Timestamp(t["signal"])] == "DEFAVORABLE" for t in bought), "sans_date": sum(not t["publication"] for t in bought),
                   "slippage": [(x, bt.stats(z, free), bt.reprice(res["trades"], free, x)) for x, z in runs.items()]})
    REPORT.write_text(text, encoding="utf-8")
    with TRADES.open("w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, list(res["trades"][0]), lineterminator="\n")
        wr.writeheader()
        wr.writerows(res["trades"])
    print(text)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"ERREUR : {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)
