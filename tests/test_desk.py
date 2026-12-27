import sys
from argparse import Namespace
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import alerts
import costs
import check_exits
import fundamentals
import indicators as ind
import journal
import market
import regime
import plot_chart
import risk_engine as risk
import scan
import stats

CFG = {"capital": 10000, "devise": "EUR", "risque_max_par_trade_pct": 1.0, "ratio_rr_min": 2.0,
       "stop_atr_defaut": 2.0, "stop_atr_min": 1.5, "stop_atr_max": 3.0, "position_max_pct": 20.0,
       "exposition_max_pct": 100.0, "heat_max_pct": 5.0, "secteur_alerte_pct": 25.0,
       "secteur_max_pct": 40.0, "secteur_max_positions": 2, "secteur_risque_max_pct": 2.0,
        "correlation_alerte": 0.7, "correlation_veto": 0.85,
       "resultats_alerte_jours": 10, "trades_min_stats": 100}


def ev(positions=(), config=CFG, **kw):
    base = dict(ticker="X", sens="long", entree=100, stop=90, objectif=120, atr=5, fx=1.0, secteur="Tech")
    return risk.evaluate(**(base | kw), config=config, positions=list(positions))


def pos(ticker, qty, entree=100, stop=90, sens="long", secteur="Autre"):
    return {"ticker": ticker, "quantite_restante": qty, "secteur": secteur, "entree": entree, "stop_actuel": stop, "sens": sens, "fx": 1.0, "devise": "EUR"}


def test_rsi_reference_wilder():
    # Exemple de référence StockCharts : premier RSI14 = 70.46, puis 66.25
    c = pd.Series([44.3389, 44.0902, 44.1497, 43.6124, 44.3278, 44.8264, 45.0955, 45.4245, 45.8433,
                   46.0826, 45.8931, 46.0328, 45.6140, 46.2820, 46.2820, 46.0028])
    r = ind.rsi(c)
    assert r.iloc[:14].isna().all()
    assert r.iloc[14] == pytest.approx(70.5, abs=0.1)
    assert r.iloc[15] == pytest.approx(66.3, abs=0.1)


def test_rsi_extremes():
    assert ind.rsi(pd.Series(np.arange(1.0, 40))).iloc[-1] == 100
    assert ind.rsi(pd.Series([5.0] * 40)).iloc[-1] == 50


def test_atr_prend_en_compte_les_gaps():
    df = pd.DataFrame({"High": [11.0] * 15 + [21.0], "Low": [9.0] * 15 + [19.0], "Close": [10.0] * 15 + [20.0]})
    a = ind.atr(df)
    assert a.iloc[14] == pytest.approx(2)
    assert a.iloc[15] == pytest.approx((2 * 13 + 11) / 14)


def test_volume_relatif():
    assert ind.relative_volume(pd.Series([100.0] * 20 + [300.0])).iloc[-1] == pytest.approx(300 / 110)


def test_sizing_un_pourcent():
    r = ev()
    assert (r["verdict"], r["quantite"], r["risque_montant"], r["ratio_rr"]) == ("GO", 10, 100, 2)


def test_sizing_converti_en_devise_du_compte():
    assert ev(fx=0.5)["quantite"] == 20


def test_short():
    r = ev(sens="short", stop=110, objectif=80)
    assert r["verdict"] == "GO" and r["quantite"] == 10


def test_tp1_pondere_le_rr():
    r = ev(tp1=110)  # moitié à 1R, moitié à 2R => 1,5R
    assert r["ratio_rr"] == 1.5 and r["verdict"] == "VETO"
    r = ev(tp1=115, objectif=130)
    assert r["ratio_rr"] == 2.25 and r["verdict"] == "GO" and r["quantite_tp1"] == 5


def test_correlation_tient_compte_du_sens():
    assert ev([pos("Y", 1)], correlations={"Y": 0.9})["verdict"] == "VETO"
    assert ev([pos("Y", 1)], correlations={"Y": 0.75})["verdict"] == "WATCHLIST"
    assert ev([pos("Y", 1, sens="short", stop=110)], correlations={"Y": 0.9})["verdict"] == "GO"


def test_concentration_sectorielle():
    r = ev([pos("Y", 35, stop=100, secteur="Tech")])
    assert r["facteur_limitant"] == "concentration sectorielle" and r["quantite"] == 5
    assert r["verdict"] == "WATCHLIST"
    assert ev(secteur=None)["verdict"] == "WATCHLIST"


@pytest.mark.parametrize("kw,motif", [
    ({"objectif": 119}, "R/R"), ({"stop": 97}, "serré"), ({"stop": 80, "objectif": 150}, "large"),
    ({"stop": 105}, "mauvais côté"), ({"objectif": 95}, "mauvais côté"), ({"quantite": 11}, "supérieure"),
    ({"config": CFG | {"capital": None}}, "capital"),
])
def test_vetos(kw, motif):
    r = ev(**kw)
    assert r["verdict"] == "VETO" and any(motif in v for v in r["vetos"])


def test_limites_portefeuille():
    assert ev(atr=1, stop=98, objectif=110)["facteur_limitant"] == "taille de la ligne"
    # Renforcer un ticker déjà risqué à 1 % est interdit
    assert ev([pos("X", 10)])["verdict"] == "VETO"
    # ... sauf si son stop est remonté au prix d'entrée
    assert ev([pos("X", 10, stop=100)])["quantite"] == 10
    assert ev([pos(f"T{i}", 10) for i in range(5)])["facteur_limitant"] == "portfolio heat"


@pytest.fixture
def jr(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "JOURNAL", tmp_path / "journal.csv")
    monkeypatch.setattr(risk, "load_config", lambda: CFG)


def order(**kw):
    return Namespace(**(dict(ticker="X", sens="long", entry=100, stop=90, target=120, quantite=10, atr=5, fx=1.0,
                             devise="EUR", secteur="Tech", tp1=None, tp1_pct=50, setup="pullback", these="a, \"b\"", derogation=None,
                             date="2026-01-05") | kw))


def test_cycle_complet(jr):
    journal.add(order())
    with pytest.raises(ValueError, match="élargit"):
        journal.move_stop(Namespace(id=1, stop=85, date="2026-01-08"))
    journal.move_stop(Namespace(id=1, stop=100, date="2026-01-08"))
    r = journal.close(Namespace(id=1, exit=115, raison="discretion", quantite=None, fx=None, lecons=None, date="2026-01-12"))
    assert r["pnl"] == 150 and r["r_multiple"] == 1.5  # R mesuré sur le stop initial
    assert journal.open_positions() == []
    assert risk.performance(journal.read(), CFG)["expectancy_r"] == 1.5
    with pytest.raises(ValueError, match="déjà clos"):
        journal.move_stop(Namespace(id=1, stop=101, date="2026-01-13"))


def test_add_refuse_un_veto_sauf_derogation(jr):
    with pytest.raises(ValueError, match="VETO"):
        journal.add(order(quantite=50))
    assert journal.read() == []
    assert "conviction" in journal.add(order(quantite=50, derogation="conviction"))["derogation"]


def test_sortie_partielle(jr):
    journal.add(order(target=130, tp1=115))
    out = dict(id=1, raison="objectif", fx=None, lecons=None, date="2026-01-12")
    r = journal.close(Namespace(exit=115, quantite=5, **out))
    assert r["statut"] == "OPEN" and r["pnl"] == 75
    assert risk.exposure(journal.open_positions())["risque"] == 50
    with pytest.raises(ValueError, match="invalide"):
        journal.close(Namespace(exit=130, quantite=6, **out))
    r = journal.close(Namespace(exit=130, quantite=None, **out))
    assert (r["statut"], r["pnl"], r["r_multiple"], r["sortie"]) == ("CLOSED_TP", 225, 2.25, 122.5)


def closed(rs, start=date(2026, 1, 1)):
    return [{"id": i, "date_entree": (start + timedelta(7 * i)).isoformat(), "r_multiple": r, "pnl": r * 100,
             "date_sortie": (start + timedelta(7 * i + 5)).isoformat(), "setup": "s", "derogation": ""}
            for i, r in enumerate(rs)]


def test_limites_sectorielles():
    two = [pos("Y", 1, secteur="Tech"), pos("Z", 1, secteur="Tech")]
    assert any("3 positions" in v for v in ev(two)["vetos"])
    assert not any("positions dans" in v for v in ev(two, ticker="Y")["vetos"])  # renforcement
    r = ev([pos("Y", 15, secteur="Tech")])  # 1,5 % déjà risqué : reste 0,5 %
    assert r["facteur_limitant"] == "risque sectoriel" and r["quantite"] == 5


def test_impact_change():
    f = risk.fx_impact(1050, 105, 52.5, 10000, 5)
    assert f["perte_change_seul"] == 50 and f["perte_au_stop_avec_choc"] == 150
    assert f["hausse_paire_annulant_le_gain_vise_pct"] == 5


def test_vue_sectorielle():
    m = pd.DataFrame([[1, 0.8], [0.8, 1]], index=["A", "B"], columns=["A", "B"])
    v = risk.sector_view({"A": "Tech", "B": "Tech"}, [pos("A", 10, secteur="Tech")], m, CFG)[0]
    assert v["correlations_90j"] == {"A/B": 0.8} and (v["positions"], v["risque_pct"]) == (1, 1)


def test_performance():
    p = risk.performance(closed([-1, -1, 2, 2, -1, -1, -1, 2] * 5), CFG)
    assert (p["winrate_pct"], p["expectancy_r"], p["profit_factor"]) == (37.5, 0.12, 1.2)
    assert p["max_drawdown_r"] == 3 + 2 - 2 and p["max_drawdown_pct_capital_reference"] == 3
    assert p["kelly"]["f_etoile_pct"] == 6.25 and p["kelly"]["kelly_050_pct"] == 3.12
    assert "inférieur à 100" in p["avertissement"] and not p["kelly"]["fiable"]
    r = np.array([-1, -1, 2, 2, -1, -1, -1, 2] * 5)
    assert p["sharpe_estime"] == pytest.approx(r.mean() / r.std(ddof=1) * (40 * 365.25 / 278) ** 0.5, abs=0.01)


def test_performance_cas_limites():
    assert risk.performance([], CFG)["trades_clos"] == 0
    assert risk.performance(closed([-1.0, -1.0]), CFG)["max_drawdown_r"] == 2
    assert risk.performance(closed([1.0]), CFG)["kelly"] is None
    assert risk.performance(closed([1.0, -1.0] * 50), CFG)["avertissement"] is None


def test_portfolio_heat_et_matrice():
    rng = np.random.default_rng(0)
    base = rng.normal(0, 0.01, 200)
    px = lambda x: pd.Series(100 * np.cumprod(1 + x))
    m = ind.correlation_matrix({"A": px(base), "B": px(base + rng.normal(0, 0.001, 200)),
                                "C": px(rng.normal(0, 0.01, 200)), "D": px(base)[:30]})
    p = risk.portfolio([pos("A", 10), pos("B", 20)], CFG, m)
    assert p["heat_pct"] == 3 and not p["heat_depasse"]
    assert [x["paire"] for x in p["paires_correlees"]] == [["A", "B"]]
    assert p["correlations_90j"]["A"]["D"] is None


def test_mansfield():
    b = pd.Series(np.full(252, 100.0))
    assert ind.mansfield(b * 2, b) == 0
    t = b.copy(); t.iloc[-1] = 110
    assert ind.mansfield(t, b) == pytest.approx((110 / (100 + 10 / 252) - 1) * 100)
    assert ind.mansfield(b[:200], b[:200]) is None


def test_classement_momentum():
    g = lambda s: pd.Series(100 * (1 + s) ** np.arange(300))
    r = ind.cross_section({"A": g(0.001), "B": g(0.003), "C": g(-0.001), "COURT": g(0.01)[:100]})
    assert [r[k]["rang"] for k in "ABC"] == [2, 1, 3] and "COURT" not in r


def test_macd_et_bollinger():
    assert ind.macd_histogram(pd.Series([5.0] * 60)).iloc[-1] == 0
    assert ind.macd_histogram(pd.Series([5.0] * 60 + [6.0])).iloc[-1] > 0
    assert ind.bollinger_width(pd.Series([99.0, 101.0] * 10)).iloc[-1] == pytest.approx(4)


def test_fondamentaux_champs_manquants():
    f = fundamentals.extract({"revenueGrowth": 0.123, "debtToEquity": 150.0, "returnOnEquity": "Infinity"})
    assert f["croissance_ca_yoy_pct"] == 12.3 and f["dette_sur_fonds_propres"] == 1.5
    assert f["roe_pct"] is None and "roe_pct" in f["champs_manquants"]


def test_force_relative_marche_baissier():
    a, b = pd.Series([100.0, 90.0]), pd.Series([100.0, 95.0])
    assert ind.relative_strength(a, b, 1) == pytest.approx(0.9 / 0.95)


def trend(step):
    c = pd.Series(100 * np.cumprod(np.full(300, 1 + step)))
    return pd.DataFrame({"High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1000.0})


def test_template_tendance():
    up = ind.trend_template(trend(0.003), 5)
    assert up["conforme"] and up["score"] == "8/8"
    assert ind.trend_template(trend(0.003), -1)["score"] == "7/8"
    assert not ind.trend_template(trend(-0.003), 5)["conforme"]
    assert not ind.trend_template(trend(0.003).tail(200), None)["conforme"]


def test_compression():
    rng = np.random.default_rng(1)
    c = pd.Series(100 + np.r_[rng.normal(0, 3, 270), rng.normal(0, 0.2, 30)])
    df = pd.DataFrame({"High": c + 1, "Low": c - 1, "Close": c})
    df.loc[df.index[-8:], ["High", "Low"]] = np.c_[c[-8:] + 0.1, c[-8:] - 0.1]
    r = ind.compression(df)
    assert r["atr_comprime"] and r["bollinger_squeeze"]
    assert not ind.compression(trend(0.0))["atr_comprime"]


def test_regime():
    ok, sous50, sous200 = ({"sup_mm50": a, "sup_mm200": b} for a, b in ((True, True), (False, True), (False, False)))
    assert regime.classify(ok, ok, 15) == "FAVORABLE"
    assert regime.classify(ok, sous50, 15) == regime.classify(ok, ok, 25) == "NEUTRE"
    assert regime.classify(sous200, ok, 15) == regime.classify(ok, ok, 30) == "DEFAVORABLE"


def test_conditions_de_marche():
    m = {"template_tendance": {"conforme": True, "criteres": {}},
         "age_jours": 1, "date_barre": "2026-01-02", "dernier_prix": 100, "atr14": 5}
    chk = lambda sens, reg, **k: risk.market_checks(sens, reg, m | k, 100)[0]
    assert chk("long", "FAVORABLE") == []
    assert "DEFAVORABLE" in chk("long", "DEFAVORABLE")[0]
    assert len(chk("short", "FAVORABLE")) == 1


def test_benchmarks_locaux():
    assert market.benchmarks("MC.PA") == ["^FCHI", "^STOXX50E"]
    assert market.benchmarks("AAPL") == ["SPY", "QQQ", "IWM"]
    assert market.is_index("EURUSD=X") and market.is_index("^TNX") and not market.is_index("SPY")


def row(t, tpl=8, rs=10.0, mom=50.0, vol=1e6, **k):
    return {"ticker": t, "devise": "USD", "cloture": 100.0, "volume_moyen_20j": vol, "volume_relatif_20j": 1.0,
            "rs_mansfield": rs, "rsi14": 60.0, "macd_histogramme_en_hausse": True, "atr14": 2.0, "mm20": 99.0,
            "mm50": 95.0, "plus_haut_20j": 105.0, "plus_haut_52s": 110.0,
            "momentum": {"classement_watchlist": {"rang": 1, "score": mom}},
            "compression": {"atr_comprime": False, "bollinger_squeeze": False},
            "template_tendance": {"score": f"{tpl}/8", "criteres": {"prix_sup_mm200": True}}} | k


F = {"template_min": 6, "liquidite_min_millions": 10, "top_min": 2, "top_max": 3, "score_min_au_dela_du_top_min": 70}


def test_entonnoir():
    top, rows = scan.rank([row("A", rs=30), row("B", rs=20), row("C", 6, rs=1, mom=10), row("D", 5), row("E", vol=1e4)], F)
    assert [m["ticker"] for m in top] == ["A", "B"]  # C éligible, mais sous 70 au-delà du top_min
    assert {m["ticker"]: m["exclu"] for m in rows} == {"A": None, "B": None, "C": None, "D": "template", "E": "liquidité"}
    assert top[0]["score"] == 40 + 25 + 7.5 + 10


def test_entonnoir_historique_court():
    m = row("N", momentum={"classement_watchlist": None}, rs_mansfield=None,
            template_tendance={"score": None, "criteres": {}})
    top, rows = scan.rank([m], F)
    assert top == [] and rows[0]["exclu"] == "historique" and rows[0]["score"] is None


def test_fraicheur_du_scan():
    t = lambda s: pd.Timestamp(s, tz="UTC")
    assert not scan.close_between(t("2026-12-25 21:30"), t("2026-12-27 15:00"))  # vendredi soir -> dimanche
    assert scan.close_between(t("2026-12-28 10:00"), t("2026-12-28 17:00"))  # clôture de Paris
    assert not scan.close_between(t("2026-12-28 21:30"), t("2026-12-29 08:00"))
    assert scan.close_between(t("2026-07-06 16:00"), t("2026-07-06 20:20"))  # clôture US en été


SAIN = {"revenueGrowth": 0.2, "earningsGrowth": 0.3, "operatingMargins": 0.25, "returnOnEquity": 0.3,
        "debtToEquity": 50, "freeCashflow": 5e9, "forwardPE": 25.0, "trailingPegRatio": 1.4}


def note(**k):
    return fundamentals.quality(fundamentals.extract(SAIN | k))


def test_qualite_etiquettes():
    assert (note()["score_fonda"], note()["etiquette_fonda"]) == (100, "Leader Quality")
    mid = note(revenueGrowth=0.02, earningsGrowth=0.01, operatingMargins=0.08, returnOnEquity=0.1)
    assert (mid["score_fonda"], mid["etiquette_fonda"]) == (67, "Correct")
    bad = note(revenueGrowth=-0.02, earningsGrowth=-0.05, operatingMargins=0.02, returnOnEquity=0.03)
    assert (bad["score_fonda"], bad["etiquette_fonda"]) == (33, "Fragile") and not bad["signaux_fragilite"]


@pytest.mark.parametrize("k,motif", [({"debtToEquity": 350}, "dette"), ({"earningsGrowth": -0.4}, "bénéfices"),
                                     ({"operatingMargins": -0.1}, "marge")])
def test_signal_de_fragilite_prime_sur_le_score(k, motif):
    q = note(**k)
    assert q["score_fonda"] >= 75 and q["etiquette_fonda"] == "Fragile" and motif in q["signaux_fragilite"][0]


def test_dette_couverte_par_le_free_cash_flow():
    assert note(debtToEquity=355, totalDebt=20e9)["signaux_fragilite"] == []  # 4 ans de FCF
    assert note(debtToEquity=355, totalDebt=40e9)["etiquette_fonda"] == "Fragile"


def test_champ_manquant_non_penalise():
    q = note(debtToEquity=None, freeCashflow=None)
    assert (q["score_fonda"], q["etiquette_fonda"], q["criteres_notes"]) == (100, "Leader Quality", "4/6")
    q = note(debtToEquity=None, freeCashflow=None, returnOnEquity=float("nan"))
    assert q["score_fonda"] is None and q["etiquette_fonda"] is None
    vide = fundamentals.extract({})
    assert fundamentals.quality(vide)["etiquette_fonda"] is None and len(vide["champs_manquants"]) == len(fundamentals.FIELDS)


def test_valorisation_hors_score_et_repli_peg():
    f = fundamentals.extract(SAIN)
    assert f["peg"] == 1.4 and f["free_cash_flow"] == "positif"
    assert note(forwardPE=300)["score_fonda"] == 100
    assert fundamentals.extract(SAIN | {"freeCashflow": -1e6})["free_cash_flow"] == "négatif"


def test_banques_sans_dette_ni_fcf():
    f = fundamentals.extract(SAIN | {"debtToEquity": 900, "freeCashflow": -1e9})
    assert fundamentals.quality(f, "Banks - Regional")["etiquette_fonda"] == "Leader Quality"
    assert fundamentals.quality(f, "Software")["etiquette_fonda"] == "Fragile"


def test_alerte_fragile():
    f = note(debtToEquity=350)
    assert "dette" in risk.fundamental_alert(f, "long")
    assert risk.fundamental_alert(f, "short") is None and risk.fundamental_alert(note(), "long") is None


def test_cellules_fonda_vides():
    assert scan.quality_cell({}) is None and scan.fonda_cells({})[:3] == [None, None, "N/A / N/A"]


def test_pivots_sur_le_trajet():
    h = pd.Series(100.0, index=pd.date_range("2026-01-01", periods=60))
    h.iloc[[20, 40]] = [108, 115]
    df = pd.DataFrame({"High": h, "Low": h - 5})
    assert plot_chart.pivots(df, 101, 112, "sommet") == [{"date": "2026-01-21", "prix": 108.0}]
    assert plot_chart.pivots(df, 101, 107, "sommet") == []


def test_etiquettes_ecartees():
    y = plot_chart.spread([100, 100.5, 120], 2)
    assert y[1] - y[0] == pytest.approx(2) and y[2] == 120 and sum(y[:2]) == pytest.approx(200.5)
    y = plot_chart.spread([10, 10, 10, 11.5], 1)
    assert min(np.diff(sorted(y))) >= 1 - 1e-9


def test_graphique_genere_meme_sans_mm200(tmp_path, monkeypatch):
    monkeypatch.setattr(plot_chart, "CHARTS", tmp_path)
    c = pd.Series(np.linspace(90, 100, 120), index=pd.bdate_range("2026-01-01", periods=120))
    df = pd.DataFrame({"Open": c - 0.2, "High": c + 1, "Low": c - 1, "Close": c, "Volume": 1000.0})
    path = plot_chart.draw("X", df, {"Entrée": 101, "Stop": 98, "Objectif": 110}, "EUR")
    assert path.stat().st_size < 150_000


def held(jr=None, **k):
    """Position longue 10 titres à 100, stop 90, objectif 120, ouverte le 5 janvier."""
    p = dict.fromkeys(journal.FIELDS) | {
        "id": 1, "ticker": "X", "sens": "long", "date_entree": "2026-01-05", "quantite": 10.0, "quantite_restante": 10.0,
        "entree": 100.0, "stop_initial": 90.0, "stop_actuel": 90.0, "objectif": 120.0, "devise": "EUR", "fx": 1.0,
        "statut": "OPEN"}
    return p | k


def play(p, *bars, fx=1.0, start=6, config=CFG):
    """Rejoue des bougies (open, high, low, close) à partir du 6 janvier."""
    named = [(f"2026-01-{start + i:02d}", dict(zip(("Open", "High", "Low", "Close"), b))) for i, b in enumerate(bars)]
    check_exits.replay(p, named, lambda devise, day: fx, config)
    return p["statut"], p["sortie"], p["pnl"], p["r_multiple"]


def test_sl_normal():
    p = held()
    assert play(p, (98, 101, 95, 97), (95, 96, 89, 91)) == ("CLOSED_SL", 90, -100, -1)
    assert p["date_sortie"] == "2026-01-07" and p["raison_sortie"] == "stop"


def test_tp_normal():
    assert play(held(), (110, 121, 109, 118)) == ("CLOSED_TP", 120, 200, 2)


def test_niveau_touche_exactement():
    assert play(held(), (95, 96, 90, 95))[0] == "CLOSED_SL"
    assert play(held(), (110, 120, 109, 118))[0] == "CLOSED_TP"


def test_gap_sous_le_stop():
    assert play(held(), (85, 88, 80, 87)) == ("CLOSED_SL", 85, -150, -1.5)


def test_gap_au_dessus_de_l_objectif():
    assert play(held(), (125, 130, 124, 128)) == ("CLOSED_TP", 125, 250, 2.5)


def test_deux_niveaux_le_meme_jour_stop_d_abord():
    assert play(held(), (100, 125, 88, 110)) == ("CLOSED_SL", 90, -100, -1)
    assert play(held(), (122, 125, 88, 110))[0] == "CLOSED_SL"  # même après une ouverture au-dessus de l'objectif


def test_rien_touche_et_pas_de_double_verification():
    p = held()
    assert play(p, (100, 105, 95, 102))[0] == "OPEN" and p["derniere_verif"] == "2026-01-06"
    assert play(p, (100, 105, 80, 102))[0] == "OPEN"  # même séance rejouée : ignorée


def test_jour_d_entree_seul_le_close_compte():
    assert play(held(), (88, 121, 87, 101), start=5)[0] == "OPEN"  # le creux peut précéder l'achat
    assert play(held(), (101, 102, 85, 86), start=5)[:2] == ("CLOSED_SL", 90)


def test_stop_deplace_en_seance():
    p = lambda: held(stop_actuel=100.0, stop_precedent=90.0, stop_date="2026-01-07")
    assert play(p(), (98, 104, 95, 103), (103, 108, 97, 107))[0] == "OPEN"  # creux avant le déplacement
    assert play(p(), (98, 104, 95, 103), (103, 108, 97, 107), (104, 105, 99, 101))[:2] == ("CLOSED_SL", 100)


def test_vente_a_decouvert():
    s = dict(sens="short", stop_initial=110.0, stop_actuel=110.0, objectif=80.0)
    assert play(held(**s), (112, 115, 108, 109)) == ("CLOSED_SL", 112, -120, -1.2)
    assert play(held(**s), (90, 92, 79, 85)) == ("CLOSED_TP", 80, 200, 2)


def test_tp1_puis_stop():
    p = held(tp1=110.0, tp1_pct=50.0)
    assert play(p, (105, 111, 104, 109))[0] == "OPEN" and p["quantite_restante"] == 5 and p["pnl"] == 50
    assert play(p, (95, 96, 89, 91), start=7) == ("CLOSED_SL", 100, 0, 0)


def test_pnl_inclut_le_change():
    # Achat à 0,90 €/$, sortie à 0,80 : +20 % en dollars, mais +6,7 % seulement en euros
    assert play(held(fx=0.9), (110, 121, 109, 118), fx=0.8)[2:] == (60, 2)


def test_run_met_le_journal_a_jour(jr, monkeypatch):
    journal.write([held(), held(id=2, ticker="SPLIT"), held(id=3, ticker="PANNE")])
    df = pd.DataFrame({"Open": [95.0], "High": [96.0], "Low": [89.0], "Close": [91.0]}, index=[pd.Timestamp("2026-01-06")])

    def load(t):
        if t == "PANNE":
            raise ValueError("Yahoo muet")
        return {"df": df, "handle": t}
    monkeypatch.setattr(market, "load", load)
    monkeypatch.setattr(market, "split_since", lambda h, d: "2026-01-06" if h == "SPLIT" else None)
    r = check_exits.run()
    assert [x["statut"] for x in journal.read()] == ["CLOSED_SL", "OPEN", "OPEN"]
    assert len(r["mouvements"]) == 1 and len(r["alertes"]) == 2
    for today in ("2026-01-07", "2026-03-01"):  # un rattrapage ancien reste affiché
        text = scan.positions_section(journal.read(), r, today)
        assert "CLOSED_SL" in text and "-100" in text and "SPLIT" in text and "cours indisponible" in text


def test_ajustement_apres_split(jr):
    journal.write([held()])
    r = journal.split(Namespace(id=1, ratio=10, date="2026-01-06"))
    assert (r["quantite"], r["entree"], r["stop_actuel"], r["objectif"]) == (100, 10, 9, 12)
    assert play(r, (11, 12.1, 10.9, 11.8), start=7) == ("CLOSED_TP", 12, 200, 2)


def cand(t, conforme=True, exclu=None, day="2026-01-05"):
    return {"ticker": t, "exclu": exclu, "score": 80.0, "date_barre": day, "cloture": 100.0, "volume_relatif_20j": 1.2,
            "template_tendance": {"conforme": conforme}}


VIDE = {"soldes": [], "template": {}, "cassure": {}, "proche": {}}
names = lambda events: [e["titre"] for e in events]


def test_alerte_silence_par_defaut():
    rows, near = [cand("A"), cand("B", conforme=False)], {"A": ("proche", 101.0)}
    ev_, state = alerts.detect(rows, near, [], None)
    assert ev_ == [] and state["template"] == {"A": "2026-01-05"}  # premier passage : mémoire remplie en silence
    assert alerts.detect(rows, near, [], state)[0] == []  # rien de nouveau


def test_alerte_nouveau_8_sur_8():
    ev_, state = alerts.detect([cand("A"), cand("B", exclu="liquidité"), cand("C", conforme=False)], {}, [], VIDE)
    assert names(ev_) == ["A 8/8"]
    # A sort du 8/8, puis y revient : silence sous 10 jours, alerte au-delà
    _, state = alerts.detect([cand("A", conforme=False, day="2026-01-06")], {}, [], state)
    assert alerts.detect([cand("A", day="2026-01-08")], {}, [], state)[0] == []
    assert names(alerts.detect([cand("A", day="2026-01-20")], {}, [], state)[0]) == ["A 8/8"]


def test_alerte_approche_puis_cassure():
    seen = VIDE | {"template": {"A": "2026-01-05"}}
    ev_, s = alerts.detect([cand("A")], {"A": ("proche", 101.0)}, [], seen)
    assert names(ev_) == ["A proche cassure"]
    ev_, s = alerts.detect([cand("A", day="2026-01-06")], {"A": ("cassure", 101.0)}, [], s)
    assert names(ev_) == ["A cassure"]
    assert alerts.detect([cand("A", day="2026-01-07")], {"A": ("proche", 103.0)}, [], s)[0] == []


def test_alerte_trade_solde_une_seule_fois():
    sl, manual = held(), held(id=2, statut="CLOSED", date_sortie="2026-01-06")
    play(sl, (95, 96, 89, 91))
    ev_, s = alerts.detect([], {}, [sl, manual, held(id=3)], None)
    assert names(ev_) == ["X SL touché"] and "-1.00 R" in ev_[0]["detail"]
    assert alerts.detect([], {}, [sl], s)[0] == []


def test_niveau_de_cassure():
    df = pd.DataFrame({"High": [100.0] * 20 + [104.0], "Close": [98.0] * 20 + [103.0]})
    assert alerts.breakout(df, 2) == ("cassure", 100)
    assert alerts.breakout(df.assign(Close=99.5), 2)[0] == "proche"
    assert alerts.breakout(df.assign(Close=97.0), 2)[0] is None


def test_titre_et_corps():
    e = [{"titre": t, "detail": "d"} for t in ("SAN.PA SL touché", "V cassure", "A 8/8", "B 8/8")]
    assert alerts.title(e[:2], date(2026, 12, 27)) == "[Alerte Desk] 27/12 — SAN.PA SL touché / V cassure"
    assert alerts.title(e, date(2026, 12, 27)).endswith("A 8/8 / +1")
    b = alerts.body(e, "<!-- x -->\n# Dernier scan\n\n## Régime : NEUTRE")
    assert "V cassure" in b and "NEUTRE" in b and "<!--" not in b


# --- V2 : dates de résultats, frais, gestion des gains, performance, collecte

TODAY = date(2027, 1, 4)
epoch = lambda s: pd.Timestamp(s, tz="UTC").timestamp()


@pytest.mark.parametrize("cal,info,attendu", [
    ([date(2027, 1, 28)], {"earningsTimestampStart": epoch("2027-01-28 10:00"), "isEarningsDateEstimate": False}, ("2027-01-28", "annoncée")),
    ([date(2027, 1, 28)], {"earningsTimestampStart": epoch("2027-01-28 21:00"), "isEarningsDateEstimate": True}, ("2027-01-28", "estimée")),
    ([date(2027, 1, 28)], {}, ("2027-01-28", "estimée")),
    ([date(2027, 1, 26), date(2027, 2, 1)], {"isEarningsDateEstimate": False}, ("2027-01-26", "estimée")),  # fourchette
    ([], {}, (None, "non vérifié")),
    ([date(2026, 10, 27)], {"earningsTimestampStart": epoch("2026-10-27")}, (None, "non vérifié")),  # date passée
    ([date(2027, 1, 28)], {"earningsTimestampStart": epoch("2027-02-11")}, ("2027-01-28", "non vérifié")),  # contradiction
    ([date(2027, 12, 1)], {}, ("2027-12-01", "non vérifié")),
    ([], {"quoteType": "ETF"}, (None, "sans objet")),
])
def test_date_de_resultats_yahoo(cal, info, attendu):
    r = market.next_earnings(cal, info, TODAY)
    assert (r["prochains_resultats"], r["resultats_statut"]) == attendu


def earn(day, statut="annoncée", official=None):
    f = {"prochains_resultats": day, "resultats_statut": statut, "resultats_detail": "x"}
    v, r, a = risk.earnings_check(f, TODAY, 10, official)
    return risk.verdict(v, r), a


def test_pas_de_go_a_dix_jours_ou_moins_des_resultats():
    assert earn("2027-01-14")[0] == earn("2027-01-14", "estimée")[0] == "WATCHLIST"  # 10 jours pile
    assert earn("2027-01-04")[0] == "WATCHLIST"
    assert earn("2027-01-15")[0] == "GO"
    assert earn(None, "non vérifié")[0] == earn("2027-03-01", "non vérifié")[0] == "WATCHLIST"
    assert earn(None, "sans objet") == ("GO", [])


def test_date_officielle_prime_et_peut_donner_un_veto():
    off = lambda d: risk.official_date(d, "https://www.sanofi.com/en/investors")
    assert earn("2027-02-20", official=off("2027-01-14"))[0] == "VETO"
    v, alertes = earn("2027-01-10", "estimée", off("2027-01-28"))
    assert v == "GO" and "2027-01-10" in alertes[0]  # l'écart avec Yahoo reste visible
    with pytest.raises(ValueError, match="passée"):
        earn(None, official=off("2026-10-30"))
    for bad in ("https://finance.yahoo.com/x", "http://www.sanofi.com"):
        with pytest.raises(ValueError, match="non officielle"):
            risk.official_date("2027-01-28", bad)
    with pytest.raises(ValueError, match="ensemble"):
        risk.official_date("2027-01-28", None)


def test_cellule_resultats_du_scan():
    c = lambda **k: scan.earnings_cell(k, "2027-01-04", 10)
    assert c() == c(prochains_resultats=None, resultats_statut="non vérifié") == "non vérifié"
    assert c(prochains_resultats="2027-01-28", resultats_statut="annoncée") == "2027-01-28 (annoncée, 24 j)"
    assert "PAS DE GO" in c(prochains_resultats="2027-01-14", resultats_statut="estimée")


FEES = CFG | {"frais": {"actif": True, "courtage_pct": 0.1, "courtage_min": 0, "change_pct": 0.15, "ttf_active": True, "ttf_pct": 0.4}}
fees = lambda **k: FEES | {"frais": FEES["frais"] | k}


def test_frais_par_ordre():
    assert costs.order_cost(1000, "EUR", FEES, "SAP.DE", achat=True) == 1
    assert costs.order_cost(1000, "USD", FEES, "V", achat=True) == 2.5
    assert costs.order_cost(1000, "EUR", FEES, "SAN.PA", achat=True) == 5  # courtage + TTF
    assert costs.order_cost(1000, "EUR", FEES, "SAN.PA") == 1  # pas de TTF à la vente
    assert costs.order_cost(1000, "EUR", FEES, "ERF.PA", achat=True) == 1  # siège au Luxembourg
    assert costs.order_cost(1000, "EUR", fees(ttf_active=False), "SAN.PA", achat=True) == 1
    assert costs.order_cost(1000, "EUR", fees(courtage_pct=0, courtage_min=2), "V") == 2  # forfait
    assert costs.order_cost(1000, "USD", fees(actif=False), "V") == costs.order_cost(1000, "USD", CFG, "V") == 0


def test_pnl_net_et_r_brut():
    p = held(devise="USD", frais_entree=2.5)
    assert play(p, (110, 121, 109, 118), config=FEES)[2:] == (200, 2)  # brut inchangé
    assert (p["frais"], p["pnl_net"]) == (5.5, 194.5)  # 2,50 à l'achat + 0,25 % de 1 200 à la vente


def test_frais_au_prorata_des_sorties_partielles():
    p = held(tp1=110.0, tp1_pct=50.0, frais_entree=1.0)
    play(p, (105, 111, 104, 109), config=FEES)
    assert (p["statut"], p["frais"], p["pnl_net"]) == ("OPEN", 1.05, 48.95)  # 0,50 + 0,55
    play(p, (121, 122, 119, 120), start=7, config=FEES)
    assert p["frais"] == 2.15 or p["frais"] == 2.16  # + 0,50 + 0,1 % de 605
    assert p["pnl_net"] == pytest.approx(p["pnl"] - p["frais"])


def test_frais_d_entree_enregistres(jr, monkeypatch):
    monkeypatch.setattr(risk, "load_config", lambda: FEES)
    assert journal.add(order(ticker="SAN.PA", target=130))["frais_entree"] == 5
    assert journal.add(order(ticker="Z", sens="short", stop=110, target=70, secteur="S"))["frais_entree"] == 1
    r = journal.close(Namespace(id=1, exit=100, raison="discretion", quantite=None, fx=None, lecons=None, date="2026-01-12"))
    assert (r["pnl"], r["pnl_net"], r["r_multiple"]) == (0, -6, 0)
    assert journal.read()[0]["pnl_net"] == -6


def test_frais_du_plan():
    c = costs.plan_costs(ev(), "USD", FEES)  # 10 titres, 100 / 90 / 120
    assert (c["entree"], c["aller_retour_au_stop"], c["aller_retour_a_l_objectif"]) == (2.5, 4.75, 5.5)
    assert c["perte_au_stop_nette"] == 104.75 and c["ratio_rr_net"] == round(194.5 / 104.75, 2)
    assert costs.plan_costs(ev(stop=105), "USD", FEES) is None


BE = CFG | {"gestion": {"breakeven_actif": True, "breakeven_r": 1.0, "trailing_actif": True, "trailing_mm": [2, 3]}}


def test_breakeven_a_partir_de_la_seance_suivante():
    p = held()
    # +1 R touché en séance, puis clôture sous l'entrée : le stop ne bouge que pour le lendemain
    assert play(p, (105, 110, 95, 99), config=BE)[0] == "OPEN"
    assert (p["stop_actuel"], p["stop_initial"], p["breakeven_date"]) == (100, 90, "2026-01-06")
    assert play(p, (103, 104, 99, 101), start=7, config=BE) == ("CLOSED_SL", 100, 0, 0)


def test_breakeven_gap_seuil_et_desactivation():
    p = held()
    assert play(p, (105, 110, 104, 109), (97, 98, 96, 97), config=BE)[:2] == ("CLOSED_SL", 97)  # gap : sortie à l'Open
    p = held()
    play(p, (105, 109.9, 104, 109), config=BE)
    assert p["stop_actuel"] == 90 and not p["breakeven_date"]
    half = BE | {"gestion": BE["gestion"] | {"breakeven_r": 1.5}}
    play(p, (109, 114, 108, 113), start=7, config=half)
    assert p["stop_actuel"] == 90
    play(p, (113, 115, 112, 114), start=8, config=half)
    assert p["stop_actuel"] == 100
    p = held()
    play(p, (105, 112, 104, 109))  # sans bloc « gestion »
    assert p["stop_actuel"] == 90


def test_breakeven_short_et_jour_d_entree():
    p = held(sens="short", stop_initial=110.0, stop_actuel=110.0, objectif=80.0)
    play(p, (95, 96, 90, 92), config=BE)
    assert p["stop_actuel"] == 100
    p = held()
    play(p, (100, 112, 99, 105), start=5, config=BE)  # le plus haut a pu précéder l'achat
    assert p["stop_actuel"] == 90


def test_breakeven_respecte_les_stops_du_trader():
    p = held(stop_actuel=104.0, stop_precedent=90.0, stop_date="2026-01-06")
    play(p, (105, 111, 104.5, 109), config=BE)
    assert p["stop_actuel"] == 104  # jamais redescendu
    # Stop remonté à 95 le 8, séances du 6 et du 7 rattrapées ensuite : 90 vaut encore pour elles
    p = held(stop_actuel=95.0, stop_precedent=90.0, stop_date="2026-01-08")
    play(p, (105, 111, 104, 109), (100, 101, 92, 99), config=BE)
    assert (p["statut"], p["stop_actuel"], p["stop_precedent"]) == ("OPEN", 95, 90)
    play(p, (100, 103, 99, 102), start=8, config=BE)
    assert (p["stop_actuel"], p["stop_date"]) == (100, "2026-01-08")


def test_trailing_position_en_gain_sous_sa_moyenne():
    s = lambda *x: pd.Series(x, index=pd.date_range("2026-01-06", periods=len(x)), dtype=float)
    t = lambda closes, g=BE["gestion"], **k: [x["mm"] for x in check_exits.trailing(held(**k), closes, g)]
    assert t(s(110, 120, 112)) == ["MM2", "MM3"]
    assert t(s(105, 120, 113)) == ["MM2"]
    assert t(s(110, 111, 112)) == [] and t(s(110, 105, 99)) == []  # au-dessus ; en perte
    assert t(s(120, 112)) == ["MM2"]  # historique trop court pour MM3
    assert t(s(110, 120, 112), {}) == []
    assert t(s(90, 80, 88), sens="short", stop_initial=110.0) == ["MM2", "MM3"]


def test_alerte_trailing_une_seule_fois():
    x = lambda d: [{"id": 1, "ticker": "V", "mm": "MM20", "niveau": 118, "cloture": 112, "date": d, "r_latent": 1.2}]
    e, s = alerts.detect([], {}, [], VIDE, x("2026-01-06"))
    assert names(e) == ["V sous MM20"] and "+1.20 R" in e[0]["detail"]
    assert alerts.detect([], {}, [], s, x("2026-01-07"))[0] == []
    assert names(alerts.detect([], {}, [], s, x("2026-01-30"))[0]) == ["V sous MM20"]


def test_extension_de_watchlist_silencieuse():
    old = VIDE | {"suivis": ["A"]}
    e, s = alerts.detect([cand("A"), cand("NEUF")], {"NEUF": ("cassure", 101.0)}, [], old)
    assert names(e) == ["A 8/8"] and s["suivis"] == ["A", "NEUF"]
    assert names(alerts.detect([cand("NEUF", day="2026-01-06")], {"NEUF": ("cassure", 1.0)}, [], s)[0]) == []


def test_stats_journal_vide():
    for rows, k in (([], "0 ouvert"), ([held()], "1 ouvert")):
        text = stats.render(stats.summary(rows, CFG))
        assert "Aucun trade clôturé" in text and k in text


def test_stats_brut_net_et_devises():
    t = lambda i, r, pnl, frais, devise: held(id=i, statut="CLOSED_TP", r_multiple=r, pnl=pnl, pnl_net=pnl - frais, frais=frais,
                                              devise=devise, date_sortie=f"2026-01-{10 + i}")
    s = stats.summary([t(1, 2, 200, 5, "EUR"), t(2, 0, 2, 5, "USD"), t(3, -1, -100, 5, "USD"), held(id=4, devise="USD")], CFG)
    assert (s["trades_clos"], s["trades_ouverts"], s["frais_total"]) == (3, 1, 15)
    assert (s["pnl_total"], s["pnl_total_net"]) == (102, 87)
    assert (s["profit_factor"], s["profit_factor_net"]) == (2.02, round(195 / 108, 2))
    assert (s["max_drawdown_montant"], s["max_drawdown_montant_net"]) == (100, 108)
    assert s["max_drawdown_pct_capital_reference_net"] == 1.08
    assert s["par_devise"]["USD"] == {"clotures": 2, "ouverts": 1, "winrate_net_pct": 0, "r_moyen": -0.5, "pnl_net": -108}
    text = stats.render(s)
    assert "échantillon" in text.lower() and "|USD|2|1|" in text


def test_stats_sans_perte():
    s = stats.summary([held(statut="CLOSED_TP", r_multiple=2.0, pnl=200.0, date_sortie="2026-01-12")], CFG)
    assert s["profit_factor"] is None and "|Profit factor|N/A|N/A|" in stats.render(s)


def test_watchlist_propre():
    w = market.watchlist()
    flat = [t for g in w["groupes"].values() for t in g]
    assert 150 <= len(flat) <= 180 and len(flat) == len(set(flat))
    assert costs.ttf_tickers() <= set(flat) and not {"ERF.PA", "ENX.PA", "AIR.PA"} & costs.ttf_tickers()


@pytest.fixture
def yahoo(monkeypatch):
    """Faux Yahoo : `fail` donne, par passage, les titres muets (ou une exception)."""
    state = Namespace(calls=[], sleeps=[], fail=[], clock=0.0)

    def download(part, **k):
        f = state.fail[len(state.calls)] if len(state.calls) < len(state.fail) else ()
        state.calls.append(list(part))
        if isinstance(f, Exception):
            raise f
        idx = pd.date_range("2026-01-05", periods=3)
        return pd.concat({t: pd.DataFrame(1.0, index=idx, columns=market.COLS) for t in part if t not in f}, axis=1)
    monkeypatch.setattr(market.yf, "download", download)
    monkeypatch.setattr(market.time, "monotonic", lambda: state.clock)

    def sleep(s):
        state.sleeps.append(s)
        state.clock += s
    monkeypatch.setattr(market.time, "sleep", sleep)
    monkeypatch.setattr(market, "_BATCH", {})
    return state


def test_collecte_ne_redemande_que_les_manquants(yahoo):
    yahoo.fail = [("^VIX",)]
    assert market.preload(["^VIX", "^TNX"]) == [] and yahoo.calls == [["^TNX", "^VIX"], ["^VIX"]]


def test_collecte_survit_aux_pannes_et_au_budget(yahoo):
    class YFRateLimitError(Exception):
        pass
    yahoo.fail = [YFRateLimitError()] * 9
    assert market.preload(["^VIX"]) == ["^VIX"] and len(yahoo.calls) == 3 and 30 in yahoo.sleeps
    yahoo.calls.clear()
    assert market.preload(["^VIX"], budget_s=20) == ["^VIX"] and len(yahoo.calls) == 1  # n'attend pas au-delà du budget


def test_rr_minimum_net_de_frais(jr, monkeypatch):
    r = ev(config=FEES)  # 2,00 brut, juste en dessous une fois les frais déduits
    assert r["verdict"] == "VETO" and r["ratio_rr"] == 2 and ["net de frais" in v for v in r["vetos"]] == [True]
    assert ev(config=FEES, objectif=125)["verdict"] == "GO"
    assert ev(config=FEES, objectif=121)["verdict"] == "GO" and ev(config=FEES, objectif=121, devise="USD")["verdict"] == "VETO"
    assert [("net" in v) for v in ev(config=FEES, objectif=115)["vetos"]] == [False]  # un seul motif de R/R
    assert ev(config=fees(actif=False))["verdict"] == "GO"
    monkeypatch.setattr(risk, "load_config", lambda: FEES)
    with pytest.raises(ValueError, match="net de frais"):
        journal.add(order(target=121, devise="USD"))
    assert journal.read() == []


@pytest.mark.parametrize("seances", [1, 15, 30, 49])
def test_titre_trop_recent_ignore_sans_arreter_le_scan(seances, monkeypatch, tmp_path, caplog):
    i = pd.bdate_range(end="2026-12-24", periods=400, tz="Europe/Paris")
    c = 100 * 1.003 ** np.arange(400)  # hausse régulière : le cours finit loin de sa MM20
    bars = pd.DataFrame({"Open": c, "High": c * 1.001, "Low": c * 0.999, "Close": c, "Volume": 1e6}, index=i)
    batch = {"A.PA": bars, "NEUF.PA": bars.tail(seances), "B.PA": bars, "^FCHI": bars, "^STOXX50E": bars}
    monkeypatch.setattr(market, "_BATCH", {t: market._batch_entry(t, df) for t, df in batch.items()})
    market.load.cache_clear()
    monkeypatch.setattr(market, "watchlist", lambda: {"tickers": ["A.PA", "NEUF.PA", "MUET.PA", "B.PA"], "indices": [], "groupes": {}, "filtre": {}})
    monkeypatch.setattr(market, "preload", lambda *a, **k: [])
    monkeypatch.setattr(market, "quote_time", lambda t: None)
    monkeypatch.setattr(check_exits, "run", lambda: {"mouvements": [], "alertes": [], "ids_soldes": [], "ids_split": [], "trailing": []})
    monkeypatch.setattr(regime, "compute", lambda: {
        "regime": "NEUTRE", "SPY": None, "QQQ": None, "VIX": {"niveau": 15},
        "contexte": dict.fromkeys(("IWM", "^FCHI", "^STOXX50E", "^TNX", "EURUSD=X"))})
    monkeypatch.setattr(fundamentals, "fetch", lambda t: (_ for _ in ()).throw(ValueError("hors ligne")))
    monkeypatch.setattr(journal, "read", lambda: [])
    monkeypatch.setattr(stats, "live", lambda *a: None)
    monkeypatch.setattr(scan, "OUT", tmp_path / "last_scan.md")
    # MUET.PA n'a aucune donnée : 3 titres reçus sur 4. NEUF.PA compte comme reçu, sinon le scan serait jugé incomplet.
    monkeypatch.setattr(market, "FETCH_ERRORS", [])
    if seances == 30:
        with pytest.raises(ValueError, match="incomplet"):
            scan.run()  # 3/4 = 75 % : le seuil de 80 % protège toujours contre une panne de Yahoo
    monkeypatch.setattr(market, "watchlist", lambda: {"tickers": ["A.PA", "NEUF.PA", "B.PA"], "indices": [], "groupes": {}, "filtre": {}})
    caplog.clear()
    try:
        text = scan.run()
    finally:
        market.load.cache_clear()
    assert [r.getMessage() for r in caplog.records] == [f"NEUF.PA ignoré : {seances} séance(s) disponible(s), minimum 50"]
    assert f"NEUF.PA ({seances} séances, minimum 50)" in text and "|NEUF.PA|" not in text
    assert all(f"|{t}|" in text.split(scan.FULL)[1] for t in ("A.PA", "B.PA"))


@pytest.mark.parametrize("absents", [("mm50",), ("mm20", "mm50"), ("atr14",)])
def test_setup_avec_un_indicateur_incalculable(absents):
    m = row("N", **dict.fromkeys(absents))
    assert scan.setup(m) in ("cassure", "base serrée", "sur moyenne", "tendance")
    far = m | {"cloture": 100.0, "plus_haut_20j": 200.0, "plus_haut_52s": 200.0, "compression": {"atr_comprime": False, "bollinger_squeeze": False}}
    assert scan.setup(far | {k: 1.0 for k in ("mm20",) if k not in absents}) == "tendance"
