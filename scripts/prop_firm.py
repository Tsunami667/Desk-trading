"""Laboratoire prop firm : deux stratégies court terme sur indices et Forex, puis simulation de challenges.

  python3 scripts/prop_firm.py                   # écrit data/backtest_prop_firm.md et data/prop_firm_trades.csv

RÈGLES FIGÉES AVANT LE PREMIER RÉSULTAT (voir l'historique git). Rien n'est ajusté ensuite ; les variantes du
rapport sont descriptives.

Données : barres H1 de Yahoo (environ 730 séances). M15 n'existe que sur 60 jours : contrôle de l'exécution seulement.

A. Cassure du range d'ouverture, sur les 4 indices. Range = première heure de la séance au comptant (New York 9h30-10h30,
   Francfort 9h-10h). Premier franchissement du haut (achat) ou du bas (vente), un seul trade par jour et par indice.
   Stop de l'autre côté du range, objectif à 2 R, sortie forcée à l'ouverture de la dernière barre : jamais de nuit.
B. Repli dans la tendance, sur les 7 actifs. Tendance : clôture H1 du bon côté de la MM200 H1 (environ 8 jours en Forex, 29
   séances sur indice). Repli : la barre touche la MM20 H1 et clôture de nouveau dans le sens de la tendance, au-delà de la
   MM20 et de sa propre ouverture. Entrée à l'ouverture suivante, stop 1,5 ATR(14) H1, objectif 2 R, jamais de week-end.
   Forex : signaux entre 7h et 20h (Londres) seulement.

Exécution pessimiste : stop et objectif dans la même barre = stop ; range cassé des deux côtés dans la même barre = perte ;
gap = prix d'ouverture. Coûts : COUTS, estimés, non fournis par une source officielle.

Compte : 100 000 $, risque fixe 0,5 % (1 R = 500 $). Coupe-circuit : plus d'entrée après 3 pertes dans la journée, ou si la
perte du jour plus le risque ouvert dépassait 1,5 %. Une position par actif. Journée au fuseau de Prague, comme FTMO.
"""
import argparse
import csv
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import numpy as np
import pandas as pd
import yfinance as yf

import indicators as ind
import market
import portfolio

REPORT, TRADES = market.DATA / "backtest_prop_firm.md", market.DATA / "prop_firm_trades.csv"
CAPITAL, RISK, DAY_STOP, MAX_LOSSES = 100_000, 0.5, 1.5, 3
RR, TREND, PULL, ATR_N, ATR_K = 2.0, 200, 20, 14, 1.5
FIRM_DAY, FIRM_TOTAL, TARGETS, MIN_DAYS = 5.0, 10.0, {"Phase 1": 10.0, "Phase 2": 5.0}, 4
SIMS, HORIZON, BLOCK, TZ = 1000, 1500, 5, "Europe/Prague"

# Spread, commission aller-retour et glissement par ordre au marché ou stop, en points ; portage par nuit, en part du prix.
ACTIFS = {
    "^GSPC": dict(nom="S&P 500", classe="Indices", spread=0.5, commission=0.0, glissement=0.25, nuit=2e-4),
    "^NDX": dict(nom="Nasdaq 100", classe="Indices", spread=1.5, commission=0.0, glissement=1.0, nuit=2e-4),
    "^GDAXI": dict(nom="DAX 40", classe="Indices", spread=1.5, commission=0.0, glissement=1.0, nuit=2e-4),
    "^STOXX50E": dict(nom="Euro Stoxx 50", classe="Indices", spread=1.5, commission=0.0, glissement=0.5, nuit=2e-4),
    "EURUSD=X": dict(nom="EUR/USD", classe="Forex", spread=0.00003, commission=0.00007, glissement=0.00002, nuit=1e-4),
    "GBPUSD=X": dict(nom="GBP/USD", classe="Forex", spread=0.00006, commission=0.00007, glissement=0.00003, nuit=1e-4),
    "JPY=X": dict(nom="USD/JPY", classe="Forex", spread=0.006, commission=0.011, glissement=0.003, nuit=1e-4),
}
_n = portfolio.num


# --- Données

def fetch(interval: str, period: str) -> dict:
    cache = market.PRICES / f"prop_{interval}_{date.today()}.pkl"
    if cache.exists():
        return pd.read_pickle(cache)
    get = lambda t: clean(yf.Ticker(t).history(period=period, interval=interval, auto_adjust=False), ACTIFS[t]["classe"])
    with ThreadPoolExecutor(4) as pool:
        out = dict(zip(ACTIFS, pool.map(get, ACTIFS)))
    market.PRICES.mkdir(parents=True, exist_ok=True)
    pd.to_pickle(out, cache)
    return out


def clean(df: pd.DataFrame, classe: str) -> pd.DataFrame:
    if df.empty:
        raise ValueError("aucune barre intraday")
    df = df[["Open", "High", "Low", "Close"]].dropna()
    df = df[(df > 0).all(axis=1) & ~df.index.duplicated()]
    df = df[df.index.dayofweek < 5]
    # Quelques barres d'enchère de clôture traînent à 18h sur le DAX.
    return df[df.index.hour < 18] if classe == "Indices" else df


# --- Un trade, barre par barre

def walk(o, h, l, c, i: int, end: int, side: int, entry: float, stop: float, target: float, first_from_open: bool = True) -> dict:
    """Suit une position de la barre `i` à `end` ; sortie forcée à l'ouverture de `end`. Stop d'abord en cas de doute.

    `first_from_open` : False si l'entrée a lieu en cours de barre `i`, dont l'ouverture est alors antérieure au trade.
    """
    risk = (entry - stop) * side
    r = lambda p: (p - entry) * side / risk
    worst, marks = [], []
    for k in range(i, end + 1):
        fresh = k > i or first_from_open
        if k == end and k > i:
            price, why = o[k], "horaire"
        elif fresh and (o[k] - stop) * side <= 0:
            price, why = o[k], "stop"
        elif fresh and (o[k] - target) * side >= 0:
            price, why = o[k], "objectif"
        elif ((l[k] if side > 0 else h[k]) - stop) * side <= 0:
            price, why = stop, "stop"
        elif ((h[k] if side > 0 else l[k]) - target) * side >= 0:
            price, why = target, "objectif"
        elif k == end:
            price, why = c[k], "horaire"
        else:
            worst.append(max(-1.0, r(l[k] if side > 0 else h[k])))
            marks.append(r(c[k]))
            continue
        worst.append(min(r(price), 0.0 if k == end or why == "objectif" else r(price)))
        marks.append(r(price))
        return {"fin": k, "sortie": float(price), "raison": why, "brut": float(r(price)), "pire": worst, "marques": marks}
    raise AssertionError("position jamais fermée")


def cost_r(t: str, entry: float, risk: float, why: str, nights: int, mult: float = 1.0) -> float:
    a = ACTIFS[t]
    points = a["spread"] + a["commission"] + a["glissement"] * (1 if why == "objectif" else 2) + a["nuit"] * entry * nights
    return mult * points / risk


def _trade(name, t, idx, i, side, entry, stop, target, x, mult) -> dict:
    risk = abs(entry - stop)
    nights = (idx[x["fin"]].date() - idx[i].date()).days
    cost = cost_r(t, entry, risk, x["raison"], nights, mult)
    return {"approche": name, "ticker": t, "classe": ACTIFS[t]["classe"], "sens": "achat" if side > 0 else "vente", "entree_le": idx[i].tz_convert("UTC"),
            # Une sortie en cours de barre n'est connue qu'à la fin de la barre.
            "sortie_le": idx[x["fin"]].tz_convert("UTC") + pd.Timedelta(hours=0 if x["raison"] == "horaire" else 1),
            "entree": float(entry), "stop": float(stop), "objectif": float(target), "sortie": x["sortie"], "raison": x["raison"],
            "r_brut": x["brut"], "cout_r": cost, "r_net": x["brut"] - cost, "levier": RISK / 100 * entry / risk,
            "temps": [z.tz_convert("UTC") for z in idx[i:x["fin"] + 1]], "pire": x["pire"], "marques": x["marques"]}


# --- Signaux

def approach_a(t: str, df: pd.DataFrame, rr: float = RR, mult: float = 1.0) -> list[dict]:
    out, idx = [], df.index
    o, h, l, c = (df[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
    for _, pos in pd.Series(range(len(df))).groupby(idx.date):
        a, end = int(pos.iloc[0]), int(pos.iloc[-1])
        # Séance écourtée ou trouée au début : pas de range fiable.
        if end - a < 3 or (idx[a].hour, idx[a].minute) not in ((9, 30), (9, 0)):
            continue
        top, bottom = h[a], l[a]
        if top <= bottom:
            continue
        for k in range(a + 1, end):
            up, down = h[k] > top, l[k] < bottom
            if not (up or down):
                continue
            side = (1 if top - o[k] <= o[k] - bottom else -1) if up and down else 1 if up else -1
            level, stop = (top, bottom) if side > 0 else (bottom, top)
            gap = (o[k] - level) * side > 0
            entry = o[k] if gap else level
            target = entry + side * rr * abs(entry - stop)
            x = walk(o, h, l, c, k, end, side, entry, stop, target, first_from_open=False)
            out.append(_trade("A", t, idx, k, side, entry, stop, target, x, mult))
            break
    return out


def approach_b(t: str, df: pd.DataFrame, rr: float = RR, mult: float = 1.0) -> list[dict]:
    out, idx, fx = [], df.index, ACTIFS[t]["classe"] == "Forex"
    o, h, l, c = (df[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
    trend, pull, atr = (x.to_numpy() for x in (ind.sma(df["Close"], TREND), ind.sma(df["Close"], PULL), ind.atr(df, ATR_N)))
    iso = idx.isocalendar()
    week = (iso["year"] * 100 + iso["week"]).to_numpy()
    last = np.searchsorted(week, week, side="right") - 1  # dernière barre de la semaine
    for i in range(TREND, len(df) - 1):
        if not np.isfinite([trend[i], pull[i], atr[i]]).all() or atr[i] <= 0 or i + 1 >= last[i]:
            continue
        if fx and not 7 <= idx[i].hour < 20:
            continue
        up = c[i] > trend[i] and l[i] <= pull[i] < c[i] and c[i] > o[i]
        down = c[i] < trend[i] and h[i] >= pull[i] > c[i] and c[i] < o[i]
        if not (up or down):
            continue
        side, entry = 1 if up else -1, o[i + 1]
        stop = entry - side * ATR_K * atr[i]
        target = entry + side * rr * abs(entry - stop)
        x = walk(o, h, l, c, i + 1, int(last[i]), side, entry, stop, target)
        out.append(_trade("B", t, idx, i + 1, side, entry, stop, target, x, mult))
    return out


# --- Compte

def day_of(ts) -> date:
    return ts.tz_convert(TZ).date()


def account(trades: list[dict], breaker: bool = True) -> tuple[list[dict], dict]:
    """Trades réellement pris. Une position par actif ; puis coupe-circuit, avec les seules sorties déjà connues."""
    order = {t: i for i, t in enumerate(ACTIFS)}
    # Seuls comptent les trades encore ouverts ou clos depuis moins de deux jours.
    recent, taken, skipped = [], [], {"position déjà ouverte": 0, "coupe-circuit": 0}
    for t in sorted(trades, key=lambda x: (x["entree_le"], order[x["ticker"]])):
        now, today = t["entree_le"], day_of(t["entree_le"])
        recent = [p for p in recent if p["sortie_le"] > now - pd.Timedelta(days=2)]
        opened = [p for p in recent if p["sortie_le"] > now]
        if any(p["ticker"] == t["ticker"] for p in opened):
            skipped["position déjà ouverte"] += 1
            continue
        done = [p["r_net"] for p in recent if p["sortie_le"] <= now and day_of(p["sortie_le"]) == today]
        room = DAY_STOP / RISK + min(0.0, sum(done)) - len(opened)
        # Tolérance de 0,2 R par perte : les frais ne doivent pas ramener la limite à 2 pertes.
        if breaker and (sum(x < 0 for x in done) >= MAX_LOSSES or room < 1 - 0.2 * len(done) - 1e-9):
            skipped["coupe-circuit"] += 1
            continue
        taken.append(t)
        recent.append(t)
    return taken, skipped


def equity(taken: list[dict], bars: dict) -> pd.DataFrame:
    """Une ligne par jour, en % du capital : PnL (latent compris), point bas du jour depuis l'ouverture, trades ouverts."""
    line = pd.DatetimeIndex(sorted(set().union(*(set(b.index.tz_convert("UTC")) for b in bars.values()))))
    close, low = np.zeros(len(line)), np.zeros(len(line))
    for t in taken:
        pos = line.searchsorted(pd.DatetimeIndex(t["temps"]))
        for k, p in enumerate(pos):
            if k == len(pos) - 1:
                low[p] += min(t["pire"][k], t["marques"][k]) - t["cout_r"]
                close[p:] += t["r_net"]
                low[p + 1:] += t["r_net"]
            else:
                q, mark = pos[k + 1], t["marques"][k] - t["cout_r"]
                low[p] += t["pire"][k] - t["cout_r"]
                close[p:q] += mark
                low[p + 1:q] += mark
    x = pd.DataFrame({"close": close * RISK, "low": low * RISK, "jour": line.tz_convert(TZ).date})
    g = x.groupby("jour")
    out = pd.DataFrame({"fin": g["close"].last(), "bas": g["low"].min()})
    start = out["fin"].shift(fill_value=0.0)
    out["pnl"], out["creux"] = out["fin"] - start, np.minimum(out["bas"] - start, 0)
    out["trades"] = pd.Series([day_of(t["entree_le"]) for t in taken], dtype=object).value_counts().reindex(out.index, fill_value=0)
    return out


# --- Statistiques

def day_ci(taken: list[dict], key: str = "r_net", n: int = 5000) -> tuple[float, float] | None:
    """Intervalle à 95 % du R moyen, par tirage de JOURNÉES entières : les trades d'un même jour sont corrélés."""
    days = {}
    for t in taken:
        days.setdefault(day_of(t["entree_le"]), []).append(t[key])
    if len(days) < 20:
        return None
    s, k = np.array([sum(v) for v in days.values()]), np.array([len(v) for v in days.values()])
    pick = np.random.default_rng(0).integers(0, len(s), (n, len(s)))
    m = s[pick].sum(axis=1) / k[pick].sum(axis=1)
    return float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5))


def streak(taken: list[dict]) -> int:
    best = run = 0
    for t in sorted(taken, key=lambda x: x["sortie_le"]):
        run = run + 1 if t["r_net"] < 0 else 0
        best = max(best, run)
    return best


def stats(taken: list[dict]) -> dict:
    if not taken:
        return {"n": 0}
    out = {"n": len(taken), "serie": streak(taken), "cout": float(np.mean([t["cout_r"] for t in taken])), "levier": max(t["levier"] for t in taken),
           "gaps": sum(t["r_brut"] < -1.05 for t in taken), "pire_brut": min(t["r_brut"] for t in taken)}
    for k in ("brut", "net"):
        r = np.array([t[f"r_{k}"] for t in taken])
        loss = -r[r < 0].sum()
        out[k] = {"win": 100 * float((r > 0).mean()), "r": float(r.mean()), "ic": day_ci(taken, f"r_{k}"), "pf": float(r[r > 0].sum() / loss) if loss else None,
                  "total_pct": float(r.sum() * RISK)}
    # `r` est ici le R net.
    out["gain_perte"] = float(r[r > 0].mean() / -r[r < 0].mean()) if (r > 0).any() and (r < 0).any() else None
    return out


def curve_stats(days: pd.DataFrame) -> dict:
    peak = days["fin"].cummax().clip(lower=0).shift(fill_value=0)
    fail = days.index[(days["fin"].shift(fill_value=0) + days["creux"]) <= -FIRM_TOTAL]
    return {"dd": float((np.maximum(peak, 0) - days["bas"]).max()), "pire_jour": float(days["creux"].min()), "pire_jour_le": days["creux"].idxmin(),
            "echec": fail[0] if len(fail) else None}


# --- Challenges

def challenge(pnl: np.ndarray, low: np.ndarray, count: np.ndarray, target: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Lignes = tentatives, colonnes = jours. Renvoie (issue, jours, trades) ; issue : 1 réussi, -1 perte totale, -2 perte du jour, 0 en cours."""
    m, d = pnl.shape
    eq, state, days, trades, active = np.zeros(m), np.zeros(m, int), np.zeros(m, int), np.zeros(m, int), np.zeros(m, int)
    for j in range(d):
        on = state == 0
        if not on.any():
            break
        p, lo, k = pnl[:, j], low[:, j], count[:, j]
        valid = on & np.isfinite(p)
        days[valid] += 1
        trades[valid] += k[valid].astype(int)
        active[valid] += k[valid] > 0
        state[valid & (lo <= -FIRM_DAY)] = -2
        state[valid & (state == 0) & (eq + np.nan_to_num(lo) <= -FIRM_TOTAL)] = -1
        go = valid & (state == 0)
        eq[go] += p[go]
        state[go & (eq >= target) & (active >= MIN_DAYS)] = 1
    return state, days, trades


def summary(state, days, trades) -> dict:
    ok, pct = state == 1, lambda x: 100 * float(np.mean(x))
    return {"reussite": pct(ok), "echec_total": pct(state == -1), "echec_jour": pct(state == -2), "en_cours": pct(state == 0), "n": len(state),
            "jours": float(days[ok].mean()) if ok.any() else None, "trades": float(trades[ok].mean()) if ok.any() else None,
            "en_60_jours": pct(ok & (days <= 60))}


def monte_carlo(days: pd.DataFrame, target: float, centre: bool = False, sims: int = SIMS, shift: float = 0.0) -> dict:
    """Tirage de blocs de 5 jours consécutifs. `centre` : mêmes risques, gain moyen ramené à zéro (témoin sans avantage).

    `shift` : décalage du gain quotidien moyen, en % du capital, pour refaire le calcul aux bornes de l'intervalle.
    """
    pnl, low, k = (days[c].to_numpy(float) for c in ("pnl", "creux", "trades"))
    move = -pnl.mean() if centre else shift
    if move:
        low, pnl = np.minimum(low + move, 0), pnl + move
    start = np.random.default_rng(0).integers(0, len(pnl), (sims, HORIZON // BLOCK))
    pick = ((start[:, :, None] + np.arange(BLOCK)) % len(pnl)).reshape(sims, -1)
    return summary(*challenge(pnl[pick], low[pick], k[pick], target))


def rolling(days: pd.DataFrame, target: float) -> dict:
    """Une tentative démarrée chaque jour de l'historique, dans l'ordre réel. Celles que la fin des données coupe restent « en cours »."""
    n = len(days)
    def grid(c):
        x = np.concatenate([days[c].to_numpy(float), np.full(n, np.nan)])
        return np.lib.stride_tricks.sliding_window_view(x, n)[:n]
    return summary(*challenge(grid("pnl"), grid("creux"), np.nan_to_num(grid("trades")), target))


# --- Contrôle M15

def replay(t: dict, m15: pd.DataFrame) -> dict | None:
    """Rejoue un trade H1 sur les barres M15 : même niveau d'entrée, même stop, même objectif, même heure limite."""
    idx = m15.index.tz_convert("UTC")
    i, end = idx.searchsorted(t["entree_le"]), idx.searchsorted(t["limite"])
    if i >= len(idx) or end >= len(idx) or idx[i] != t["entree_le"] or idx[end] != t["limite"]:
        return None
    side = 1 if t["sens"] == "achat" else -1
    o, h, l, c = (m15[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
    fresh = True
    if t["approche"] == "A":
        while i < end and ((h[i] if side > 0 else l[i]) - t["entree"]) * side <= 0:
            i += 1
        fresh = False
        if i >= end:
            return None
    return walk(o, h, l, c, i, end, side, t["entree"], t["stop"], t["objectif"], first_from_open=fresh)


# --- Rapport

ci = lambda x: "[N/A]" if x is None else f"[{_n(x[0], 2, '', True)} ; {_n(x[1], 2, '', True)}]"
pc = lambda x, s=True: _n(x, 1, " %", s)


def verdict(s: dict) -> str:
    x = s["net"]["ic"]
    if x is None:
        return "échantillon insuffisant"
    return "avantage statistique" if x[0] > 0 else "rejetée : perdante au seuil de 95 %" if x[1] < 0 else "rejetée : aucun avantage démontré"


def render(meta: dict, res: dict, cells: list, variants: list, years: list, check: dict) -> str:
    out = ["# Laboratoire prop firm : deux approches court terme (simulé)\n",
           f"**Données** : Yahoo Finance, barres H1, relevé le {meta['releve']} · {meta['debut']} au {meta['fin']} · compte fictif de {_n(CAPITAL, 0)} $, "
           f"risque {_n(RISK, 1)} % par trade (1 R = {_n(CAPITAL * RISK / 100, 0)} $), objectif fixe à {_n(RR, 0)} R\n", "## Verdict\n"]
    for k, r in res.items():
        s, e = r["stats"], r["courbe"]
        out += [f"- **Approche {k} ({r['nom']}) : {verdict(s)}.** R moyen net {_n(s['net']['r'], 3, ' R', True)} {ci(s['net']['ic'])}, {s['n']} trades, "
                f"résultat {pc(s['net']['total_pct'])}, drawdown max {pc(e['dd'], False)}."
                + (f" **Le compte aurait été perdu (-10 %) le {e['echec']}** : la suite de la courbe est théorique." if e["echec"] else "")]
    out += ["\n## Règles testées\n",
            "Règles écrites et committées avant le premier résultat, sans réglage ensuite.\n",
            "- **A, cassure du range d'ouverture** (4 indices) : première heure de la séance au comptant, un trade par jour et par indice, stop de l'autre côté "
            "du range, objectif 2 R, sortie avant la clôture.",
            "- **B, repli dans la tendance** (4 indices, 3 paires) : clôture H1 du bon côté de la MM200, repli sur la MM20, stop 1,5 ATR, objectif 2 R, "
            "position possible la nuit, jamais le week-end.",
            f"- **Coupe-circuit** : plus d'entrée après {MAX_LOSSES} pertes dans la journée, ou si la perte du jour et le risque ouvert pouvaient dépasser "
            f"{_n(DAY_STOP, 1)} % (hors frais et gaps). {', '.join(f'{k} : {v}' for k, v in meta['bloques'].items())} entrées bloquées.\n",
            "## Données disponibles\n", "|Actif|Symbole|Barres H1|Séances|Début|M15 disponible|", "|" + "---|" * 6]
    out += [f"|{ACTIFS[t]['nom']}|{t}|{_n(a, 0)}|{b}|{d}|{m} séances|" for t, a, b, d, m in meta["donnees"]]
    out += ["\nLe M15, préférable, ne couvre qu'environ 60 jours : trop court pour un test. Il sert plus bas à contrôler l'exécution. "
            "Indices : cours au comptant, pas les CFD d'une prop firm. Aucune matière première.\n",
            "## Résultats par approche et par actif\n",
            "|Approche|Actif|Trades|Win rate brut|Win rate net|R brut [95 %]|Coût moyen|R net [95 %]|Profit factor net|Résultat net|", "|" + "---|" * 10]
    for k, name, s in cells:
        if s["n"]:
            b, n = s["brut"], s["net"]
            out.append(f"|{k}|{name}|{s['n']}|{pc(b['win'], False)}|{pc(n['win'], False)}|{_n(b['r'], 3, '', True)} {ci(b['ic'])}|{_n(s['cout'], 3)} R|"
                       f"{_n(n['r'], 3, '', True)} {ci(n['ic'])}|{_n(n['pf'])}|{pc(n['total_pct'])}|")
    out += ["\nLes intervalles tirent des journées entières, car les indices bougent ensemble. Avec autant de lignes, une ou deux peuvent sortir du lot par hasard.\n",
            "|Risque du compte|" + "|".join(f"Approche {k}" for k in res) + "|", "|---|" + "---|" * len(res)]
    line = lambda name, f: "|" + name + "|" + "|".join(f(r) for r in res.values()) + "|"
    out += [line("Drawdown max (latent compris)", lambda r: pc(r["courbe"]["dd"], False)),
            line("Pire journée (latent compris)", lambda r: f"{pc(r['courbe']['pire_jour'])} ({r['courbe']['pire_jour_le']})"),
            line("Pire série de pertes consécutives", lambda r: str(r["stats"]["serie"])),
            line("Date de perte du compte (-10 %)", lambda r: str(r["courbe"]["echec"] or "jamais")),
            line("Gain moyen / perte moyenne (net)", lambda r: _n(r["stats"]["gain_perte"])),
            line("Trades perdant plus de 1,05 R en brut (gap)", lambda r: f"{r['stats']['gaps']}, pire {_n(r['stats']['pire_brut'], 1, ' R', True)}"),
            line("Levier maximal d'une position", lambda r: _n(r["stats"]["levier"], 1)),
            line("Sorties : objectif / stop / horaire", lambda r: " / ".join(pc(r["sorties"][x], False) for x in ("objectif", "stop", "horaire"))),
            "\nLe coupe-circuit bloque les nouvelles entrées ; il ne ferme pas les positions ouvertes et ne protège pas d'un gap. L'approche B garde des positions la nuit : "
            "elle peut donc perdre bien plus de 1,5 % dans la journée. L'approche A sort surtout à l'heure limite, d'où un rapport gain/perte réel loin des 2 R visés.\n",
            "Quand plusieurs indices cassent à la même heure, ils sont pris dans l'ordre S&P 500, Nasdaq 100, DAX, Euro Stoxx : le Nasdaq est donc souvent bloqué par le risque déjà ouvert.",
            "\n### Par année\n", "|Approche|Année|Trades|R moyen net|Résultat net|", "|---|---|---|---|---|"]
    out += [f"|{k}|{y}|{n}|{_n(r, 3, '', True)}|{pc(p)}|" for k, y, n, r, p in years]
    out += ["\n## Simulation de challenges\n",
            f"Règles : +10 % (phase 1) ou +5 % (phase 2) avant -10 % au total ou -5 % dans la journée, latent compris, {MIN_DAYS} jours de trading au moins, sans limite de temps. "
            f"Monte Carlo : {_n(SIMS, 0)} tirages de blocs de {BLOCK} jours. Fenêtres glissantes : un départ chaque jour de l'historique.\n",
            "|Approche|Phase|Méthode|Réussite|Échec -10 %|Échec -5 % jour|Non terminé|Jours moyens*|Trades moyens*|Réussite en 60 jours|", "|" + "---|" * 10]
    for k, r in res.items():
        for ph, m in r["challenges"].items():
            for name, x in m.items():
                if name in ("Monte Carlo", "Fenêtres glissantes"):
                    out.append(f"|{k}|{ph}|{name}|**{pc(x['reussite'], False)}**|{pc(x['echec_total'], False)}|{pc(x['echec_jour'], False)}|{pc(x['en_cours'], False)}|"
                               f"{_n(x['jours'], 0)}|{_n(x['trades'], 0)}|{pc(x['en_60_jours'], False)}|")
    out += ["\n\\* Séances et trades, tentatives réussies seulement.\n",
            "**Le bon point de comparaison n'est pas 0 %.** Sans limite de temps, un compte sans aucun avantage finit par toucher l'une des deux bornes :\n",
            "|Approche|Phase|Avec la stratégie|Si le vrai R moyen est à une borne de son intervalle|Témoin sans avantage ni frais|", "|" + "---|" * 5]
    out += [f"|{k}|{ph}|{pc(m['Monte Carlo']['reussite'], False)}|de {pc(m['bornes'][0], False)} à {pc(m['bornes'][1], False)}|{pc(m['temoin']['reussite'], False)}|" for k, r in res.items() for ph, m in r["challenges"].items()]
    out += ["", *[f"- Approche {k}, les deux phases enchaînées (Monte Carlo) : {pc(math.prod(m['Monte Carlo']['reussite'] / 100 for m in r['challenges'].values()) * 100, False)}."
                  for k, r in res.items()],
            "\nLes fenêtres glissantes se recouvrent presque entièrement : elles ne valent pas autant de tentatives indépendantes.\n",
            "## Sensibilité (descriptive, rien n'en est retenu)\n", "|Scénario|Approche|Trades|Win rate net|R net [95 %]|Résultat net|", "|" + "---|" * 6]
    out += [f"|{name}|{k}|{s['n']}|{pc(s['net']['win'], False)}|{_n(s['net']['r'], 3, '', True)} {ci(s['net']['ic'])}|{pc(s['net']['total_pct'])}|" for name, k, s in variants]
    out += ["\n## Contrôle de l'exécution en M15\n",
            "Mêmes trades, rejoués sur les barres M15 des 60 derniers jours, pour mesurer l'erreur due aux barres d'une heure.\n",
            "|Approche|Trades comparés|Même issue|R brut moyen en H1|R brut moyen en M15|", "|---|---|---|---|---|"]
    out += [f"|{k}|{x['n']}|{pc(x['meme'], False)}|{_n(x['h1'], 3, '', True)}|{_n(x['m15'], 3, '', True)}|" for k, x in check.items()]
    out += ["\n## Coûts supposés\n", "|Actif|Spread|Commission aller-retour|Glissement par ordre|Portage par nuit|", "|" + "---|" * 5]
    f = lambda x: f"{x:.5f}".rstrip("0").rstrip(".").replace(".", ",") or "0"
    out += [f"|{a['nom']}|{f(a['spread'])}|{f(a['commission'])}|{f(a['glissement'])}|{_n(a['nuit'] * 100, 2)} %|" for a in ACTIFS.values()]
    out += ["\nEn points de cours. **Ce sont des estimations**, à remplacer par les conditions de ta prop firm. L'objectif, ordre limite, est compté sans glissement.\n",
            "## Limites et biais\n",
            "- **Période courte** : moins de trois ans. Yahoo ne garde qu'environ 730 séances en H1 : ce test ne pourra pas être refait à l'identique plus tard. "
            "La liste des trades est dans `data/prop_firm_trades.csv`.",
            "- **Barres d'une heure** : l'ordre réel des prix dans la barre est inconnu. Le stop est supposé touché en premier, ce qui est un peu pessimiste.",
            "- **Indices au comptant** : la première cotation d'un indice est en partie périmée, et les CFD cotent aussi hors séance. Un stop tenu la nuit sur CFD peut être touché alors que l'indice au comptant est fermé.",
            "- **Aucune actualité** : NFP, CPI et banques centrales ne sont ni évités ni signalés. Or spreads et glissements explosent à ces moments, et certaines prop firms y interdisent de trader.",
            "- **Aucune donnée de carnet** : spreads fixes, alors qu'ils s'élargissent à l'ouverture et la nuit.",
            "- **Règles réelles** : elles varient. [FTMO](https://ftmo.com/en/trading-objectives/) (page lue le 27/12/2026) calcule la limite du jour depuis le solde à minuit, et non depuis la valeur latente comme ici. "
            "Il annonce aussi, pour les comptes Swing achetés depuis le 17/12/2026 dans certains pays, 3 % de perte par jour et 6 % d'objectif en phase 2 : plus dur que ce qui est simulé.",
            "- **Monte Carlo** : il suppose que l'avenir ressemble à ces trois ans. Il ne crée aucune information nouvelle.",
            "- **Frais du challenge, règles de cohérence et partage des gains** non comptés.\n",
            "Résultats simulés, sans garantie pour l'avenir. Relancer : `python3 scripts/prop_firm.py`.\n"]
    return "\n".join(out)


def main() -> int:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    h1, m15 = fetch("1h", "730d"), fetch("15m", "60d")
    idx = [t for t in ACTIFS if ACTIFS[t]["classe"] == "Indices"]
    make = lambda k, rr=RR, mult=1.0: [x for t in (idx if k == "A" else ACTIFS) for x in (approach_a if k == "A" else approach_b)(t, h1[t], rr, mult)]
    res, cells, years, check, blocked = {}, [], [], {}, {}
    for k, name in (("A", "cassure du range d'ouverture"), ("B", "repli dans la tendance")):
        taken, skipped = account(make(k))
        blocked[k] = skipped["coupe-circuit"]
        used = {t: h1[t] for t in (idx if k == "A" else ACTIFS)}
        days, s = equity(taken, used), stats(taken)
        phases = {ph: {"Monte Carlo": monte_carlo(days, x), "Fenêtres glissantes": rolling(days, x), "temoin": monte_carlo(days, x, centre=True),
                      "bornes": [monte_carlo(days, x, shift=(b - s["net"]["r"]) * RISK * s["n"] / len(days))["reussite"] for b in s["net"]["ic"]]} for ph, x in TARGETS.items()}
        res[k] = {"nom": name, "taken": taken, "stats": s, "courbe": curve_stats(days), "challenges": phases,
                  "sorties": {w: 100 * float(np.mean([t["raison"] == w for t in taken])) for w in ("objectif", "stop", "horaire")}}
        cells.append((k, "**Tous**", s))
        for c in ("Indices", "Forex"):
            if k == "B":
                cells.append((k, f"**{c}**", stats([t for t in taken if t["classe"] == c])))
        cells += [(k, ACTIFS[t]["nom"], stats([x for x in taken if x["ticker"] == t])) for t in used]
        for y in sorted({day_of(t["entree_le"]).year for t in taken}):
            r = [t["r_net"] for t in taken if day_of(t["entree_le"]).year == y]
            years.append((k, y, len(r), float(np.mean(r)), float(np.sum(r) * RISK)))
        pairs = []
        for t in taken:
            if t["entree_le"] < m15[t["ticker"]].index[0]:
                continue
            ends = h1[t["ticker"]].index
            same = [z for z in ends[ends.searchsorted(t["entree_le"]):][:200] if (z.date() == t["entree_le"].tz_convert(ends.tz).date() if k == "A" else z.isocalendar()[:2] == t["entree_le"].tz_convert(ends.tz).isocalendar()[:2])]
            t["limite"] = same[-1].tz_convert("UTC")
            if x := replay(t, m15[t["ticker"]]):
                pairs.append((t["r_brut"], x["brut"], t["raison"] == x["raison"]))
        if pairs:
            a, b, c = map(np.array, zip(*pairs))
            check[k] = {"n": len(pairs), "h1": float(a.mean()), "m15": float(b.mean()), "meme": 100 * float(c.mean())}
    variants = [(n, k, stats(account(make(k, rr, mult), brk)[0])) for n, rr, mult, brk in (
        ("**Référence** (2 R)", RR, 1, True), ("Objectif 1,5 R", 1.5, 1, True), ("Objectif 2,5 R", 2.5, 1, True), ("Sans aucun frais", RR, 0, True),
        ("Frais doublés", RR, 2, True), ("Sans coupe-circuit", RR, 1, False)) for k in ("A", "B")]
    meta = {"releve": market.now_utc(), "debut": min(d.index[0].date() for d in h1.values()), "fin": max(d.index[-1].date() for d in h1.values()), "bloques": blocked,
            "donnees": [(t, len(d), len(set(d.index.date)), d.index[0].date(), len(set(m15[t].index.date))) for t, d in h1.items()]}
    text = render(meta, res, cells, variants, years, check)
    REPORT.write_text(text, encoding="utf-8")
    keep = ["approche", "ticker", "sens", "entree_le", "sortie_le", "entree", "stop", "objectif", "sortie", "raison", "r_brut", "cout_r", "r_net"]
    with TRADES.open("w", newline="", encoding="utf-8") as fh:
        wr = csv.writer(fh, lineterminator="\n")
        wr.writerow(keep)
        wr.writerows([round(t[c], 6) if isinstance(t[c], float) else t[c] for c in keep] for r in res.values() for t in r["taken"])
    print(text)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"ERREUR : {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)
