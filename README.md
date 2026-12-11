# Assistant d'analyse des émissions de CO₂

Assistant conversationnel qui répond en langage naturel à des questions sur les émissions de CO₂ des pays du monde (1950-2025), en s'appuyant sur un serveur MCP, un agent ReAct (LangGraph + llama3.2) et des graphiques Plotly dans une interface Streamlit.

**Auteure :** Selma Lalou — M2 Ingénierie en Intelligence Artificielle, Université Paris 8
**Cours :** Advanced Programming Tools for AI — Mini-projet Agentic DataViz

---

## 1. Jeu de données

| | |
|---|---|
| **Nom** | CO2 and Greenhouse Gas Emissions — Our World in Data |
| **Source** | https://github.com/owid/co2-data (fichier `owid-co2-data.csv`) |
| **Date de récupération** | 11/12/2026 |
| **Licence** | CC BY 4.0 |
| **Taille brute** | 56 269 lignes × 79 colonnes, 1750-2025, 259 entités (pays et agrégats) |
| **Taille après nettoyage** | 15 825 lignes × 12 colonnes, 220 pays, 1950-2025 (`data/co2_clean.csv`) |
| **Colonnes principales** | `pays`, `annee`, `population`, `co2` (Mt), `co2_per_capita` (t/hab), `share_global_co2` (%), `coal_co2`, `oil_co2`, `gas_co2`, `cement_co2` |
| **Données personnelles** | Aucune (données agrégées par pays) |

Détail des colonnes et des limites : [`data/SOURCE.md`](data/SOURCE.md).
Nettoyage (suppression des agrégats « World », « Europe »…, période ≥ 1950, lignes sans `co2`) : section 4 du notebook.

## 2. Questions auxquelles le projet répond

**Utilisateur visé :** un·e journaliste ou chargé·e de mission climat qui doit comparer rapidement des pays sans écrire de SQL.

1. Quels pays émettent le plus de CO₂ sur une année donnée ?
2. Comment les émissions de la France ont-elles évolué depuis 1950, comparées à d'autres pays ?
3. D'où viennent les émissions d'un pays (charbon, pétrole, gaz, ciment), et qui émet le plus par habitant ?

## 3. Architecture

![Architecture](assets/architecture.png)

| Fichier | Rôle |
|---|---|
| `mcp_co2_server.py` | Serveur MCP (FastMCP, transport stdio) avec 5 tools qui interrogent le CSV via DuckDB : `chercher_pays`, `top_emetteurs`, `evolution_pays`, `repartition_sources`, `comparer_pays`. Chaque tool retourne une `str` ; les requêtes SQL utilisent des paramètres liés (`?`). |
| `viz.py` | Tool local `make_dashboard` (`@tool` LangChain) : dashboard Plotly de 4 graphiques enregistré dans `assets/dashboard.html`. |
| `agent.py` | Agent ReAct (`create_react_agent`) connecté au serveur via `MultiServerMCPClient` (lancé avec `sys.executable`), system prompt, mémoire `MemorySaver`, garde-fou anti-hallucination, fonction `run_agent(question, thread_id)`. |
| `app.py` | Interface Streamlit : chat avec historique, dashboard, onglet « Vue d'ensemble » (3 graphiques), état des services et messages d'erreur. |
| `notebooks/01_exploration.ipynb` | Exploration, nettoyage, tests des tools, de l'agent et du dashboard, limites, conclusion. |

**Garde-fou anti-hallucination :** chaque nombre présent dans la réponse du LLM est comparé aux résultats des tools. Si un chiffre n'y figure pas, la réponse est remplacée par les résultats exacts des tools (voir section 9 du notebook).

**Filtre hors sujet :** avant l'agent, un appel LLM court classe la question (OUI / NON : concerne-t-elle les émissions de CO2 ?). Une question hors sujet (« Quelle est la capitale de l'Italie ? ») est refusée sans appeler de tool. Ce filtre a été ajouté car le modèle 3B ignorait la règle correspondante du system prompt.

## 4. Installation

Prérequis : Python 3.11, [Ollama](https://ollama.com) installé.

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/Mac : source .venv/bin/activate)
pip install -r requirements.txt
ollama pull llama3.2
```

Données : le fichier brut est fourni dans `data/`. Pour le re-télécharger : `python data/download.py`.
Le fichier nettoyé `data/co2_clean.csv` est produit par la section 4 du notebook.

## 5. Lancement

```bash
python -m streamlit run app.py
```

Ollama doit être lancé (application Ollama ou `ollama serve`). L'interface s'ouvre sur http://localhost:8501.

## 6. Exemples de questions testées

Réponses obtenues avec llama3.2 (section 7 du notebook) :

**Question simple (1 tool : `top_emetteurs`)**
> *Quels sont les 5 pays qui émettent le plus de CO2 en 2024 ?*
>
> 1. Chine : 12 401,11 millions de tonnes
> 2. États-Unis : 4 911,72 millions de tonnes
> 3. Inde : 3 175,55 millions de tonnes
> 4. Russie : 1 788,47 millions de tonnes
> 5. Japon : 969,62 millions de tonnes

**Question multi-tools (`comparer_pays` → `make_dashboard`)**
> *Compare la France et l'Allemagne en 2024 et montre-moi un dashboard.*
>
> France : 261,3 millions de tonnes — Allemagne : 573,9 millions de tonnes.
> Par habitant : France 3,93 t/hab — Allemagne 6,79 t/hab.
> Part du total mondial : France 0,68 % — Allemagne 1,49 %.
> *(+ dashboard de 4 graphiques)*

**Question de suivi (mémoire, `repartition_sources`)**
> *Et d'où viennent les émissions du premier de ces deux pays ?*
>
> Charbon : 18,2 Mt (7,0 %) — Pétrole : 170,0 Mt (65,0 %) — Gaz : 62,3 Mt (23,8 %) — Ciment : 5,3 Mt (2,0 %)

## 7. Limites connues

- **Modèle de petite taille (llama3.2, 3B)** : il peut inventer un rang ou des chiffres, ou mal lire un format de nombre. Les cas observés et leurs corrections sont documentés dans la section 9 du notebook. Le garde-fou bloque les chiffres absents des données, mais ne détecte pas un rang inventé (« 4e pays »).
- **Noms de pays en anglais** dans les données : l'agent doit appeler `chercher_pays` si l'utilisateur écrit en français.
- **Données** : émissions territoriales (hors importations) ; les années les plus récentes sont des estimations ; le détail par énergie manque pour certains petits pays.
- **Performances** : la première question peut prendre jusqu'à une minute (chargement du modèle par Ollama) ; un nouveau processus serveur MCP est lancé à chaque question.
- **Windows + Jupyter** : les logs du serveur MCP sont redirigés vers `mcp_server.log` (correctif d'une erreur `UnsupportedOperation: fileno`).
- **Filtre hors sujet** : il ajoute un appel LLM par question (1 à 2 s) ; en cas de doute il laisse passer la question, donc une question ambiguë peut atteindre l'agent.