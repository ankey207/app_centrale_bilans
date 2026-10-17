# -*- coding: utf-8 -*-
"""
Interface Streamlit de l'assistant de questions sur la Centrale des bilans.

Lancement (depuis ce dossier) :
    .venv\\Scripts\\streamlit run app.py --server.port 8510 --server.address localhost
"""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st

import config
from agent import Assistant
from controle_donnees import inspecter_charges, inspecter_coherence_declarations, messages_coherence_declarations

st.set_page_config(page_title="Assistant Centrale des bilans", page_icon=":material/query_stats:", layout="wide")

EXEMPLES = [
    "Combien d'entreprises par système comptable et par type de contrôle ?",
    "Quelles sont les 10 divisions qui réalisent le plus gros chiffre d'affaires ?",
    "Quelle est la marge nette médiane par division pour les entreprises du système NORMAL ?",
    "Top 20 des entreprises par valeur ajoutée, avec leur activité et leur effectif",
    "Effectif total et part du personnel ivoirien par type de contrôle",
    "Quels pays contrôlent le plus de capital, et dans combien d'entreprises ?",
    "Comment est calculée la valeur ajoutée pour une entreprise SMT ?",
]

LIBELLES_OUTILS = {
    "catalogue": lambda a: "Lecture du catalogue des modèles",
    "rechercher": lambda a: f"Recherche : {a.get('question', '')}",
    "decrire_modele": lambda a: f"Structure du modèle {a.get('modele', '')}",
    "lire_memoires": lambda a: "Lecture des règles métier : " + ", ".join(a.get("identifiants", [])),
    "valeurs_possibles": lambda a: f"Valeurs de nomenclature de {a.get('modele', '')}.{a.get('colonne', '')}",
    "proposer_requete": lambda a: f"Validation de la requête « {a.get('titre', '')} »",
}


@st.cache_resource(show_spinner="Chargement de la couche sémantique SLayer…")
def assistant(version_calcul: str = "rn_kzc_20261015") -> Assistant:
    return Assistant()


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
        st.warning(f"Le contrôle de cohérence des déclarations est indisponible : {type(err).__name__}.")
        return
    for message in messages:
        st.warning(message)


def afficher_avertissement_charges():
    """Affichage local uniquement : ni trace d'outil ni historique du modèle."""
    try:
        info = config.BASE_SOURCE.stat()
        controle = controle_charges(str(config.BASE_SOURCE), (info.st_mtime_ns, info.st_size))
    except Exception as err:
        st.warning(f"Le contrôle des charges n'a pas pu être effectué : {type(err).__name__}. Vérifiez la base source.")
        return
    if controle.nombre:
        montant = f"{controle.maximum:.2e}".replace(".", ",")
        st.warning(
            f"La base contient {controle.nombre} charge(s) très élevée(s), jusqu'à {montant} FCFA "
            f"(poste(s) : {', '.join(controle.comptes)}). Ces montants sont conservés dans les calculs. "
            "Vérifiez la source avant d'interpréter les totaux et statistiques de charges.",
        )


def initialiser_session():
    st.session_state.setdefault("historique_llm", [])  # echanges avec le modele, sans aucune donnee
    st.session_state.setdefault("conversation", [])    # ce qui est affiche a l'utilisateur


def afficher_tableau(resultat: dict, cle: str):
    if resultat["erreur"]:
        st.error(f"Exécution impossible : {resultat['erreur']}")
        return
    tableau: pd.DataFrame = resultat["tableau"]
    if tableau.empty:
        st.info("La requête ne renvoie aucune ligne.")
    else:
        colonnes_numeriques = tableau.select_dtypes("number").columns
        st.dataframe(
            tableau, width="stretch", hide_index=True,
            column_config={c: st.column_config.NumberColumn(format="localized") for c in colonnes_numeriques},
        )
        st.caption(f"{len(tableau):,} ligne(s)".replace(",", " "))
    if resultat["tronque"]:
        st.warning("Affichage limité aux 5 000 premières lignes : précisez la question pour réduire le résultat.")
    st.download_button("Télécharger (CSV)", tableau.to_csv(index=False, sep=";").encode("utf-8-sig"),
                       file_name=f"{cle}.csv", mime="text/csv", key=f"csv_{cle}", on_click="ignore")


def afficher_tour(tour: dict, numero: int):
    with st.chat_message("user"):
        st.markdown(tour["question"])
    with st.chat_message("assistant"):
        if tour.get("erreur"):
            st.error(tour["erreur"])
            return
        if tour["texte"]:
            st.markdown(tour["texte"])
        for i, requete in enumerate(tour["requetes"], start=1):
            st.markdown(f"#### {requete['titre']}")
            if requete["resume"]:
                st.caption(requete["resume"])
            afficher_tableau(requete["resultat"], f"q{numero}_{i}")
            with st.expander("Requête SLayer et SQL exécuté"):
                st.code(json.dumps(requete["requete"], ensure_ascii=False, indent=2), language="json")
                if requete["resultat"]["sql"]:
                    st.code(requete["resultat"]["sql"], language="sql")
        if tour["trace"]:
            with st.expander(f"Démarche de l'assistant ({len(tour['trace'])} étapes, sans accès aux données)"):
                for etape in tour["trace"]:
                    st.markdown(f"**{LIBELLES_OUTILS.get(etape['outil'], lambda a: etape['outil'])(etape['arguments'])}**")
                    if etape["outil"] == "proposer_requete":
                        st.caption(etape["retour"])


def traiter(question: str):
    tour = {"question": question, "texte": "", "requetes": [], "trace": []}
    try:
        agent = assistant()
        with st.status("Analyse de la question…", expanded=True) as statut:
            def suivi(outil, arguments):
                statut.write(LIBELLES_OUTILS.get(outil, lambda a: outil)(arguments))
            reponse = agent.repondre(question, st.session_state.historique_llm, suivi=suivi)
            for requete in reponse.requetes:
                statut.write(f"Exécution par SLayer : {requete.titre}")
                resultat = agent.executer(requete.requete)
                tour["requetes"].append({
                    "titre": requete.titre, "resume": requete.resume, "requete": requete.requete,
                    "resultat": {"tableau": resultat.tableau, "sql": resultat.sql, "erreur": resultat.erreur, "tronque": resultat.tronque},
                })
            statut.update(label="Terminé", state="complete", expanded=False)
        tour["texte"], tour["trace"] = reponse.texte, reponse.trace
        st.session_state.historique_llm = reponse.historique
    except Exception as err:
        tour["erreur"] = f"{type(err).__name__} : {err}"
    st.session_state.conversation.append(tour)


def barre_laterale():
    with st.sidebar:
        st.markdown("### Assistant Centrale des bilans")
        st.caption(f"Exercice {config.EXERCICE} · base `{config.BASE_SOURCE.name}` (lecture seule) · modèle {config.DEEPSEEK_MODEL}")
        st.info(
            "Le modèle de langage ne voit jamais les données : il consulte uniquement la couche sémantique SLayer "
            "(définitions, règles de calcul, nomenclatures) et propose des requêtes. SLayer les valide, puis "
            "l'application les exécute et affiche les tableaux.",
            icon=":material/lock:",
        )
        if st.button("Nouvelle conversation", width="stretch"):
            st.session_state.historique_llm, st.session_state.conversation = [], []
            st.rerun()
        st.markdown("**Exemples de questions**")
        for exemple in EXEMPLES:
            if st.button(exemple, width="stretch"):
                st.session_state.question_exemple = exemple


def main():
    initialiser_session()
    barre_laterale()
    st.title("Questions sur la Centrale des bilans")
    afficher_avertissement_charges()
    afficher_avertissements_declarations()
    for numero, tour in enumerate(st.session_state.conversation, start=1):
        afficher_tour(tour, numero)
    question = st.chat_input("Posez votre question sur les états financiers…") or st.session_state.pop("question_exemple", None)
    if question:
        traiter(question)
        st.rerun()


main()
