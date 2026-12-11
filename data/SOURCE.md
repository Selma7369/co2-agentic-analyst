# Source des données

## Jeu de données
**CO2 and Greenhouse Gas Emissions** — Our World in Data (OWID)

- **URL :** https://github.com/owid/co2-data
- **Fichier :** `owid-co2-data.csv` (lien direct : https://raw.githubusercontent.com/owid/co2-data/master/owid-co2-data.csv)
- **Date de récupération :** 11/12/2026
- **Licence :** CC BY 4.0 (réutilisation libre en citant Our World in Data)
- **Récupération :** `python data/download.py` (le script télécharge le fichier une seule fois dans `data/`)

## Taille et couverture
- Fichier brut : 56 269 lignes × 79 colonnes, de 1750 à 2025, 259 entités (pays et agrégats)
- Fichier nettoyé `co2_clean.csv` : 15 825 lignes × 12 colonnes, 220 pays, de 1950 à 2025
- Une ligne correspond à un **pays** pour une **année**. Les données sont agrégées : aucune donnée personnelle.

## Colonnes utilisées (fichier nettoyé)

| Colonne | Description | Unité |
|---|---|---|
| `pays` | Nom du pays (en anglais) | — |
| `iso_code` | Code ISO à 3 lettres | — |
| `annee` | Année | — |
| `population` | Population | habitants |
| `gdp` | PIB (dollars internationaux de 2011) | $ |
| `co2` | Émissions annuelles de CO₂ (hors changement d'usage des sols) | millions de tonnes |
| `co2_per_capita` | Émissions par habitant | tonnes / habitant |
| `share_global_co2` | Part des émissions mondiales | % |
| `coal_co2` | Émissions dues au charbon | millions de tonnes |
| `oil_co2` | Émissions dues au pétrole | millions de tonnes |
| `gas_co2` | Émissions dues au gaz | millions de tonnes |
| `cement_co2` | Émissions dues au ciment | millions de tonnes |

## Limites connues
- Le fichier brut mélange les pays et des agrégats (World, Europe, High-income countries…). Ces agrégats sont supprimés au nettoyage (`iso_code` vide).
- Avant 1950, environ la moitié des valeurs de `co2` manquent. Le projet se limite donc à la période 1950-2025.
- Le détail par énergie (`gas_co2`, `coal_co2`) manque souvent pour les petits pays et le PIB pour les années récentes.
- Ce sont des émissions **territoriales** : les émissions liées aux biens importés ne sont pas comptées.
- Les dernières années sont des estimations qui peuvent être révisées.
