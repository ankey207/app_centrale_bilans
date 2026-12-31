# -*- coding: utf-8 -*-
"""Page Production : paramètres, lancement, suivi et téléchargement."""
import streamlit as st

import Acces_duckdb
import pilotage_production as pilotage


ETAPES = [
    ("Étape 01", ":material/database: **Base DuckDB**", "Charger la base créée par le script de migration."),
    ("Étape 02", ":material/table_view: **Modèle Excel**", "Choisir le classeur correspondant au tableau souhaité."),
    ("Étape 03", ":material/download: **Téléchargement**", "Récupérer le fichier nommé avec la date du jour."),
]
UNITES = {
    "division": ("divisions", "Toutes les divisions", "Divisions spécifiques", "Choisir une ou plusieurs divisions"),
    "groupe": ("groupes", "Tous les groupes", "Groupes spécifiques", "Choisir un ou plusieurs groupes"),
    "activite": ("activités", "Toutes les activités", "Activités spécifiques", "Choisir une ou plusieurs activités"),
}
SELECTION_VIDE = {
    "division": "Sélectionnez au moins une division ou gardez l'option Toutes les divisions.",
    "groupe": "Sélectionnez au moins un groupe ou gardez l'option Tous les groupes.",
    "activite": "Sélectionnez au moins une activité ou gardez l'option Toutes les activités.",
}

for colonne, (numero, titre, texte) in zip(st.columns(3), ETAPES):
    with colonne.container(border=True, height="stretch"):
        st.caption(numero)
        st.markdown(titre)
        st.write(texte)

st.subheader("Paramètres de production", icon=":material/tune:")

gauche, droite = st.columns([1.05, 1])
with gauche:
    db_upload = st.file_uploader("Base DuckDB", type=["duckdb", "db"], key="upload_base")
    excel_upload = st.file_uploader("Maquette Excel", type=["xlsx"], key="upload_maquette")
    # Réservé sous la maquette : le contrôle a besoin des choix faits dans la colonne de droite.
    alerte_maquette = st.container()
    db_path = pilotage.save_upload(db_upload, ".duckdb")
    template_path = pilotage.save_upload(excel_upload, ".xlsx")

with droite:
    production = st.selectbox("Type de production", pilotage.PRODUCTIONS, key="production_type")
    detail = None
    if "detail" in production:
        detail = st.selectbox("Bloc à produire", pilotage.BLOCS_DETAIL, key="production_detail")

    # Sélection par niveau : None = toutes les unités, [] = choix spécifique encore vide.
    selections = {"division": None, "groupe": None, "activite": None}
    unit_kind = pilotage.production_unit_kind(production)
    if unit_kind:
        unit_label, toutes, specifiques, invite = UNITES[unit_kind]
        portee = st.segmented_control(
            f"{unit_label.capitalize()} à produire",
            ["toutes", "specifiques"],
            format_func={"toutes": toutes, "specifiques": specifiques}.get,
            default="toutes",
            required=True,
            key=f"production_portee_{unit_kind}",
        )
        if portee == "specifiques":
            selections[unit_kind] = []
            if db_upload is None:
                st.info(f"Chargez d'abord la base DuckDB pour afficher la liste des {unit_label}.")
            else:
                try:
                    options = pilotage.options_unites(str(db_path), unit_kind)
                except Exception as err:
                    st.warning(f"Impossible de charger la liste des {unit_label} : {err}")
                else:
                    selections[unit_kind] = st.multiselect(
                        f"Sélection des {unit_label}",
                        options,
                        placeholder=invite,
                        key=f"production_unites_{unit_kind}",
                    )

    # Contrôle immédiat (< 1 s) : une maquette inadaptée ne ferait échouer la production
    # qu'après plusieurs dizaines de secondes de calcul.
    probleme_maquette = None
    if excel_upload is not None:
        probleme_maquette = pilotage.verifier_maquette(
            template_path, production, db_path, selections[unit_kind] if unit_kind else None
        )
    if probleme_maquette:
        alerte_maquette.error(probleme_maquette, title="Maquette incompatible", icon=":material/error:")

    lancer = st.button(
        "Lancer la production",
        type="primary",
        icon=":material/play_arrow:",
        width="stretch",
        key="launch_production_button",
        disabled=probleme_maquette is not None,
        help="Chargez une maquette adaptée à la production choisie." if probleme_maquette else None,
    )

if lancer:
    st.session_state.pop("production_result", None)
    if db_upload is None or excel_upload is None:
        st.error("La base DuckDB et le fichier Excel sont obligatoires.")
        st.stop()
    if unit_kind and selections[unit_kind] == []:
        st.error(SELECTION_VIDE[unit_kind])
        st.stop()
    message_erreur = Acces_duckdb.test_connexion1(str(db_path))
    if message_erreur is not None:
        st.error(message_erreur)
        st.stop()

    st.subheader("Suivi de la production", icon=":material/monitoring:")
    st.session_state["production_result"] = pilotage.produire(
        production,
        db_path,
        template_path,
        excel_upload.name,
        detail,
        selections["division"],
        selections["groupe"],
        selections["activite"],
    )

resultat = st.session_state.get("production_result")
if resultat is not None:
    if resultat["status"] == "error":
        st.error(resultat["message"])
        if resultat.get("error") is not None:
            st.exception(resultat["error"])
    else:
        if resultat["status"] == "incomplete":
            erreurs = resultat["errors"]
            st.warning(
                f"{len(erreurs)} bloc(s) en échec ({', '.join(erreurs)}). Les autres feuilles ont été produites.",
                title="Production incomplète",
            )
            with st.expander("Détail des erreurs", icon=":material/error:"):
                for bloc, message in erreurs.items():
                    st.markdown(f"- **{bloc}** : `{message}`")
        elif resultat["mime_type"] == "application/zip":
            st.success("Images économiques produites avec succès.")
        else:
            st.success("Fichier Excel produit avec succès.")
        for message in resultat.get("ecarts", []):
            st.warning(message, title="Écart entre la centrale et la somme des entreprises")
        for message in resultat.get("warnings", []):
            st.warning(message, title="Contrôle du jeu de données complet")
        st.caption(f"Fichier disponible : {resultat['download_name']}")
        st.download_button(
            resultat["button_label"],
            data=resultat["data"],
            file_name=resultat["download_name"],
            mime=resultat["mime_type"],
            type="primary",
            icon=":material/download:",
            width="stretch",
            key="download_excel_button",
            on_click="ignore",
        )
    if resultat.get("log"):
        with st.expander("Journal de production", icon=":material/receipt_long:"):
            st.code(resultat["log"], language=None)
