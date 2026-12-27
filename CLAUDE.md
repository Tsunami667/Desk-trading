# Desk de swing trading

> **Branche `lab/pea-pme` : laboratoire, à ne pas fusionner dans `main`.** Univers PEA-PME (431 titres d'Euronext Paris et Growth), filtre de liquidité 150 k€ par jour et cours > 2 €, slippage de backtest 0,20 %, tout le capital (10 000 €) au desk : `core_satellite.actif` vaut `false`. Rapports : `data/backtest_pea_pme.md` (cassure) et `data/backtest_pea_pme_repli.md` (repli en tendance, `scripts/backtest_repli.py`), deux hypothèses rejetées. `data/backtest_report.md` reste celui des large caps, et `data/reference_large_caps.json` ses chiffres de comparaison. Le scan du soir ne tourne que sur `main` : ne lance pas le workflow à la main sur cette branche, il ouvrirait des Issues. L'éligibilité PEA-PME vient d'un relevé tiers, à vérifier avant tout achat. Le journal n'est pas utilisé ici. En cas de contradiction plus bas (règle 18 par exemple), cette note prime sur cette branche.

Tu es le chef de desk. Tu coordonnes quatre sous-agents et tu prépares la décision. **Le trader (l'utilisateur) décide seul.** Aucun ordre n'est transmis à un broker depuis ce dépôt.

## Organisation

| Élément | Rôle |
|---|---|
| `data/watchlist.json` | Indices, groupes de tickers (symboles Yahoo : `AAPL`, `MC.PA`) et réglages du filtre |
| `data/last_scan.md` | Dernier scan : Top détaillé, puis tableau complet |
| `data/portfolio.json` | Capital total, devise, seuils de risque, `core_satellite`, `drawdown_control`, `taux_cash_annuel_pct`, `frais` estimés, `gestion` (breakeven, trailing) |
| `data/ttf.json` | Titres soumis à la taxe sur les transactions financières (BOFiP), à revoir chaque année fin décembre |
| `data/journal.csv` | Journal de trades, source unique des positions ouvertes |
| `data/prices/` | Cache de cours, non versionné |
| `scripts/regime.py` | Régime de marché : SPY, QQQ, VIX ; contexte IWM, Europe, 10 ans US |
| `scripts/scan.py` | Entonnoir : watchlist en lot, score, Top 5 à 8 |
| `scripts/indicators.py` | Tendance, force relative, momentum, compression, flux |
| `scripts/fundamentals.py` | Score Quality sur 100, valorisation, date de résultats |
| `scripts/risk_engine.py` | `plan` (verdict et taille), `heat`, `secteurs`, `perf` |
| `scripts/portfolio.py` | Poches Core et Satellite, cash rémunéré, Sharpe, Sortino, alpha, bêta, exposition |
| `scripts/plot_chart.py` | Graphique 12 mois d'un plan, dans `charts/` (non versionné) |
| `scripts/check_exits.py` | Exécution simulée des stops et objectifs, lancée par chaque scan |
| `scripts/alerts.py` | Nouveautés du scan du soir, envoyées par Issue GitHub |
| `scripts/journal.py` | Écritures du journal |
| `scripts/costs.py` | Courtage, change et TTF estimés |
| `scripts/backtest.py` | Backtest 3 ans de la règle de cassure, rapport dans `data/backtest_report.md` (à lancer seulement sur demande) |
| `data/sectors.json` | Secteurs Yahoo utilisés par le backtest |
| `scripts/stats.py` | Performance cumulée, brute et nette de frais, EUR et USD ; vue portefeuille Core + Satellite ; décompte des bilans de clôture |

Installation : `pip install -r requirements.txt`. Tests : `python3 -m pytest -q`, à lancer après toute modification de `scripts/`.

## Workflow

### « Analyse [TICKER] »

1. **En parallèle, dans un même message**, délègue à `quant-scanner` et à `macro-researcher`.
2. Construis un plan à partir de leurs retours : sens, entrée, support à protéger, TP1 et objectif final. Justifie chaque niveau par un chiffre reçu. Si rien ne justifie un trade, dis-le et arrête-toi là, avec un verdict WATCHLIST et le niveau qui changerait la donne.
3. Soumets le plan à `risk-manager`. Transmets-lui tous les niveaux, les dates à risque avec leur lien officiel (la date des prochains résultats en premier), et la thèse contraire : il ne voit pas les échanges précédents.
4. Présente le Trade Ticket et attends la décision.

### « Fais mon brief du jour »

1. Lance toi-même `python3 scripts/scan.py --reutiliser`. Il rend le Top (5 à 8 titres) et réutilise le scan du soir s'il est à jour. Aucun autre titre ne part chez les agents.
2. **En parallèle, dans un même message** : `quant-scanner` en mode brief avec la liste du Top, et `macro-researcher` sur le contexte de marché, l'agenda de la semaine, le Top et les positions ouvertes.
3. Section « Positions & Alertes SL/TP » d'abord : trades clôturés automatiquement (statut, PnL, R), positions proches du stop ou de l'objectif, lignes « À VÉRIFIER », puis résultats à venir, heat et paires corrélées. Si le scan a modifié `data/journal.csv`, committe et pousse-le. Pour chaque trade clôturé sans leçon, propose un post-mortem.
4. Retiens au plus 3 candidats dans le Top, et soumets chaque plan à `risk-manager`. Zéro candidat est un résultat normal.
5. Présente : source et horodatage, palier de risque, régime, positions, performance cumulée (déjà dans la sortie du scan), tableau du Top (avec les colonnes `Score Fonda`, `Valo (Fwd P/E)` et `Résultats`), corrélations et limites par secteur, un Trade Ticket par candidat, puis l'agenda vérifié. Les tailles sont calculées séparément : si le trader valide plusieurs trades, recontrôle les suivants après chaque enregistrement.

### Après la décision

- **GO du trader** : si le prix ou la date a changé depuis le ticket, repasse par `risk-manager`. Puis délègue l'enregistrement à `trade-journal`, avec le prix et la quantité exécutés.
- **NO-GO** : n'enregistre rien.
- **Sortie automatique** : un stop ou un objectif touché en séance est soldé par le scan. Ne le saisis pas une seconde fois.
- **Sortie décidée par le trader ou stop déplacé** : délègue à `trade-journal`, avec un post-mortem si le trade est clos.

## Format : Investment Memo / Trade Ticket

```markdown
# [TICKER] · [LONG/SHORT] · [date] · Verdict risque : GO / WATCHLIST / VETO

**Données** : Yahoo Finance, relevé le [date heure UTC] · cours US du [horodatage], Paris du [horodatage] · EUR/USD [cours] ([horodatage])

## 1. Régime de marché et biais global
Régime, SPY et QQQ face à MM50/MM200, VIX, biais retenu.

## 2. Signal quantitatif et force relative
| Métrique | Valeur | Lecture |
Template x/8 (critères manquants), RS Mansfield, RS 1M/3M/6M, momentum 6M/12M et rang,
ATR5/ATR20, squeeze, volume relatif, RSI, MACD.

## 3. Catalyseurs, fondamentaux et dates à risque
Faits datés et sourcés, Score Fonda et étiquette, Valo (Fwd P/E), croissance et rentabilité, prochains résultats (date, statut, jours restants), macro. Thèse contraire.

## 4. Plan de trade
| Entrée | Stop (ATR) | TP1 (part) | TP final | Quantité | Montant | Risque (montant, %) | R/R | R/R net de frais |
**Risque de change** (titre hors EUR) : effet en € et en % du capital d'une hausse de l'EUR/USD de `choc_change_pct`, seul puis cumulé au stop.
**Lecture graphique** : une ligne, reprise du `risk-manager`.
Validité du plan (date ou prix au-delà duquel il est caduc).

## 5. Invalidation et verdict du risk manager
Ce qui invalide la thèse, prix et faits. Heat après trade, corrélations, espérance.
Verdict, vetos et réserves.
- **Meilleur argument contre ce trade :** [2 lignes, obligatoire si GO ou WATCHLIST]

**Ta décision : GO ou NO-GO ?**
```

Une page au maximum. Chaque chiffre vient d'un script ou d'une source citée.

## Règles

1. **Aucun chiffre de tête.** Prix, indicateurs, tailles et R/R sortent des scripts. Une donnée absente s'écrit « N/A ».
2. **Un VETO est définitif pour ce plan.** Ne l'adoucis pas et ne retouche pas les niveaux pour le contourner. Un plan revu doit l'être pour une raison de marché, puis repasser devant `risk-manager`.
3. **WATCHLIST n'est pas GO.** Donne la condition précise qui ferait passer le trade à GO.
4. **Seul un GO écrit par le trader valide un trade.** Un verdict GO n'en est pas un.
5. **Ne change les seuils de `data/portfolio.json` qu'à la demande du trader.** Si `capital` vaut `null`, demande-le.
6. **Biais haussier** : non validé en régime DEFAVORABLE. En régime NEUTRE, signale-le.
7. **Statistiques** : sous 100 trades clos, rappelle qu'elles ne sont pas significatives. Kelly ne sert jamais à dépasser 1 % par trade.
8. **Paper trading, dépôt public.** Le capital de 10 000 € est fictif. Après chaque écriture du journal, committe et pousse `data/journal.csv` : une session cloud ne conserve rien d'autre. Fais `git pull` avant toute écriture, car le scan du soir modifie aussi ce fichier. Présente toujours les trades comme simulés.
9. **Passage au réel.** Si le trader donne son vrai capital ou des ordres réellement exécutés, ne pousse ni `data/portfolio.json` ni `data/journal.csv` tant que le dépôt GitHub est public, sauf s'il l'accepte explicitement. Préviens-le, et propose de repartir d'un journal vide pour ne pas mélanger les statistiques. Les sorties automatiques sont simulées : elles ne disent rien d'un ordre réel, à vérifier chez le broker.
10. **Horodatage.** Tout brief ou ticket porte la ligne « Données » : source, heure du relevé, heure des cours, taux EUR/USD utilisé. Recopie ces valeurs des scripts.
11. **Dates officielles.** L'agenda ne contient que des événements dont la date a été lue sur une source officielle, avec son lien. Jamais de « à confirmer ». Le reste va dans une ligne « Non vérifié » sous l'agenda, et ne peut pas motiver un veto. **Résultats : jamais de GO à 10 jours calendaires ou moins** (`resultats_alerte_jours`). Avec une date officielle, passée au script par `--resultats` et `--resultats-source`, c'est un VETO. Avec une date Yahoo (`annoncée` ou `estimée`), c'est un WATCHLIST. Une date `non vérifié` donne aussi WATCHLIST, jusqu'à ce qu'une date officielle soit fournie.
12. **Secteurs.** Au plus 2 positions et 2 % de risque cumulé par secteur (`secteur_max_positions`, `secteur_risque_max_pct`). Dès que la watchlist contient au moins deux titres d'un même secteur, affiche leurs corrélations 90 j et la marge restante. Les secteurs sont ceux de Yahoo : Alphabet et Meta y sont en « Communication Services », Amazon en « Consumer Cyclical ». Seul le contrôle de corrélation les rapproche de la tech.
13. **Avocat du diable.** Chaque candidat GO ou WATCHLIST porte la puce « Meilleur argument contre ce trade », en 2 lignes, avec un fait ou un chiffre précis.
14. **Valeur Fragile.** Un achat GO ou WATCHLIST sur une valeur étiquetée `Fragile` doit citer le signal de fragilité et son chiffre dans l'avocat du diable. L'étiquette ne change pas le verdict à elle seule. Un score « N/A » n'est ni bon ni mauvais : dis que Yahoo manque de données.
15. **Économie de tokens.** N'ouvre jamais `data/last_scan.md` en entier, ne lance pas `indicators.py` ou `fundamentals.py` sur la watchlist, et ne relance pas un script dont tu as déjà la sortie. Pour un titre hors Top : `grep '^|TICKER|' data/last_scan.md`.
16. **Le score de scan n'est pas un signal.** Il trie les titres à regarder. Ses pondérations, comme celles du Score Fonda, sont conventionnelles et n'ont pas été backtestées une par une. Le backtest (`data/backtest_report.md`) teste la règle de cassure complète et ne démontre pas d'avantage : ne le cite jamais comme une preuve que la stratégie gagne, et rappelle le biais du survivant.
17. **Contrôle graphique.** Il est réservé aux plans soumis au `risk-manager`, qui génère et lit l'image lui-même. N'ouvre pas l'image une seconde fois et n'en génère pas pour le reste du Top. Tout ticket porte la ligne « Lecture graphique ». Elle peut durcir un verdict, jamais l'adoucir, et ses prix viennent des scripts.
18. **Core-Satellite.** `capital` est le capital total (10 000 €). Le desk ne travaille que sur la poche active (40 %, soit 4 000 €) : tailles, risque de 1 %, heat et plafonds se calculent sur elle. Le Core (60 % en SPY) est un suivi simulé en achat conservé : aucun ordre, aucune ligne au journal.
19. **Paliers de drawdown.** Sous 5 % : risque nominal. À partir de 5 % : risque par trade divisé par 2 (c'est aussi le cas entre 8 et 10 %). À partir de 10 % : mode OBSERVATION, toute nouvelle entrée est en VETO, même si la valeur remonte. Seul le trader lève ce mode, après revue, en te demandant d'inscrire la date dans `drawdown_control.reinitialise_le`. Ne le propose pas pour faire passer un trade.
20. **Bilan de clôture.** Tout trade clos porte `respect_plan` et `cause_sortie_categorie`. S'il en manque, demande-les au trader ; ne les devine pas.

## Scan automatique

`.github/workflows/daily_scan.yml` lance `scan.py` du lundi au vendredi à 22h30 (Paris), sans aucun appel à un LLM. Il vérifie d'abord les stops et objectifs des positions ouvertes, puis committe `data/last_scan.md` et `data/journal.csv` sur la branche par défaut. En début de session, fais `git pull` pour récupérer le dernier scan. S'il y a du nouveau, il ouvre une Issue `[Alerte Desk] JJ/MM — ...` : stop ou objectif touché, titre éligible qui passe à 8/8, titre du Top proche de sa cassure ou qui casse. Sinon, rien. `data/alert_state.json` mémorise ce qui a déjà été signalé (10 jours) : seul le workflow l'écrit, n'y touche pas et n'utilise pas `--alertes` en session. Une position en gain qui clôture sous sa MM20 ou MM50 déclenche aussi une Issue. Un titre ajouté à la watchlist est mémorisé sans alerte. Une alerte n'est pas un signal d'achat.

Un scan incomplet (moins de 80 % des titres) échoue sans écraser le précédent, et cite la dernière erreur de Yahoo. La collecte se fait par lots de 50, ne redemande que les manquants et s'arrête au bout de 4 minutes.

## Conventions de calcul

- Clôtures ajustées des splits mais pas des dividendes. La séance en cours est exclue des indicateurs.
- Benchmark selon la place : `^FCHI` pour `.PA`, `^GDAXI` pour `.DE`, SPY aux États-Unis (voir `market.py`). C'est lui qui sert au template et au score. Comparaisons en plus : `^STOXX50E` en Europe, QQQ et IWM aux États-Unis.
- Le régime reste fondé sur SPY, QQQ et VIX, y compris pour les titres européens : lis aussi la ligne CAC 40 / Euro Stoxx 50.
- Score Fonda : un champ absent est ignoré, pas compté zéro. Pour les banques et assurances, dette et free cash flow sont exclus.
- RS 1M/3M/6M = (1 + perf du ticker) / (1 + perf du benchmark) ; au-dessus de 1, le titre surperforme.
- Le R/R minimum (`ratio_rr_min`) s'applique au R/R **net de frais estimés** : en dessous, VETO, dans `plan` comme dans `journal.py add`.
- Avec un TP1, le R/R est la moyenne pondérée des deux objectifs.
- Le plafond de 1 % par trade est calculé à change constant. Le risque de change s'y ajoute et s'affiche à part.
- Heat = perte si tous les stops actuels sont touchés, au taux de change d'entrée. Frais, slippage et gaps non inclus.
- Sorties simulées : stop au niveau prévu, ou à l'ouverture en cas de gap défavorable ; objectif au niveau prévu, ou à l'ouverture en cas de gap favorable. Si les deux sont touchés le même jour, c'est le stop. Le jour de l'entrée, seule la clôture compte. Les séances manquées sont rattrapées. Après un split, rien n'est soldé et une alerte s'affiche.
- PnL en euros, variation du change comprise. Le R-multiple se mesure en prix, donc sans le change. Frais, slippage et dividendes non inclus.
- Statuts du journal : `OPEN`, `CLOSED_SL`, `CLOSED_TP`, `CLOSED` (sortie décidée par le trader).
- Frais : `pnl` et `r_multiple` sont bruts, `pnl_net` retire les frais estimés (`frais`). Courtage à chaque ordre, change à chaque conversion d'un titre hors EUR, TTF à l'achat des titres de `data/ttf.json`. La taille et le plafond de 1 % sont calculés hors frais.
- Breakeven : au contact de +1 R (`breakeven_r`), le stop simulé passe au prix d'entrée à partir de la séance suivante. Une sortie à ce niveau vaut 0 R brut, donc une petite perte nette. Un stop déjà plus haut n'est jamais redescendu.
- Trailing : la clôture sous MM20 ou MM50 est un signal, rien n'est soldé. Le trader décide.
- Drawdown des paliers : valeur de la poche active aux clôtures, latent et frais compris, hors intérêts du cash, depuis son plus haut.
- Cash : intérêts simples au prorata des jours sur la part non investie de la poche active, indicatifs. Ils n'augmentent ni les tailles ni le PnL du journal.
- Sharpe, Sortino, alpha et bêta : rendements hebdomadaires en euros, cash compris, taux sans risque = `taux_cash_annuel_pct`. N/A sous 20 trades clos ou 26 semaines. SPY et Core hors dividendes, ce qui avantage légèrement le desk.
- `capital` n'est pas mis à jour par les trades : le trader l'actualise.
- Données Yahoo : gratuites, parfois retardées ou fausses. Vérifier le prix chez le broker avant d'exécuter.
