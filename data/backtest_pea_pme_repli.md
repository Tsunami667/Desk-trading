# Backtest PEA-PME : achat sur repli en tendance haussière (simulé, branche lab/pea-pme)

**Données** : Yahoo Finance, relevé le 2026-12-27T19:50+00:00 · signaux du 2023-12-24 au 2026-12-24 · 431 titres · 10 000 € fictifs · slippage 0,20 % par ordre

## Verdict

- **Hypothèse rejetée, perdante de façon démontrée.** R moyen net -0,08 R [-0,11 ; -0,05] ; par semaines entières : [-0,12 ; -0,04].
- Résultat net : -4 717 € (-47,2 %) en 3 ans, 1339 trades, 48 % du capital investi en moyenne.
- Écart de R moyen avec la cassure (repli moins cassure) : +0,10 R [-0,15 ; +0,32]. L'intervalle contient zéro : la différence n'est pas démontrée. Le stop n'est pas le même (2,5 ATR contre 2) : 1 R n'a pas tout à fait la même taille.

## Comparaison

|Stratégie ou référence|Trades|Win rate net|Profit factor net|R moyen net [95 %]|Drawdown max|Résultat net|En %|Exposition moyenne|
|---|---|---|---|---|---|---|---|---|
|**Repli PEA-PME**|1339|49,6 %|0,70|-0,08 R [-0,11 ; -0,05]|48,1 %|-4 717 €|-47,2 %|48 %|
|Cassure PEA-PME, sans paliers|128|17,2 %|0,74|-0,18 R [-0,41 ; +0,07]|23,3 %|-1 791 €|-17,9 %|21 %|
|MSCI Europe Small Cap (ETF SMC.PA, dividendes réinvestis)|-|-|-|-|15,4 %|+4 030 €|+40,3 %|100 %|
|CAC 40, hors dividendes|-|-|-|-|16,7 %|+1 075 €|+10,7 %|100 %|
|SPY en euros, hors dividendes|-|-|-|-|22,6 %|+6 114 €|+61,1 %|100 %|
|Titres PEA-PME liquides au départ, à parts égales (biais du survivant)|-|-|-|-|27,3 %|+504 €|+5,0 %|100 %|

Mêmes données, même capital, mêmes frais et mêmes limites de risque pour les deux stratégies, sans paliers de drawdown ni intérêts du cash. Références sans frais.

Avec les paliers de drawdown du desk : -1 275 € (-12,7 %), 251 trades, arrêt le 2024-06-12 (mode OBSERVATION).

## Règles testées

Règles écrites et committées avant le premier résultat, sans aucune variante de réglage.

- **Tendance** : clôture > MM200, et MM200 plus haute que 20 séances plus tôt.
- **Liquidité** : au moins 150 000 € échangés par jour sur 20 séances, cours réellement coté > 2 €, à la date du signal.
- **Repli** : RSI(2) < 10, ou 3 clôtures de suite sous la MM5. Achat à l'Open suivant.
- **Sortie** : première clôture au-dessus de la MM5, ou 10e séance, vente à l'Open suivant. Stop à 2,5 ATR(14) sous le prix payé.
- **Risque** : 1 % par trade, limites du desk (heat 5 %, ligne 20 %, 2 titres par secteur, corrélations, 10 jours avant résultats connus).
- **Écart avec le desk** : ni R/R minimum de 2 (pas d'objectif de prix), ni filtre de régime (l'hypothèse n'en prévoit pas). 110 achats ont eu lieu en régime DEFAVORABLE.

## Détail des trades

|Sortie|Trades|Part|R moyen net|PnL net|Séances en position|
|---|---|---|---|---|---|
|retour MM5|1174|87,7 %|+0,06 R|+4 920 €|3,1|
|10 séances|13|1,0 %|-0,68 R|-335 €|10,0|
|stop|152|11,4 %|-1,11 R|-9 315 €|4,2|

Gain moyen +0,29 R, perte moyenne -0,44 R, pire trade -3,81 R. Avant frais (slippage compris) : R moyen -0,03 R. Frais : 3 436 €. Les 5 meilleurs trades apportent +711 €. Positions encore ouvertes à la fin : 3 (+17 € latents).

**Où part l'argent** : avant tout coût, les mêmes trades font +2 471 €, soit +0,03 R [+0,00 ; +0,06]. Slippage et frais coûtent 7 202 €.

Taille des achats : 0,08 % du volume quotidien moyen en médiane, 1,17 % au maximum.

|Année de sortie|Trades|R moyen net|Résultat net (latent compris)|
|---|---|---|---|
|2023|1|-0,25 R|-109 €|
|2024|403|-0,08 R|-1 873 €|
|2025|488|-0,01 R|+268 €|
|2026|447|-0,15 R|-3 003 €|

## Sensibilité au slippage

|Slippage par ordre|Trades|R moyen net [95 %]|Profit factor net|Résultat net|Mêmes trades que la référence, prix recalculés|
|---|---|---|---|---|---|
|0,00 %|1319|-0,03 R [-0,06 ; +0,00]|0,92|-1 303 € (-13,0 %)|-962 €|
|0,05 %|1318|-0,03 R [-0,06 ; -0,01]|0,84|-2 584 € (-25,8 %)|-1 904 €|
|**0,20 %** (référence)|1339|-0,08 R [-0,11 ; -0,05]|0,70|-4 717 € (-47,2 %)|-4 731 €|
|0,40 %|1346|-0,15 R [-0,18 ; -0,12]|0,53|-6 887 € (-68,9 %)|-8 500 €|

Le résultat net rejoue tout le portefeuille : d'autres trades peuvent être pris. La dernière colonne isole le coût du slippage, sur les trades clos.

## Signaux

6876 signaux, 1342 achats. Motifs d'abandon (un seul par signal) :

- titre déjà en portefeuille : 2629
- limite sectorielle : 1745
- heat maximal atteint : 1128
- capital déjà investi ou titre trop cher : 20
- corrélation ≥ 0,70 avec une position : 10
- résultats à 10 jours ou moins : 2

## Limites

- **Biais du survivant, non corrigé** : l'univers est la liste PEA-PME de décembre 2026. Les sociétés en faillite, radiées ou rachetées depuis 2023 manquent. Il touche plus encore cette stratégie que la cassure : acheter un titre qui baisse est justement ce qui coûte cher quand la société ne se relève pas. **Les résultats sont donc probablement surestimés.**
- **Dates de résultats à Paris** : Yahoo n'en donne presque aucune. 1250 achats sur 1342 n'ont aucune date connue. Une partie des replis suit sans doute une mauvaise publication, sans que le test le voie.
- **Liquidité** : fourchettes larges, exécution partielle et suspensions ne sont pas simulées. Le slippage réel est sans doute plus élevé les jours de forte baisse, justement ceux des achats et des stops.
- **Ouverture** : Yahoo peut donner un prix d'Open différent du fixing réellement accessible, surtout sur Euronext Growth.
- **Une seule période de trois ans**, sans long marché baissier. Dividendes ignorés pour la stratégie. Listes TTF, secteurs et éligibilité actuels appliqués au passé.
- **Deuxième hypothèse testée sur les mêmes données** : plus on en essaie, plus l'une d'elles peut paraître bonne par hasard.

Résultats simulés, sans garantie pour l'avenir. Relancer : `python3 scripts/backtest_repli.py`.
