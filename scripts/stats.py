"""Tableau de bord de performance, à partir de data/journal.csv.

  python3 scripts/stats.py          # résumé Markdown, repris dans data/last_scan.md
  python3 scripts/stats.py --json   # mêmes chiffres, en JSON

« Brut » : avant frais. « Net » : après les frais estimés (voir costs.py). Le R-multiple reste brut, il
juge la technique. L'expectancy en R est le R moyen ; celle en euros est le gain moyen par trade.
Seuls les trades entièrement clos comptent. Le drawdown suit le résultat cumulé, sortie après sortie :
il ignore les pertes latentes. Kelly et Sharpe restent dans `risk_engine.py perf`.
"""
import argparse
import json
import sys

import journal
import risk_engine

TITLE = "## Performance cumulée (simulée)"


def _by_currency(rows: list[dict]) -> dict:
    out = {}
    for d in sorted({"EUR", "USD"} | {r["devise"] for r in rows}):
        mine = [r for r in rows if r["devise"] == d]
        done = [r for r in mine if r["statut"].startswith("CLOSED")]
        n = len(done)
        out[d] = {"clotures": n, "ouverts": len(mine) - n,
                  "winrate_net_pct": round(100 * sum(risk_engine.net(r) > 0 for r in done) / n, 1) if n else None,
                  "r_moyen": round(sum(r["r_multiple"] for r in done) / n, 2) if n else None,
                  "pnl_net": round(sum(risk_engine.net(r) for r in done), 2)}
    return out


def summary(rows: list[dict], config: dict) -> dict:
    done = [r for r in rows if r["statut"].startswith("CLOSED")]
    return risk_engine.performance(done, config) | {"trades_ouverts": len(rows) - len(done),
                                                    "devise_compte": config["devise"], "par_devise": _by_currency(rows)}


def render(s: dict) -> str:
    n, k = s["trades_clos"], s["trades_ouverts"]
    if not n:
        return f"{TITLE}\n\nAucun trade clôturé pour l'instant ({k} ouvert{'s' * (k > 1)}) : pas encore de statistiques.\n"
    v = lambda x, unit="": "N/A" if x is None else f"{x:g}{unit}"
    cur = " €" if s["devise_compte"] == "EUR" else f" {s['devise_compte']}"
    line = lambda name, key, unit="": f"|{name}|{v(s[key], unit)}|{v(s[key + '_net'], unit)}|"
    out = [TITLE + "\n", f"**{n}** clôturé{'s' * (n > 1)}, **{k}** ouvert{'s' * (k > 1)} · "
           f"R moyen (expectancy, brut) : **{s['expectancy_r']:+.2f} R** · frais estimés : {v(s['frais_total'], cur)}\n"]
    if s["avertissement"]:
        out += [f"*{s['avertissement'][0].upper()}{s['avertissement'][1:]}.*\n"]
    out += ["|Métrique|Brut|Net de frais|", "|---|---|---|",
            line("Win rate", "winrate_pct", " %"), line("PnL total", "pnl_total", cur),
            line("Expectancy par trade", "expectancy_montant", cur), line("Profit factor", "profit_factor"),
            line("Drawdown max", "max_drawdown_montant", cur),
            line("Drawdown max (% du capital)", "max_drawdown_pct_capital_reference", " %"), "",
            "|Devise|Clôturés|Ouverts|Win rate net|R moyen|PnL net|", "|---|---|---|---|---|---|"]
    out += [f"|{d}|{x['clotures']}|{x['ouverts']}|{v(x['winrate_net_pct'], ' %')}|{v(x['r_moyen'])}|{v(x['pnl_net'], cur)}|"
            for d, x in s["par_devise"].items()]
    return "\n".join(out) + "\n"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    s = summary(journal.read(), risk_engine.load_config())
    print(json.dumps(s, ensure_ascii=False, indent=1) if a.json else render(s))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"ERREUR : {e}", file=sys.stderr)
        sys.exit(1)
