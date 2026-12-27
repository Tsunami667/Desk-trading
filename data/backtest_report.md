# Backtest de la stratégie de cassure (simulé)

**Données** : Yahoo Finance, relevé le 2026-12-27T17:16+00:00 · signaux du 2023-12-24 au 2026-12-24 · 175/175 titres · slippage 0,05 % par ordre · frais de `data/portfolio.json`

## Verdict

- **Aucun avantage démontré** : l'intervalle à 95 % du R moyen net contient zéro. R moyen net : +0,24 R, intervalle [-0,07 ; +0,54].
- Résultat net sur la période : +2 489 € (+24,9 %), soit 36,2 points de moins que SPY en euros, avec 30 % du capital investi en moyenne.
- Les 5 meilleurs trades apportent +1 654 € ; sans eux, le résultat serait de +835 €.

## Règle des 10 jours avant résultats : avant / après

|Métrique|Avant (sans la règle)|Après (avec la règle)|
|---|---|---|
|Trades clôturés|117|109|
|Win rate net|30,8 %|29,4 %|
|Profit factor net|1,44|1,59|
|R moyen net [intervalle à 95 %]|+0,21 R [-0,09 ; +0,53]|+0,24 R [-0,07 ; +0,54]|
|Drawdown max|994 € (8,8 %)|787 € (7,3 %)|
|Performance nette|+2 234 € (+22,3 %)|+2 489 € (+24,9 %)|

**9 trades filtrés**, pour un PnL net de -159 €. Effets en chaîne, la place libérée changeant la suite : 3 trades disparus (-76 €) et 4 nouveaux (+50 €). Le reste de l'écart vient des tailles et des positions encore ouvertes.

Le nouveau R moyen reste dans l'intervalle d'avant : l'effet de la règle sur la rentabilité n'est pas démontré. Elle se justifie comme protection contre les gaps, pas comme source de gain.

|Trade filtré|Entrée|Publication|Jours|Sortie|R net|PnL net|
|---|---|---|---|---|---|---|
|NOW|2025-01-29|2025-01-29|0|2025-01-30|-2,64 R|-212 €|
|DELL|2024-05-30|2024-05-30|0|2024-05-31|-2,35 R|-231 €|
|SCR.PA|2025-07-25|2025-07-31|6|2025-07-31|-2,27 R|-138 €|
|BA|2026-01-21|2026-01-27|6|2026-01-28|-1,81 R|-152 €|
|AMD|2026-04-27|2026-05-05|8|2026-04-28|-1,42 R|-128 €|
|AVGO|2025-06-05|2025-06-05|0|2025-06-09|-1,10 R|-70 €|
|CEG|2024-05-09|2024-05-09|0|2024-05-24|+2,22 R|+205 €|
|AF.PA|2025-08-01|2025-08-01|0|2025-08-07|+2,88 R|+290 €|
|DELL|2026-05-27|2026-05-28|1|2026-05-29|+3,32 R|+278 €|

**Cas DELL (entrée du 30/05/2024, -2,35 R)** : publication connue de Yahoo le 2024-05-30. Le trade est bien filtré.

**Entrées sans date de publication vérifiée** (non bloquées, version « après ») :

|Zone|Entrées|Sans date vérifiée|
|---|---|---|
|États-Unis|57|0 (0 %)|
|Europe|53|17 (32 %)|
|dont Paris|27|15 (56 %)|
|dont Allemagne|18|0 (0 %)|
|dont Pays-Bas|8|2 (25 %)|

Yahoo ne donne aucune date sur la période pour 45 titres sur 175, dont 41 à Paris. Sur ces titres, la règle n'a donc pas pu jouer, alors que le desk réel, lui, refuserait un GO sans date vérifiée. Une date est jugée absente au-delà de 190 jours sans publication.

## Résultats, slippage inclus

|Métrique|Avant frais|Net de frais|
|---|---|---|
|Trades clôturés|109|109|
|Win rate|32,1 %|29,4 %|
|R moyen|+0,30 R|+0,24 R|
|Expectancy par trade|+27,59 €|+21,51 €|
|Profit factor|1,84|1,59|
|PnL des trades clôturés|+3 007 €|+2 345 €|
|Drawdown max (clôture, latent compris)|N/A|787 € (7,3 %)|

Frais : 662 €. En fin de période : 1 position(s) encore ouverte(s), +152 € latents, compris dans le résultat et le drawdown mais pas dans les statistiques par trade. Le R avant frais se mesure en prix, sans le change ; le PnL et le R net incluent le change.

## Année par année

|Année|Trades|Win rate net|R moyen net|Profit factor net|Résultat net|Perf.|SPY (€)|CAC 40|
|---|---|---|---|---|---|---|---|---|
|2023 (partiel)|0|N/A|N/A|N/A|+0 €|+0,0 %|-0,2 %|-0,3 %|
|2024|40|32 %|+0,33 R|1,69|+1 048 €|+10,5 %|+31,1 %|-2,2 %|
|2025|26|27 %|+0,03 R|1,04|+264 €|+2,4 %|+3,1 %|+10,4 %|
|2026|43|28 %|+0,28 R|1,85|+1 177 €|+10,4 %|+19,5 %|+2,9 %|

Trades rangés à leur date de sortie ; résultat et performance incluent les positions latentes.

## Face aux indices, achat conservé

|En euros|Performance|Drawdown max|
|---|---|---|
|**Stratégie, nette**|+24,9 %|7,3 %|
|SPY, hors dividendes|+61,1 %|23,3 %|
|SPY, dividendes réinvestis|+67,0 %|23,0 %|
|CAC 40, hors dividendes|+10,7 %|16,7 %|
|Les titres de la watchlist à parts égales (indicateur de biais)|+86,8 %|20,8 %|

## Sensibilité

|Scénario|Trades|R moyen net|Profit factor net|Résultat net|Drawdown max|
|---|---|---|---|---|---|
|**Référence** (0,05 %)|109|+0,24 R|1,59|+2 489 € (+24,9 %)|7,3 %|
|Slippage 0 %|108|+0,21 R|1,56|+2 342 € (+23,4 %)|7,0 %|
|Slippage 0,10 %|109|+0,29 R|1,76|+3 109 € (+31,1 %)|7,5 %|
|Ni frais ni slippage|137|+0,22 R|1,50|+2 673 € (+26,7 %)|7,6 %|
|Sans breakeven|95|+0,39 R|1,65|+3 383 € (+33,8 %)|5,3 %|
|Bougie ambiguë : toujours le stop|109|+0,24 R|1,59|+2 489 € (+24,9 %)|7,3 %|
|Objectif fixe à 3 R|216|-0,03 R|0,87|-1 123 € (-11,2 %)|26,7 %|

**Coût du slippage à trades identiques** : -161 € à 0,05 %, -322 € à 0,10 %. C'est la mesure à retenir. Dans le tableau, chaque scénario rejoue tout le portefeuille : quelques centimes suffisent à faire sortir un trade au breakeven ou à le laisser courir, puis à changer les suivants. Les écarts entre lignes y sont donc en partie du bruit, et non une hiérarchie des réglages.

## Signaux et exécution

1036 signaux, 110 entrées. Motifs d'abandon (un seul par signal) :

- prix d'ouverture au-dessus du maximum (R/R net < 2) : 657
- limite sectorielle : 103
- ouverture trop près du stop (< 1,5 ATR) : 58
- ouverture au-delà du stop ou de l'objectif : 49
- titre déjà en portefeuille : 37
- résultats à 10 jours ou moins : 10
- capital déjà investi ou titre trop cher : 7
- corrélation ≥ 0,70 avec une position : 5

Bougies touchant stop et objectif : 0 (stop : 0, objectif : 0). Avec un stop à 2 ATR et un objectif plus loin encore, une seule séance couvre rarement les deux : cette règle n'a pas joué. Sorties au breakeven : 40.

## Limites à garder en tête

- **Biais du survivant, non corrigé** : la watchlist est celle d'aujourd'hui. Elle contient les gagnants des dernières années et ignore les titres sortis des indices, radiés ou effondrés. **Les résultats sont donc probablement surestimés.** Ordre de grandeur : ces titres, achetés à parts égales au début, font +86,8 % contre +61,1 % pour SPY.
- **Une seule période, courte** : trois ans ne couvrent pas un vrai marché baissier prolongé. Les seuils n'ont pas été optimisés ici.
- **Non simulé** : lecture graphique, actualités, choix du trader. Ces filtres enlèveraient des trades, bons ou mauvais.
- **Dates de résultats incomplètes en Europe** : la règle des 10 jours est surtout testée aux États-Unis et en Allemagne. À Paris, certains trades ont sans doute été pris juste avant une publication inconnue de Yahoo. Aux États-Unis, la date utilisée est celle de la publication réelle, supposée connue 10 jours avant.
- **Données actuelles appliquées au passé** : secteurs Yahoo, liste TTF et son taux, frais.
- **Dividendes ignorés** pour la stratégie et le CAC 40, ce qui les pénalise un peu.
- **Bougies journalières** : l'ordre réel entre stop et objectif dans une même séance reste inconnu. Taille sur capital fixe, sans réinvestir les gains.

Résultats simulés sur le passé, sans garantie pour l'avenir. Relancer : `python3 scripts/backtest.py`.
