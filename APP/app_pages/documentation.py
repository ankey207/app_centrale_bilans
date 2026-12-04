# -*- coding: utf-8 -*-
"""Page Documentation : contenu rédigé dans content/documentation.md."""
from pathlib import Path

import streamlit as st


CONTENU = Path(__file__).resolve().parents[1] / "content" / "documentation.md"

st.header("Documentation technique et fonctionnelle", icon=":material/menu_book:")
if CONTENU.exists():
    st.markdown(CONTENU.read_text(encoding="utf-8"))
else:
    st.warning("Le fichier `content/documentation.md` est introuvable.", title="Contenu indisponible")
