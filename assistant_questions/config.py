# -*- coding: utf-8 -*-
"""Parametres de l'assistant, lus depuis le fichier .env du dossier."""

import os
from pathlib import Path

from dotenv import load_dotenv

DOSSIER = Path(__file__).resolve().parent
PROJET = DOSSIER.parent
load_dotenv(DOSSIER / ".env")

EXERCICE = os.getenv("EXERCICE", "2024")
# Base DuckDB de l'application, ouverte uniquement en lecture.
BASE_SOURCE = Path(os.getenv("BASE_SOURCE", PROJET / "database" / f"centrale_bilans_{EXERCICE}.duckdb")).resolve()
# Libelles des divisions, groupes et activites (CIAP).
FICHIER_CIAP = PROJET / "APP" / "CIAP_demantele.xlsx"

# Stockage de SLayer : modeles, regles de calcul et memoires metier.
STOCKAGE_SLAYER = DOSSIER / "slayer_data" / "slayer.db"
DATASOURCE = "centrale"

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-v4-pro")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
# Délai maximal d'un appel au modèle, puis nombre de relances automatiques (délai dépassé, coupure
# réseau, surcharge 429 ou erreur 5xx). Les appels normaux durent moins de 40 secondes.
DEEPSEEK_DELAI_S = float(os.getenv("DEEPSEEK_DELAI_S", "90"))
DEEPSEEK_RELANCES = int(os.getenv("DEEPSEEK_RELANCES", "2"))
