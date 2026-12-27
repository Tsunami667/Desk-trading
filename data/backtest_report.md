# Backtest de la stratégie de cassure (simulé)

**Données** : Yahoo Finance, relevé le 2026-12-27T17:05+00:00 · signaux du 2023-12-24 au 2026-12-24 · 175/175 titres · slippage 0,05 % par ordre · frais de `data/portfolio.json`

## Verdict

- **Aucun avantage démontré** : l'intervalle à 95 % du R moyen net contient zéro. R moyen net : +0,21 R, intervalle [-0,09 ; +0,53].
- Résultat net sur la période : +2 234 € (+22,3 %), soit 38,8 points de moins que SPY en euros, avec 30 % du capital investi en moyenne.
- Les 5 meilleurs trades apportent +1 654 € ; sans eux, le résultat serait de +579 €.

## Résultats, slippage inclus

|Métrique|Avant frais|Net de frais|
|---|---|---|
|Trades clôturés|117|117|
|Win rate|33,3 %|30,8 %|
|R moyen|+0,28 R|+0,21 R|
|Expectancy par trade|+24,01 €|+17,86 €|
|Profit factor|1,65|1,44|
|PnL des trades clôturés|+2 809 €|+2 089 €|
|Drawdown max (clôture, latent compris)|N/A|994 € (8,8 %)|

Frais : 719 €. En fin de période : 1 position(s) encore ouverte(s), +152 € latents, compris dans le résultat et le drawdown mais pas dans les statistiques par trade. Le R avant frais se mesure en prix, sans le change ; le PnL et le R net incluent le change.

## Année par année

|Année|Trades|Win rate net|R moyen net|Profit factor net|Résultat net|Perf.|SPY (€)|CAC 40|
|---|---|---|---|---|---|---|---|---|
|2023 (partiel)|0|N/A|N/A|N/A|+0 €|+0,0 %|-0,2 %|-0,3 %|
|2024|42|33 %|+0,31 R|1,58|+1 022 €|+10,2 %|+31,1 %|-2,2 %|
|2025|30|27 %|-0,16 R|0,78|-96 €|-0,9 %|+3,1 %|+10,4 %|
|2026|45|31 %|+0,36 R|1,85|+1 307 €|+12,0 %|+19,5 %|+2,9 %|

Trades rangés à leur date de sortie ; résultat et performance incluent les positions latentes.

## Face aux indices, achat conservé

|En euros|Performance|Drawdown max|
|---|---|---|
|**Stratégie, nette**|+22,3 %|8,8 %|
|SPY, hors dividendes|+61,1 %|23,3 %|
|SPY, dividendes réinvestis|+67,0 %|23,0 %|
|CAC 40, hors dividendes|+10,7 %|16,7 %|
|Les titres de la watchlist à parts égales (indicateur de biais)|+86,8 %|20,8 %|

## Sensibilité

|Scénario|Trades|R moyen net|Profit factor net|Résultat net|Drawdown max|
|---|---|---|---|---|---|
|**Référence** (0,05 %)|117|+0,21 R|1,44|+2 234 € (+22,3 %)|8,8 %|
|Slippage 0 %|116|+0,18 R|1,41|+2 105 € (+21,0 %)|8,5 %|
|Slippage 0,10 %|117|+0,26 R|1,53|+2 661 € (+26,6 %)|7,7 %|
|Ni frais ni slippage|151|+0,27 R|1,62|+3 542 € (+35,4 %)|8,5 %|
|Sans breakeven|103|+0,27 R|1,40|+2 540 € (+25,4 %)|7,2 %|
|Bougie ambiguë : toujours le stop|117|+0,21 R|1,44|+2 234 € (+22,3 %)|8,8 %|
|Objectif fixe à 3 R|221|+0,07 R|1,04|+364 € (+3,6 %)|18,2 %|

**Coût du slippage à trades identiques** : -171 € à 0,05 %, -343 € à 0,10 %. C'est la mesure à retenir. Dans le tableau, chaque scénario rejoue tout le portefeuille : quelques centimes suffisent à faire sortir un trade au breakeven ou à le laisser courir, puis à changer les suivants. Les écarts entre lignes y sont donc en partie du bruit, et non une hiérarchie des réglages.

## Signaux et exécution

1036 signaux, 118 entrées. Motifs d'abandon (un seul par signal) :

- prix d'ouverture au-dessus du maximum (R/R net < 2) : 654
- limite sectorielle : 100
- ouverture trop près du stop (< 1,5 ATR) : 58
- ouverture au-delà du stop ou de l'objectif : 49
- titre déjà en portefeuille : 41
- capital déjà investi ou titre trop cher : 10
- corrélation ≥ 0,70 avec une position : 6

Bougies touchant stop et objectif : 0 (stop : 0, objectif : 0). Avec un stop à 2 ATR et un objectif plus loin encore, une seule séance couvre rarement les deux : cette règle n'a pas joué. Sorties au breakeven : 40.

## Limites à garder en tête

- **Biais du survivant, non corrigé** : la watchlist est celle d'aujourd'hui. Elle contient les gagnants des dernières années et ignore les titres sortis des indices, radiés ou effondrés. **Les résultats sont donc probablement surestimés.** Ordre de grandeur : ces titres, achetés à parts égales au début, font +86,8 % contre +61,1 % pour SPY.
- **Une seule période, courte** : trois ans ne couvrent pas un vrai marché baissier prolongé. Les seuils n'ont pas été optimisés ici.
- **Non simulé** : règle des 10 jours avant résultats (le backtest achète donc parfois la veille d'une publication), lecture graphique, actualités, choix du trader. Ces filtres enlèveraient des trades, bons ou mauvais.
- **Données actuelles appliquées au passé** : secteurs Yahoo, liste TTF et son taux, frais.
- **Dividendes ignorés** pour la stratégie et le CAC 40, ce qui les pénalise un peu.
- **Bougies journalières** : l'ordre réel entre stop et objectif dans une même séance reste inconnu. Taille sur capital fixe, sans réinvestir les gains.

Résultats simulés sur le passé, sans garantie pour l'avenir. Relancer : `python3 scripts/backtest.py`.
