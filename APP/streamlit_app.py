# -*- coding: utf-8 -*-
"""Point d'entrée : configuration, en-tête commun et navigation entre les pages.

Le thème est défini dans ``.streamlit/config.toml`` ; chaque page est un script de
``app_pages/`` et la logique partagée se trouve dans ``pilotage_production.py``.
"""
from pathlib import Path

import streamlit as st


LOGO_PATH = Path(__file__).resolve().parent / "assets" / "logo_anstat.png"

st.set_page_config(
    page_title="Centrale de bilans et images économiques - ANStat",
    page_icon=str(LOGO_PATH),
    layout="wide",
)

page = st.navigation(
    [
        st.Page("app_pages/production.py", title="Production", icon=":material/play_circle:", default=True),
        st.Page("app_pages/documentation.py", title="Documentation", icon=":material/menu_book:"),
        st.Page("app_pages/definitions_indicateurs.py", title="Définition des indicateurs", icon=":material/functions:"),
        st.Page("app_pages/a_propos.py", title="À propos", icon=":material/info:"),
    ],
    position="top",
)

with st.sidebar:
    st.image(str(LOGO_PATH), alt="Logo de l'ANStat", width="stretch")
    st.caption("Production automatisée de la centrale des bilans.")
    st.caption("Base : DuckDB · Sortie : Excel (OpenPyXL)")

st.title("Centrale de bilans et images économiques")
st.caption("Application web de production de la centrale des bilans")

page.run()
