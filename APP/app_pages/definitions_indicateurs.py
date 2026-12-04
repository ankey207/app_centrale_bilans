# -*- coding: utf-8 -*-
"""Page Définition des indicateurs : contenu de content/definitions_indicateurs.json."""
import json
from pathlib import Path

import streamlit as st


CONTENU = Path(__file__).resolve().parents[1] / "content" / "definitions_indicateurs.json"

st.header("Définition des indicateurs", icon=":material/functions:")
contenu = json.loads(CONTENU.read_text(encoding="utf-8")) if CONTENU.exists() else {}
if contenu.get("intro_md"):
    st.markdown(contenu["intro_md"])

blocs = contenu.get("tabs", [])
if not blocs:
    st.warning("Le contenu des définitions d'indicateurs est indisponible.", title="Contenu indisponible")
else:
    for onglet, bloc in zip(st.tabs([bloc.get("label", bloc.get("key", "Bloc")) for bloc in blocs]), blocs):
        with onglet:
            titre = bloc.get("title", "Bloc")
            st.subheader(titre)
            if bloc.get("pre_md"):
                st.markdown(bloc["pre_md"])
            st.table(bloc.get("rows", []), hide_index=True, alt=f"Indicateurs du {titre[0].lower()}{titre[1:]}")
            if bloc.get("post_md"):
                st.markdown(bloc["post_md"])
