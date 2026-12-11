"""Tool local make_dashboard : génère un dashboard Plotly (4 graphiques) en HTML dans assets/.

Différence avec les tools MCP : ce tool est une simple fonction Python décorée @tool (LangChain).
Il s'exécute dans le même processus que l'agent, sans passer par le protocole MCP.
"""
import os

import pandas as pd
import plotly.graph_objects as go
from langchain_core.tools import tool
from plotly.subplots import make_subplots

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(BASE_DIR, "data", "co2_clean.csv")
ASSETS_DIR = os.path.join(BASE_DIR, "assets")

COULEURS_SOURCES = {"Charbon": "#4B4B4B", "Pétrole": "#C0392B", "Gaz": "#2980B9", "Ciment": "#95A5A6",
                    "Autres": "#D5D8DC"}


def construire_figure(pays_liste: str, annee: int):
    """Construit la figure Plotly. Retourne (figure, résumé texte, pays inconnus).
    Séparée du @tool pour pouvoir l'afficher directement dans Streamlit."""
    df = pd.read_csv(CSV_PATH)
    noms_dispo = {p.lower(): p for p in df["pays"].unique()}
    demandes = [p.strip() for p in pays_liste.split(",") if p.strip()]
    pays = [noms_dispo[p.lower()] for p in demandes if p.lower() in noms_dispo]
    inconnus = [p for p in demandes if p.lower() not in noms_dispo]
    if not pays:
        raise ValueError(f"Aucun pays reconnu dans « {pays_liste} » (noms en anglais, ex. France, China).")

    annee_ok = df[df["annee"] == annee]
    if annee_ok.empty:
        raise ValueError(f"Pas de données pour l'année {annee} (période {df['annee'].min()}-{df['annee'].max()}).")
    sel = df[df["pays"].isin(pays)]
    an = annee_ok[annee_ok["pays"].isin(pays)].set_index("pays").reindex(pays)

    fig = make_subplots(
        rows=2, cols=2,
        subplot_titles=(
            "Évolution des émissions de CO₂ (Mt)",
            f"Émissions par habitant en {annee} (t/hab)",
            f"Part de chaque source en {annee} (%)",
            f"Top 10 mondial en {annee} (Mt)",
        ),
        vertical_spacing=0.16, horizontal_spacing=0.16,
    )

    # 1. Courbes d'évolution
    for p in pays:
        d = sel[sel["pays"] == p]
        fig.add_trace(go.Scatter(x=d["annee"], y=d["co2"], mode="lines", name=p, legendgroup="pays"), row=1, col=1)

    # 2. Barres par habitant
    fig.add_trace(
        go.Bar(x=pays, y=an["co2_per_capita"], marker_color="#16A085", showlegend=False,
               text=an["co2_per_capita"].round(1), textposition="outside", cliponaxis=False),
        row=1, col=2,
    )

    # 3. Barres empilées : part de chaque source dans le total des émissions (même calcul que le tool
    #    MCP repartition_sources) ; « Autres » = reste (torchage, autres industries)
    sources = [("coal_co2", "Charbon"), ("oil_co2", "Pétrole"), ("gas_co2", "Gaz"), ("cement_co2", "Ciment")]
    parts = an[[c for c, _ in sources]].div(an["co2"], axis=0) * 100
    parts["autres"] = (100 - parts.sum(axis=1, min_count=1)).clip(lower=0)
    for col, nom in sources + [("autres", "Autres")]:
        fig.add_trace(
            go.Bar(x=pays, y=parts[col].round(1), name=nom, marker_color=COULEURS_SOURCES[nom],
                   legendgroup="sources", hovertemplate="%{x} — " + nom + " : %{y:.1f} %<extra></extra>"),
            row=2, col=1,
        )

    # 4. Top 10 mondial de l'année, pays demandés mis en évidence
    top = annee_ok.nlargest(10, "co2").iloc[::-1]
    couleurs = ["#E67E22" if p in pays else "#BDC3C7" for p in top["pays"]]
    fig.add_trace(
        go.Bar(x=top["co2"], y=top["pays"], orientation="h", marker_color=couleurs, showlegend=False),
        row=2, col=2,
    )

    fig.update_layout(
        barmode="stack", height=800, template="plotly_white",
        title=f"Dashboard CO₂ — {', '.join(pays)} ({annee})",
        legend=dict(orientation="h", y=-0.1),
        margin=dict(l=60, r=30, t=90, b=60),
    )
    fig.update_annotations(font_size=14)  # titres des sous-graphiques un peu plus petits
    fig.update_yaxes(automargin=True)      # laisse la place aux noms de pays du top 10

    # Résumé texte : ce que le LLM pourra citer (chiffres réels, pas inventés)
    lignes = []
    for p in pays:
        if pd.isna(an.loc[p, "co2"]):
            lignes.append(f"{p} : pas de données en {annee}")
            continue
        detail = ", ".join(f"{nom.lower()} {parts.loc[p, col]:.1f} %"
                           for col, nom in sources if pd.notna(parts.loc[p, col]))
        lignes.append(f"{p} : {an.loc[p, 'co2']:.1f} Mt, {an.loc[p, 'co2_per_capita']:.2f} t/hab (sources : {detail})")
    return fig, " ; ".join(lignes), inconnus


@tool
def make_dashboard(pays_liste: str, annee: int = 2024) -> str:
    """Génère un dashboard Plotly de 4 graphiques pour un ou plusieurs pays et l'enregistre en HTML :
    évolution des émissions depuis 1950, émissions par habitant, sources (charbon/pétrole/gaz/ciment)
    et position dans le top 10 mondial.
    pays_liste : noms anglais séparés par des virgules, ex. "France, Germany, China".
    annee : année de comparaison (1950-2025), 2024 par défaut.
    À appeler EN DERNIER, après avoir obtenu les chiffres avec les tools MCP."""
    try:
        fig, resume, inconnus = construire_figure(pays_liste, int(annee))
        os.makedirs(ASSETS_DIR, exist_ok=True)
        chemin = os.path.join(ASSETS_DIR, "dashboard.html")
        fig.write_html(chemin, include_plotlyjs="cdn")
        texte = (
            f"Dashboard enregistré : {chemin}\n"
            f"Il contient 4 graphiques : (1) évolution des émissions depuis 1950, (2) émissions par habitant "
            f"en {annee}, (3) part du charbon, du pétrole, du gaz et du ciment en {annee}, "
            f"(4) position dans le top 10 mondial de {annee}.\n"
            f"Chiffres {annee} : {resume}"
        )
        if inconnus:
            texte += f"\nPays ignorés (introuvables) : {', '.join(inconnus)}"
        return texte
    except Exception as e:
        return f"Erreur dans make_dashboard : {e}"