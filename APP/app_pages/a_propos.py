# -*- coding: utf-8 -*-
"""Page À propos : contenu rédigé dans content/a_propos.md."""
from pathlib import Path

import streamlit as st


CONTENU = Path(__file__).resolve().parents[1] / "content" / "a_propos.md"

st.header("À propos", icon=":material/info:")
if CONTENU.exists():
    st.markdown(CONTENU.read_text(encoding="utf-8"))
else:
    st.warning("Le fichier `content/a_propos.md` est introuvable.", title="Contenu indisponible")
