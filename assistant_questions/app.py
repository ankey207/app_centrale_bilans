# -*- coding: utf-8 -*-
"""
Interface Streamlit de l'assistant de questions sur la Banque des données financières (BDF).

Lancement (depuis ce dossier) ; port 8510 et accès local fixés dans .streamlit/config.toml :
    .venv\\Scripts\\streamlit run app.py
"""

from __future__ import annotations

import json
import time

import pandas as pd
import streamlit as st

import config
from agent import Assistant
from controle_donnees import (inspecter_ca_negatifs, inspecter_charges, inspecter_coherence_declarations, inspecter_exercices,
                              messages_coherence_declarations)

st.set_page_config(page_title="Assistant BDF", page_icon=":material/query_stats:", layout="wide")

# Trois exemples seulement : une évolution, un ratio du tableau de la Centrale, une méthode de calcul.
EXEMPLES = [
    (":material/trending_up:", "Évolution du chiffre d'affaires et de la valeur ajoutée d'un exercice à l'autre"),
    (":material/percent:", "Statistiques du ratio charges de personnel / chiffre d'affaires de la division C10, comme le tableau des ratios"),
    (":material/menu_book:", "Comment est calculée la valeur ajoutée pour une entreprise SMT ?"),
]

CAPACITES = [
    (":material/table_chart:", "Indicateurs et agrégats (CA, valeur ajoutée, résultat net, effectifs…) par activité, groupe ou division"),
    (":material/calendar_month:", "Un exercice précis ou l'évolution d'un exercice à l'autre (le dernier exercice par défaut)"),
    (":material/percent:", "Les 25 ratios des tableaux de la Centrale et leurs sept statistiques"),
    (":material/description:", "Les indicateurs de la Centrale des bilans et des images économiques, produits issus de la BDF"),
    (":material/menu_book:", "Les définitions et les méthodes de calcul"),
]


def etape(outil: str, arguments: dict) -> tuple[str, str]:
    """Libellé et détail d'une étape de l'assistant ; aucune donnée d'entreprise n'y figure."""
    if outil == "rechercher":
        return "Recherche dans la couche sémantique", arguments.get("question", "")
    if outil == "decrire_modele":
        colonnes = arguments.get("colonnes") or []
        return f"Définition des colonnes de {arguments.get('modele', '')}", ", ".join(colonnes) or "Toutes les colonnes"
    if outil == "lire_memoires":
        return "Lecture des règles métier", ", ".join(arguments.get("identifiants", []))
    if outil == "valeurs_possibles":
        return "Valeurs de nomenclature", f"{arguments.get('modele', '')}.{arguments.get('colonne', '')}"
    if outil == "proposer_requete":
        return f"Requête « {arguments.get('titre', '')} »", "Validation par SLayer"
    if outil == "deepseek":
        return "Le service DeepSeek ne répond pas", ""
    return outil, ""


@st.cache_resource(show_spinner="Chargement de la couche sémantique SLayer…")
def assistant(version_calcul: str = "bdf_exercices_20261122") -> Assistant:
    return Assistant()


@st.cache_data(max_entries=2, show_spinner=False)
def exercices_disponibles(chemin: str, version_base: tuple[int, int]) -> list[int]:
    from configurer_slayer import exercices_de_la_base
    return exercices_de_la_base(chemin)


def libelle_exercices() -> str:
    try:
        info = config.BASE_SOURCE.stat()
        exercices = exercices_disponibles(str(config.BASE_SOURCE), (info.st_mtime_ns, info.st_size))
    except Exception:
        return "exercices indisponibles"
    if not exercices:
        return "aucun exercice"
    if len(exercices) == 1:
        return f"exercice {exercices[0]}"
    return f"exercices {exercices[0]} à {exercices[-1]}" if exercices == list(range(exercices[0], exercices[-1] + 1))         else "exercices " + ", ".join(map(str, exercices))


@st.cache_data(max_entries=2, show_spinner=False)
def controle_charges(chemin: str, version_base: tuple[int, int]):
    # version_base invalide le cache après remplacement ou modification de la base.
    return inspecter_charges(chemin)


@st.cache_data(max_entries=2, show_spinner=False)
def controle_declarations(chemin: str, version_base: tuple[int, int], version_calcul: str = "rn_kzc_20261015"):
    return messages_coherence_declarations(inspecter_coherence_declarations(chemin))


def afficher_avertissements_declarations():
    """Ces alertes restent dans l'interface, hors des échanges avec DeepSeek."""
    if not config.BASE_SOURCE.is_file():
        return  # Le contrôle des charges signale déjà la base absente.
    try:
        info = config.BASE_SOURCE.stat()
        messages = controle_declarations(str(config.BASE_SOURCE), (info.st_mtime_ns, info.st_size))
    except Exception as err:
        st.warning(f"Le contrôle de cohérence des déclarations est indisponible : {type(err).__name__}.",
                   title="Contrôle de la base")
        return
    for message in messages:
        st.warning(message, title="Cohérence des déclarations")


@st.cache_data(max_entries=2, show_spinner=False)
def controle_exercices(chemin: str, version_base: tuple[int, int]):
    return inspecter_exercices(chemin)


def afficher_avertissement_exercices():
    """Lignes sans exercice valide : l'assistant les ignore, l'utilisateur doit le savoir."""
    if not config.BASE_SOURCE.is_file():
        return  # Le contrôle des charges signale déjà la base absente.
    try:
        info = config.BASE_SOURCE.stat()
        controle = controle_exercices(str(config.BASE_SOURCE), (info.st_mtime_ns, info.st_size))
    except Exception:
        return
    if controle.lignes:
        st.warning(
            f"{controle.lignes} ligne(s) de {controle.entreprises} entreprise(s) (table(s) : {', '.join(controle.tables)}) "
            "n'ont pas d'exercice valide (EXERCICE absent ou qui n'est pas une année). L'assistant les ignore : "
            "corrigez la source pour les inclure.",
            title="Exercice non renseigné",
        )


@st.cache_data(max_entries=2, show_spinner=False)
def controle_ca_negatifs(chemin: str, version_base: tuple[int, int]):
    return inspecter_ca_negatifs(chemin)


def afficher_avertissement_ca_negatifs():
    """CA négatifs : conservés dans les totaux, exclus des répartitions par tranche de CA, jamais corrigés."""
    if not config.BASE_SOURCE.is_file():
        return  # Le contrôle des charges signale déjà la base absente.
    try:
        info = config.BASE_SOURCE.stat()
        negatifs = controle_ca_negatifs(str(config.BASE_SOURCE), (info.st_mtime_ns, info.st_size))
    except Exception:
        return
    if negatifs:
        detail = ", ".join(f"{nombre} en {exercice}" for exercice, nombre in negatifs)
        st.warning(
            f"Des entreprises déclarent un chiffre d'affaires négatif ({detail}). Ces montants sont conservés dans les totaux, "
            "mais exclus de la répartition par tranche de CA, comme dans la feuille RepartitionCa de la Centrale.",
            title="Chiffres d'affaires négatifs",
        )


def afficher_avertissement_charges():
    """Affichage local uniquement : ni trace d'outil ni historique du modèle."""
    try:
        info = config.BASE_SOURCE.stat()
        controle = controle_charges(str(config.BASE_SOURCE), (info.st_mtime_ns, info.st_size))
    except Exception as err:
        st.warning(f"Le contrôle des charges n'a pas pu être effectué : {type(err).__name__}. Vérifiez la base source.",
                   title="Contrôle de la base")
        return
    if controle.nombre:
        montant = f"{controle.maximum:.2e}".replace(".", ",")
        st.warning(
            f"La base contient {controle.nombre} charge(s) très élevée(s), jusqu'à {montant} FCFA "
            f"(poste(s) : {', '.join(controle.comptes)}). Ces montants sont conservés dans les calculs. "
            "Vérifiez la source avant d'interpréter les totaux et statistiques de charges.",
            title="Charges très élevées",
        )


def initialiser_session():
    st.session_state.setdefault("historique_llm", [])  # echanges avec le modele, sans aucune donnee
    st.session_state.setdefault("conversation", [])    # ce qui est affiche a l'utilisateur


def nouvelle_conversation():
    st.session_state.historique_llm, st.session_state.conversation = [], []


def choisir_exemple(question: str):
    st.session_state.question_exemple = question


def afficher_tableau(resultat: dict, titre: str, cle: str):
    if resultat["erreur"]:
        st.error(resultat["erreur"], title="Exécution impossible")
        return
    tableau: pd.DataFrame = resultat["tableau"]
    if tableau.empty:
        st.info("La requête ne renvoie aucune ligne.", icon=":material/info:")
        return
    colonnes_numeriques = tableau.select_dtypes("number").columns
    st.dataframe(
        tableau, hide_index=True, alt=titre,
        column_config={c: st.column_config.NumberColumn(format="localized") for c in colonnes_numeriques},
    )
    if resultat["tronque"]:
        st.warning("Affichage limité aux 5 000 premières lignes : précisez la question pour réduire le résultat.")
    with st.container(horizontal=True, vertical_alignment="center"):
        st.caption(f"{len(tableau):,} ligne(s)".replace(",", " "))
        st.download_button("Télécharger (CSV)", tableau.to_csv(index=False, sep=";").encode("utf-8-sig"),
                           file_name=f"{cle}.csv", mime="text/csv", key=f"csv_{cle}", on_click="ignore",
                           icon=":material/download:", type="tertiary")


def afficher_requete(requete: dict, cle: str):
    with st.container(border=True):
        st.markdown(f"**{requete['titre']}**")
        if requete["resume"]:
            st.caption(requete["resume"])
        afficher_tableau(requete["resultat"], requete["titre"], cle)
        with st.expander("Requête SLayer", icon=":material/code:"):
            st.code(json.dumps(requete["requete"], ensure_ascii=False, indent=2), language="json")


def afficher_demarche(tour: dict):
    """Rejoue la démarche de l'assistant : étapes repliées, sans aucune donnée."""
    duree = f" · {tour['duree']:.0f} s" if tour.get("duree") else ""
    with st.status(f"Démarche de l'assistant · {len(tour['trace'])} étape(s){duree}", type="compact", state="complete"):
        for trace in tour["trace"]:
            libelle, detail = etape(trace["outil"], trace["arguments"])
            refus = trace["outil"] == "deepseek" or (trace["outil"] == "proposer_requete" and trace["retour"].startswith("Requête refusée"))
            with st.status(libelle, type="step", state="error" if refus else "complete"):
                if detail:
                    st.caption(detail)
                if trace["outil"] == "proposer_requete":
                    st.caption(trace["retour"])


def afficher_tour(tour: dict, numero: int):
    with st.chat_message("user"):
        st.markdown(tour["question"])
    with st.chat_message("assistant"):
        if tour.get("erreur"):
            st.error(tour["erreur"], title="L'assistant n'a pas pu répondre")
            return
        if tour["trace"]:
            afficher_demarche(tour)
        if tour["texte"]:
            st.markdown(tour["texte"])
        for i, requete in enumerate(tour["requetes"], start=1):
            afficher_requete(requete, f"q{numero}_{i}")


def traiter(question: str):
    """Affiche la question et la démarche en direct, puis range le tour dans la conversation."""
    tour = {"question": question, "texte": "", "requetes": [], "trace": []}
    debut = time.perf_counter()
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        try:
            agent = assistant()
            with st.status(":shimmer[Analyse de la question]", type="compact") as statut:
                def suivi(outil, arguments):
                    libelle, detail = etape(outil, arguments)
                    with st.status(libelle, type="step", state="complete"):
                        st.caption(detail or " ")
                reponse = agent.repondre(question, st.session_state.historique_llm, suivi=suivi)
                for requete in reponse.requetes:
                    with st.status(f"Calcul du tableau « {requete.titre} »", type="step") as calcul:
                        resultat = agent.executer(requete.requete)
                        st.caption(resultat.erreur or f"{len(resultat.tableau)} ligne(s)")
                        calcul.update(state="error" if resultat.erreur else "complete")
                    tour["requetes"].append({
                        "titre": requete.titre, "resume": requete.resume, "requete": requete.requete,
                        "resultat": {"tableau": resultat.tableau, "erreur": resultat.erreur, "tronque": resultat.tronque},
                    })
                statut.update(label=f"Analyse terminée en {time.perf_counter() - debut:.0f} s", state="complete")
            tour["texte"], tour["trace"] = reponse.texte, reponse.trace
            st.session_state.historique_llm = reponse.historique
        except Exception as err:
            tour["erreur"] = f"{type(err).__name__} : {err}"
    tour["duree"] = time.perf_counter() - debut
    st.session_state.conversation.append(tour)


def barre_laterale():
    with st.sidebar:
        st.subheader("Assistant BDF", icon=":material/query_stats:")
        st.caption(f"Banque des données financières · {libelle_exercices()} · base `{config.BASE_SOURCE.name}` "
                   f"(lecture seule) · modèle {config.DEEPSEEK_MODEL}")
        st.button("Nouvelle conversation", icon=":material/add_comment:", width="stretch",
                  on_click=nouvelle_conversation, disabled=not st.session_state.conversation)
        st.caption("Exemples de questions")
        for icone, exemple in EXEMPLES:
            st.button(exemple, icon=icone, type="tertiary", width="stretch", on_click=choisir_exemple, args=(exemple,))
        st.caption(
            ":material/lock: Le modèle de langage ne voit jamais les données : il consulte la couche sémantique SLayer "
            "(définitions, règles de calcul, nomenclatures) et propose des requêtes, que l'application valide, exécute "
            "et affiche."
        )


def accueil():
    st.markdown("Posez votre question en français : l'assistant construit la requête, l'application calcule le tableau.")
    with st.container(border=True):
        for icone, capacite in CAPACITES:
            st.markdown(f"{icone} {capacite}")


def main():
    initialiser_session()
    barre_laterale()
    st.title("Questions sur la Banque des données financières")
    afficher_avertissement_charges()
    afficher_avertissement_exercices()
    afficher_avertissement_ca_negatifs()
    afficher_avertissements_declarations()
    question = (st.chat_input("Posez votre question sur les états financiers…", submit_mode="stop")
                or st.session_state.pop("question_exemple", None))
    if not st.session_state.conversation and not question:
        accueil()
    for numero, tour in enumerate(st.session_state.conversation, start=1):
        afficher_tour(tour, numero)
    if question:
        traiter(question)
        st.rerun()


main()
