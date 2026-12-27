"""Laboratoire prop firm. Aucun accès réseau."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import prop_firm as pf


def bars(rows, start="2026-01-05 09:30", tz="America/New_York"):
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=pd.date_range(start, periods=len(rows), freq="h", tz=tz), dtype=float)


OR, FLAT = (100, 101, 99, 100), (100, 100.5, 99.5, 100)


def one(*rows, **k):
    r = pf.approach_a("^GSPC", bars([OR, *rows]), mult=0, **k)
    return [(t["sens"], t["entree"], t["raison"], round(t["r_brut"], 3)) for t in r]


@pytest.mark.parametrize("rows,attendu", [
    ([FLAT] * 6, []),                                                                              # pas de cassure
    ([FLAT, (100, 102, 100, 102), (102, 105.5, 102, 105), *[FLAT] * 3], [("achat", 101, "objectif", 2)]),
    ([FLAT, (100, 102, 100, 102), (102, 102, 98, 98), *[FLAT] * 3], [("achat", 101, "stop", -1)]),
    ([FLAT, (100, 102, 100, 102), (102, 106, 98, 105), *[FLAT] * 3], [("achat", 101, "stop", -1)]),  # les deux : stop
    ([(100, 102, 98, 100), *[FLAT] * 5], [("achat", 101, "stop", -1)]),                             # cassé des deux côtés
    ([(100, 100, 98, 98), (98, 98, 94, 95), *[FLAT] * 4], [("vente", 99, "objectif", 2)]),
    ([FLAT, (102, 102, 101.5, 102), (102, 102, 98.5, 98.5), *[FLAT] * 3], [("achat", 102, "stop", -1)]),  # ouverture au-delà du niveau
    ([FLAT, (100, 102, 100, 102), (97, 98, 96, 98), *[FLAT] * 3], [("achat", 101, "stop", -2)]),    # gap : pire que -1 R
    ([FLAT, FLAT, FLAT, FLAT, FLAT, (100, 110, 90, 100)], []),                                      # dernière barre : pas d'entrée
])
def test_cassure_du_range(rows, attendu):
    assert one(*rows) == attendu


def test_a_sort_avant_la_cloture():
    r = pf.approach_a("^GSPC", bars([OR, FLAT, (100, 102, 100, 102), (102, 103, 101.5, 102), (102, 103, 101.5, 102), (102, 103, 102, 103), (102.5, 110, 90, 95)]), mult=0)[0]
    assert (r["raison"], r["sortie"], r["r_brut"]) == ("horaire", 102.5, 0.75)


def trending(n=600, tz="Europe/London"):
    x = 100 + np.arange(n) * 0.02 + np.sin(np.arange(n) / 5)
    o = np.r_[x[0], x[:-1]]
    i = pd.date_range("2026-01-05", periods=n * 2, freq="h", tz=tz)
    i = i[i.dayofweek < 5][:n]
    return pd.DataFrame({"Open": o, "High": np.maximum(o, x) + 0.05, "Low": np.minimum(o, x) - 0.05, "Close": x}, index=i)


def test_b_suit_la_tendance_sans_regarder_le_futur():
    df = trending()
    full = pf.approach_b("EURUSD=X", df)
    assert full and {t["sens"] for t in full} == {"achat"}
    key = lambda ts, cut: [(t["entree_le"], t["entree"], t["stop"]) for t in ts if t["entree_le"] < cut]
    cut = df.index[449].tz_convert("UTC")
    assert key(full, cut) == key(pf.approach_b("EURUSD=X", df.iloc[:452]), cut)
    for t in full:
        assert 7 <= (t["entree_le"].tz_convert("Europe/London") - pd.Timedelta(hours=1)).hour < 20
        assert t["entree_le"].isocalendar()[:2] == t["sortie_le"].isocalendar()[:2]  # jamais de week-end
        assert (t["objectif"] - t["entree"]) == pytest.approx(2 * (t["entree"] - t["stop"]))


def test_couts():
    a = pf.ACTIFS["^GSPC"]
    assert pf.cost_r("^GSPC", 6000, 10, "stop", 0) == pytest.approx((a["spread"] + 2 * a["glissement"]) / 10)
    assert pf.cost_r("^GSPC", 6000, 10, "objectif", 0) == pytest.approx((a["spread"] + a["glissement"]) / 10)
    assert pf.cost_r("^GSPC", 6000, 10, "stop", 2) - pf.cost_r("^GSPC", 6000, 10, "stop", 0) == pytest.approx(6000 * a["nuit"] * 2 / 10)


def tr(t, start, hours, r, classe="Indices"):
    a = pd.Timestamp(start, tz="UTC")
    times = [a + pd.Timedelta(hours=h) for h in range(hours)]
    return {"ticker": t, "classe": classe, "entree_le": a, "sortie_le": times[-1] + pd.Timedelta(hours=1), "r_net": r, "r_brut": r, "cout_r": 0.0, "levier": 1,
            "temps": times, "pire": [min(r, -0.5)] * hours, "marques": [0.0] * (hours - 1) + [r]}


def test_coupe_circuit():
    d = "2026-01-06 "
    seq = [tr("^GSPC", d + f"{h:02}:00", 1, -1.05) for h in range(9, 14)] + [tr("^GSPC", "2026-01-07 09:00", 1, -1)]
    taken, skipped = pf.account(seq)
    assert len(taken) == 4 and skipped["coupe-circuit"] == 2 and len(pf.account(seq, breaker=False)[0]) == 6
    together = [tr(t, d + "09:00", 3, -1) for t in ("^GSPC", "^NDX", "^GDAXI", "^STOXX50E")]
    assert len(pf.account(together)[0]) == 3  # le risque ouvert compte aussi
    assert pf.account([tr("^GSPC", d + "09:00", 3, 1), tr("^GSPC", d + "10:00", 1, 1)])[1]["position déjà ouverte"] == 1


def test_courbe_quotidienne_latent_compris():
    i = pd.date_range("2026-01-06 09:00", periods=30, freq="h", tz="UTC")
    b = {"^GSPC": pd.DataFrame({"Close": 1.0}, index=i)}
    d = pf.equity([tr("^GSPC", "2026-01-06 09:00", 2, 2), tr("^GSPC", "2026-01-06 12:00", 1, -1)], b)
    assert d["pnl"].tolist() == [0.5, 0] and d["creux"].iloc[0] == -0.25 and d["trades"].tolist() == [2, 0]


def sim(pnl, low=None, target=10.0):
    p = np.array([pnl], float)
    return [int(x[0]) for x in pf.challenge(p, np.array([low], float) if low else np.minimum(p, 0), np.ones_like(p), target)]


def test_regles_du_challenge():
    assert sim([3, 3, 3, 1]) == [1, 4, 4]
    assert sim([11, 0, 0, 0]) == [1, 4, 4]            # 4 jours de trading au minimum
    assert sim([-4, -4, -2]) == [-1, 3, 3]
    assert sim([1, 1], [-5, 0]) == [-2, 1, 1]         # latent : la journée finit en gain, mais le seuil a été touché
    assert sim([1, 1, 1]) == [0, 3, 3]
    assert sim([2, 2, 1, 0], target=5) == [1, 4, 4]


def test_monte_carlo_et_temoin():
    g = np.random.default_rng(1).normal(0, 0.6, 400)
    mk = lambda x: pd.DataFrame({"pnl": x, "creux": np.minimum(x, 0), "trades": 1})
    fair = pf.monte_carlo(mk(g - g.mean()), 10.0)
    assert 40 < fair["reussite"] < 60  # sans avantage, un pile ou face
    assert pf.monte_carlo(mk(g + 0.3), 10.0)["reussite"] > 95 and pf.monte_carlo(mk(g - 0.3), 10.0)["reussite"] < 5
    assert pf.monte_carlo(mk(g + 0.3), 10.0, centre=True)["reussite"] == pytest.approx(fair["reussite"], abs=8)
    r = pf.rolling(mk(np.full(30, 1.0)), 10.0)
    assert r["n"] == 30 and r["reussite"] == 70 and r["en_cours"] == 30 and r["jours"] == 10


def test_serie_et_intervalle_par_journee():
    t = [tr("^GSPC", f"2026-01-{d:02} 09:00", 1, r) for d, r in enumerate([1, -1, -1, 1, -1, -1, -1, 2] * 3, 1)]
    assert pf.streak(t) == 3
    low, high = pf.day_ci(t)
    assert low < np.mean([x["r_net"] for x in t]) < high and pf.day_ci(t[:10]) is None


def test_challenge_aux_bornes_de_l_intervalle():
    g = np.random.default_rng(2).normal(0, 0.6, 400)
    d = pd.DataFrame({"pnl": g, "creux": np.minimum(g, 0), "trades": 1})
    low, mid, high = (pf.monte_carlo(d, 10.0, shift=x)["reussite"] for x in (-0.05, 0, 0.05))
    assert low < mid < high
