# Backtest PEA-PME de la stratégie de cassure (simulé, branche lab/pea-pme)

**Données** : Yahoo Finance, relevé le 2026-12-27T18:03+00:00 · signaux du 2023-12-24 au 2026-12-24 · 431/431 titres · slippage 0,20 % par ordre · frais de `data/portfolio.json`

## Verdict

- **Aucun avantage démontré** : l'intervalle à 95 % du R moyen net contient zéro. R moyen net : -0,31 R, intervalle [-0,74 ; +0,20].
- Résultat net du trading sur la période : -440 € (-4,4 %), soit 65,5 points de moins que SPY en euros, avec 3 % du capital investi en moyenne.
- **La stratégie s'est arrêtée le 2024-12-17** : drawdown de 10 % atteint, mode OBSERVATION, plus aucune entrée ensuite (553 signaux bloqués). Ces chiffres ne couvrent donc qu'une partie des 3 ans.
- Sur les 3 ans complets, sans ce verrou : -1 791 € (-17,9 %), drawdown max 23,3 %, 128 trades, R moyen net -0,18 R [-0,41 ; +0,07].
- Les 5 meilleurs trades apportent +1 291 € ; sans eux, le résultat serait de -1 731 €.

## PEA-PME face aux large caps

Même moteur, même capital (10 000 €), trading seul, hors intérêts du cash.

|Univers|Trades|Win rate net|Profit factor net|R moyen net [95 %]|Résultat net|Drawdown max|Investi|
|---|---|---|---|---|---|---|---|
|**PEA-PME, règles actuelles, slippage 0,20 %** (arrêté le 2024-12-17)|34|14,7 %|0,75|-0,31 R [-0,74 ; +0,20]|-440 € (-4,4 %)|10,7 %|3 %|
|**PEA-PME, sans palier de drawdown, slippage 0,20 %** (3 ans complets)|128|17,2 %|0,74|-0,18 R [-0,41 ; +0,07]|-1 791 € (-17,9 %)|23,3 %|21 %|
|Large caps, premier rapport (sans règle des résultats ni paliers, slippage 0,05 %)|117|30,8 %|1,44|+0,21 R [-0,09 ; +0,53]|+2 234 € (+22,3 %)|8,8 %|30 %|
|Large caps, règles actuelles, slippage 0,05 %|111|30,6 %|1,52|+0,25 R [-0,04 ; +0,55]|+2 180 € (+21,8 %)|7,3 %|30 %|
|Large caps, règles actuelles, slippage 0,20 %|106|31,1 %|1,42|+0,21 R [-0,09 ; +0,51]|+1 916 € (+19,2 %)|7,1 %|30 %|
|Large caps, sans palier de drawdown, slippage 0,20 %|106|31,1 %|1,59|+0,23 R [-0,07 ; +0,54]|+2 596 € (+26,0 %)|7,1 %|30 %|

**Comparaison à égalité** : les deux lignes « sans palier de drawdown », au même slippage et sur 3 ans complets. Écart de R moyen, PEA-PME moins large caps : -0,41 R [-0,79 ; -0,01]. L'intervalle exclut zéro : sur cette période, la méthode a fait moins bien.

|Référence passive|Performance|Drawdown max|
|---|---|---|
|CAC 40, hors dividendes|+10,7 %|16,7 %|
|MSCI Europe Small Cap (ETF SMC.PA, dividendes réinvestis)|+40,3 %|15,4 %|
|SPY en euros, hors dividendes|+61,1 %|22,6 %|
|Titres PEA-PME liquides au départ, à parts égales (biais du survivant)|+5,0 %|27,3 %|

CAC Mid & Small et CAC Small : N/A, Yahoo ne donne que la dernière séance de ces indices.

## Filtre de liquidité

Au moins 150 000 € échangés par jour en moyenne sur 20 séances, et cours > 2 €. Il est appliqué **à la date de chaque signal**, avec le cours réellement coté ce jour-là (regroupements d'actions annulés).

|Titres|Nombre|
|---|---|
|Univers testé|431|
|**Retenus au dernier jour**|**94**|
|Écartés au dernier jour|337 (volume : 184, cours : 149, sans cotation récente : 4)|
|Retenus au premier jour|86|
|Retenus en moyenne (min - max)|90 (69 - 106)|
|Jamais retenus en 3 ans|218|

Le filtre a supprimé 1230 signaux de cassure sur 1953. Taille des ordres d'achat : 0,11 % du volume quotidien moyen en médiane, 1,32 % au maximum.

## Performance par secteur

Sur les 3 ans complets, sans palier de drawdown (128 trades), pour ne pas perdre les signaux bloqués.

|Secteur (Yahoo)|Trades|Win rate net|R moyen net [95 %]|PnL net|Meilleur trade|
|---|---|---|---|---|---|
|Healthcare|36|25 %|+0,21 R [-0,28 ; +0,74]|+700 €|+315 €|
|Energy|6|17 %|+0,24 R (N/A)|+161 €|+363 €|
|Consumer Defensive|3|33 %|+0,36 R (N/A)|+108 €|+204 €|
|Financial Services|12|25 %|-0,05 R [-0,94 ; +0,95]|-80 €|+246 €|
|Communication Services|1|0 %|-1,04 R (N/A)|-98 €|-98 €|
|Basic Materials|3|0 %|-0,77 R (N/A)|-194 €|-4 €|
|Utilities|3|0 %|-1,45 R (N/A)|-320 €|-97 €|
|Technology|31|19 %|-0,22 R [-0,65 ; +0,28]|-595 €|+236 €|
|Industrials|21|10 %|-0,42 R [-0,84 ; +0,10]|-678 €|+260 €|
|Consumer Cyclical|12|0 %|-0,72 R [-0,93 ; -0,46]|-796 €|-4 €|

10 secteurs, dont 5 avec au moins 10 trades. **Aucun secteur ne gagne de façon démontrée** (intervalle entièrement positif) : ce classement décrit le passé, il ne dit pas où concentrer les achats. Intervalle entièrement négatif : Consumer Cyclical. Colonne « Meilleur trade » : si elle dépasse le PnL du secteur, tout son gain tient à une seule ligne.

## Portefeuille

|Depuis le 2023-12-22|Départ|Rendement net|Drawdown max|
|---|---|---|---|
|Poche active seule, cash rémunéré|10 000 €|+264 € (+2,6 %)|9,2 %|
|SPY seul|10 000 €|+6 073 € (+60,7 %)|22,6 %|

**Origine du rendement de la poche active** : trading -440 € (-4,4 %) · cash rémunéré à 2,50 % : +704 € (+7,0 %)

|Métrique annualisée, nette|Poche active|
|---|---|
|Sharpe|-0,45|
|Sortino|-0,60|
|Alpha face à SPY [intervalle à 95 %]|-1,5 % [-5,4 ; +2,5]|
|Bêta face à SPY|-0,01|

Exposition moyenne de la poche active (*time in market*) : 3 % du capital

SPY et Core hors dividendes, frais d'achat déduits. Le taux du cash est supposé constant sur toute la période.

**Effet des règles de portefeuille** (trading seul, hors intérêts du cash) :

|Version|Capital actif|Trades|R moyen net|Résultat net|Drawdown max|
|---|---|---|---|---|---|
|Sans paliers de drawdown|10 000 €|128|-0,18 R|-1 791 € (-17,9 %)|23,3 %|
|Avec paliers de drawdown|10 000 €|34|-0,31 R|-440 € (-4,4 %)|10,7 %|

**Séances passées dans chaque palier** : NOMINAL 15 % · REDUIT 18 % · OBSERVATION 67 %. Les paliers réagissent après la perte : ils limitent la suite, pas le premier choc.

## Règle des 10 jours avant résultats : avant / après

Mesure isolée, sur 10 000 € et sans palier de drawdown.

|Métrique|Avant (sans la règle)|Après (avec la règle)|
|---|---|---|
|Trades clôturés|128|128|
|Win rate net|17,2 %|17,2 %|
|Profit factor net|0,74|0,74|
|R moyen net [intervalle à 95 %]|-0,18 R [-0,41 ; +0,07]|-0,18 R [-0,41 ; +0,07]|
|Drawdown max|2 501 € (23,4 %)|2 500 € (23,3 %)|
|Performance nette|-1 792 € (-17,9 %)|-1 791 € (-17,9 %)|

**1 trade(s) filtré(s)**, pour un PnL net de +193 €. Effets en chaîne, la place libérée changeant la suite : 0 trade(s) disparu(s) (+0 €) et 1 nouveau(x) (+194 €). Le reste de l'écart vient des tailles et des positions encore ouvertes.

Le nouveau R moyen reste dans l'intervalle d'avant : l'effet de la règle sur la rentabilité n'est pas démontré. Elle se justifie comme protection contre les gaps, pas comme source de gain.

|Trade filtré|Entrée|Publication|Jours|Sortie|R net|PnL net|
|---|---|---|---|---|---|---|
|VLA.PA|2025-08-08|2025-08-12|4|2025-08-13|+2,23 R|+193 €|

**Entrées sans date de publication vérifiée** (non bloquées, version « après ») :

|Zone|Entrées|Sans date vérifiée|
|---|---|---|
|États-Unis|0|0 (N/A)|
|Europe|128|119 (93 %)|
|dont Paris|128|119 (93 %)|
|dont Allemagne|0|0 (N/A)|
|dont Pays-Bas|0|0 (N/A)|

Yahoo ne donne aucune date sur la période pour 207 titres sur les 213 qui ont passé le filtre au moins un jour, dont 207 à Paris. Sur ces titres, la règle n'a donc pas pu jouer, alors que le desk réel, lui, refuserait un GO sans date vérifiée. Une date est jugée absente au-delà de 190 jours sans publication.

## Résultats, slippage inclus

|Métrique|Avant frais|Net de frais|
|---|---|---|
|Trades clôturés|34|34|
|Win rate|14,7 %|14,7 %|
|R moyen|-0,26 R|-0,31 R|
|Expectancy par trade|-9,75 €|-12,94 €|
|Profit factor|0,80|0,75|
|PnL des trades clôturés|-332 €|-440 €|
|Drawdown max (clôture, latent compris)|N/A|1 149 € (10,7 %)|

Frais : 108 €. En fin de période : 0 position(s) encore ouverte(s), +0 € latents, compris dans le résultat et le drawdown mais pas dans les statistiques par trade. Le R avant frais se mesure en prix, sans le change ; le PnL et le R net incluent le change.

## Année par année

Sur les 3 ans complets, sans palier de drawdown.

|Année|Trades|Win rate net|R moyen net|Profit factor net|Résultat net|Perf.|SPY (€)|CAC 40|
|---|---|---|---|---|---|---|---|---|
|2023 (partiel)|0|N/A|N/A|N/A|+0 €|+0,0 %|-0,2 %|-0,3 %|
|2024|33|15 %|-0,29 R|0,66|-673 €|-6,7 %|+31,1 %|-2,2 %|
|2025|51|20 %|-0,14 R|0,79|-643 €|-6,9 %|+3,1 %|+10,4 %|
|2026|44|16 %|-0,14 R|0,76|-476 €|-5,5 %|+19,5 %|+2,9 %|

Trades rangés à leur date de sortie ; résultat et performance incluent les positions latentes.

## Face aux indices, achat conservé

|En euros|Performance|Drawdown max|
|---|---|---|
|**Stratégie, nette**|-4,4 %|10,7 %|
|SPY, hors dividendes|+61,1 %|22,6 %|
|SPY, dividendes réinvestis|+67,0 %|22,4 %|
|CAC 40, hors dividendes|+10,7 %|16,7 %|
|MSCI Europe Small Cap (ETF), dividendes réinvestis|+40,3 %|15,4 %|
|Les titres de la watchlist à parts égales (indicateur de biais)|+5,0 %|27,3 %|

## Sensibilité

Sans palier de drawdown : sinon, chaque ligne dépendrait surtout de la date du verrou. Tableau descriptif, aucun réglage n'en est tiré.

|Scénario|Trades|R moyen net|Profit factor net|Résultat net|Drawdown max|
|---|---|---|---|---|---|
|**Référence** (0,20 %)|128|-0,18 R|0,74|-1 791 € (-17,9 %)|23,3 %|
|Slippage 0 %|132|-0,07 R|0,93|-448 € (-4,5 %)|17,5 %|
|Slippage 0,05 %|131|-0,06 R|0,93|-501 € (-5,0 %)|17,9 %|
|Slippage 0,40 %|128|-0,20 R|0,71|-2 074 € (-20,7 %)|24,8 %|
|Au moins 300 k€ échangés par jour|104|-0,15 R|0,76|-1 319 € (-13,2 %)|18,9 %|
|Au moins 1 M€ échangé par jour|69|-0,14 R|0,76|-857 € (-8,6 %)|14,5 %|
|Ni frais ni slippage|154|-0,07 R|0,89|-841 € (-8,4 %)|19,2 %|
|Sans breakeven|119|-0,22 R|0,69|-2 401 € (-24,0 %)|30,3 %|
|Bougie ambiguë : toujours le stop|128|-0,18 R|0,74|-1 791 € (-17,9 %)|23,3 %|
|Objectif fixe à 3 R|234|-0,12 R|0,78|-2 487 € (-24,9 %)|37,6 %|

**Coût du slippage à trades identiques** : -606 € à 0,20 %, -1 212 € à 0,40 %. C'est la mesure à retenir. Dans le tableau, chaque scénario rejoue tout le portefeuille : quelques centimes suffisent à faire sortir un trade au breakeven ou à le laisser courir, puis à changer les suivants. Les écarts entre lignes y sont donc en partie du bruit, et non une hiérarchie des réglages.

## Signaux et exécution

723 signaux, 34 entrées. Motifs d'abandon (un seul par signal) :

- mode observation (drawdown) : 553
- prix d'ouverture au-dessus du maximum (R/R net < 2) : 106
- titre déjà en portefeuille : 15
- ouverture au-delà du stop ou de l'objectif : 6
- ouverture trop près du stop (< 1,5 ATR) : 5
- limite sectorielle : 3
- capital déjà investi ou titre trop cher : 1

Bougies touchant stop et objectif : 0 (stop : 0, objectif : 0). Avec un stop à 2 ATR et un objectif plus loin encore, une seule séance couvre rarement les deux : cette règle n'a pas joué. Sorties au breakeven : 7.

## Limites à garder en tête

- **Biais du survivant, non corrigé** : l'univers est la liste PEA-PME de décembre 2026. Les sociétés radiées, rachetées ou en faillite depuis 2023 n'y sont plus, et celles devenues trop grosses pour le PEA-PME non plus. Sur des petites valeurs, où les faillites sont plus fréquentes, ce biais pèse plus que sur les large caps. Les rachats avec prime manquent aussi, ce qui joue un peu en sens inverse. **Les résultats sont donc probablement surestimés.** Ordre de grandeur : ces titres, achetés à parts égales au début, font +5,0 % contre +61,1 % pour SPY.
- **Une seule période, courte** : trois ans ne couvrent pas un vrai marché baissier prolongé. Les seuils n'ont pas été optimisés ici.
- **Non simulé** : lecture graphique, actualités, choix du trader. Ces filtres enlèveraient des trades, bons ou mauvais.
- **Dates de résultats très incomplètes à Paris** : voir le tableau des entrées sans date vérifiée. Des trades ont sans doute été pris juste avant une publication inconnue de Yahoo. En réel, `risk_engine` refuse un GO sans date vérifiée.
- **Sensibilité à la liquidité** : carnets d'ordres étroits, fourchettes larges, exécution partielle et suspensions ne sont pas simulés. Un stop sur une petite valeur peut être exécuté bien plus bas que prévu. Les volumes Yahoo ne comptent en général qu'Euronext, et les données de petites valeurs contiennent plus d'erreurs.
- **Éligibilité PEA-PME non garantie** : elle vient d'un relevé tiers daté du 27/12/2026, appliqué à tout le passé. Aucune liste d'État n'existe.
- **Données actuelles appliquées au passé** : secteurs Yahoo, liste TTF et son taux, frais.
- **Dividendes ignorés** pour la stratégie et le CAC 40, ce qui les pénalise un peu.
- **Bougies journalières** : l'ordre réel entre stop et objectif dans une même séance reste inconnu. Taille sur capital fixe, sans réinvestir les gains.

Résultats simulés sur le passé, sans garantie pour l'avenir. Relancer : `python3 scripts/backtest.py`.
