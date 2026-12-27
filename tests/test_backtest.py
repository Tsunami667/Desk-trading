import re
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import backtest as bt
import indicators as ind
import regime

CFG = {"capital": 10000, "devise": "EUR", "risque_max_par_trade_pct": 1.0, "ratio_rr_min": 2.0, "stop_atr_defaut": 2.0,
       "stop_atr_min": 1.5, "stop_atr_max": 3.0, "position_max_pct": 20.0, "exposition_max_pct": 100.0, "heat_max_pct": 5.0,
       "secteur_alerte_pct": 25.0, "secteur_max_pct": 40.0, "secteur_max_positions": 2, "secteur_risque_max_pct": 2.0,
       "correlation_alerte": 0.7, "correlation_veto": 0.85, "trades_min_stats": 100, "resultats_alerte_jours": 10,
       "gestion": {"breakeven_actif": True, "breakeven_r": 1.0}}
FEES = CFG | {"frais": {"actif": True, "courtage_pct": 0.1, "courtage_min": 0, "change_pct": 0.15, "ttf_active": True, "ttf_pct": 0.4}}


def walk(n=700, seed=0, drift=0.001):
    r = np.random.default_rng(seed)
    c = 100 * np.cumprod(1 + r.normal(drift, 0.015, n))
    o = c * (1 + r.normal(0, 0.004, n))
    return pd.DataFrame({"Open": o, "High": np.maximum(o, c) * (1 + abs(r.normal(0, 0.006, n))),
                         "Low": np.minimum(o, c) * (1 - abs(r.normal(0, 0.006, n))), "Close": c,
                         "Volume": r.integers(1e6, 5e6, n).astype(float)}, index=pd.bdate_range("2023-01-02", periods=n))


@pytest.mark.parametrize("seed", range(6))
def test_indicateurs_identiques_a_ceux_du_scan(seed):
    df, bench = walk(seed=seed), walk(seed=99, drift=0.0004)["Close"].drop(pd.Timestamp("2024-07-04"))
    x = bt.features(df, bench)
    for cut in (400, 555, 700):
        d, r = df.iloc[:cut], x.iloc[cut - 1]
        mans, comp = ind.mansfield(d["Close"], bench), ind.compression(d)
        assert r["rs"] == pytest.approx(ind.mansfield(d["Close"], bench[bench.index <= d.index[-1]])) and mans is not None
        assert f"{int(r['template'])}/8" == ind.trend_template(d, r["rs"])["score"]
        assert r["atr"] == pytest.approx(ind.atr(d).iloc[-1]) and r["rsi"] == pytest.approx(ind.rsi(d["Close"]).iloc[-1])
        assert (r["comprime"], r["squeeze"]) == (comp["atr_comprime"], comp["bollinger_squeeze"])
        assert r["haut"] == d["High"].iloc[-21:-1].max() and r["vol"] == pytest.approx(ind.relative_volume(d["Volume"]).iloc[-1])


def test_aucun_biais_du_futur():
    df, bench = walk(), walk(seed=9)["Close"]
    full = bt.features(df, bench).iloc[:500]
    pd.testing.assert_frame_equal(full, bt.features(df.iloc[:500], bench.iloc[:500]))


def test_regime_historique():
    up, vix = pd.Series(np.arange(1.0, 301), index=pd.bdate_range("2023-01-02", periods=300)), 15.0
    v = pd.Series(vix, index=up.index)
    v.iloc[-1] = 30
    r = bt.regimes(up, up, v)
    assert (r.iloc[-2], r.iloc[-1], r.iloc[0]) == ("FAVORABLE", "DEFAVORABLE", "DEFAVORABLE")


@pytest.mark.parametrize("bar,attendu", [
    ((100, 105, 95), None),
    ((100, 105, 89), ("stop", 90, False)),
    ((100, 121, 95), ("objectif", 120, False)),
    ((85, 125, 80), ("stop", 85, False)),        # gap sous le stop : Open
    ((125, 130, 80), ("objectif", 125, False)),  # gap au-dessus de l'objectif : Open
    ((100, 121, 89), ("stop", 90, True)),        # stop à 10, objectif à 20
    ((112, 121, 89), ("objectif", 120, True)),   # objectif à 8, stop à 22
    ((105, 121, 89), ("stop", 90, True)),        # égalité : stop
])
def test_sortie_sur_une_bougie(bar, attendu):
    assert bt.exit_on_bar(*bar, stop=90, target=120) == attendu


def test_scenario_stop_toujours_d_abord():
    assert bt.exit_on_bar(112, 121, 89, 90, 120, stop_first=True) == ("stop", 90, True)


DAYS = pd.bdate_range("2026-01-05", periods=6)
D = [d for d in DAYS]


def world(**bars):
    """Marché miniature : {ticker: [(open, high, low, close), ...]} à partir du 6 janvier (signal le 5)."""
    feats = {t: pd.DataFrame(b, columns=["Open", "High", "Low", "Close"], index=DAYS[1:1 + len(b)], dtype=float) for t, b in bars.items()}
    return {"feats": feats, "days": DAYS, "close": pd.DataFrame({t: f["Close"] for t, f in feats.items()}).reindex(DAYS).ffill(),
            "fx": {"EUR": pd.Series(1.0, index=DAYS), "USD": pd.Series([0.9, 0.9, 0.8, 0.8, 0.8, 0.8], index=DAYS)},
            "devise": {t: "EUR" for t in bars}, "corr": {}, "resultats": {}}


def sig(t, score=80, day=1, **k):
    """Clôture 100, ATR 5 : stop 90. Haut 98, bas 73 : objectif 123."""
    return {"ticker": t, "signal": D[day - 1], "jour": D[day], "score": score, "cloture": 100.0, "atr": 5.0, "haut": 98.0, "bas": 73.0} | k


def go(d, sigs, config=CFG, sector=None, **k):
    sigs = sorted(sigs, key=lambda s: (s["jour"], -s["score"], s["ticker"]))
    return bt.simulate(d, sigs, config, sector or {t: f"S{t}" for t in d["feats"]}, D[0], **({"slippage": 0} | k))


FLAT = (100, 101, 99, 100)


def test_entree_a_l_open_de_j_plus_1_avec_slippage():
    r = go(world(A=[(101, 102, 99, 100), (100, 124, 99, 122)]), [sig("A")], slippage=0.05)
    t = r["trades"][0]
    assert t["date_entree"] == "2026-01-06" and t["entree"] == pytest.approx(101 * 1.0005)
    assert t["sortie"] == pytest.approx(123 * 0.9995) and t["quantite"] == 9  # 100 € de risque / 11
    assert t["pnl_net"] == pytest.approx((123 * 0.9995 - 101 * 1.0005) * 9)


def test_prix_maximal_depasse_le_trade_est_ignore():
    r = go(world(A=[(101.1, 102, 99, 100)]), [sig("A")])  # R/R = 21,9 / 11,1 < 2
    assert not r["trades"] and not r["ouverts"] and sum(r["ignores"].values()) == 1 and "maximum" in next(iter(r["ignores"]))
    # 101 passe sans frais, plus avec : la règle porte bien sur le R/R net
    assert go(world(A=[(101, 102, 99, 100)]), [sig("A")])["ouverts"]
    assert not go(world(A=[(101, 102, 99, 100)]), [sig("A")], FEES)["ouverts"]


def test_la_bougie_d_entree_compte():
    assert go(world(A=[(100, 101, 89, 95)]), [sig("A")])["trades"][0]["date_sortie"] == "2026-01-06"


def test_breakeven_des_la_seance_suivante():
    # +1 R touché le 7, qui repasse aussi sous l'entrée : pas de sortie ce jour-là
    d = world(A=[FLAT, (101, 110, 95, 104), (103, 104, 99, 101)])
    t = go(d, [sig("A")])["trades"][0]
    assert (t["date_sortie"], t["sortie"], t["breakeven"], t["r_multiple"]) == ("2026-01-08", 100, True, 0)
    assert not go(d, [sig("A")], breakeven=False)["trades"]


def test_priorite_au_meilleur_score_si_le_heat_manque():
    names = "ABCDEF"
    cfg = CFG | {"heat_max_pct": 1.0}
    d = world(**{t: [FLAT] for t in names})
    d["corr"] = {(a, b, D[0]): 0.0 for a in names for b in names}
    r = go(d, [sig("A", 70), sig("B", 90), sig("C", 80)], cfg)
    assert [p["ticker"] for p in r["ouverts"]] == ["B"] and r["ignores"] == {"heat maximal atteint": 2}
    r = go(d, [sig(t, 90) for t in "CBA"], cfg)
    assert [p["ticker"] for p in r["ouverts"]] == ["A"]  # à score égal, ordre alphabétique


def test_limites_secteur_correlation_et_doublon():
    d = world(**{t: [FLAT, FLAT] for t in "ABC"})
    d["corr"] = {(a, b, day): 0.0 for a in "ABC" for b in "ABC" for day in D}
    r = go(d, [sig(t) for t in "ABC"], sector=dict.fromkeys("ABC", "Tech"))
    assert len(r["ouverts"]) == 2 and r["ignores"] == {"limite sectorielle": 1}
    d["corr"][("A", "B", D[0])] = 0.75
    r = go(d, [sig("A"), sig("B"), sig("A", day=2)])
    assert [p["ticker"] for p in r["ouverts"]] == ["A"]
    assert r["ignores"] == {"corrélation ≥ 0,70 avec une position": 1, "titre déjà en portefeuille": 1}


def test_frais_change_et_valeur_du_portefeuille():
    d = world(A=[FLAT, (110, 124, 109, 122)])
    d["devise"]["A"] = "USD"
    r = go(d, [sig("A")], FEES)
    t = r["trades"][0]
    assert t["quantite"] == 11  # 100 € / (10 $ x 0,9)
    buy, sell = 100 * 11 * 0.9, 123 * 11 * 0.8
    assert t["pnl_net"] == pytest.approx(sell - buy - round(buy * 0.0025, 2) - round(sell * 0.0025, 2))
    assert r["equity"].iloc[-1] == pytest.approx(10000 + t["pnl_net"]) and r["latent"] == pytest.approx(0)
    assert bt.reprice(r["trades"], FEES, 0) == pytest.approx(t["pnl_net"])
    assert bt.reprice(r["trades"], FEES, 0.1) < bt.reprice(r["trades"], FEES, 0.05) < t["pnl_net"]


def test_position_ouverte_valorisee_mais_hors_statistiques():
    r = go(world(A=[(100, 106, 99, 105)]), [sig("A")])
    assert not r["trades"] and r["latent"] == pytest.approx(50) and r["equity"].iloc[-1] == 10050
    assert bt.stats(r, CFG)["resultat"] == 50


def test_correlation_identique_au_risk_engine():
    a, b = walk(seed=1), walk(seed=2).drop(pd.bdate_range("2024-03-04", periods=4))
    b["Close"] = b["Close"] * (a["Close"].reindex(b.index) / 100) ** 0.8
    d = {"feats": {"A": a, "B": b}, "corr": {}}
    for day in a.index[[80, 300, 699]]:
        ref = ind.correlation_matrix({"A": a["Close"][:day], "B": b["Close"][:day]}).loc["A", "B"]
        assert bt.correlation(d, "B", "A", day) == pytest.approx(ref)
    assert np.isnan(bt.correlation(d, "A", "B", a.index[30]))


def test_drawdown_et_annees():
    eq = pd.Series([9900, 10500, 9975, 11000.0], index=pd.to_datetime(["2024-12-30", "2024-12-31", "2025-01-02", "2025-12-31"]))
    assert bt.drawdown(eq, 10000) == (525, pytest.approx(5))
    assert bt.drawdown(eq.iloc[:1], 10000)[0] == 100  # perte dès le départ
    y = bt.yearly({"equity": eq, "trades": []}, {"SPY": eq}, 10000)
    assert [(x["annee"], round(x["eur"])) for x in y] == [(2024, 500), (2025, 500)]
    assert sum(x["eur"] for x in y) == eq.iloc[-1] - 10000


def test_intervalle_de_confiance():
    assert bt.confidence([1.0] * 5) is None
    low, high = bt.confidence([-1.0, 2.5] * 30)
    assert low < 0.75 < high and (low, high) == bt.confidence([-1.0, 2.5] * 30)


def test_rapport_meme_sans_trade():
    r = go(world(A=[(130, 131, 129, 130)]), [sig("A")])
    bench = {k: r["equity"] for k in ("SPY", "SPY dividendes", "CAC 40", "watchlist")}
    meta = dict(releve="x", debut="2026-01-05", fin="2026-01-12", titres=1, demandes=1, capital=10000, capital_total=10000, signaux=1, sans_dates=[])
    s = bt.stats(r, CFG)
    text = bt.render(meta, r, s, bt.yearly(r, bench, 10000), bench, [("Référence", s)], CFG, (r, s, r, s), bt.overview(r, bench, r["equity"], CFG), [("x", 10000, s)])
    assert "Trop peu de trades" in text and "Biais du survivant" in text and not re.search(r"\bnan\b", text)


@pytest.mark.parametrize("publication,entre", [
    (date(2026, 1, 6), False),   # le jour même
    (date(2026, 1, 16), False),  # 10 jours pile
    (date(2026, 1, 17), True),
    (date(2026, 1, 5), True),    # publiée la veille : la suivante est inconnue
    (date(2026, 12, 1), True),   # trou de plus de 190 jours
])
def test_pas_d_entree_a_dix_jours_ou_moins_des_resultats(publication, entre):
    d = world(A=[FLAT])
    d["resultats"] = {"A": [publication]}
    r = go(d, [sig("A")])
    assert bool(r["ouverts"]) == entre and len(r["bloques"]) == (not entre)
    assert go(d, [sig("A")], earnings=False)["ouverts"]  # « avant » : la règle est coupée


def test_sans_date_le_trade_passe_mais_il_est_compte():
    d = world(**{"A": [FLAT], "B.PA": [FLAT], "C.DE": [FLAT]})
    d["resultats"] = {"A": [date(2026, 2, 20)], "B.PA": [], "C.DE": None}
    d["corr"] = {(a, b, D[0]): 0.0 for a in d["feats"] for b in d["feats"]}
    r = go(d, [sig(t) for t in d["feats"]])
    assert len(r["ouverts"]) == 3
    assert bt.coverage(r) == [("États-Unis", 1, 0), ("Europe", 2, 2), ("dont Paris", 1, 1), ("dont Allemagne", 1, 1), ("dont Pays-Bas", 0, 0)]


def test_comparaison_avant_apres():
    d = world(A=[(100, 101, 89, 95)], B=[FLAT, (100, 124, 99, 122)])
    d["resultats"], d["corr"] = {"A": [date(2026, 1, 8)]}, {("A", "B", D[0]): 0.9}
    s = [sig("A", 90), sig("B", 80)]
    old, new = go(d, s, earnings=False), go(d, s)
    diff = {k: [t["ticker"] for t in v] for k, v in bt.compare(old, new).items()}
    assert diff == {"filtres": ["A"], "deplaces": [], "nouveaux": ["B"]}  # B prend la place libérée


def test_publication_convertie_au_fuseau_de_la_place(monkeypatch):
    idx = pd.DatetimeIndex(["2026-07-13 20:00", "2026-04-14 08:00"], tz="America/New_York")
    monkeypatch.setattr(bt.yf, "Ticker", lambda t: type("T", (), {"get_earnings_dates": lambda self, limit: pd.DataFrame(index=idx)})())
    assert bt.earnings_history("ASML.AS") == [date(2026, 4, 14), date(2026, 7, 14)]
    assert bt.earnings_history("DELL") == [date(2026, 4, 14), date(2026, 7, 13)]


def test_paliers_de_drawdown_dans_le_backtest():
    dd = CFG | {"drawdown_control": {"actif": True, "reduit_pct": 0.5, "reduit_facteur": 0.5, "observation_pct": 50}}
    bars = dict(A=[(100, 101, 89, 95)], B=[FLAT, FLAT, FLAT])
    d = world(**bars)
    d["corr"] = {(a, b, x): 0.0 for a in "AB" for b in "AB" for x in D}
    s = [sig("A"), sig("B") | {"jour": D[2]}]  # la perte de D1 agit sur l'entrée de D2
    full, half = go(d, s), go(d, s, dd)
    assert (full["investi"].iloc[-1], half["investi"].iloc[-1]) == (900, 400)  # 9 titres, puis 4 (4,5 arrondi)
    assert half["paliers"]["REDUIT"] > 0
    stop = go(d, s, CFG | {"drawdown_control": dd["drawdown_control"] | {"observation_pct": 0.6}})
    assert not stop["ouverts"] and stop["ignores"]["mode observation (drawdown)"] == 1


# --- Laboratoire PEA-PME

SEUILS = {"template_min": 6, "liquidite_min_millions": 0.15, "prix_min": 2.0}


@pytest.mark.parametrize("cours,volume,age,motif", [
    (10, 15_000, 0, None), (10, 14_999, 0, "volume"), (2.0, 1e6, 0, "cours"), (2.01, 1e6, 0, None),
    (10, None, 0, "volume"), (10, float("nan"), 0, "volume"), (10, 1e6, 30, "suspendu")])
def test_filtre_de_liquidite(cours, volume, age, motif):
    assert bt.scan.illiquid(cours, volume, SEUILS, age) == motif


def test_cours_reel_avant_un_regroupement():
    i = pd.bdate_range("2026-01-05", periods=4)
    close, splits = pd.Series([10.0, 10, 12, 12], index=i), pd.Series([0.01], index=i[2:3])  # 1 pour 100
    assert bt.unadjusted(close, splits).tolist() == pytest.approx([0.1, 0.1, 12, 12])
    assert bt.unadjusted(close, pd.Series([2.0], index=i[2:3])).tolist() == [20, 20, 12, 12]
    assert close.tolist() == [10, 10, 12, 12]


def test_un_penny_stock_regroupe_ensuite_reste_exclu():
    df = walk(600)
    late = pd.Series([0.001], index=[df.index[-1] + pd.Timedelta(days=1)])
    ok = lambda s: bt.tradable(bt.features(df, df["Close"], s), SEUILS).iloc[30:]
    assert ok(late[:0]).all() and not ok(late).any()


def test_secteurs_et_ecart():
    t = lambda s, r: {"secteur": s, "pnl_net": r * 100.0, "r_net": float(r)}
    x = bt.by_sector([t("A", 3), t("A", -1), t("B", -1), t(None, 5)])
    assert [(k["secteur"], k["trades"], k["win"], k["pnl"]) for k in x] == [("N/A", 1, 100, 500), ("A", 2, 50, 200), ("B", 1, 0, -100)]
    assert x[1]["r"] == 1 and x[1]["ic"] is None
    low, high = bt.gap_ci([-1.0] * 30, [1.0] * 30)
    assert low == high == -2
