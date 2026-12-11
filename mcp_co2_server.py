"""Serveur MCP « CO2 » : expose les émissions de CO2 par pays (Our World in Data).

Lancement manuel (test) : python mcp_co2_server.py
Transport : stdio (le client LangGraph lance ce fichier comme sous-processus).

Règles respectées :
- chaque tool retourne une str (jamais un DataFrame) ;
- les valeurs venant du LLM passent par des paramètres liés (?) DuckDB, jamais par une f-string ;
- les chemins sont relatifs à ce fichier ;
- une erreur renvoie un message lisible au lieu de faire planter le serveur.
"""
import os

import duckdb
from mcp.server.fastmcp import FastMCP

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(BASE_DIR, "data", "co2_clean.csv")

mcp = FastMCP("CO2Server")

# Connexion DuckDB en mémoire + vue sur le CSV nettoyé (créée une seule fois).
# Le chemin est une constante du programme, pas une entrée utilisateur.
con = duckdb.connect()
con.execute(f"CREATE VIEW co2 AS SELECT * FROM read_csv_auto('{CSV_PATH.replace(os.sep, '/')}')")

ANNEE_MIN, ANNEE_MAX = con.execute("SELECT MIN(annee), MAX(annee) FROM co2").fetchone()


def _pays_existe(pays: str) -> str | None:
    """Retourne le nom exact du pays (insensible à la casse) ou None."""
    row = con.execute(
        "SELECT DISTINCT pays FROM co2 WHERE lower(pays) = lower(?)", [pays.strip()]
    ).fetchone()
    return row[0] if row else None


def _pays_introuvable(pays: str) -> str:
    return (
        f"Pays « {pays} » introuvable. Les noms sont en anglais (ex. France, China, "
        f"United States, Germany). Utilise le tool chercher_pays pour trouver le nom exact."
    )


@mcp.tool()
def chercher_pays(recherche: str) -> str:
    """Cherche le nom exact d'un pays dans le jeu de données (noms en anglais).
    À utiliser AVANT les autres tools si tu n'es pas sûr de l'orthographe.
    Exemple : recherche="united" -> United States, United Kingdom, United Arab Emirates."""
    try:
        rows = con.execute(
            "SELECT DISTINCT pays FROM co2 WHERE pays ILIKE ? ORDER BY pays LIMIT 15",
            [f"%{recherche.strip()}%"],
        ).fetchall()
        if not rows:
            return f"Aucun pays ne contient « {recherche} »."
        return "Pays trouvés : " + ", ".join(r[0] for r in rows)
    except Exception as e:
        return f"Erreur dans chercher_pays : {e}"


@mcp.tool()
def top_emetteurs(annee: int, n: int = 10, par_habitant: bool = False) -> str:
    """Classement des N pays qui émettent le plus de CO2 pour une année donnée.
    par_habitant=False : émissions totales (millions de tonnes).
    par_habitant=True : tonnes de CO2 par habitant (seulement les pays de plus d'1 million d'habitants)."""
    try:
        if not (ANNEE_MIN <= annee <= ANNEE_MAX):
            return f"Année {annee} hors période. Données disponibles de {ANNEE_MIN} à {ANNEE_MAX}."
        n = max(1, min(int(n), 30))
        # Le choix de la colonne se fait par une liste blanche, jamais à partir du texte du LLM
        if par_habitant:
            sql = """SELECT pays, co2_per_capita AS valeur FROM co2
                     WHERE annee = ? AND population > 1000000 AND co2_per_capita IS NOT NULL
                     ORDER BY valeur DESC LIMIT ?"""
            unite = "t CO2 / habitant"
        else:
            sql = """SELECT pays, co2 AS valeur FROM co2
                     WHERE annee = ? ORDER BY valeur DESC LIMIT ?"""
            unite = "Mt CO2"
        rows = con.execute(sql, [annee, n]).fetchall()
        titre = "par habitant" if par_habitant else "en émissions totales"
        lignes = [f"{i}. {p} : {v:.2f} {unite}" for i, (p, v) in enumerate(rows, 1)]
        return f"Top {n} des émetteurs de CO2 {titre} en {annee} :\n" + "\n".join(lignes)
    except Exception as e:
        return f"Erreur dans top_emetteurs : {e}"


@mcp.tool()
def evolution_pays(pays: str, annee_debut: int = 1950, annee_fin: int = 2025, pas: int = 5) -> str:
    """Évolution des émissions de CO2 d'un pays entre deux années (en millions de tonnes),
    avec une valeur tous les `pas` ans, le pic et la variation totale en %."""
    try:
        nom = _pays_existe(pays)
        if nom is None:
            return _pays_introuvable(pays)
        pas = max(1, int(pas))
        rows = con.execute(
            """SELECT annee, co2, co2_per_capita FROM co2
               WHERE pays = ? AND annee BETWEEN ? AND ? ORDER BY annee""",
            [nom, annee_debut, annee_fin],
        ).fetchall()
        if not rows:
            return f"Pas de données pour {nom} entre {annee_debut} et {annee_fin}."
        debut, fin = rows[0], rows[-1]
        pic = max(rows, key=lambda r: r[1])
        variation = (fin[1] - debut[1]) / debut[1] * 100 if debut[1] else float("nan")
        echantillon = [r for r in rows if (r[0] - debut[0]) % pas == 0 or r is fin]
        lignes = [f"  {a} : {c:.1f} Mt ({h:.2f} t/hab)" for a, c, h in echantillon]
        return (
            f"Émissions de CO2 de {nom} de {debut[0]} à {fin[0]} :\n" + "\n".join(lignes)
            + f"\nPic : {pic[1]:.1f} Mt en {pic[0]}."
            + f"\nVariation {debut[0]} → {fin[0]} : {variation:+.1f} %."
        )
    except Exception as e:
        return f"Erreur dans evolution_pays : {e}"


@mcp.tool()
def repartition_sources(pays: str, annee: int) -> str:
    """Répartition des émissions de CO2 d'un pays par source (charbon, pétrole, gaz, ciment)
    pour une année, en millions de tonnes et en pourcentage."""
    try:
        nom = _pays_existe(pays)
        if nom is None:
            return _pays_introuvable(pays)
        row = con.execute(
            """SELECT co2, coal_co2, oil_co2, gas_co2, cement_co2 FROM co2
               WHERE pays = ? AND annee = ?""",
            [nom, annee],
        ).fetchone()
        if row is None:
            return f"Pas de données pour {nom} en {annee}."
        total = row[0]
        noms = ["Charbon", "Pétrole", "Gaz", "Ciment"]
        lignes = []
        for source, val in zip(noms, row[1:]):
            if val is None:
                lignes.append(f"  {source} : donnée manquante")
            else:
                lignes.append(f"  {source} : {val:.1f} Mt ({val / total * 100:.1f} %)")
        return f"Sources des émissions de {nom} en {annee} (total {total:.1f} Mt) :\n" + "\n".join(lignes)
    except Exception as e:
        return f"Erreur dans repartition_sources : {e}"


@mcp.tool()
def comparer_pays(pays_liste: str, annee: int) -> str:
    """Compare plusieurs pays pour une année : émissions totales, par habitant et part mondiale.
    pays_liste : noms séparés par des virgules, ex. "France, Germany, China"."""
    try:
        lignes, inconnus = [], []
        for p in [x.strip() for x in pays_liste.split(",") if x.strip()]:
            nom = _pays_existe(p)
            if nom is None:
                inconnus.append(p)
                continue
            row = con.execute(
                "SELECT co2, co2_per_capita, share_global_co2 FROM co2 WHERE pays = ? AND annee = ?",
                [nom, annee],
            ).fetchone()
            if row is None:
                lignes.append(f"  {nom} : pas de données en {annee}")
            else:
                c, h, s = row
                lignes.append(f"  {nom} : {c:.1f} Mt | {h:.2f} t/hab | {s:.2f} % du total mondial")
        texte = f"Comparaison en {annee} :\n" + "\n".join(lignes) if lignes else "Aucun pays valide."
        if inconnus:
            texte += f"\nPays introuvables : {', '.join(inconnus)} (utilise chercher_pays)."
        return texte
    except Exception as e:
        return f"Erreur dans comparer_pays : {e}"


if __name__ == "__main__":
    mcp.run(transport="stdio")
