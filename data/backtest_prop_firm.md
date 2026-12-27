# Laboratoire prop firm : deux approches court terme (simulé)

**Données** : Yahoo Finance, barres H1, relevé le 2026-12-27T18:35+00:00 · 2024-01-26 au 2026-12-25 · compte fictif de 100 000 $, risque 0,5 % par trade (1 R = 500 $), objectif fixe à 2 R

## Verdict

- **Approche A (cassure du range d'ouverture) : rejetée : aucun avantage démontré.** R moyen net +0,030 R [-0,02 ; +0,08], 2371 trades, résultat +35,9 %, drawdown max 26,1 %. **Le compte aurait été perdu (-10 %) le 2024-03-18** : la suite de la courbe est théorique.
- **Approche B (repli dans la tendance) : rejetée : aucun avantage démontré.** R moyen net -0,020 R [-0,09 ; +0,05], 1692 trades, résultat -17,0 %, drawdown max 40,0 %. **Le compte aurait été perdu (-10 %) le 2024-06-10** : la suite de la courbe est théorique.

## Règles testées

Règles écrites et committées avant le premier résultat, sans réglage ensuite.

- **A, cassure du range d'ouverture** (4 indices) : première heure de la séance au comptant, un trade par jour et par indice, stop de l'autre côté du range, objectif 2 R, sortie avant la clôture.
- **B, repli dans la tendance** (4 indices, 3 paires) : clôture H1 du bon côté de la MM200, repli sur la MM20, stop 1,5 ATR, objectif 2 R, position possible la nuit, jamais le week-end.
- **Coupe-circuit** : plus d'entrée après 3 pertes dans la journée, ou si la perte du jour et le risque ouvert pouvaient dépasser 1,5 % (hors frais et gaps). A : 443, B : 1539 entrées bloquées.

## Données disponibles

|Actif|Symbole|Barres H1|Séances|Début|M15 disponible|
|---|---|---|---|---|---|
|S&P 500|^GSPC|5 069|730|2024-01-30|60 séances|
|Nasdaq 100|^NDX|5 077|730|2024-01-30|60 séances|
|DAX 40|^GDAXI|6 548|729|2024-02-09|60 séances|
|Euro Stoxx 50|^STOXX50E|6 556|729|2024-01-26|60 séances|
|EUR/USD|EURUSD=X|17 249|730|2024-03-11|59 séances|
|GBP/USD|GBPUSD=X|17 253|730|2024-03-11|59 séances|
|USD/JPY|JPY=X|17 153|730|2024-03-11|59 séances|

Le M15, préférable, ne couvre qu'environ 60 jours : trop court pour un test. Il sert plus bas à contrôler l'exécution. Indices : cours au comptant, pas les CFD d'une prop firm. Aucune matière première.

## Résultats par approche et par actif

|Approche|Actif|Trades|Win rate brut|Win rate net|R brut [95 %]|Coût moyen|R net [95 %]|Profit factor net|Résultat net|
|---|---|---|---|---|---|---|---|---|---|
|A|**Tous**|2371|49,7 %|47,2 %|+0,087 [+0,04 ; +0,14]|0,057 R|+0,030 [-0,02 ; +0,08]|1,08|+35,9 %|
|A|S&P 500|671|52,2 %|50,1 %|+0,076 [+0,01 ; +0,14]|0,038 R|+0,038 [-0,03 ; +0,11]|1,11|+12,6 %|
|A|Nasdaq 100|275|53,8 %|50,5 %|+0,091 [+0,01 ; +0,18]|0,026 R|+0,066 [-0,02 ; +0,16]|1,26|+9,0 %|
|A|DAX 40|717|46,9 %|46,3 %|+0,104 [+0,02 ; +0,18]|0,040 R|+0,064 [-0,02 ; +0,14]|1,14|+23,1 %|
|A|Euro Stoxx 50|708|48,6 %|44,2 %|+0,079 [+0,01 ; +0,15]|0,104 R|-0,025 [-0,10 ; +0,05]|0,94|-8,9 %|
|B|**Tous**|1692|39,1 %|38,5 %|+0,074 [+0,00 ; +0,15]|0,094 R|-0,020 [-0,09 ; +0,05]|0,97|-17,0 %|
|B|**Indices**|540|44,3 %|43,7 %|+0,152 [+0,02 ; +0,29]|0,080 R|+0,072 [-0,06 ; +0,21]|1,12|+19,5 %|
|B|**Forex**|1152|36,6 %|36,0 %|+0,038 [-0,05 ; +0,13]|0,101 R|-0,063 [-0,15 ; +0,03]|0,91|-36,4 %|
|B|S&P 500|105|47,6 %|47,6 %|+0,170 [-0,09 ; +0,44]|0,064 R|+0,106 [-0,15 ; +0,37]|1,18|+5,6 %|
|B|Nasdaq 100|83|50,6 %|50,6 %|+0,344 [+0,01 ; +0,69]|0,050 R|+0,294 [-0,04 ; +0,64]|1,52|+12,2 %|
|B|DAX 40|173|42,2 %|42,2 %|+0,107 [-0,11 ; +0,33]|0,062 R|+0,045 [-0,17 ; +0,27]|1,07|+3,9 %|
|B|Euro Stoxx 50|179|41,3 %|39,7 %|+0,097 [-0,09 ; +0,29]|0,121 R|-0,024 [-0,21 ; +0,17]|0,96|-2,2 %|
|B|EUR/USD|432|36,3 %|36,1 %|+0,039 [-0,09 ; +0,17]|0,104 R|-0,065 [-0,19 ; +0,07]|0,91|-14,0 %|
|B|GBP/USD|393|38,4 %|38,4 %|+0,114 [-0,02 ; +0,26]|0,106 R|+0,008 [-0,13 ; +0,15]|1,01|+1,6 %|
|B|USD/JPY|327|34,9 %|33,0 %|-0,056 [-0,19 ; +0,08]|0,091 R|-0,147 [-0,28 ; -0,01]|0,78|-24,0 %|

Les intervalles tirent des journées entières, car les indices bougent ensemble. Avec autant de lignes, une ou deux peuvent sortir du lot par hasard.

|Risque du compte|Approche A|Approche B|
|---|---|---|
|Drawdown max (latent compris)|26,1 %|40,0 %|
|Pire journée (latent compris)|-1,7 % (2024-08-14)|-3,8 % (2026-06-17)|
|Pire série de pertes consécutives|12|13|
|Date de perte du compte (-10 %)|2024-03-18|2024-06-10|
|Gain moyen / perte moyenne (net)|1,20|1,55|
|Trades perdant plus de 1,05 R en brut (gap)|0, pire -1,0 R|50, pire -3,6 R|
|Levier maximal d'une position|5,8|7,2|
|Sorties : objectif / stop / horaire|10,1 % / 27,7 % / 62,2 %|30,1 % / 56,0 % / 13,9 %|

Le coupe-circuit bloque les nouvelles entrées ; il ne ferme pas les positions ouvertes et ne protège pas d'un gap. L'approche B garde des positions la nuit : elle peut donc perdre bien plus de 1,5 % dans la journée. L'approche A sort surtout à l'heure limite, d'où un rapport gain/perte réel loin des 2 R visés.

Quand plusieurs indices cassent à la même heure, ils sont pris dans l'ordre S&P 500, Nasdaq 100, DAX, Euro Stoxx : le Nasdaq est donc souvent bloqué par le risque déjà ouvert.

### Par année

|Approche|Année|Trades|R moyen net|Résultat net|
|---|---|---|---|---|
|A|2024|759|+0,021|+8,1 %|
|A|2025|817|+0,069|+28,2 %|
|A|2026|795|-0,001|-0,3 %|
|B|2024|518|-0,039|-10,1 %|
|B|2025|572|-0,040|-11,5 %|
|B|2026|602|+0,015|+4,6 %|

## Simulation de challenges

Règles : +10 % (phase 1) ou +5 % (phase 2) avant -10 % au total ou -5 % dans la journée, latent compris, 4 jours de trading au moins, sans limite de temps. Monte Carlo : 1 000 tirages de blocs de 5 jours. Fenêtres glissantes : un départ chaque jour de l'historique.

|Approche|Phase|Méthode|Réussite|Échec -10 %|Échec -5 % jour|Non terminé|Jours moyens*|Trades moyens*|Réussite en 60 jours|
|---|---|---|---|---|---|---|---|---|---|
|A|Phase 1|Monte Carlo|**67,9 %**|32,1 %|0,0 %|0,0 %|85|269|31,0 %|
|A|Phase 1|Fenêtres glissantes|**57,5 %**|39,3 %|0,0 %|3,2 %|63|201|32,5 %|
|A|Phase 2|Monte Carlo|**77,2 %**|22,8 %|0,0 %|0,0 %|39|122|61,7 %|
|A|Phase 2|Fenêtres glissantes|**68,3 %**|29,0 %|0,0 %|2,8 %|30|97|58,7 %|
|B|Phase 1|Monte Carlo|**37,4 %**|62,6 %|0,0 %|0,0 %|92|204|17,5 %|
|B|Phase 1|Fenêtres glissantes|**23,3 %**|72,0 %|0,0 %|4,7 %|48|114|15,6 %|
|B|Phase 2|Monte Carlo|**57,6 %**|42,4 %|0,0 %|0,0 %|39|89|46,1 %|
|B|Phase 2|Fenêtres glissantes|**53,4 %**|43,7 %|0,0 %|2,9 %|31|68|45,7 %|

\* Séances et trades, tentatives réussies seulement.

**Le bon point de comparaison n'est pas 0 %.** Sans limite de temps, un compte sans aucun avantage finit par toucher l'une des deux bornes :

|Approche|Phase|Avec la stratégie|Si le vrai R moyen est à une borne de son intervalle|Témoin sans avantage ni frais|
|---|---|---|---|---|
|A|Phase 1|67,9 %|de 34,9 % à 90,9 %|49,0 %|
|A|Phase 2|77,2 %|de 54,1 % à 93,1 %|63,2 %|
|B|Phase 1|37,4 %|de 11,8 % à 71,4 %|47,3 %|
|B|Phase 2|57,6 %|de 32,7 % à 78,9 %|64,4 %|

- Approche A, les deux phases enchaînées (Monte Carlo) : 52,4 %.
- Approche B, les deux phases enchaînées (Monte Carlo) : 21,5 %.

Les fenêtres glissantes se recouvrent presque entièrement : elles ne valent pas autant de tentatives indépendantes.

## Sensibilité (descriptive, rien n'en est retenu)

|Scénario|Approche|Trades|Win rate net|R net [95 %]|Résultat net|
|---|---|---|---|---|---|
|**Référence** (2 R)|A|2371|47,2 %|+0,030 [-0,02 ; +0,08]|+35,9 %|
|**Référence** (2 R)|B|1692|38,5 %|-0,020 [-0,09 ; +0,05]|-17,0 %|
|Objectif 1,5 R|A|2416|47,9 %|+0,015 [-0,03 ; +0,06]|+18,2 %|
|Objectif 1,5 R|B|1928|42,9 %|-0,043 [-0,10 ; +0,02]|-41,4 %|
|Objectif 2,5 R|A|2348|46,8 %|+0,035 [-0,02 ; +0,09]|+41,6 %|
|Objectif 2,5 R|B|1529|34,3 %|-0,041 [-0,13 ; +0,04]|-31,4 %|
|Sans aucun frais|A|2379|49,7 %|+0,087 [+0,04 ; +0,14]|+103,1 %|
|Sans aucun frais|B|1706|39,1 %|+0,073 [+0,00 ; +0,15]|+61,9 %|
|Frais doublés|A|2316|45,5 %|-0,024 [-0,07 ; +0,03]|-27,7 %|
|Frais doublés|B|1627|37,7 %|-0,117 [-0,19 ; -0,04]|-95,0 %|
|Sans coupe-circuit|A|2814|47,8 %|+0,032 [-0,01 ; +0,08]|+45,0 %|
|Sans coupe-circuit|B|2578|37,3 %|-0,052 [-0,11 ; +0,01]|-67,3 %|

## Contrôle de l'exécution en M15

Mêmes trades, rejoués sur les barres M15 des 60 derniers jours, pour mesurer l'erreur due aux barres d'une heure.

|Approche|Trades comparés|Même issue|R brut moyen en H1|R brut moyen en M15|
|---|---|---|---|---|
|A|188|100,0 %|+0,203|+0,199|
|B|134|100,0 %|+0,307|+0,305|

## Coûts supposés

|Actif|Spread|Commission aller-retour|Glissement par ordre|Portage par nuit|
|---|---|---|---|---|
|S&P 500|0,5|0|0,25|0,02 %|
|Nasdaq 100|1,5|0|1|0,02 %|
|DAX 40|1,5|0|1|0,02 %|
|Euro Stoxx 50|1,5|0|0,5|0,02 %|
|EUR/USD|0,00003|0,00007|0,00002|0,01 %|
|GBP/USD|0,00006|0,00007|0,00003|0,01 %|
|USD/JPY|0,006|0,011|0,003|0,01 %|

En points de cours. **Ce sont des estimations**, à remplacer par les conditions de ta prop firm. L'objectif, ordre limite, est compté sans glissement.

## Limites et biais

- **Période courte** : moins de trois ans. Yahoo ne garde qu'environ 730 séances en H1 : ce test ne pourra pas être refait à l'identique plus tard. La liste des trades est dans `data/prop_firm_trades.csv`.
- **Barres d'une heure** : l'ordre réel des prix dans la barre est inconnu. Le stop est supposé touché en premier, ce qui est un peu pessimiste.
- **Indices au comptant** : la première cotation d'un indice est en partie périmée, et les CFD cotent aussi hors séance. Un stop tenu la nuit sur CFD peut être touché alors que l'indice au comptant est fermé.
- **Aucune actualité** : NFP, CPI et banques centrales ne sont ni évités ni signalés. Or spreads et glissements explosent à ces moments, et certaines prop firms y interdisent de trader.
- **Aucune donnée de carnet** : spreads fixes, alors qu'ils s'élargissent à l'ouverture et la nuit.
- **Règles réelles** : elles varient. [FTMO](https://ftmo.com/en/trading-objectives/) (page lue le 27/12/2026) calcule la limite du jour depuis le solde à minuit, et non depuis la valeur latente comme ici. Il annonce aussi, pour les comptes Swing achetés depuis le 17/12/2026 dans certains pays, 3 % de perte par jour et 6 % d'objectif en phase 2 : plus dur que ce qui est simulé.
- **Monte Carlo** : il suppose que l'avenir ressemble à ces trois ans. Il ne crée aucune information nouvelle.
- **Frais du challenge, règles de cohérence et partage des gains** non comptés.

Résultats simulés, sans garantie pour l'avenir. Relancer : `python3 scripts/prop_firm.py`.
