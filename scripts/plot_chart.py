"""Graphique de contrôle d'un plan de trade : charts/[TICKER].png.

  python3 scripts/plot_chart.py --ticker SAN.PA --entry 102.50 --stop 98.42 --target 112.52 [--tp1 107]

Bougies et volumes sur 12 mois, MM20/50/200, plus haut 52 semaines, niveaux du ticket en pointillés.
La sortie JSON donne aussi les pivots situés sur le trajet (sommets pour un long, creux pour un
short), sur les 2 ans d'historique : les prix cités viennent de là, jamais d'une lecture de l'image.
"""
import argparse
import json
import sys

import matplotlib

matplotlib.use("Agg")
import mplfinance as mpf
import pandas as pd
from PIL import Image

import indicators as ind
import market

CHARTS = market.DATA.parent / "charts"
BARS, MARGIN = 252, 56  # séances affichées ; marge à droite pour les étiquettes
INK, MUTED, GRID = "#191919", "#666666", "#e7e7e7"
MAS = {20: "#257de0", 50: "#f47230", 200: "#00b894"}


def pivots(df: pd.DataFrame, low: float, high: float, side: str, k: int = 5) -> list[dict]:
    """Extrêmes locaux (max ou min sur ±k séances) strictement entre deux prix, du plus proche de l'entrée au plus loin."""
    s = df["High"] if side == "sommet" else df["Low"]
    roll = s.rolling(2 * k + 1, center=True)
    ext = s[(s == (roll.max() if side == "sommet" else roll.min())) & (s > low) & (s < high)]
    out = [{"date": d.date().isoformat(), "prix": round(float(p), 2)} for d, p in ext.items()]
    return sorted(out, key=lambda x: x["prix"], reverse=side == "creux")


def spread(values: list[float], gap: float) -> list[float]:
    """Écarte des étiquettes trop proches, en gardant leur ordre et leur position moyenne."""
    order = sorted(range(len(values)), key=values.__getitem__)
    groups = []  # [positions voulues, indices]
    for i in order:
        groups.append(([values[i]], [i]))
        while len(groups) > 1:
            (a, ia), (b, ib) = groups[-2:]
            top = sum(a) / len(a) + (len(a) - 1) * gap / 2
            bottom = sum(b) / len(b) - (len(b) - 1) * gap / 2
            if bottom - top >= gap:
                break
            groups[-2:] = [(a + b, ia + ib)]
    out = [0.0] * len(values)
    for v, idx in groups:
        start = sum(v) / len(v) - (len(v) - 1) * gap / 2
        for n, i in enumerate(idx):
            out[i] = start + n * gap
    return out


def draw(ticker: str, df: pd.DataFrame, levels: dict[str, float], devise: str | None, obstacles: list[dict] = ()):
    """`levels` : Entrée, Stop, Objectif et éventuellement TP1.

    `obstacles` : pivots sur le trajet ; ceux d'avant la fenêtre affichée sont tracés à droite. Renvoie le chemin du PNG."""
    view = df.tail(BARS)
    hi52 = float(view["High"].max())
    mas = {n: ind.sma(df["Close"], n).tail(BARS) for n in MAS}
    plots = [mpf.make_addplot(s, color=MAS[n], width=1.6) for n, s in mas.items() if s.notna().any()]
    # Bougies neutres (blanc = hausse, noir = baisse) : la couleur est réservée aux moyennes et aux niveaux.
    mc = mpf.make_marketcolors(up="#ffffff", down="#4a4a4a", edge="#4a4a4a", wick="#4a4a4a",
                               volume={"up": "#c2c2c2", "down": "#7d7d7d"})
    mc["vcedge"] = mc["volume"]
    style = mpf.make_mpf_style(marketcolors=mc, facecolor="#ffffff", figcolor="#ffffff", gridcolor=GRID,
                               gridstyle="-", edgecolor="#c2c2c2", y_on_right=False,
                               rc={"font.size": 10, "text.color": INK, "axes.labelcolor": MUTED,
                                   "xtick.color": MUTED, "ytick.color": MUTED})
    prices = [float(view["Low"].min()), hi52, *levels.values(),
              *(float(x) for s in mas.values() for x in (s.min(), s.max()) if x == x)]
    pad = (max(prices) - min(prices)) * 0.04
    lim = (min(prices) - pad, max(prices) + pad)
    fig, axes = mpf.plot(view, type="candle", volume=True, addplot=plots, style=style, returnfig=True,
                         figsize=(12, 7.5), panel_ratios=(5, 1), ylim=lim, xlim=(-2, len(view) + MARGIN),
                         ylabel=f"Prix ({devise or '?'})", ylabel_lower="Volume", datetime_format="%m/%Y",
                         xrotation=0, update_width_config={"candle_linewidth": 0.7, "volume_width": 0.7},
                         scale_padding={"left": 0.6, "right": 0.3, "top": 0.5, "bottom": 0.6}, warn_too_much_data=10_000)
    ax, n = axes[0], len(view)
    colors = {"Entrée": INK, "Stop": "#dc3c3d", "Objectif": "#0aac23", "TP1": "#0aac23"}
    lines = [(name, p, colors[name], (0, (5, 3)), 1.6) for name, p in levels.items()]
    lines.append(("Haut 52 s.", hi52, "#7d7d7d", ":", 1.4))
    start = view.index[0].date().isoformat()
    for o in [o for o in obstacles if o["date"] < start][:4]:
        lines.append((f"Pivot {o['date'][5:7]}/{o['date'][:4]}", o["prix"], "#7d7d7d", ":", 1.4))
    where = spread([p for _, p, *_ in lines], (lim[1] - lim[0]) * 0.034)
    for (name, p, color, dash, width), y in zip(lines, where):
        ax.plot([n - 40 if name.startswith("Pivot") else 0, n + 2], [p, p], color=color, linestyle=dash, linewidth=width, zorder=3)
        ax.plot([n + 2, n + 6], [p, y], color=color, linewidth=1)
        ax.text(n + 7, y, f"{name} {p:.2f}", color=INK, va="center", fontsize=10,
                fontweight="bold" if name in levels else "normal")
    handles = [matplotlib.lines.Line2D([], [], color=MAS[k], linewidth=2, label=f"MM{k}")
               for k, s in mas.items() if s.notna().any()]
    ax.legend(handles=handles, loc="lower right", bbox_to_anchor=(1, 1), frameon=False, ncols=3)
    ax.set_title(f"{ticker} · 12 mois au {view.index[-1].date()} · bougie blanche = hausse, foncée = baisse",
                 loc="left", fontsize=11, color=INK)
    CHARTS.mkdir(exist_ok=True)
    path = CHARTS / f"{ticker}.png"
    fig.savefig(path, dpi=100)
    matplotlib.pyplot.close(fig)
    # Palette de 64 couleurs : l'image pèse environ trois fois moins, sans perte visible.
    Image.open(path).convert("RGB").quantize(64).save(path, optimize=True)
    return path


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ticker", required=True, type=str.upper)
    for k in ("entry", "stop", "target"):
        p.add_argument(f"--{k}", required=True, type=float)
    p.add_argument("--tp1", type=float)
    a = p.parse_args()
    if not (min(a.stop, a.target) < a.entry < max(a.stop, a.target)) or min(a.stop, a.target) <= 0:
        raise ValueError("l'entrée doit se trouver entre le stop et l'objectif")
    m = market.load(a.ticker)
    df, long_ = m["df"], a.target > a.entry
    levels = {"Entrée": a.entry, "Stop": a.stop, "Objectif": a.target} | ({"TP1": a.tp1} if a.tp1 else {})
    side = "sommet" if long_ else "creux"
    found = pivots(df, *sorted((a.entry, a.target)), side)
    path = draw(a.ticker, df, levels, m["devise"], found)
    print(json.dumps({
        "image": str(path), "date_barre": df.index[-1].date().isoformat(),
        "historique_depuis": df.index[0].date().isoformat(),
        "debut_du_graphique": df.index[-BARS:][0].date().isoformat(),
        "plus_haut_52s": round(float(df["High"].tail(BARS).max()), 2),
        f"{'sommets' if long_ else 'creux'}_entre_entree_et_objectif": found[:8], "nombre_total": len(found),
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"ERREUR : {e}", file=sys.stderr)
        sys.exit(1)
