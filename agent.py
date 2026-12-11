"""Agent ReAct (LangGraph) connecté au serveur MCP CO2 + tool local make_dashboard.

Utilisation :
    reponse, etapes = await run_agent("Quels pays émettent le plus en 2024 ?", thread_id="demo")
"""
import logging
import os
import re
import sys

import mcp.client.stdio as mcp_stdio
import requests
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import MemorySaver
from langgraph.prebuilt import create_react_agent

from viz import make_dashboard

logging.getLogger("httpx").setLevel(logging.WARNING)  # masque les logs de chaque requête vers Ollama

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SERVER_PATH = os.path.join(BASE_DIR, "mcp_co2_server.py")

LOG_PATH = os.path.join(BASE_DIR, "mcp_server.log")

# ─── Correctif Windows + Jupyter ───────────────────────────────────────────────
# stdio_client envoie le stderr du serveur MCP vers sys.stderr. Dans Jupyter, sys.stderr n'est pas
# un vrai fichier (pas de fileno) -> « UnsupportedOperation: fileno » sous Windows.
# On redirige donc les logs du serveur vers un vrai fichier : mcp_server.log.
mcp_stdio.stdio_client.__wrapped__.__defaults__ = (open(LOG_PATH, "a", encoding="utf-8"),)

OLLAMA_URL = "http://localhost:11434"
MODELE = "llama3.2"

# ─── System prompt ─────────────────────────────────────────────────────────────
SYSTEM_PROMPT = """Tu es un assistant qui analyse les émissions de CO2 par pays (données 1950-2025).
Réponds en français, de façon courte.

Règles :
1. Pour toute question sur le CO2, appelle un tool. Ta réponse reprend UNIQUEMENT les chiffres
   écrits dans les résultats des tools : n'invente aucun chiffre et aucun rang.
2. Choix du tool :
   - classement d'une année -> top_emetteurs
   - évolution d'un pays dans le temps -> evolution_pays
   - charbon, pétrole, gaz, ciment -> repartition_sources
   - plusieurs pays -> comparer_pays
   - nom de pays en français ou incertain -> chercher_pays d'abord (les noms sont en anglais)
3. Si l'utilisateur demande un graphique ou un dashboard, appelle make_dashboard en dernier.
4. Si l'année n'est pas précisée, utilise 2024.
5. Si la question n'a aucun rapport avec le CO2, n'appelle aucun tool et dis que tu ne traites
   que les émissions de CO2.
6. Pour une question de suivi, utilise la conversation pour savoir de quel pays ou de quelle année on parle.
7. Garde les unités des tools : Mt (millions de tonnes), t/hab, %. Ne convertis pas les chiffres.
"""

# Mémoire partagée par tous les appels : une conversation = un thread_id
MEMOIRE = MemorySaver()


# ─── Garde-fou anti-hallucination ──────────────────────────────────────────────
# Un petit modèle peut inventer des chiffres malgré le prompt. On vérifie donc dans le code
# que chaque nombre de la réponse existe dans les résultats des tools (à l'arrondi près).
_NOMBRE = re.compile(r"\d(?:[\d\u202f\u00a0 ,.]*\d)?")


def _valeurs_possibles(token: str) -> set[float]:
    """« 12,401.11 », « 12 401 » ou « 261,3 » -> valeurs numériques possibles (formats FR et EN)."""
    s = re.sub(r"[\s\u202f\u00a0]", "", token)
    seps = [i for i, c in enumerate(s) if c in ",."]
    if not seps:
        return {float(s)}
    sans_separateur = re.sub(r"[,.]", "", s)
    avec_decimale = re.sub(r"[,.]", "", s[:seps[-1]]) + "." + s[seps[-1] + 1:]
    return {float(sans_separateur), float(avec_decimale)}


def _nombres(texte: str):
    for m in _NOMBRE.finditer(texte):
        try:
            yield m.group().strip(), _valeurs_possibles(m.group().strip())
        except ValueError:
            pass


def chiffres_suspects(reponse: str, textes_tools: list[str]) -> list[str]:
    """Retourne les nombres de la réponse introuvables dans les résultats des tools."""
    reference = {v for t in textes_tools for _, vals in _nombres(t) for v in vals}
    # Seule conversion acceptée : Mt -> tonnes (x 1 000 000), car « 261,3 Mt » = « 261 300 000 tonnes »
    reference |= {r * 1_000_000 for r in reference}
    suspects = []
    for brut, vals in _nombres(reponse):
        # petits entiers (« 5 pays ») et années : tolérés
        if any(v.is_integer() and (v <= 10 or 1900 <= v <= 2100) for v in vals):
            continue
        if not any(abs(v - r) <= max(0.06, 0.01 * abs(r)) for v in vals for r in reference):
            suspects.append(brut)
    return suspects


def _texte(contenu) -> str:
    """Les tools MCP renvoient une liste de blocs {"type": "text", ...} : on la remet en texte."""
    if isinstance(contenu, list):
        return "\n".join(b.get("text", "") for b in contenu if isinstance(b, dict))
    return str(contenu)


# ─── Filtre « hors sujet » ─────────────────────────────────────────────────────
# Le modèle 3B ignore parfois la règle 5 du prompt (il a répondu « Rome » à une question sur l'Italie).
# On fait donc un appel LLM court et séparé, AVANT l'agent, qui classe la question en OUI / NON.
PROMPT_FILTRE = """Tu es un filtre. L'assistant ne traite QUE les questions sur les émissions de CO2 des pays
(classements, évolution, comparaisons, sources : charbon, pétrole, gaz, ciment, émissions par habitant, graphiques).
Une question de suivi courte (« et pour l'Allemagne ? », « et en 1990 ? ») liée à la question précédente est acceptée.

Question précédente : {precedente}
Nouvelle question : {question}

La nouvelle question concerne-t-elle les émissions de CO2 ? Réponds par un seul mot : OUI ou NON."""

MESSAGE_HORS_SUJET = (
    "Je réponds uniquement aux questions sur les émissions de CO2 des pays (classements, évolution, "
    "comparaisons, sources d'énergie, émissions par habitant). Par exemple : « Quels pays émettent "
    "le plus de CO2 en 2024 ? »"
)


async def est_hors_sujet(question: str, precedente: str) -> bool:
    """True seulement si le LLM répond clairement NON. En cas de doute, on laisse passer."""
    reponse = await creer_llm().ainvoke(PROMPT_FILTRE.format(question=question, precedente=precedente or "aucune"))
    return reponse.content.strip().upper().startswith("NON")


def verifier_services() -> list[str]:
    """Retourne la liste des problèmes détectés (vide si tout va bien)."""
    problemes = []
    try:
        r = requests.get(f"{OLLAMA_URL}/api/tags", timeout=3)
        modeles = [m["name"] for m in r.json().get("models", [])]
        if not any(m.startswith(MODELE) for m in modeles):
            problemes.append(f"Le modèle {MODELE} n'est pas installé : lance `ollama pull {MODELE}`.")
    except requests.exceptions.RequestException:
        problemes.append("Ollama ne répond pas sur localhost:11434 : lance `ollama serve`.")
    if not os.path.exists(SERVER_PATH):
        problemes.append(f"Serveur MCP introuvable : {SERVER_PATH}")
    if not os.path.exists(os.path.join(BASE_DIR, "data", "co2_clean.csv")):
        problemes.append("data/co2_clean.csv introuvable : exécute d'abord le notebook (section 4).")
    return problemes


def creer_llm():
    return ChatOpenAI(
        model=MODELE,
        base_url=f"{OLLAMA_URL}/v1",
        api_key="ollama",  # Ollama n'utilise pas de clé : valeur factice exigée par le client OpenAI
        temperature=0,
    )


async def creer_agent():
    """Démarre le client MCP, récupère les tools et construit l'agent ReAct."""
    client = MultiServerMCPClient({
        "co2": {
            "command": sys.executable,  # même interpréteur Python que l'agent (venv), jamais "python" en dur
            "args": [SERVER_PATH],
            "transport": "stdio",
        }
    })
    tools_mcp = await client.get_tools()
    tools = tools_mcp + [make_dashboard]
    agent = create_react_agent(creer_llm(), tools, prompt=SYSTEM_PROMPT, checkpointer=MEMOIRE)
    return agent, [t.name for t in tools]


async def run_agent(question: str, thread_id: str = "default"):
    """Pose une question à l'agent. Retourne (reponse, etapes).
    etapes : liste de dicts {"tool": nom, "args": arguments, "resultat": début du résultat}."""
    problemes = verifier_services()
    if problemes:
        raise RuntimeError(" | ".join(problemes))

    agent, _ = await creer_agent()
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 15}

    # Filtre hors sujet (avec la question précédente du même thread, pour accepter les suivis)
    etat = await agent.aget_state(config)
    anciennes = [m.content for m in etat.values.get("messages", []) if isinstance(m, HumanMessage)]
    if await est_hors_sujet(question, anciennes[-1] if anciennes else ""):
        return MESSAGE_HORS_SUJET, [{"tool": "filtre_hors_sujet", "args": {"question": question},
                                     "resultat": "question refusée : sans rapport avec les émissions de CO2"}]
    result = await agent.ainvoke({"messages": [HumanMessage(content=question)]}, config=config)
    messages = result["messages"]

    # Ne garder que les messages de CE tour (après la dernière question posée)
    debut = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    tour = messages[debut + 1:]

    etapes = []
    for m in tour:
        if isinstance(m, AIMessage) and m.tool_calls:
            for tc in m.tool_calls:
                etapes.append({"tool": tc["name"], "args": tc["args"], "resultat": ""})
        elif isinstance(m, ToolMessage):
            for e in etapes:
                if e["tool"] == m.name and not e["resultat"]:
                    e["resultat"] = _texte(m.content)
                    break

    reponse = messages[-1].content if messages else "Aucune réponse."
    reponse = re.sub(r"^\[Graphique.*\]\s*$", "", reponse, flags=re.MULTILINE).strip()

    # Garde-fou : on compare aux résultats de TOUS les tools de la conversation (suivi inclus)
    textes_tools = [_texte(m.content) for m in messages if isinstance(m, ToolMessage)]
    suspects = chiffres_suspects(reponse, textes_tools)
    if suspects:
        # "  \n" = retour à la ligne en Markdown (affichage propre dans Streamlit)
        resultats_tour = "\n\n".join(e["resultat"].replace("\n", "  \n") for e in etapes if e["resultat"])
        reponse = (
            f"La réponse du modèle contenait des chiffres absents des données ({', '.join(suspects)}). "
            f"Voici les résultats exacts des tools :\n\n{resultats_tour}"
        )
        etapes.append({"tool": "garde_fou", "args": {"chiffres_suspects": suspects}, "resultat": "réponse remplacée"})

    return reponse, etapes