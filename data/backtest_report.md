# Backtest de la stratégie de cassure (simulé)

**Données** : Yahoo Finance, relevé le 2026-12-27T17:30+00:00 · signaux du 2023-12-24 au 2026-12-24 · 175/175 titres · slippage 0,05 % par ordre · frais de `data/portfolio.json`

## Verdict

- **Aucun avantage démontré** : l'intervalle à 95 % du R moyen net contient zéro. R moyen net : +0,25 R, intervalle [-0,05 ; +0,57].
- Résultat net du trading sur la période : +809 € (+20,2 %), soit 40,9 points de moins que SPY en euros, avec 30 % du capital investi en moyenne.
- Les 5 meilleurs trades apportent +622 € ; sans eux, le résultat serait de +187 €.

## Portefeuille Core-Satellite 60 / 40

|Depuis le 2023-12-22|Départ|Rendement net|Drawdown max|
|---|---|---|---|
|Poche active seule, cash rémunéré|4 000 €|+1 041 € (+26,0 %)|5,9 %|
|Poche Core (SPY)|6 000 €|+3 644 € (+60,7 %)|23,3 %|
|**Core + Satellite**|10 000 €|+4 685 € (+46,8 %)|16,1 %|
|SPY seul|10 000 €|+6 073 € (+60,7 %)|23,3 %|

**Origine du rendement de la poche active** : trading +809 € (+20,2 %) · cash rémunéré à 2,50 % : +232 € (+5,8 %)

|Métrique annualisée, nette|Poche active|Core + Satellite|
|---|---|---|
|Sharpe|0,83|0,99|
|Sortino|1,31|1,41|
|Alpha face à SPY [intervalle à 95 %]|+3,7 % [-3,4 ; +10,8]|+1,0 % [-1,6 ; +3,6]|
|Bêta face à SPY|0,11|0,68|

Exposition moyenne de la poche active (*time in market*) : 30 % du capital

Core acheté au départ et conservé, sans rééquilibrage. SPY et Core hors dividendes, frais d'achat déduits. Le taux du cash est supposé constant sur toute la période.

**Effet des changements, un par un** (trading seul, hors intérêts du cash) :

|Version|Capital actif|Trades|R moyen net|Résultat net|Drawdown max|
|---|---|---|---|---|---|
|Version précédente|10 000 €|109|+0,24 R|+2 489 € (+24,9 %)|7,3 %|
|+ paliers de drawdown|10 000 €|111|+0,25 R|+2 180 € (+21,8 %)|7,3 %|
|+ poche active réduite (**référence**)|4 000 €|108|+0,25 R|+809 € (+20,2 %)|6,8 %|

**Séances passées dans chaque palier** : NOMINAL 97 % · REDUIT 3 % · OBSERVATION 0 %. Les paliers réagissent après la perte : ils limitent la suite, pas le premier choc.

## Règle des 10 jours avant résultats : avant / après

Mesure isolée, faite sur la version précédente du desk (10 000 €, sans palier de drawdown).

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
|Trades clôturés|108|108|
|Win rate|34,3 %|31,5 %|
|R moyen|+0,32 R|+0,25 R|
|Expectancy par trade|+9,30 €|+6,95 €|
|Profit factor|1,71|1,47|
|PnL des trades clôturés|+1 004 €|+751 €|
|Drawdown max (clôture, latent compris)|N/A|287 € (6,8 %)|

Frais : 254 €. En fin de période : 1 position(s) encore ouverte(s), +61 € latents, compris dans le résultat et le drawdown mais pas dans les statistiques par trade. Le R avant frais se mesure en prix, sans le change ; le PnL et le R net incluent le change.

## Année par année

|Année|Trades|Win rate net|R moyen net|Profit factor net|Résultat net|Perf.|SPY (€)|CAC 40|
|---|---|---|---|---|---|---|---|---|
|2023 (partiel)|0|N/A|N/A|N/A|+0 €|+0,0 %|-0,2 %|-0,3 %|
|2024|42|31 %|+0,23 R|1,33|+225 €|+5,6 %|+31,1 %|-2,2 %|
|2025|26|31 %|+0,07 R|1,04|+102 €|+2,4 %|+3,1 %|+10,4 %|
|2026|40|32 %|+0,39 R|1,93|+482 €|+11,2 %|+19,5 %|+2,9 %|

Trades rangés à leur date de sortie ; résultat et performance incluent les positions latentes.

## Face aux indices, achat conservé

|En euros|Performance|Drawdown max|
|---|---|---|
|**Stratégie, nette**|+20,2 %|6,8 %|
|SPY, hors dividendes|+61,1 %|23,3 %|
|SPY, dividendes réinvestis|+67,0 %|23,0 %|
|CAC 40, hors dividendes|+10,7 %|16,7 %|
|Les titres de la watchlist à parts égales (indicateur de biais)|+86,8 %|20,8 %|

## Sensibilité

|Scénario|Trades|R moyen net|Profit factor net|Résultat net|Drawdown max|
|---|---|---|---|---|---|
|**Référence** (0,05 %)|108|+0,25 R|1,47|+809 € (+20,2 %)|6,8 %|
|Slippage 0 %|106|+0,25 R|1,56|+927 € (+23,2 %)|6,6 %|
|Slippage 0,10 %|108|+0,27 R|1,55|+938 € (+23,4 %)|7,0 %|
|Ni frais ni slippage|137|+0,22 R|1,47|+949 € (+23,7 %)|6,7 %|
|Sans breakeven|92|+0,39 R|1,70|+1 384 € (+34,6 %)|5,1 %|
|Bougie ambiguë : toujours le stop|108|+0,25 R|1,47|+809 € (+20,2 %)|6,8 %|
|Objectif fixe à 3 R|121|+0,22 R|1,39|+599 € (+15,0 %)|10,6 %|

**Coût du slippage à trades identiques** : -62 € à 0,05 %, -123 € à 0,10 %. C'est la mesure à retenir. Dans le tableau, chaque scénario rejoue tout le portefeuille : quelques centimes suffisent à faire sortir un trade au breakeven ou à le laisser courir, puis à changer les suivants. Les écarts entre lignes y sont donc en partie du bruit, et non une hiérarchie des réglages.

## Signaux et exécution

1036 signaux, 109 entrées. Motifs d'abandon (un seul par signal) :

- prix d'ouverture au-dessus du maximum (R/R net < 2) : 655
- limite sectorielle : 97
- ouverture trop près du stop (< 1,5 ATR) : 57
- ouverture au-delà du stop ou de l'objectif : 49
- titre déjà en portefeuille : 37
- résultats à 10 jours ou moins : 14
- capital déjà investi ou titre trop cher : 12
- corrélation ≥ 0,70 avec une position : 6

Bougies touchant stop et objectif : 0 (stop : 0, objectif : 0). Avec un stop à 2 ATR et un objectif plus loin encore, une seule séance couvre rarement les deux : cette règle n'a pas joué. Sorties au breakeven : 37.

## Limites à garder en tête

- **Biais du survivant, non corrigé** : la watchlist est celle d'aujourd'hui. Elle contient les gagnants des dernières années et ignore les titres sortis des indices, radiés ou effondrés. **Les résultats sont donc probablement surestimés.** Ordre de grandeur : ces titres, achetés à parts égales au début, font +86,8 % contre +61,1 % pour SPY.
- **Une seule période, courte** : trois ans ne couvrent pas un vrai marché baissier prolongé. Les seuils n'ont pas été optimisés ici.
- **Non simulé** : lecture graphique, actualités, choix du trader. Ces filtres enlèveraient des trades, bons ou mauvais.
- **Dates de résultats incomplètes en Europe** : la règle des 10 jours est surtout testée aux États-Unis et en Allemagne. À Paris, certains trades ont sans doute été pris juste avant une publication inconnue de Yahoo. Aux États-Unis, la date utilisée est celle de la publication réelle, supposée connue 10 jours avant.
- **Données actuelles appliquées au passé** : secteurs Yahoo, liste TTF et son taux, frais.
- **Dividendes ignorés** pour la stratégie et le CAC 40, ce qui les pénalise un peu.
- **Bougies journalières** : l'ordre réel entre stop et objectif dans une même séance reste inconnu. Taille sur capital fixe, sans réinvestir les gains.

Résultats simulés sur le passé, sans garantie pour l'avenir. Relancer : `python3 scripts/backtest.py`.
