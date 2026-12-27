"""Backtest historique de la stratégie de cassure du desk, avec les règles de risque réelles.

  python3 scripts/backtest.py                    # 3 ans, écrit data/backtest_report.md
  python3 scripts/backtest.py --trades FICHIER   # écrit aussi la liste des trades, en CSV

Signal, à la clôture de J (aucune donnée postérieure) : template 8/8, clôture au-dessus du plus haut des
20 séances précédentes, volume >= 1,5 fois la moyenne, liquidité du filtre, régime non DEFAVORABLE.
Plan : stop = clôture - 2 ATR, objectif = plus haut 20 j + amplitude des 20 j (celui des tickets du desk).
Entrée : à l'Open de J+1, si `risk_engine.evaluate` rend GO à ce prix, stop et objectif inchangés. Ce contrôle
applique le prix maximal (R/R net >= 2), la distance du stop, la taille, le heat, les secteurs, les corrélations.
Résultats : pas d'entrée à `resultats_alerte_jours` (10) jours calendaires ou moins de la prochaine publication
connue de Yahoo. Sans date connue, le trade n'est pas bloqué, mais il est compté « sans date vérifiée ».
Priorité, si plusieurs signaux arrivent ensemble : meilleur score de scan, puis ordre alphabétique.
Sorties : gap au-delà d'un niveau = Open ; stop et objectif dans la même bougie = le plus proche de l'Open
(stop en cas d'égalité) ; breakeven actif dès la séance suivante. Slippage défavorable à chaque ordre.
Paliers de drawdown du desk, lus à la clôture de la veille ; en OBSERVATION, plus aucune entrée jusqu'à la fin.
Taille sur le capital fixe de la poche active : gains non réinvestis, base réduite si les pertes entament le capital.
"""
import argparse
import csv
import json
import pickle
import sys
from bisect import bisect_left, bisect_right
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import numpy as np
import pandas as pd
import yfinance as yf

import costs
import indicators as ind
import market
import portfolio
import regime
import risk_engine
import scan

REPORT = market.DATA / "backtest_report.md"
SECTORS = market.DATA / "sectors.json"
YEARS, SLIPPAGE, VOLUME_MIN = 3, 0.05, 1.5
# Au-delà d'un semestre sans publication, il manque forcément une date chez Yahoo.
TROU_JOURS = 190
RANKS = ("rs", "m6", "m12")


# --- Données

def earnings_history(ticker: str) -> list[date] | None:
    """Dates de publication connues de Yahoo, passées et à venir, au fuseau de la place. None si la requête échoue."""
    try:
        d = yf.Ticker(ticker).get_earnings_dates(limit=30)
    except Exception:
        return None
    return [] if d is None else sorted({x.date() for x in d.index.tz_convert(market.place(ticker)[1])})


def next_known(dates: list[date] | None, day: date) -> date | None:
    """Prochaine publication connue à partir de `day` inclus, ou None si Yahoo a un trou à cet endroit."""
    i = bisect_left(dates or [], day)
    return dates[i] if dates and i < len(dates) and (dates[i] - day).days <= TROU_JOURS else None


def collect(tickers: list[str], core: list[str] = []) -> dict:
    """Cinq ans de cours (3 testés, 2 pour amorcer les indicateurs), gardés en cache pour la journée."""
    cache = market.PRICES / f"backtest_v2_{'_'.join(core)}_{date.today()}.pkl"
    if cache.exists():
        return pickle.loads(cache.read_bytes())
    market.preload(tickers + ["SPY", "QQQ", "^VIX", "^FCHI", "EURUSD=X"] + core, period="5y")
    adj = yf.Ticker("SPY").history(period="5y", auto_adjust=True)["Close"]
    out = {"bars": {t: x["df"].set_axis(pd.DatetimeIndex(x["df"].index.date)) for t, x in market._BATCH.items()},
           "devise": {t: market.place(t)[3] for t in tickers}, "spy_dividendes": adj.set_axis(pd.DatetimeIndex(adj.index.date))}
    with ThreadPoolExecutor(4) as pool:
        out["resultats"] = dict(zip(tickers, pool.map(earnings_history, tickers)))
    failed = [t for t, x in out["resultats"].items() if x is None]
    # Sans ce contrôle, une panne de Yahoo désactiverait la règle des résultats sans le dire.
    if len(failed) > 0.05 * len(tickers):
        raise ValueError(f"dates de résultats indisponibles pour {len(failed)}/{len(tickers)} titres, relancer plus tard")
    market.PRICES.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(pickle.dumps(out))
    return out


def sectors(tickers: list[str]) -> dict:
    """Secteurs Yahoo actuels, conservés dans data/sectors.json ; seuls les manquants sont demandés."""
    known = json.loads(SECTORS.read_text(encoding="utf-8")) if SECTORS.exists() else {}
    for t in (t for t in tickers if t not in known):
        try:
            known[t] = (yf.Ticker(t).info or {}).get("sector")
        except Exception:
            continue
    known = {t: s for t, s in sorted(known.items()) if s}
    SECTORS.write_text(json.dumps(known, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return known


def clean(df: pd.DataFrame) -> pd.DataFrame:
    """Écarte les barres sans prix et rend High / Low cohérents avec Open et Close."""
    df = df[(df[["Open", "High", "Low", "Close"]] > 0).all(axis=1)].copy()
    df["High"], df["Low"] = df[["Open", "High", "Close"]].max(axis=1), df[["Open", "Low", "Close"]].min(axis=1)
    return df[~df.index.duplicated(keep="last")]


# --- Signaux

def features(df: pd.DataFrame, bench: pd.Series) -> pd.DataFrame:
    """Version historique des indicateurs du scan : la ligne J n'utilise que les séances <= J."""
    c, x = df["Close"], df[["Open", "High", "Low", "Close"]].copy()
    ratio = (c / bench.reindex(c.index)).dropna()
    x["rs"] = ((ratio / ratio.rolling(252).mean() - 1) * 100).reindex(c.index).ffill()
    m50, m150, m200 = (ind.sma(c, n) for n in (50, 150, 200))
    x["template"] = sum(k.astype(int) for k in (
        c > m50, c > m150, c > m200, m150 > m200, m200 > m200.shift(21), c >= 0.75 * df["High"].rolling(252).max(),
        c >= 1.30 * df["Low"].rolling(252).min(), x["rs"] > 0))
    x["complet"] = (np.arange(len(c)) >= 251) & x["rs"].notna()
    x["atr"] = ind.atr(df)
    x["haut"], x["bas"] = df["High"].rolling(20).max().shift(), df["Low"].rolling(20).min().shift()
    x["vol"] = ind.relative_volume(df["Volume"])
    x["echanges"] = c * df["Volume"].rolling(20).mean()
    x["rsi"], hist = ind.rsi(c), ind.macd_histogram(c)
    x["macd"] = hist > hist.shift()
    x["comprime"] = ind.atr(df, 5) / ind.atr(df, 20) < 0.80
    x["squeeze"] = ind.bollinger_width(c).rolling(126).rank(method="max", pct=True) <= 0.20
    x["m6"], x["m12"] = c / c.shift(126) - 1, c / c.shift(252) - 1
    return x


def regimes(spy: pd.Series, qqq: pd.Series, vix: pd.Series) -> pd.Series:
    b = [{"sup_mm50": s > ind.sma(s, 50), "sup_mm200": s > ind.sma(s, 200)} for s in (spy, qqq)]
    b[1] = {k: v.reindex(spy.index, method="ffill") for k, v in b[1].items()}
    v = vix.reindex(spy.index, method="ffill")
    return pd.Series([regime.classify(*({k: bool(x.loc[d]) for k, x in y.items()} for y in b), v.loc[d]) for d in spy.index],
                     index=spy.index)


def prepare(raw: dict, tickers: list[str]) -> dict:
    bars = {t: clean(df) for t, df in raw["bars"].items()}
    feats = {t: features(bars[t], bars[market.benchmarks(t)[0]]["Close"]) for t in tickers if t in bars}
    days = pd.DatetimeIndex(sorted(set().union(*(f.index for f in feats.values()))))
    # Dernière valeur connue, comme le scan du soir ; au-delà de 5 séances sans cours, plus rien.
    panel = lambda k: pd.DataFrame({t: f[k] for t, f in feats.items()}).reindex(days).ffill(limit=5)
    rs, m6, m12 = (panel(k) for k in RANKS)
    both = m6.notna() & m12.notna()
    mom = (m6.where(both).rank(axis=1, pct=True) + m12.where(both).rank(axis=1, pct=True)) / 2
    fx = 1 / bars["EURUSD=X"]["Close"]
    return {"feats": feats, "days": days, "rs_rang": rs.rank(axis=1, pct=True), "mom_rang": mom, "close": panel("Close").ffill(),
            "regime": regimes(*(bars[t]["Close"] for t in ("SPY", "QQQ", "^VIX"))).reindex(days, method="ffill"),
            "fx": {"EUR": pd.Series(1.0, index=days), "USD": fx.reindex(days, method="ffill")},
            "devise": raw["devise"], "resultats": raw["resultats"], "bars": bars, "corr": {}}


def signals(d: dict, f: dict, start: pd.Timestamp) -> list[dict]:
    """Signaux de cassure depuis `start`, avec le jour d'exécution (séance suivante du titre)."""
    out = []
    for t, x in d["feats"].items():
        ok = (x["complet"] & (x["template"] == 8) & (x["Close"] > x["haut"]) & (x["vol"] >= VOLUME_MIN)
              & (x["echanges"] >= f["liquidite_min_millions"] * 1e6) & (x.index >= start))
        for i in np.flatnonzero(ok):
            day, r = x.index[i], x.iloc[i]
            if d["regime"][day] == "DEFAVORABLE" or i + 1 >= len(x) or (x.index[i + 1] - day).days > 7:
                continue
            m = {"compression": {"atr_comprime": bool(r["comprime"]), "bollinger_squeeze": bool(r["squeeze"])}, "rsi14": r["rsi"],
                 "macd_histogramme_en_hausse": bool(r["macd"]), "template_tendance": {"score": "8/8"}}
            out.append({"ticker": t, "signal": day, "jour": x.index[i + 1], "score": scan.score(m, d["rs_rang"].at[day, t], d["mom_rang"].at[day, t]),
                        "cloture": float(r["Close"]), "atr": float(r["atr"]), "haut": float(r["haut"]), "bas": float(r["bas"])})
    return sorted(out, key=lambda s: (s["jour"], -s["score"], s["ticker"]))


def correlation(d: dict, a: str, b: str, day: pd.Timestamp) -> float:
    """Même calcul que ind.correlation_matrix (90 séances communes), arrêté à `day`; en numpy, car appelé des milliers de fois."""
    key = (*sorted((a, b)), day)
    if key not in d["corr"]:
        x, y = (d["feats"][t]["Close"] for t in key[:2])
        x, y = (s.iloc[max(0, bisect_right(s.index, day) - 150):bisect_right(s.index, day)] for s in (x, y))
        _, i, j = np.intersect1d(x.index.values, y.index.values, assume_unique=True, return_indices=True)
        rx, ry = (v[1:] / v[:-1] - 1 for v in (x.to_numpy()[i], y.to_numpy()[j]))
        d["corr"][key] = float(np.corrcoef(rx[-90:], ry[-90:])[0, 1]) if len(rx) >= 60 else float("nan")
    return d["corr"][key]


# --- Exécution

def exit_on_bar(o: float, h: float, l: float, stop: float, target: float, stop_first: bool = False) -> tuple | None:
    """(« stop » | « objectif », prix théorique, bougie ambiguë ?) pour une position longue, ou None."""
    if o <= stop:
        return "stop", o, False
    if o >= target:
        return "objectif", o, False
    hit_stop, hit_target = l <= stop, h >= target
    if hit_stop and hit_target:
        nearer = target - o < o - stop - 1e-9
        return ("objectif", target, True) if nearer and not stop_first else ("stop", stop, True)
    return ("stop", stop, False) if hit_stop else ("objectif", target, False) if hit_target else None


def _reason(r: dict) -> str:
    text = " ; ".join(r["vetos"] + r["reserves"])
    for key, label in (("OBSERVATION", "mode observation (drawdown)"), ("R/R", "prix d'ouverture au-dessus du maximum (R/R net < 2)"), ("mauvais côté", "ouverture au-delà du stop ou de l'objectif"),
                       ("trop serré", "ouverture trop près du stop (< 1,5 ATR)"), ("trop large", "ouverture trop loin du stop (> 3 ATR)"),
                       ("positions dans", "limite sectorielle"), ("sector", "limite sectorielle"), ("secteur", "limite sectorielle"),
                       ("corrélation", "corrélation ≥ 0,70 avec une position"), ("heat", "heat maximal atteint"),
                       ("aucune action", "capital déjà investi ou titre trop cher")):
        if key in text:
            return label
    return text


def simulate(d: dict, sigs: list[dict], config: dict, sector: dict, start: pd.Timestamp, slippage: float = SLIPPAGE,
             breakeven: bool = True, stop_first: bool = False, target_r: float | None = None, earnings: bool = True) -> dict:
    slip, base, g = slippage / 100, config["capital"], config.get("gestion") or {}
    be_r = g.get("breakeven_r", 1.0) if breakeven and g.get("breakeven_actif", True) else None
    orders, pos, closed, curve, invested = {}, [], [], {}, {}
    ignored, ambiguous, blocked = Counter(), Counter(), []
    peak, worst, tier, tiers = base, 0.0, risk_engine.drawdown_tier(0.0, 0.0, config), Counter()
    realised = 0.0  # PnL net encaissé, frais d'entrée déduits dès l'achat
    for s in sigs:
        orders.setdefault(s["jour"], []).append(s)

    for day in d["days"][d["days"] >= start]:
        # 1. Entrées à l'Open, d'après les positions connues la veille au soir.
        for s in orders.get(day, []):
            t, cur = s["ticker"], d["devise"][s["ticker"]]
            if any(p["ticker"] == t for p in pos):
                ignored["titre déjà en portefeuille"] += 1
                continue
            fx = float(d["fx"][cur][s["signal"]])
            o, stop = float(d["feats"][t].at[day, "Open"]), s["cloture"] - config["stop_atr_defaut"] * s["atr"]
            target = 2 * s["haut"] - s["bas"] if target_r is None else s["cloture"] + target_r * (s["cloture"] - stop)
            corr = {p["ticker"]: correlation(d, t, p["ticker"], s["signal"]) for p in pos}
            r = risk_engine.evaluate(ticker=t, sens="long", entree=o, stop=stop, objectif=target, atr=s["atr"], fx=fx, devise=cur,
                                     config=config | {"capital": min(base, base + realised)}, positions=pos,
                                     secteur=sector.get(t), correlations={k: v for k, v in corr.items() if v == v}, palier=tier)
            if r["verdict"] != "GO" or any(v != v for v in corr.values()):
                ignored[_reason(r) or "corrélation incalculable"] += 1
                continue
            # En dernier : on ne compte que les entrées que cette règle empêche à elle seule.
            due = next_known(d["resultats"].get(t), day.date())
            if earnings and due and (due - day.date()).days <= config["resultats_alerte_jours"]:
                ignored[f"résultats à {config['resultats_alerte_jours']} jours ou moins"] += 1
                blocked.append((t, day.date().isoformat()))
                continue
            fill, q = o * (1 + slip), r["quantite"]
            fee = costs.order_cost(fill * q * fx, cur, config, t, achat=True)
            realised -= fee
            pos.append({"ticker": t, "secteur": sector.get(t), "sens": "long", "devise": cur, "fx": fx, "quantite_restante": q,
                        "entree": fill, "stop_actuel": stop, "stop_initial": stop, "objectif": target, "signal": s["signal"],
                        "date_entree": day, "ouverture": o, "score": s["score"], "frais": fee,
                        "publication": due.isoformat() if due else ""})
        # 2. Sorties. L'entrée ayant lieu à l'Open, toute la bougie du jour compte aussi pour les nouvelles lignes.
        for p in list(pos):
            x = d["feats"][p["ticker"]]
            if day not in x.index:
                continue
            o, h, l = (float(v) for v in x.loc[day, ["Open", "High", "Low"]])
            hit = exit_on_bar(o, h, l, p["stop_actuel"], p["objectif"], stop_first)
            if hit:
                kind, price, amb = hit
                level, price = price, price * (1 - slip)
                q, fx = p["quantite_restante"], float(d["fx"][p["devise"]][day])
                fee = costs.order_cost(price * q * fx, p["devise"], config)
                gross = (price * fx - p["entree"] * p["fx"]) * q
                risk = (p["entree"] - p["stop_initial"]) * q * p["fx"]
                realised += gross - fee
                ambiguous[kind] += amb
                pos.remove(p)
                closed.append({"id": len(closed) + 1, **{k: p[k] for k in ("ticker", "secteur", "devise", "score", "entree", "stop_initial", "objectif", "publication")},
                               "signal": p["signal"].date().isoformat(), "date_entree": p["date_entree"].date().isoformat(),
                               "date_sortie": day.date().isoformat(), "quantite": q, "sortie": price, "ouverture": p["ouverture"], "niveau_sortie": level,
                               "fx_entree": p["fx"], "fx_sortie": fx, "raison": kind,
                               "breakeven": p["stop_actuel"] > p["stop_initial"], "pnl": gross, "frais": p["frais"] + fee,
                               "pnl_net": gross - p["frais"] - fee, "r_multiple": (price - p["entree"]) / (p["entree"] - p["stop_initial"]),
                               "r_net": (gross - p["frais"] - fee) / risk, "setup": "cassure", "derogation": ""})
            # 3. Breakeven : ne protège qu'à partir de la séance suivante.
            elif be_r is not None and h >= p["entree"] + be_r * (p["entree"] - p["stop_initial"]):
                p["stop_actuel"] = max(p["stop_actuel"], p["entree"])
        # 4. Valeur du portefeuille à la clôture, pertes latentes et change compris.
        value = [p["quantite_restante"] * d["close"].at[day, p["ticker"]] * d["fx"][p["devise"]][day] for p in pos]
        cost = [p["quantite_restante"] * p["entree"] * p["fx"] for p in pos]
        curve[day], invested[day] = base + realised + sum(value) - sum(cost), sum(value)
        tiers[tier["palier"]] += 1
        peak = max(peak, curve[day])
        now = (peak - curve[day]) / peak * 100
        worst = max(worst, now)
        tier = risk_engine.drawdown_tier(now, worst, config)
    equity = pd.Series(curve)
    return {"trades": closed, "ouverts": pos, "equity": equity, "investi": pd.Series(invested), "paliers": tiers, "latent": float(equity.iloc[-1] - base - realised),
            "investi_pct": float((pd.Series(invested) / equity).mean() * 100), "ignores": ignored, "bloques": blocked, "ambigus": ambiguous}


# --- Statistiques

def reprice(trades: list[dict], config: dict, slippage: float) -> float:
    """PnL net des mêmes trades avec un autre slippage. Isole son coût, sans changer ni les entrées ni les sorties."""
    total = 0.0
    for t in trades:
        buy = t["ouverture"] * (1 + slippage / 100) * t["quantite"] * t["fx_entree"]
        sell = t["niveau_sortie"] * (1 - slippage / 100) * t["quantite"] * t["fx_sortie"]
        total += sell - buy - costs.order_cost(buy, t["devise"], config, t["ticker"], True) - costs.order_cost(sell, t["devise"], config)
    return total


def drawdown(equity: pd.Series, base: float) -> tuple[float, float]:
    """(plus forte baisse en montant, plus forte baisse en %), mesurées depuis un sommet antérieur."""
    peak = equity.cummax().clip(lower=base)
    return float((peak - equity).max()), float(((peak - equity) / peak).max() * 100)


def confidence(rs: list[float], n: int = 5000) -> tuple[float, float] | None:
    """Intervalle à 95 % du R moyen, par tirage avec remise (graine fixe : résultat reproductible)."""
    if len(rs) < 10:
        return None
    x = np.random.default_rng(0).choice(np.array(rs), (n, len(rs))).mean(axis=1)
    return float(np.percentile(x, 2.5)), float(np.percentile(x, 97.5))


def stats(res: dict, config: dict) -> dict:
    base, t = config["capital"], res["trades"]
    dd, dd_pct = drawdown(res["equity"], base)
    p = risk_engine.performance(t, config)
    return p | {"win_brut": 100 * float(np.mean([x["pnl"] > 0 for x in t])) if t else None,
                "r_net": float(np.mean([x["r_net"] for x in t])) if t else None, "ic": confidence([x["r_net"] for x in t]),
                "dd": dd, "dd_pct": dd_pct, "resultat": float(res["equity"].iloc[-1] - base),
                "resultat_pct": float((res["equity"].iloc[-1] / base - 1) * 100)}


def yearly(res: dict, bench: dict, base: float) -> list[dict]:
    """Une ligne par année civile. Performance = variation de valeur sur l'année, positions latentes comprises."""
    eq, out = res["equity"], []
    for y in sorted(set(eq.index.year)):
        def change(s, first=None):
            before, during = s[s.index.year < y], s[s.index.year == y]
            ref = before.iloc[-1] if len(before) else first if first is not None else during.iloc[0]
            return float(during.iloc[-1] - ref), float((during.iloc[-1] / ref - 1) * 100)
        t = [x for x in res["trades"] if int(x["date_sortie"][:4]) == y]
        win, lost = sum(x["pnl_net"] for x in t if x["pnl_net"] > 0), -sum(x["pnl_net"] for x in t if x["pnl_net"] < 0)
        eur, pct = change(eq, base)
        out.append({"annee": y, "trades": len(t), "win": 100 * sum(x["pnl_net"] > 0 for x in t) / len(t) if t else None,
                    "r": float(np.mean([x["r_net"] for x in t])) if t else None, "pf": win / lost if lost else None,
                    "eur": eur, "pct": pct, **{k: change(s)[1] for k, s in bench.items()}})
    return out


def benchmarks(d: dict, raw: dict, start: pd.Timestamp, base: float) -> dict:
    """Séries en euros sur la période, départ à la dernière clôture avant `start`. Achat conservé, sans frais."""
    first = d["days"][max(0, d["days"].searchsorted(start) - 1)]
    on = lambda s: s.reindex(d["days"], method="ffill")[lambda x: x.index >= first]
    usd = d["fx"]["USD"]
    px = pd.DataFrame({t: d["close"][t] * d["fx"][d["devise"][t]] for t in d["feats"]})[lambda x: x.index >= first]
    px = px.loc[:, px.iloc[0].notna()]
    s = {"SPY": on(d["bars"]["SPY"]["Close"]) * usd, "SPY dividendes": on(raw["spy_dividendes"]) * usd,
         "CAC 40": on(d["bars"]["^FCHI"]["Close"]), "watchlist": (px / px.iloc[0]).mean(axis=1)}
    return {k: (v.dropna() / v.dropna().iloc[0] * base) for k, v in s.items()}


def compare(before: dict, after: dict) -> dict:
    """Trades que la règle des résultats retire, et effets en chaîne sur le reste du portefeuille."""
    key = lambda t: (t["ticker"], t["date_entree"])
    a, b = ({key(t): t for t in r["trades"]} for r in (before, after))
    cut = set(after["bloques"])
    return {"filtres": [t for k, t in a.items() if k in cut], "deplaces": [t for k, t in a.items() if k not in cut and k not in b],
            "nouveaux": [t for k, t in b.items() if k not in a]}


def coverage(res: dict) -> list[tuple]:
    """(zone, entrées, sans date de publication vérifiée) pour toutes les entrées, soldées ou non."""
    p = [(t["ticker"], bool(t["publication"])) for t in res["trades"]] + \
        [(t["ticker"], bool(t["publication"])) for t in res["ouverts"]]
    zones = (("États-Unis", lambda t: "." not in t), ("Europe", lambda t: "." in t), ("dont Paris", lambda t: t.endswith(".PA")),
             ("dont Allemagne", lambda t: t.endswith(".DE")), ("dont Pays-Bas", lambda t: t.endswith(".AS")))
    return [(z, sum(f(t) for t, _ in p), sum(f(t) and not ok for t, ok in p)) for z, f in zones]


# --- Rapport

_n = portfolio.num


def overview(res: dict, bench: dict, core: pd.Series, config: dict) -> dict:
    """Vue portefeuille, en ajoutant la veille du départ (tout en cash) à la courbe du backtest."""
    first = bench["SPY"].index[0]
    before = lambda s, x: pd.concat([pd.Series({first: float(x)}), s]) if s.index[0] > first else s
    eq, inv = before(res["equity"], config["capital"]), before(res["investi"], 0)
    on = lambda s: s.reindex(eq.index, method="ffill")
    return portfolio.summarise(eq, inv, on(bench["SPY"]), on(core), config, len(res["trades"]))


def portfolio_section(view: dict, steps: list[tuple], res: dict, config: dict) -> list[str]:
    e, pc = lambda x: _n(x, 0, " €", True), lambda x: _n(x, 1, " %", True)
    t, n = res["paliers"], sum(res["paliers"].values())
    out = ["## Portefeuille" + (f" Core-Satellite {view['poches']}" if view.get("poches") else "") + "\n", portfolio.render(view),
           "Core acheté au départ et conservé, sans rééquilibrage. SPY et Core hors dividendes, frais d'achat déduits. "
           "Le taux du cash est supposé constant sur toute la période.\n",
           "**Effet des changements, un par un** (trading seul, hors intérêts du cash) :\n",
           "|Version|Capital actif|Trades|R moyen net|Résultat net|Drawdown max|", "|" + "---|" * 6]
    out += [f"|{name}|{_n(c, 0, ' €')}|{s['trades_clos']}|{_n(s['r_net'], 2, ' R', True)}|{e(s['resultat'])} ({pc(s['resultat_pct'])})|{_n(s['dd_pct'], 1, ' %')}|"
            for name, c, s in steps]
    if (config.get("drawdown_control") or {}).get("actif"):
        out += ["\n**Séances passées dans chaque palier** : " + " · ".join(f"{k} {_n(100 * t[k] / n, 0, ' %')}" for k in ("NOMINAL", "REDUIT", "OBSERVATION"))
                + ". Les paliers réagissent après la perte : ils limitent la suite, pas le premier choc.\n"]
    return out


def earnings_section(res: dict, s: dict, before: tuple[dict, dict], config: dict, meta: dict) -> list[str]:
    old, so = before
    lim, diff = config["resultats_alerte_jours"], compare(old, res)
    e = lambda x: _n(x, 0, " €", True)
    ci = lambda x: f"{_n(x['r_net'], 2, ' R', True)} " + ("(N/A)" if x["ic"] is None else f"[{_n(x['ic'][0], 2, '', True)} ; {_n(x['ic'][1], 2, '', True)}]")
    rows = [("Trades clôturés", lambda x: str(x["trades_clos"])), ("Win rate net", lambda x: _n(x.get("winrate_pct_net"), 1, " %")),
            ("Profit factor net", lambda x: _n(x.get("profit_factor_net"))), ("R moyen net [intervalle à 95 %]", ci),
            ("Drawdown max", lambda x: f"{_n(x['dd'], 0, ' €')} ({_n(x['dd_pct'], 1, ' %')})"),
            ("Performance nette", lambda x: f"{e(x['resultat'])} ({_n(x['resultat_pct'], 1, ' %', True)})")]
    out = [f"## Règle des {lim} jours avant résultats : avant / après\n",
           f"Mesure isolée, faite sur la version précédente du desk ({_n(meta['capital_total'], 0, ' €')}, sans palier de drawdown).\n", "|Métrique|Avant (sans la règle)|Après (avec la règle)|", "|---|---|---|",
           *[f"|{n}|{f(so)}|{f(s)}|" for n, f in rows]]
    cut, moved, new = (diff[k] for k in ("filtres", "deplaces", "nouveaux"))
    total = lambda ts: sum(t["pnl_net"] for t in ts)
    out += ["", f"**{len(cut)} trades filtrés**, pour un PnL net de {e(total(cut))}. Effets en chaîne, la place libérée changeant la suite : "
            f"{len(moved)} trades disparus ({e(total(moved))}) et {len(new)} nouveaux ({e(total(new))}). "
            "Le reste de l'écart vient des tailles et des positions encore ouvertes.\n"]
    if so["ic"] and s["ic"] and so["ic"][0] <= s["r_net"] <= so["ic"][1]:
        out += ["Le nouveau R moyen reste dans l'intervalle d'avant : l'effet de la règle sur la rentabilité n'est pas démontré. "
                "Elle se justifie comme protection contre les gaps, pas comme source de gain.\n"]
    if cut:
        out += ["|Trade filtré|Entrée|Publication|Jours|Sortie|R net|PnL net|", "|" + "---|" * 7]
        out += [f"|{t['ticker']}|{t['date_entree']}|{t['publication']}|{(date.fromisoformat(t['publication']) - date.fromisoformat(t['date_entree'])).days}|"
                f"{t['date_sortie']}|{_n(t['r_net'], 2, ' R', True)}|{e(t['pnl_net'])}|" for t in sorted(cut, key=lambda t: t["r_net"])] + [""]
    dell = [t for t in old["trades"] if (t["ticker"], t["date_entree"]) == ("DELL", "2024-05-30")]
    if dell:
        t = dell[0]
        ok = t in cut
        out += [f"**Cas DELL (entrée du 30/05/2024, {_n(t['r_net'], 2, ' R', True)})** : publication connue de Yahoo le {t['publication'] or 'N/A'}. "
                + ("Le trade est bien filtré.\n" if ok else "**Le trade n'est pas filtré.**\n")]
    out += ["**Entrées sans date de publication vérifiée** (non bloquées, version « après ») :\n", "|Zone|Entrées|Sans date vérifiée|", "|---|---|---|",
            *[f"|{z}|{n}|{k} ({_n(100 * k / n, 0, ' %') if n else 'N/A'})|" for z, n, k in coverage(res)], ""]
    empty = meta["sans_dates"]
    out += [f"Yahoo ne donne aucune date sur la période pour {len(empty)} titres sur {meta['titres']}"
            + (f", dont {sum(t.endswith('.PA') for t in empty)} à Paris" if empty else "") + ". Sur ces titres, la règle n'a donc pas pu jouer, alors que "
            f"le desk réel, lui, refuserait un GO sans date vérifiée. Une date est jugée absente au-delà de {TROU_JOURS} jours sans publication.\n"]
    return out


def render(meta: dict, res: dict, s: dict, years: list[dict], bench: dict, variants: list[tuple], config: dict,
           before: tuple[dict, dict, dict, dict], view: dict, steps: list[tuple]) -> str:
    t, base = res["trades"], meta["capital"]
    e = lambda x: _n(x, 0, " €", True)
    pc = lambda x: _n(x, 1, " %", True)
    low, high = s["ic"] or (None, None)
    if low is None:
        verdict = "Trop peu de trades pour conclure."
    elif low > 0:
        verdict = "Le R moyen net est positif au seuil de 95 %, sous réserve des biais listés plus bas."
    elif high < 0:
        verdict = "Le R moyen net est négatif au seuil de 95 % : la règle perd de l'argent sur cette période."
    else:
        verdict = "**Aucun avantage démontré** : l'intervalle à 95 % du R moyen net contient zéro."
    spy, best = bench["SPY"], sorted((x["pnl_net"] for x in t), reverse=True)[:5]
    gap = s["resultat_pct"] - (spy.iloc[-1] / base - 1) * 100
    out = [
        "# Backtest de la stratégie de cassure (simulé)\n",
        f"**Données** : Yahoo Finance, relevé le {meta['releve']} · signaux du {meta['debut']} au {meta['fin']} · "
        f"{meta['titres']}/{meta['demandes']} titres · slippage {_n(SLIPPAGE)} % par ordre · frais de `data/portfolio.json`\n",
        "## Verdict\n",
        f"- {verdict} R moyen net : {_n(s['r_net'], 2, ' R', True)}, intervalle [{_n(low, 2, '', True)} ; {_n(high, 2, '', True)}].",
        f"- Résultat net du trading sur la période : {e(s['resultat'])} ({pc(s['resultat_pct'])}), soit {_n(abs(gap), 1)} points "
        f"{'de plus' if gap > 0 else 'de moins'} que SPY en euros, avec {_n(res['investi_pct'], 0)} % du capital investi en moyenne.",
        f"- Les 5 meilleurs trades apportent {e(sum(best))} ; sans eux, le résultat serait de {e(s['resultat'] - sum(best))}.\n",
        *portfolio_section(view, steps, res, config),
        *earnings_section(before[2], before[3], before[:2], config, meta),
        "## Résultats, slippage inclus\n", "|Métrique|Avant frais|Net de frais|", "|---|---|---|",
        f"|Trades clôturés|{len(t)}|{len(t)}|",
        f"|Win rate|{_n(s['win_brut'], 1, ' %')}|{_n(s.get('winrate_pct_net'), 1, ' %')}|",
        f"|R moyen|{_n(s.get('expectancy_r'), 2, ' R', True)}|{_n(s['r_net'], 2, ' R', True)}|",
        f"|Expectancy par trade|{_n(s.get('expectancy_montant'), 2, ' €', True)}|{_n(s.get('expectancy_montant_net'), 2, ' €', True)}|",
        f"|Profit factor|{_n(s.get('profit_factor'))}|{_n(s.get('profit_factor_net'))}|",
        f"|PnL des trades clôturés|{e(s.get('pnl_total'))}|{e(s.get('pnl_total_net'))}|",
        f"|Drawdown max (clôture, latent compris)|N/A|{_n(s['dd'], 0, ' €')} ({_n(s['dd_pct'], 1, ' %')})|\n",
        f"Frais : {_n(s.get('frais_total'), 0, ' €')}. En fin de période : {len(res['ouverts'])} position(s) encore ouverte(s), "
        f"{e(res['latent'])} latents, compris dans le résultat et le drawdown mais pas dans les statistiques par trade. "
        f"Le R avant frais se mesure en prix, sans le change ; le PnL et le R net incluent le change.\n",
        "## Année par année\n",
        "|Année|Trades|Win rate net|R moyen net|Profit factor net|Résultat net|Perf.|SPY (€)|CAC 40|", "|" + "---|" * 9]
    for y in years:
        part = " (partiel)" if (y["annee"] == int(meta["debut"][:4]) and meta["debut"][5:] > "01-05") else ""
        out.append(f"|{y['annee']}{part}|{y['trades']}|{_n(y['win'], 0, ' %')}|{_n(y['r'], 2, ' R', True)}|{_n(y['pf'])}|"
                   f"{e(y['eur'])}|{pc(y['pct'])}|{pc(y['SPY'])}|{pc(y['CAC 40'])}|")
    out += ["\nTrades rangés à leur date de sortie ; résultat et performance incluent les positions latentes.\n",
            "## Face aux indices, achat conservé\n", "|En euros|Performance|Drawdown max|", "|---|---|---|",
            f"|**Stratégie, nette**|{pc(s['resultat_pct'])}|{_n(s['dd_pct'], 1, ' %')}|"]
    names = {"SPY": "SPY, hors dividendes", "SPY dividendes": "SPY, dividendes réinvestis", "CAC 40": "CAC 40, hors dividendes",
             "watchlist": "Les titres de la watchlist à parts égales (indicateur de biais)"}
    out += [f"|{names[k]}|{pc((v.iloc[-1] / base - 1) * 100)}|{_n(drawdown(v, base)[1], 1, ' %')}|" for k, v in bench.items()]
    out += ["", "## Sensibilité\n", "|Scénario|Trades|R moyen net|Profit factor net|Résultat net|Drawdown max|", "|" + "---|" * 6]
    out += [f"|{name}|{v['trades_clos']}|{_n(v['r_net'], 2, ' R', True)}|{_n(v.get('profit_factor_net'))}|"
            f"{e(v['resultat'])} ({pc(v['resultat_pct'])})|{_n(v['dd_pct'], 1, ' %')}|" for name, v in variants]
    amb, same = res["ambigus"], {x: reprice(t, config, x) for x in (0, 0.05, 0.10)}
    out += [f"\n**Coût du slippage à trades identiques** : {e(same[0.05] - same[0])} à 0,05 %, {e(same[0.10] - same[0])} à 0,10 %. "
            "C'est la mesure à retenir. Dans le tableau, chaque scénario rejoue tout le portefeuille : quelques centimes suffisent à "
            "faire sortir un trade au breakeven ou à le laisser courir, puis à changer les suivants. Les écarts entre lignes y sont donc "
            "en partie du bruit, et non une hiérarchie des réglages."]
    out += ["\n## Signaux et exécution\n",
            f"{meta['signaux']} signaux, {len(t) + len(res['ouverts'])} entrées. Motifs d'abandon (un seul par signal) :\n",
            *[f"- {k} : {v}" for k, v in res["ignores"].most_common()],
            f"\nBougies touchant stop et objectif : {sum(amb.values())} (stop : {amb['stop']}, objectif : {amb['objectif']}). "
            + ("Avec un stop à 2 ATR et un objectif plus loin encore, une seule séance couvre rarement les deux : cette règle n'a pas joué. "
               if not sum(amb.values()) else "") +
            f"Sorties au breakeven : {sum(x['breakeven'] and x['raison'] == 'stop' for x in t)}.\n",
            "## Limites à garder en tête\n",
            "- **Biais du survivant, non corrigé** : la watchlist est celle d'aujourd'hui. Elle contient les gagnants des dernières années "
            "et ignore les titres sortis des indices, radiés ou effondrés. **Les résultats sont donc probablement surestimés.** "
            f"Ordre de grandeur : ces titres, achetés à parts égales au début, font {pc((bench['watchlist'].iloc[-1] / base - 1) * 100)} "
            f"contre {pc((spy.iloc[-1] / base - 1) * 100)} pour SPY.",
            "- **Une seule période, courte** : trois ans ne couvrent pas un vrai marché baissier prolongé. Les seuils n'ont pas été optimisés ici.",
            "- **Non simulé** : lecture graphique, actualités, choix du trader. "
            "Ces filtres enlèveraient des trades, bons ou mauvais.",
            "- **Dates de résultats incomplètes en Europe** : la règle des 10 jours est surtout testée aux États-Unis et en Allemagne. À Paris, "
            "certains trades ont sans doute été pris juste avant une publication inconnue de Yahoo. Aux États-Unis, la date utilisée est celle "
            "de la publication réelle, supposée connue 10 jours avant.",
            "- **Données actuelles appliquées au passé** : secteurs Yahoo, liste TTF et son taux, frais.",
            "- **Dividendes ignorés** pour la stratégie et le CAC 40, ce qui les pénalise un peu.",
            "- **Bougies journalières** : l'ordre réel entre stop et objectif dans une même séance reste inconnu. "
            "Taille sur capital fixe, sans réinvestir les gains.\n",
            "Résultats simulés sur le passé, sans garantie pour l'avenir. Relancer : `python3 scripts/backtest.py`.\n"]
    return "\n".join(out)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--trades", metavar="FICHIER")
    a = p.parse_args()
    w, config = market.watchlist(), risk_engine.load_config()
    if not config.get("capital"):
        raise ValueError("capital non renseigné dans data/portfolio.json")
    core_ticker = (config.get("core_satellite") or {}).get("core_ticker") or "SPY"
    raw = collect(w["tickers"], [core_ticker])
    if core_ticker not in raw["bars"]:
        raise ValueError(f"cours de {core_ticker} absents chez Yahoo")
    tickers = [t for t in w["tickers"] if t in raw["bars"]]
    if len(tickers) < 0.8 * len(w["tickers"]):
        raise ValueError(f"données incomplètes : {len(tickers)}/{len(w['tickers'])} titres")
    d, sector = prepare(raw, tickers), sectors(tickers)
    end = d["days"][-1]
    start = end - pd.DateOffset(years=YEARS)
    sigs = signals(d, w["filtre"], start)
    run = lambda cfg=config, **k: simulate(d, sigs, cfg, sector, start, **k)
    res = run()
    s = stats(res, config)
    # Version précédente : tout le capital au desk, sans palier. Sert aux comparaisons « avant / après ».
    v2 = config | {"capital": config["capital_total"], "drawdown_control": {"actif": False}}
    tiers_only = v2 | {"drawdown_control": config.get("drawdown_control")}
    old, ref, mid = run(v2, earnings=False), run(v2), run(tiers_only)
    before = (old, stats(old, v2), ref, stats(ref, v2))
    steps = [("Version précédente", v2["capital"], before[3]), ("+ paliers de drawdown", v2["capital"], stats(mid, tiers_only)),
             ("+ poche active réduite (**référence**)", config["capital"], s)]
    free = config | {"frais": (config.get("frais") or {}) | {"actif": False}}
    variants = [("**Référence** (0,05 %)", s)] + [(n, stats(r, config)) for n, r in (
        ("Slippage 0 %", run(slippage=0)), ("Slippage 0,10 %", run(slippage=0.10)),
        ("Ni frais ni slippage", run(free, slippage=0)), ("Sans breakeven", run(breakeven=False)),
        ("Bougie ambiguë : toujours le stop", run(stop_first=True)), ("Objectif fixe à 3 R", run(target_r=3)))]
    bench = benchmarks(d, raw, start, config["capital"])
    core = raw["bars"][core_ticker]["Close"].reindex(d["days"], method="ffill") * d["fx"][market.place(core_ticker)[3]]
    view = overview(res, bench, core, config)
    meta = {"releve": market.now_utc(), "debut": start.date().isoformat(), "fin": end.date().isoformat(), "titres": len(tickers),
            "demandes": len(w["tickers"]), "capital": config["capital"], "capital_total": config["capital_total"], "signaux": len(sigs),
            "sans_dates": [t for t in tickers if not any(start.date() <= x <= end.date() for x in raw["resultats"].get(t) or [])]}
    text = render(meta, res, s, yearly(res, bench, config["capital"]), bench, variants, config, before, view, steps)
    REPORT.write_text(text, encoding="utf-8")
    if a.trades:
        with open(a.trades, "w", newline="", encoding="utf-8") as fh:
            wr = csv.DictWriter(fh, list(res["trades"][0]) if res["trades"] else ["id"])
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
