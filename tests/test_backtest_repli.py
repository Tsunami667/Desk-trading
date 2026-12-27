"""Backtest du repli PEA-PME. Aucun accès réseau."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import backtest_repli as br

CFG = {"capital": 10000, "devise": "EUR", "risque_max_par_trade_pct": 1.0, "ratio_rr_min": 2.0, "stop_atr_min": 1.5, "stop_atr_max": 3.0,
       "position_max_pct": 20.0, "exposition_max_pct": 100.0, "heat_max_pct": 5.0, "secteur_alerte_pct": 25.0, "secteur_max_pct": 40.0,
       "secteur_max_positions": 2, "secteur_risque_max_pct": 2.0, "correlation_alerte": 0.7, "correlation_veto": 0.85, "resultats_alerte_jours": 10,
       "drawdown_control": {"actif": False}, "frais": {"actif": False}}
DAYS = pd.bdate_range("2026-01-05", periods=16)


def play(rows, mm5=200.0, dates=None, slippage=0.0, **k):
    """Signal le premier jour ; ATR 2, donc stop 5 sous l'entrée."""
    x = pd.DataFrame(rows + [(100, 101, 99, 100)] * (len(DAYS) - len(rows)), columns=["Open", "High", "Low", "Close"], index=DAYS, dtype=float)
    x["mm5"] = mm5
    d = {"days": DAYS, "resultats": {"X.PA": dates}, "close": pd.DataFrame({"X.PA": x["Close"]}), "feats": {"X.PA": x}, "corr": {}}
    s = [{"ticker": "X.PA", "signal": DAYS[0], "jour": DAYS[1], "atr": 2.0, "rsi2": 5.0, "echanges": 1e6}]
    return br.simulate(d, {"X.PA": x}, s, CFG | k, {"X.PA": "Technology"}, DAYS[0], slippage)


F = (100, 101, 99, 100)


@pytest.mark.parametrize("rows,mm5,attendu", [
    ([F, F, (100, 104, 99, 103), (105, 106, 104, 105)], 102, (DAYS[3], 105, "retour MM5", 2)),   # clôture au-dessus, vente à l'Open suivant
    ([F, (100, 104, 99, 103), (90, 91, 89, 90)], 102, (DAYS[2], 90, "retour MM5", 1)),            # vente à l'Open même en gap baissier
    ([F, F, (99, 100, 94, 96)], 200, (DAYS[2], 95, "stop", 2)),
    ([F, (100, 101, 94, 100)], 200, (DAYS[1], 95, "stop", 1)),                                    # stop dès le jour d'entrée
    ([F, F, (92, 93, 90, 91)], 200, (DAYS[2], 92, "stop", 2)),                                    # gap sous le stop
    ([F, F, (99, 110, 94, 109)], 102, (DAYS[2], 95, "stop", 2)),                                  # stop en séance avant la clôture
    ([F] * 12, 200, (DAYS[11], 100, "10 séances", 10)),
])
def test_sorties(rows, mm5, attendu):
    t, = play(rows, mm5)["trades"]
    assert (pd.Timestamp(t["date_sortie"]), t["niveau_sortie"], t["raison"], t["seances"]) == attendu


def test_taille_slippage_et_resultats():
    t, = play([F] * 12)["trades"]
    assert t["quantite"] == 20 and t["stop_initial"] == 95  # 1 % de 10 000 / 5 € ; plafond de ligne : 20
    t, = play([F] * 12, slippage=0.2)["trades"]
    assert t["entree"] == pytest.approx(100.2) and t["stop_initial"] == pytest.approx(95.2) and t["sortie"] == pytest.approx(99.8)
    r = play([F] * 12, dates=[DAYS[5].date()])
    assert not r["trades"] and r["ignores"] == {"résultats à 10 jours ou moins": 1}


def bars(n=400, seed=3):
    c = 20 * np.exp(np.cumsum(np.random.default_rng(seed).normal(0.001, 0.015, n)))
    i = pd.bdate_range("2025-01-01", periods=n)
    return pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "atr": 0.4, "echanges": 1e6, "reel": c}, index=i)


def test_signaux_definition_et_absence_de_futur():
    x, f = bars(), {"liquidite_min_millions": 0.15, "prix_min": 2}
    get = lambda z: br.signals({}, {"X.PA": br.indicators(z)}, f, z.index[0])
    full, cut = get(x), x.index[330]
    assert full and [s for s in full if s["jour"] <= cut] == [s for s in get(x.iloc[:331]) if s["jour"] <= cut]
    c = x["Close"]
    for s in full:
        i = x.index.get_loc(s["signal"])
        m = lambda n, j=i: c.iloc[j - n + 1:j + 1].mean()
        assert c.iloc[i] > m(200) > m(200, i - 20) and x.index[i + 1] == s["jour"]
        assert s["rsi2"] < 10 or all(c.iloc[j] < m(5, j) for j in (i, i - 1, i - 2))
    assert get(x.assign(echanges=1e5)) == [] and get(x.assign(reel=1.5)) == []


def test_verdict_exige_les_deux_intervalles():
    assert br.verdict((0.01, 0.2), (0.01, 0.2)).startswith("avantage")
    assert br.verdict((0.01, 0.2), (-0.01, 0.2)) == "rejetée, aucun avantage démontré"
    assert "perdante" in br.verdict((-0.3, -0.1), (-0.3, -0.1)) and br.verdict(None, None) == "échantillon insuffisant"
