# Carte Desirable Cities

**Ouvrir** : double-cliquer sur `start.bat` (ou sur `web/index.html`). Ni serveur ni internet.

## Changer les données

1. Remplacer dans `data/raw/` : `communes_carte.json` (totaux et croisements) et
   `mots_communes.csv` (mots). Colonnes : `data/raw/LISEZMOI.txt`.
   Le plus simple, depuis la racine du projet : `python src/update_carte.py` fait les étapes 1 et 2.
2. Lancer `python build_data.py`. Il s'arrête si les mots ne redonnent pas les totaux.
3. Recharger la page.

Données actuelles : version finale sans les sections « Climat », et sans les phrases types les plus
courantes : textes généraux copiés d'un article à l'autre, phrases négatives (« hors unité urbaine ») et phrases
administratives (logements, trajet au travail, taxe foncière, bassin, catastrophe naturelle…). Elles sont retirées par
`src/standard_sentences.py` ; liste : `schema/standard_sentences.csv`, relecture : `docs/phrases_types.csv` (phrases) et
`docs/revue_mots.csv` (mots, avant le retrait des phrases administratives).

## Ce que montre la carte

- **Navigation** : la France est divisée par département, ou par région avec le bouton au-dessus de la carte.
  Puis département, commune (clic sur la carte ou le classement).
- **Recherche** : un lieu (région, département, commune) ou un mot-clé codé. Un mot colore toute
  la carte ; on peut aussi cliquer sur un mot des listes. Accents et tirets facultatifs.
- **Accueil** : objectif, méthode, familles, mots-clés et limites ; un clic sur l'aperçu ouvre la carte
  (`index.html#map` l'ouvre directement). Textes dans `web/index.html`,
  définitions des familles dans `web/app.js` (`MEANING`) ; les mots et les nombres viennent des données.
- **Overlay colours** : superpose plusieurs familles, comme les panneaux transparents du logo (50 % d'opacité au
  maximum, même ordre d'arrière en avant). Chaque famille a sa propre échelle : une couleur forte veut dire
  « beaucoup pour cette famille », pas « plus que les autres ». Les panneaux de devant ressortent un peu plus.
- **Total** : somme des mots codés. Il suit le nombre de communes et la longueur des articles.
- **Links** : nombre de phrases qui relient un environnement et une réponse (`NxE` à `BxR`).
  Une phrase peut compter dans plusieurs cases : ne pas les additionner.
- **Natural** : sans les sections « Climat », mais d'autres paragraphes types restent ; la page le signale.
- **Per 100 sentences** : 100 × mots codés / phrases, sur tout le territoire choisi.
- **Gap to French average** : écart de ce taux à celui de toutes les communes affichées.
  Couleur de la famille : au-dessus. Gris : en dessous. L'échelle s'arrête à ±100 %.
- **Couleurs** : si un lieu dépasse beaucoup les autres, l'échelle s'arrête au 95e centile (« ≥ » dans la légende).
- **Commune size** : filtre toute la page, moyenne française comprise.
- **Typical words** : mots vus au moins 3 fois et 1,2 fois plus que ne le prévoit le taux français.
- **Communes sous 20 phrases** : hachurées pour les taux et les écarts (`SHORT` dans `web/app.js`).
- **Save SVG / PNG** : la carte affichée, sur fond blanc, avec titre, légende et sources.

## Fichiers

- `build_data.py` : prépare `web/data/`
- `web/` : la page
- `data/geo/` : contours 2026 (Etalab, IGN Admin Express), simplifiés à 1 000 m
