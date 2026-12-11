"""Interface Streamlit de l'assistant CO2.

Lancement : python -m streamlit run app.py
Prérequis : Ollama lancé avec le modèle llama3.2, et data/co2_clean.csv généré par le notebook.
"""
import asyncio
import os
import uuid

import pandas as pd
import plotly.express as px
import streamlit as st

from agent import MODELE, run_agent, verifier_services
from viz import construire_figure

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(BASE_DIR, "data", "co2_clean.csv")

st.set_page_config(page_title="Assistant CO₂", page_icon="🌍", layout="wide")


# ─── Données pour l'onglet « Vue d'ensemble » ──────────────────────────────────
@st.cache_data
def charger_donnees():
    return pd.read_csv(CSV_PATH)


# ─── État de la session (historique + identifiant de conversation) ─────────────
if "messages" not in st.session_state:
    st.session_state.messages = []          # [{"role", "content", "etapes", "dashboard"}]
if "thread_id" not in st.session_state:
    st.session_state.thread_id = str(uuid.uuid4())


# ─── Barre latérale ────────────────────────────────────────────────────────────
with st.sidebar:
    st.header("⚙️ État des services")
    problemes = verifier_services()
    if problemes:
        for p in problemes:
            st.error(p)
    else:
        st.success(f"Ollama ({MODELE}) et données OK")

    st.header("🧠 Mémoire")
    memoire = st.toggle("Mémoire de conversation", value=True,
                        help="Désactivée : chaque question est envoyée dans un nouveau thread, "
                             "l'agent oublie les échanges précédents.")
    if st.button("🗑️ Nouvelle conversation", width="stretch"):
        st.session_state.messages = []
        st.session_state.thread_id = str(uuid.uuid4())
        st.rerun()

    st.header("💡 Exemples")
    exemples = [
        "Quels sont les 5 pays qui émettent le plus de CO2 en 2024 ?",
        "Compare la France et l'Allemagne en 2024 et montre-moi un dashboard.",
        "Et d'où viennent les émissions du premier de ces deux pays ?",
        "Quels pays émettent le plus par habitant en 2024 ?",
    ]
    question_exemple = None
    for ex in exemples:
        if st.button(ex, width="stretch"):
            question_exemple = ex

    st.caption("Données : Our World in Data (CC BY 4.0), 1950-2025.")


# ─── Affichage d'un message de l'assistant ────────────────────────────────────
def afficher_reponse(msg):
    st.markdown(msg["content"])
    if msg.get("dashboard"):
        try:
            fig, _, _ = construire_figure(msg["dashboard"]["pays_liste"], msg["dashboard"]["annee"])
            st.plotly_chart(fig, width="stretch", key=f"dash_{msg['id']}")
        except Exception as e:
            st.warning(f"Dashboard impossible à afficher : {e}")
    if msg.get("etapes"):
        with st.expander(f"🔧 Étapes de l'agent ({len(msg['etapes'])} tool(s) appelé(s))"):
            for e in msg["etapes"]:
                st.markdown(f"**`{e['tool']}`** — arguments : `{e['args']}`")
                if e.get("resultat"):
                    st.code(e["resultat"], language=None)


def poser_question(question: str):
    st.session_state.messages.append({"role": "user", "content": question})
    thread = st.session_state.thread_id if memoire else str(uuid.uuid4())
    try:
        with st.spinner("L'agent réfléchit et interroge le serveur MCP…"):
            reponse, etapes = asyncio.run(run_agent(question, thread_id=thread))
    except RuntimeError as e:  # services indisponibles (Ollama arrêté, fichiers manquants)
        reponse, etapes = f"❌ **Service indisponible** : {e}", []
    except Exception as e:  # serveur MCP qui plante, erreur réseau, etc.
        reponse, etapes = (
            f"❌ **Erreur pendant l'exécution de l'agent** : `{type(e).__name__}: {e}`\n\n"
            "Vérifie qu'Ollama tourne (`ollama serve`) et consulte `mcp_server.log`.", []
        )

    # Si l'agent a appelé make_dashboard, on garde ses arguments pour afficher la figure
    dashboard = None
    for e in etapes:
        if e["tool"] == "make_dashboard" and not str(e.get("resultat", "")).startswith("Erreur"):
            dashboard = {"pays_liste": e["args"].get("pays_liste", ""), "annee": int(e["args"].get("annee", 2024))}
    st.session_state.messages.append({
        "role": "assistant", "content": reponse, "etapes": etapes,
        "dashboard": dashboard, "id": len(st.session_state.messages),
    })


# ─── Page principale ───────────────────────────────────────────────────────────
st.title("🌍 Assistant d'analyse des émissions de CO₂")
st.caption("Pose une question en langage naturel : un agent ReAct (LangGraph + llama3.2) "
           "interroge un serveur MCP (DuckDB) et génère des graphiques Plotly.")

onglet_chat, onglet_vue = st.tabs(["💬 Assistant", "📊 Vue d'ensemble"])

with onglet_chat:
    question = st.chat_input("Ex. : Comment ont évolué les émissions de la Chine depuis 1990 ?")
    question = question or question_exemple
    if question:
        poser_question(question)

    if not st.session_state.messages:
        st.info("👋 Pose une question ou clique sur un exemple dans la barre latérale.")
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            if msg["role"] == "user":
                st.markdown(msg["content"])
            else:
                afficher_reponse(msg)

with onglet_vue:
    if not os.path.exists(CSV_PATH):
        st.error("data/co2_clean.csv introuvable : exécute d'abord le notebook (section 4).")
    else:
        df = charger_donnees()
        annees = sorted(df["annee"].unique())
        annee = st.select_slider("Année", options=annees, value=2024 if 2024 in annees else annees[-1])

        col1, col2 = st.columns(2)
        with col1:
            top = df[df["annee"] == annee].nlargest(10, "co2").sort_values("co2")
            fig1 = px.bar(top, x="co2", y="pays", orientation="h",
                          title=f"Top 10 des émetteurs en {annee}",
                          labels={"co2": "Émissions (Mt)", "pays": ""})
            st.plotly_chart(fig1, width="stretch")
        with col2:
            hab = df[(df["annee"] == annee) & (df["population"] > 1_000_000)].nlargest(10, "co2_per_capita")
            fig2 = px.bar(hab.sort_values("co2_per_capita"), x="co2_per_capita", y="pays", orientation="h",
                          title=f"Top 10 par habitant en {annee} (pays > 1 M hab.)",
                          labels={"co2_per_capita": "t CO₂ / habitant", "pays": ""},
                          color_discrete_sequence=["#16A085"])
            st.plotly_chart(fig2, width="stretch")

        choix = st.multiselect("Pays à comparer", sorted(df["pays"].unique()),
                               default=["France", "Germany", "China", "United States"])
        if choix:
            fig3 = px.line(df[df["pays"].isin(choix)], x="annee", y="co2", color="pays",
                           title="Évolution des émissions depuis 1950",
                           labels={"co2": "Émissions (Mt)", "annee": "Année"})
            st.plotly_chart(fig3, width="stretch")