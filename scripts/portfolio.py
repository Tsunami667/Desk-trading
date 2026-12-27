"""Couche portefeuille : poches Core et Satellite, cash rémunéré, ratios de performance.

Poche active (Satellite) : le desk. Sa valeur de trading est `equity`, au cours de clôture, nette de frais.
Le cash non investi rapporte `taux_cash_annuel_pct`, en intérêts simples au prorata des jours. Il est compté
à part : il ne gonfle ni les tailles, ni le drawdown qui pilote les paliers de risque.
Core : achat conservé, sans rééquilibrage, frais d'achat déduits, hors dividendes.

Sharpe et Sortino : rendements hebdomadaires nets, cash compris, annualisés, taux sans risque = taux du cash.
Alpha et bêta : régression hebdomadaire face à SPY en euros. La semaine, et non le jour, parce que Paris
ferme avant New York : en quotidien, le bêta des titres européens serait sous-estimé.
"""
import math

import numpy as np
import pandas as pd

import costs
import market

MIN_TRADES, MIN_WEEKS = 20, 26
INSUFFISANT = "N/A (échantillon insuffisant)"


# --- Calculs purs

def drawdowns(equity: pd.Series, base: float | None = None) -> pd.Series:
    """Baisse depuis le plus haut antérieur, en %. `base` : valeur de départ, déjà un sommet."""
    peak = equity.cummax()
    peak = peak.clip(lower=base) if base is not None else peak
    return (peak - equity) / peak * 100


def interest(equity: pd.Series, invested: pd.Series, rate_pct: float) -> pd.Series:
    """Intérêts cumulés sur le cash de la clôture précédente, au prorata des jours calendaires."""
    days = equity.index.to_series().diff().dt.days.fillna(0)
    cash = (equity - invested).clip(lower=0).shift().fillna(0)
    return (cash * rate_pct / 100 / 365 * days).cumsum()


def hold(price: pd.Series, amount: float, fee: float) -> pd.Series:
    return (amount - fee) * price / price.iloc[0]


def ratios(value: pd.Series, spy: pd.Series, rate_pct: float, trades: int) -> dict:
    """Sharpe, Sortino, alpha (annualisé, avec intervalle à 95 %) et bêta ; None si l'échantillon est insuffisant."""
    out = dict.fromkeys(("sharpe", "sortino", "alpha_pct", "alpha_ic", "beta"))
    w = pd.DataFrame({"v": value, "m": spy}).ffill().resample("W-FRI").last().pct_change().dropna()
    if trades < MIN_TRADES or len(w) < MIN_WEEKS:
        return out
    x, m = (w[k].to_numpy() - rate_pct / 100 / 52 for k in ("v", "m"))
    down = math.sqrt(np.mean(np.minimum(x, 0) ** 2))
    if x.std(ddof=1) > 1e-12:
        out["sharpe"] = float(x.mean() / x.std(ddof=1) * math.sqrt(52))
    if down > 1e-12:
        out["sortino"] = float(x.mean() / down * math.sqrt(52))
    if m.std() > 1e-12:
        beta = float(np.cov(x, m, ddof=1)[0, 1] / m.var(ddof=1))
        alpha, n = x.mean() - beta * m.mean(), len(x)
        error = math.sqrt(((x - alpha - beta * m) ** 2).sum() / (n - 2) * (1 / n + m.mean() ** 2 / ((m - m.mean()) ** 2).sum()))
        out |= {"beta": beta, "alpha_pct": float(alpha * 5200), "alpha_ic": tuple(float((alpha + k * 1.96 * error) * 5200) for k in (-1, 1))}
    return out


def summarise(equity: pd.Series, invested: pd.Series, spy: pd.Series, core: pd.Series, config: dict, trades: int) -> dict:
    """Vue d'ensemble. Séries en devise du compte, même index, première ligne = veille du départ (tout en cash)."""
    base, rate = config["capital"], config.get("taux_cash_annuel_pct") or 0.0
    total, cs = config.get("capital_total") or base, config.get("core_satellite") or {}
    fee = lambda amount, ticker: costs.order_cost(amount, market.place(ticker)[3], config)
    earned = interest(equity, invested, rate)
    active, alone = equity + earned, hold(spy, total, fee(total, "SPY"))
    line = lambda name, s, start: {"nom": name, "depart": start, "gain": float(s.iloc[-1] - start),
                                   "rendement_pct": float((s.iloc[-1] / start - 1) * 100), "drawdown_pct": float(drawdowns(s, start).max())}
    out = {"debut": equity.index[0].date().isoformat(), "fin": equity.index[-1].date().isoformat(), "taux_cash_pct": rate,
           "gain_trading": float(equity.iloc[-1] - base), "gain_cash": float(earned.iloc[-1]), "capital_actif": base,
           "exposition_pct": float((invested / equity).iloc[1:].mean() * 100) if len(equity) > 1 else None,
           "lignes": [line("Poche active seule, cash rémunéré", active, base)],
           "ratios": {"Poche active": ratios(active, spy, rate, trades)}}
    if cs.get("actif"):
        part = total * cs["core_pct"] / 100
        kept = hold(core, part, fee(part, cs["core_ticker"]))
        out["lignes"] += [line(f"Poche Core ({cs['core_ticker']})", kept, part), line("**Core + Satellite**", active + kept, total)]
        out["ratios"]["Core + Satellite"] = ratios(active + kept, spy, rate, trades)
        out["poches"] = f"{cs['core_pct']:g} / {100 - cs['core_pct']:g}"
    out["lignes"].append(line("SPY seul", alone, total))
    return out


# --- Portefeuille réel (simulé), reconstruit depuis le journal

def _closes(p: dict) -> pd.Series:
    """Clôtures dans l'unité du journal : Yahoo réajuste tout l'historique à chaque split, pas le journal."""
    m = market.load(p["ticker"])
    c, s = m["df"]["Close"], m["handle"].splits
    c = c.set_axis(pd.DatetimeIndex(c.index.date))
    closed = p["statut"] != "OPEN"
    limit = p["date_sortie"] if closed else max(p["date_entree"], p["split_date"] or "")
    after = [float(r) for d, r in s.items() if d.date().isoformat() > limit]
    if after and not closed:
        raise ValueError(f"{p['ticker']} (id {p['id']}) : split à ajuster avec journal.py split")
    return c * math.prod(after)


def fx_series(devise: str, compte: str) -> pd.Series | float:
    factor = 1.0
    if devise in ("GBp", "GBX"):
        devise, factor = "GBP", 0.01
    if devise == compte:
        return factor
    c = market.load(f"{compte}{devise}=X")["df"]["Close"]
    return factor / c.set_axis(pd.DatetimeIndex(c.index.date))


def in_account(price: pd.Series, devise: str, compte: str, days: pd.DatetimeIndex) -> pd.Series:
    fx = fx_series(devise, compte)
    on = lambda s: s.reindex(s.index.union(days)).ffill().reindex(days)
    return on(price) * (fx if isinstance(fx, float) else on(fx))


def position_value(p: dict, value: pd.Series, config: dict) -> tuple[pd.Series, pd.Series]:
    """(PnL net réalisé et latent, montant investi) d'une ligne du journal, jour par jour.

    Une sortie partielle au TP1 est placée à sa date ; les autres sorties partielles, à la date de la dernière.
    """
    sign, days, entry = 1 if p["sens"] == "long" else -1, value.index, pd.Timestamp(p["date_entree"])
    cost, paid = p["entree"] * p["fx"], p["frais_entree"] or 0.0
    qty, done = pd.Series(0.0, index=days), pd.Series(0.0, index=days)
    qty[days >= entry], done[days >= entry] = p["quantite"], -paid
    closed, last = p["statut"] != "OPEN", pd.Timestamp(p["date_sortie"]) if p["date_sortie"] else None
    if closed and p["tp1_date"] and pd.Timestamp(p["tp1_date"]) < last:
        q, since = math.floor(p["quantite"] * p["tp1_pct"] / 100 + 1e-9), days >= pd.Timestamp(p["tp1_date"])
        sold = p["tp1"] * p["fx"] * q
        qty[since], done[since] = p["quantite"] - q, -paid + (sold - cost * q) * sign - costs.order_cost(sold, p["devise"], config)
    if last is not None:
        left, net = p["quantite_restante"], p["pnl"] if p["pnl_net"] is None else p["pnl_net"]
        qty[days >= last], done[days >= last] = left, net - paid * left / p["quantite"]
    price = value.fillna(cost)  # avant la première cotation connue : au prix de revient
    return done + (price - cost) * qty * sign, price * qty


def live(rows: list[dict], config: dict, since: str | None = None) -> dict:
    """Valeur quotidienne de la poche active et séries de comparaison, depuis la veille du départ."""
    cs, compte = config.get("core_satellite") or {}, config["devise"]
    starts = [r["date_entree"] for r in rows] + ([since] if since else [])
    if not starts:
        raise ValueError("aucune date de départ")
    start = pd.Timestamp(min(starts))
    closes, missing = {}, []
    for p in rows:
        try:
            closes[p["id"]] = _closes(p)
        except ValueError as e:
            if p["statut"] == "OPEN" or "aucune donnée" not in str(e):
                raise
            missing.append(p["ticker"])  # trade soldé dont le titre a quitté Yahoo : au prix de revient jusqu'à sa sortie
    index = lambda t: market.load(t)["df"]["Close"].pipe(lambda c: c.set_axis(pd.DatetimeIndex(c.index.date)))
    spy, core = index("SPY"), index(cs.get("core_ticker") or "SPY")
    days = spy.index
    for c in closes.values():
        days = days.union(c.index)
    # Dates du journal : une sortie du jour compte tout de suite, sans attendre la clôture de la séance.
    days = days.union(pd.DatetimeIndex([pd.Timestamp(r[k]) for r in rows for k in ("date_entree", "tp1_date", "date_sortie") if r[k]]))
    before = days[days < start]
    days = before[-1:].union(days[days >= start])
    equity, invested = pd.Series(float(config["capital"]), index=days), pd.Series(0.0, index=days)
    for p in rows:
        price = in_account(closes[p["id"]], p["devise"], compte, days) if p["id"] in closes else pd.Series(np.nan, index=days)
        gain, amount = position_value(p, price, config)
        equity, invested = equity + gain, invested + amount
    return {"equity": equity, "invested": invested, "spy": in_account(spy, "USD", compte, days),
            "core": in_account(core, market.place(cs.get("core_ticker") or "SPY")[3], compte, days),
            "manquants": missing, "tronque": not len(before) or before[-1] < spy.index[0]}


# --- Affichage

def num(x, digits=2, unit="", sign=False) -> str:
    if x is None or x != x:
        return "N/A"
    x = 0.0 if round(x, digits) == 0 else x
    return f"{x:{'+' if sign else ''},.{digits}f}".replace(",", " ").replace(".", ",") + unit


def render(s: dict) -> str:
    pct = lambda x: num(x, 1, " %", True)
    out = ["|Depuis le " + s["debut"] + "|Départ|Rendement net|Drawdown max|", "|---|---|---|---|"]
    out += [f"|{x['nom']}|{num(x['depart'], 0, ' €')}|{num(x['gain'], 0, ' €', True)} ({pct(x['rendement_pct'])})|{num(x['drawdown_pct'], 1, ' %')}|"
            for x in s["lignes"]]
    share = lambda x: num(x / s["capital_actif"] * 100, 1, " %", True)
    out += ["", f"**Origine du rendement de la poche active** : trading {num(s['gain_trading'], 0, ' €', True)} ({share(s['gain_trading'])}) · "
            f"cash rémunéré à {num(s['taux_cash_pct'], 2)} % : {num(s['gain_cash'], 0, ' €', True)} ({share(s['gain_cash'])})\n"]
    r = s["ratios"]
    cell = lambda x, f: INSUFFISANT if x is None else f(x)
    alpha = lambda x: INSUFFISANT if x["alpha_pct"] is None else f"{pct(x['alpha_pct'])} [{num(x['alpha_ic'][0], 1, '', True)} ; {num(x['alpha_ic'][1], 1, '', True)}]"
    out += ["|Métrique annualisée, nette|" + "|".join(r) + "|", "|---|" + "---|" * len(r),
            "|Sharpe|" + "|".join(cell(x["sharpe"], num) for x in r.values()) + "|",
            "|Sortino|" + "|".join(cell(x["sortino"], num) for x in r.values()) + "|",
            "|Alpha face à SPY [intervalle à 95 %]|" + "|".join(alpha(x) for x in r.values()) + "|",
            "|Bêta face à SPY|" + "|".join(cell(x["beta"], num) for x in r.values()) + "|", "",
            f"Exposition moyenne de la poche active (*time in market*) : {num(s['exposition_pct'], 0, ' % du capital')}\n"]
    return "\n".join(out)
