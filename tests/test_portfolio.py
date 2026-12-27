"""Couche portefeuille V3 : poches, cash, paliers de drawdown, ratios, bilans. Aucun accès réseau."""
import re
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import journal
import market
import portfolio as pf
import risk_engine as risk
import scan
import stats

CFG = {"capital": 4000, "capital_total": 10000, "devise": "EUR", "risque_max_par_trade_pct": 1.0, "ratio_rr_min": 2.0,
       "stop_atr_min": 1.5, "stop_atr_max": 3.0, "position_max_pct": 20.0, "exposition_max_pct": 100.0, "heat_max_pct": 5.0,
       "secteur_max_pct": 40.0, "secteur_alerte_pct": 30.0, "secteur_max_positions": 2, "secteur_risque_max_pct": 2.0,
       "correlation_alerte": 0.7, "correlation_veto": 0.85, "trades_min_stats": 100, "taux_cash_annuel_pct": 2.5,
       "core_satellite": {"actif": True, "core_pct": 60, "core_ticker": "SPY", "suivi_depuis": None},
       "drawdown_control": {"actif": True, "reduit_pct": 5.0, "reduit_facteur": 0.5, "observation_pct": 10.0, "reinitialise_le": None}}
D = pd.bdate_range("2026-01-05", periods=6)


def trade(**k):
    base = dict.fromkeys(journal.FIELDS) | {
        "id": 1, "date_entree": "2026-01-06", "ticker": "AAA.PA", "sens": "long", "quantite": 10.0, "quantite_restante": 10.0,
        "entree": 80.0, "stop_initial": 76.0, "stop_actuel": 76.0, "objectif": 90.0, "devise": "EUR", "fx": 1.0,
        "statut": "OPEN", "frais_entree": 2.0, "secteur": "X"}
    return base | k


@pytest.fixture
def cours(monkeypatch):
    """Faux Yahoo : {ticker: clôtures sur D}. Un titre absent n'a « aucune donnée »."""
    prices = {"SPY": [100.0] * 6, "EURUSD=X": [1.0] * 6, "AAA.PA": [80, 80, 80, 80, 80, 80]}

    def load(t):
        if t not in prices:
            raise ValueError(f"aucune donnée pour {t}")
        return {"df": pd.DataFrame({"Close": np.array(prices[t], float)}, index=D), "handle": NS(splits=pd.Series(dtype=float))}
    monkeypatch.setattr(market, "load", load)
    return prices


# --- Poches

def test_poche_active():
    c = {"capital": 10000, "core_satellite": {"actif": True, "core_pct": 60}}
    assert (risk.active_pocket(c)["capital"], risk.active_pocket(c)["capital_total"]) == (4000, 10000)
    for off in ({"capital": 10000}, {"capital": 10000, "core_satellite": {"actif": False, "core_pct": 60}}):
        assert risk.active_pocket(off)["capital"] == 10000
    assert risk.active_pocket({"capital": None, "core_satellite": {"actif": True, "core_pct": 60}})["capital"] is None
    with pytest.raises(ValueError):
        risk.active_pocket({"capital": 1, "core_satellite": {"actif": True, "core_pct": 100}})


def test_configuration_du_depot():
    c = risk.load_config()
    assert c["capital"] == c["capital_total"] == 10000  # lab : tout le capital au desk, comme la référence large caps
    assert c["taux_cash_annuel_pct"] >= 0 and c["risque_max_par_trade_pct"] == 1.0 and c["ratio_rr_min"] == 2.0


# --- Paliers

@pytest.mark.parametrize("now,worst,palier,risque", [
    (0, 0, "NOMINAL", 1.0), (4.99, 4.99, "NOMINAL", 1.0), (5, 5, "REDUIT", 0.5), (8, 8, "REDUIT", 0.5), (9.99, 9.99, "REDUIT", 0.5),
    (3, 9, "NOMINAL", 1.0),           # remonté : le palier réduit se lève seul
    (10, 10, "OBSERVATION", 0.0), (2, 10.5, "OBSERVATION", 0.0),  # l'observation reste verrouillée
])
def test_paliers(now, worst, palier, risque):
    t = risk.drawdown_tier(now, worst, CFG)
    assert (t["palier"], t["risque_max_par_trade_pct"]) == (palier, risque)


def test_palier_desactive_ou_absent():
    assert risk.drawdown_tier(50, 50, CFG | {"drawdown_control": {"actif": False}})["palier"] == "NOMINAL"
    assert risk.drawdown_tier(50, 50, {"risque_max_par_trade_pct": 1.0})["palier"] == "NOMINAL"


def plan(palier, **k):
    return risk.evaluate(**dict(ticker="B", sens="long", entree=20, stop=18, objectif=26, atr=1, fx=1, positions=[], config=CFG, secteur="Y", palier=palier) | k)


def test_le_palier_agit_sur_la_taille():
    tier = lambda dd: risk.drawdown_tier(dd, dd, CFG)
    assert plan(None)["quantite"] == plan(tier(0))["quantite"] == 20  # 40 € de risque
    r = plan(tier(6))
    assert (r["verdict"], r["quantite"], r["risque_pct"]) == ("GO", 10, 0.5)
    assert plan(tier(6), quantite=20)["verdict"] == "VETO"
    blocked = plan(tier(10))
    assert blocked["verdict"] == "VETO" and "OBSERVATION" in blocked["vetos"][0]


def test_palier_depuis_le_journal(cours):
    assert risk.current_tier([], CFG)["palier"] == "NOMINAL"
    big = trade(quantite=50.0, quantite_restante=50.0)
    cours["AAA.PA"] = [80, 80, 75, 75, 75, 75]  # -250 € latents - 2 € de frais = 6,3 %
    t = risk.current_tier([big], CFG)
    assert (t["palier"], t["drawdown_pct"]) == ("REDUIT", 6.3)
    cours["AAA.PA"] = [80, 80, 70, 79, 79, 79]  # 12,55 % touchés, puis remontée
    assert risk.current_tier([big], CFG)["palier"] == "OBSERVATION"
    reset = CFG | {"drawdown_control": CFG["drawdown_control"] | {"reinitialise_le": D[3].date().isoformat()}}
    assert risk.current_tier([big], reset)["palier"] == "NOMINAL"


def test_sortie_du_jour_comptee_avant_la_cloture(cours):
    late = (D[-1] + pd.Timedelta(days=1)).date().isoformat()
    t = trade(statut="CLOSED_SL", quantite_restante=0.0, date_sortie=late, pnl=-498.0, frais=2.0, pnl_net=-500.0)
    assert risk.current_tier([t], CFG)["palier"] == "OBSERVATION"


def test_titre_radie(cours):
    gone = trade(ticker="ZZZ.PA", statut="CLOSED_SL", quantite_restante=0.0, date_sortie="2026-01-08", pnl=-248.0, pnl_net=-250.0)
    t = risk.current_tier([gone], CFG)
    assert t["palier"] == "REDUIT" and t["cours_manquants"] == ["ZZZ.PA"] and "ZZZ.PA" in scan.tier_line(t, CFG)
    with pytest.raises(ValueError):
        risk.current_tier([trade(ticker="ZZZ.PA")], CFG)  # position ouverte sans cours : pas de palier inventé


def test_ligne_de_palier_en_tete_de_scan():
    line = lambda dd: scan.tier_line(risk.drawdown_tier(dd, dd, CFG), CFG)
    assert "NOMINAL" in line(0) and "1 %, soit 40 €" in line(0)
    assert "REDUIT" in line(6) and "0.5 %, soit 20 €" in line(6)
    assert "OBSERVATION" in line(11) and "bloquées" in line(11)


# --- Valeur quotidienne

def test_valeur_de_la_poche_active(cours):
    cours["AAA.PA"] = [80, 81, 82, 83, 84, 85]
    x = pf.live([trade()], CFG)
    assert x["equity"].tolist() == [4000, 4008, 4018, 4028, 4038, 4048] and x["invested"].tolist() == [0, 810, 820, 830, 840, 850]
    assert not x["tronque"]


def test_valeur_finale_egale_au_pnl_du_journal(cours):
    """Sorties partielles, change et frais : la courbe doit finir exactement sur le pnl_net du journal."""
    cours |= {"BBB": [50, 50, 55, 60, 60, 60], "EURUSD=X": [1.0, 1.0, 1.25, 1.25, 1.25, 1.25]}
    p = trade(ticker="BBB", devise="USD", entree=50.0, stop_initial=45.0, tp1=55.0, tp1_pct=50.0)
    c = CFG | {"frais": {"actif": True, "courtage_pct": 0.1, "courtage_min": 0, "change_pct": 0.15, "ttf_active": False, "ttf_pct": 0.4}}
    p["tp1_date"] = "2026-01-07"
    journal.apply_exit(p, 55.0, 5, "2026-01-07", 0.8, "tp1", c)
    half = pf.live([p], c)["equity"]
    assert half.iloc[-1] == pytest.approx(4000 + p["pnl_net"] + (60 * 0.8 - 50) * 5 - 1, abs=0.02)
    journal.apply_exit(p, 60.0, 5, "2026-01-08", 0.8, "objectif", c)
    x = pf.live([p], c)
    assert p["statut"] == "CLOSED_TP" and x["equity"].iloc[-1] == pytest.approx(4000 + p["pnl_net"], abs=0.02)
    assert x["invested"].iloc[-1] == 0


def test_cours_reajuste_apres_un_split(cours, monkeypatch):
    """Trade soldé à 80, puis split 2 pour 1 : Yahoo affiche 40 sur tout l'historique."""
    old = market.load
    split = pd.Series([2.0], index=[pd.Timestamp("2026-01-12")])
    monkeypatch.setattr(market, "load", lambda t: old(t) | {"handle": NS(splits=split if t == "AAA.PA" else split[:0])})
    cours["AAA.PA"] = [40] * 6
    closed = trade(statut="CLOSED", quantite_restante=0.0, date_sortie="2026-01-08", pnl=0.0, pnl_net=-3.0)
    assert pf.live([closed], CFG)["equity"].tolist() == [4000, 3998, 3998, 3997, 3997, 3997]
    with pytest.raises(ValueError, match="split"):
        pf.live([trade()], CFG)


# --- Cash et ratios

def test_interets_au_prorata():
    i = pd.to_datetime(["2026-01-01", "2026-07-02", "2027-01-01"])
    eq = pd.Series([1000.0, 1000, 1000], index=i)
    assert pf.interest(eq, eq * 0, 2.5).iloc[-1] == pytest.approx(25)
    assert pf.interest(eq, eq * 0.4, 2.5).iloc[-1] == pytest.approx(15)
    assert pf.interest(eq, eq * 1.2, 2.5).iloc[-1] == 0  # pas d'intérêts négatifs


def weekly(r):
    return pd.Series(100 * np.cumprod(1 + np.r_[0, r]), index=pd.date_range("2024-01-05", periods=len(r) + 1, freq="W-FRI"))


def test_alpha_beta_sharpe():
    m = np.random.default_rng(0).normal(0.002, 0.02, 104)
    rf = 2.5 / 100 / 52
    spy = weekly(m)
    r = pf.ratios(weekly(rf + 0.001 + 0.5 * (m - rf)), spy, 2.5, 50)
    assert r["beta"] == pytest.approx(0.5) and r["alpha_pct"] == pytest.approx(5.2)
    same = pf.ratios(spy, spy, 2.5, 50)
    x = m - rf
    assert same["beta"] == pytest.approx(1) and same["alpha_pct"] == pytest.approx(0, abs=1e-9)
    assert same["sharpe"] == pytest.approx(x.mean() / x.std(ddof=1) * 52 ** 0.5)
    assert same["sortino"] == pytest.approx(x.mean() / np.sqrt(np.mean(np.minimum(x, 0) ** 2)) * 52 ** 0.5)


@pytest.mark.parametrize("weeks,trades", [(104, 19), (20, 50), (0, 0)])
def test_echantillon_insuffisant(weeks, trades):
    s = weekly(np.full(weeks, 0.001))
    assert set(pf.ratios(s, s, 2.5, trades).values()) == {None}


def test_courbe_plate_sans_division_par_zero():
    s = weekly(np.zeros(60))
    assert set(pf.ratios(s, s, 0.0, 50).values()) == {None}


def test_vue_core_satellite():
    i = pd.to_datetime(["2026-01-01", "2027-01-01"])
    eq, spy = pd.Series([4000.0, 4400], index=i), pd.Series([100.0, 90], index=i)
    s = pf.summarise(eq, eq * 0, spy, spy, CFG, 5)
    by = {x["nom"]: x for x in s["lignes"]}
    assert (s["gain_trading"], s["gain_cash"]) == (400, pytest.approx(100))
    assert by["Poche active seule, cash rémunéré"]["rendement_pct"] == pytest.approx(12.5)
    assert by["Poche Core (SPY)"]["gain"] == pytest.approx(-600)
    assert by["**Core + Satellite**"]["rendement_pct"] == pytest.approx(-1) and by["SPY seul"]["drawdown_pct"] == pytest.approx(10)
    text = pf.render(s)
    assert pf.INSUFFISANT in text and not re.search(r"\bnan\b", text)
    alone = pf.summarise(eq, eq * 0, spy, spy, CFG | {"core_satellite": {"actif": False}}, 5)
    assert [x["nom"] for x in alone["lignes"]] == ["Poche active seule, cash rémunéré", "SPY seul"]


# --- stats.py

def test_stats_journal_vide_sans_planter(cours, monkeypatch):
    since = CFG | {"core_satellite": CFG["core_satellite"] | {"suivi_depuis": "2026-01-06"}}
    text = stats.render(stats.summary([], since, stats.live([], since)))
    assert "Aucun trade clôturé" in text and "Core + Satellite" in text and pf.INSUFFISANT in text
    assert pf.INSUFFISANT in stats.render(stats.summary([], CFG, stats.live([], CFG)))
    monkeypatch.setattr(market, "load", lambda t: (_ for _ in ()).throw(ValueError("Yahoo muet")))
    assert "Yahoo muet" in stats.render(stats.summary([], since, stats.live([], since)))


def test_decompte_des_bilans():
    t = lambda i, r, plan, cause: trade(id=i, statut="CLOSED", quantite_restante=0.0, date_sortie="2026-01-08", pnl=r * 40.0, pnl_net=r * 40.0 - 2,
                                        frais=2.0, r_multiple=float(r), respect_plan=plan, cause_sortie_categorie=cause)
    rows = [t(1, 2, "oui", "tp_atteint"), t(2, -1, "oui", "marche_global"), t(3, -2, "non", "marche_global"), t(4, -1, "", None)]
    b = stats.review(rows)
    assert b["causes"] == {"marche_global": {"trades": 2, "r_moyen": -1.5}, "tp_atteint": {"trades": 1, "r_moyen": 2.0}}
    assert b["respect_plan"] == {"oui": 2, "non": 1, "à renseigner": 1} and b["a_renseigner"] == [4]
    text = stats.render(stats.summary(rows, CFG))
    assert "marche_global : 2 (-1.50 R" in text and "Bilan à compléter** : trade(s) 4" in text


# --- journal.py

@pytest.fixture
def jr(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "JOURNAL", tmp_path / "journal.csv")
    monkeypatch.setattr(risk, "load_config", lambda: CFG)


def test_bilan_au_journal(jr):
    journal.write([trade(), trade(id=2, statut="CLOSED_TP", quantite_restante=0.0)])
    note = lambda **k: journal.note(NS(**dict(id=2, lecons=None, respect_plan=None, cause=None) | k))
    note(respect_plan="oui", cause="tp_atteint")
    note(lecons="Attendre le volume")  # n'efface pas les champs
    r = journal.read()[1]
    assert (r["respect_plan"], r["cause_sortie_categorie"], r["lecons"]) == ("oui", "tp_atteint", "Attendre le volume")
    for bad in ({}, {"cause": "malchance"}, {"respect_plan": "bof"}, {"id": 1, "cause": "tp_atteint"}):
        with pytest.raises(ValueError):
            note(**bad)
    journal.close(NS(id=1, exit=84.0, quantite=None, date="2026-01-09", fx=None, raison="discretion", lecons=None, respect_plan="non", cause="hors_zone"))
    assert (journal.read()[0]["respect_plan"], journal.read()[0]["cause_sortie_categorie"]) == ("non", "hors_zone")


def test_ancien_journal_sans_les_deux_champs(jr):
    old = [f for f in journal.FIELDS if f not in ("respect_plan", "cause_sortie_categorie")]
    row = trade(statut="CLOSED", quantite_restante=0.0, r_multiple=1.0, pnl=40.0, date_sortie="2026-01-08")
    journal.JOURNAL.write_text(",".join(old) + "\n" + ",".join("" if row[f] is None else str(row[f]) for f in old) + "\n")
    rows = journal.read()
    assert stats.review(rows)["a_renseigner"] == [1]
    journal.write(rows)
    assert journal.read()[0]["respect_plan"] == ""


def test_add_bloque_en_observation_et_derogation_si_yahoo_muet(jr, monkeypatch):
    order = lambda **k: NS(**dict(ticker="B", sens="long", entry=20.0, stop=18.0, target=26.0, atr=1.0, fx=1.0, tp1=None, tp1_pct=50, secteur="Y",
                                  devise="EUR", quantite=10, date="2026-01-09", setup="s", these="t", derogation=None) | k)
    monkeypatch.setattr(risk, "current_tier", lambda *a: risk.drawdown_tier(10, 10, CFG))
    with pytest.raises(ValueError, match="OBSERVATION"):
        journal.add(order())
    monkeypatch.setattr(risk, "current_tier", lambda *a: (_ for _ in ()).throw(ValueError("Yahoo muet")))
    with pytest.raises(ValueError, match="incalculable"):
        journal.add(order())
    assert journal.read() == [] and journal.add(order(derogation="déjà exécuté"))["id"] == 1
