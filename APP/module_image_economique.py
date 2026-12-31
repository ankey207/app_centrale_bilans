# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import os
import pickle
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
import zipfile
from contextlib import redirect_stdout
from copy import copy
from pathlib import Path
from zipfile import BadZipFile

import duckdb
import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.utils import column_index_from_string
from openpyxl.utils.exceptions import InvalidFileException

import module_centrale_bilan_web as centrale
from population_entreprises import CODE_ACTIVITE_NON_RENSEIGNEE, preparer_population
from declarations_comptables import CATEGORIE_JURIDIQUE_AUTRES, CATEGORIES_JURIDIQUES, categorie_juridique_sql, resultats_declares_sql


APP_DIR = Path(__file__).resolve().parent
# Remplissage des classeurs en parallèle : au plus 4 processus, chacun avec au moins 2 images.
PROCESSUS_MAX = 4
# Début des lignes du journal reprises en avertissement dans l'interface (écarts de la feuille Analyse).
PREFIXE_ALERTE = "ALERTE écart avec la centrale :"
ALERTES_MAX = 20
DEFAULT_CIAP_PATH = APP_DIR / "CIAP_demantele.xlsx"

# Lignes du tableau 1 de la maquette, dans l'ordre : Etablissement public, Société Anonyme, SARL,
# Entreprise individuelle, Autres (regroupement des codes : declarations_comptables.CATEGORIES_JURIDIQUES).
LEGAL_ORDER = [*dict.fromkeys(CATEGORIES_JURIDIQUES.values()), CATEGORIE_JURIDIQUE_AUTRES]
# Tailles dans l'ordre des lignes du tableau 3 de la maquette (49 à 52) ; les trois dernières forment les PME.
SIZE_CODE_TO_LABEL = {"GE": "Grandes Entreprises", "ME": "Moyennes Entreprises", "PE": "Petites Entreprises", "Micro": "Micro-entreprises"}
SIZE_LABELS = list(SIZE_CODE_TO_LABEL.values())
SIZE_CODES_PME = ["ME", "PE", "Micro"]
# Colonnes du tableau 1 de la maquette : la micro-entreprise y précède la petite et la moyenne.
LEGAL_COLUMNS = {"Grandes Entreprises": "C", "Micro-entreprises": "E", "Petites Entreprises": "G", "Moyennes Entreprises": "H", "Total": "I"}
TOP_CITY_COUNT = 13  # lignes 25 à 37 du tableau 2 de la maquette
MISSING_CITY_VALUES = {"", "NAN", "NONE", "NULL", "-", "0"}
CITY_ALIASES = {
    "ABJ": "ABIDJAN",
    "ABIDJAN CEDEX": "ABIDJAN",
    "CEDEX ABIDJAN": "ABIDJAN",
}
NUMBER_WORDS = {0: "zéro", 1: "un", 2: "deux", 3: "trois", 4: "quatre", 5: "cinq", 6: "six", 7: "sept", 8: "huit", 9: "neuf", 10: "dix"}

EFFECTIF_COLUMNS = ["H", "I", "J", "K", "L", "M", "N"]
EFFECTIF_SPREAD_COLUMNS = ["H", "J", "L", "N", "P", "R", "T"]
EFFECTIF_GENDER_COLUMNS = ["P", "R"]

BILAN_HL_MAP = {8: 46, 9: 47, 11: 48, 12: 49, 13: 50, 15: 51, 16: 52, 18: 53, 20: 54, 22: 55, 23: 56, 24: 57, 26: 58, 27: 59, 28: 60, 29: 61, 30: 62, 31: 63, 32: 64, 33: 65, 34: 66, 35: 67, 36: 68, 37: 69, 38: 70, 39: 71, 40: 72, 41: 73, 42: 74}
BILAN_K_MAP = {50: 46, 51: 47, 52: 48, 53: 49, 54: 50, 55: 51, 56: 52, 57: 53, 58: 54, 59: 55, 60: 56, 61: 57, 62: 58, 63: 59, 64: 60, 65: 61, 66: 62, 67: 63, 68: 64, 69: 65, 70: 66, 71: 67, 72: 68, 73: 69, 74: 70, 75: 71, 76: 72, 78: 74}
BILAN_J_ROWS = [139, 141, 142, 143, 144, 145, 146, 147, 149, 150, 151, 152, 153, 154, 156, 157, 158, 159, 160, 162, 163, 163, 164, 165, 166, 167, 168]

RATIO_MAP = {11: 182, 13: 184, 15: 187, 17: 189, 19: 191, 22: 196, 24: 199, 28: 204, 30: 207, 32: 210, 34: 213, 36: 216, 38: 219, 42: 224, 46: 229, 49: 232, 52: 235, 57: 240, 60: 243, 63: 246, 68: 251, 71: 254, 74: 257, 80: 261, 83: 264}
RATIO_TARGET_COLUMNS = ["P", "R", "T", "V", "X", "Z", "AB"]
RATIO_SOURCE_COLUMNS = ["E", "F", "G", "H", "I", "J", "K"]


def zero_if_missing(value):
    return 0 if pd.isna(value) else value


def nombre_disponible(value):
    """Cellule vide : 0, comme zero_if_missing. Texte non numérique (« N/A » de la
    centrale, donnée non déclarée) : None, la donnée est indisponible."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return 0
    nombre = pd.to_numeric(value, errors="coerce")
    return None if pd.isna(nombre) else nombre


def part_disponible(numerator, denominator, digits=1):
    return "N/A" if numerator is None or denominator is None else f"{safe_pct(numerator, denominator, digits)}%"


def normalize_city(value) -> str:
    city = "" if pd.isna(value) else str(value).strip().upper()
    if city in MISSING_CITY_VALUES:
        return "AUTRES"

    city = city.replace("\xa0", " ")
    city = re.sub(r"\s+", " ", city).strip()
    if "BP" in city:
        normalized = re.sub(r"\b\d+\s*BP\s*\d*", " BP ", city)
        match = re.search(r"\bBP\s*(?:\d+\s*)?([A-ZÀÂÄÉÈÊËÎÏÔÖÙÛÜÇ' -]+?)(?:\s*\(|$)", normalized)
        if match:
            city = match.group(1).strip()

    city = re.sub(r"\([^)]*\)", "", city)
    city = re.sub(r"[^A-ZÀÂÄÉÈÊËÎÏÔÖÙÛÜÇ' -]", " ", city)
    city = re.sub(r"\s+", " ", city).strip()
    city = CITY_ALIASES.get(city, city)
    return "AUTRES" if city in MISSING_CITY_VALUES else city


def safe_pct(numerator, denominator, digits=1):
    denominator = zero_if_missing(denominator)
    if denominator == 0:
        return 0
    return round(100 * zero_if_missing(numerator) / denominator, digits)


def sepm(value):
    return f"{int(float(zero_if_missing(value))):,}".replace(",", " ")


def mont(value):
    value = zero_if_missing(value)
    try:
        value = float(value)
    except (TypeError, ValueError):
        return sepm(0)
    for divisor, unit in ((1e9, "Milliards"), (1e6, "Millions")):
        if abs(value) >= divisor:
            amount = f"{value / divisor:,.2f}".rstrip("0").rstrip(".")
            return f"{amount.replace(',', ' ').replace('.', ',')} {unit}"
    return sepm(value)


def montant_disponible(value):
    nombre = pd.to_numeric(value, errors="coerce")
    return "N/A" if pd.isna(nombre) else mont(nombre)


def majmin(text):
    result = ""
    for token in str(text).split(" "):
        if "D'" in token:
            part = token[:2].lower() + token[2:]
        elif "QU'" in token:
            part = token[:3].lower() + token[3:]
        else:
            part = token
        result += (" " if result else "") + (part.lower() if len(part) < 3 else part[0] + part[1:].lower())
    return result


def convltc(value):
    if value is None:
        return 0
    if isinstance(value, (int, float)) and not pd.isna(value):
        return int(value)
    text = str(value).replace(" ", "").replace("\xa0", "")
    if not text:
        return 0
    try:
        return int(float(text))
    except ValueError:
        return 0


def col_idx(column):
    return column if isinstance(column, int) else column_index_from_string(column)


def read_block(ws, start_row, end_row, start_col, end_col):
    return [
        list(row)
        for row in ws.iter_rows(
            min_row=start_row,
            max_row=end_row,
            min_col=col_idx(start_col),
            max_col=col_idx(end_col),
            values_only=True,
        )
    ]


def write_rows_to_columns(ws, start_row, columns, rows):
    target_columns = [col_idx(column) for column in columns]
    for row_offset, values in enumerate(rows):
        row_number = start_row + row_offset
        for column_number, value in zip(target_columns, values):
            ws.cell(row=row_number, column=column_number, value=value)


def append_text(ws, cell_ref, text):
    ws[cell_ref] = f"{ws[cell_ref].value or ''}{text}"


def clear_range(ws, start_row, end_row, start_col, end_col):
    if end_row < start_row:
        return
    for row in ws.iter_rows(min_row=start_row, max_row=end_row, min_col=col_idx(start_col), max_col=col_idx(end_col)):
        for cell in row:
            if not isinstance(cell, MergedCell):
                cell.value = None


# Feuilles du modèle image économique remplies pour chaque unité.
FEUILLES_MODELE = ("Analyse", "EffectifSalaire", "BilanTFT", "Ratio (2)", "ClassementVA", "ClassementCA")


def verifier_modele(template_path: Path):
    """Échoue immédiatement si le modèle n'est pas un modèle image économique, avant
    le calcul de la première unité (plusieurs dizaines de secondes)."""
    try:
        workbook = load_workbook(template_path, read_only=True)
        feuilles = workbook.sheetnames
        workbook.close()
    except (BadZipFile, InvalidFileException, KeyError, OSError, ValueError) as exc:
        raise ValueError(f"Le modèle image économique est invalide: {template_path}") from exc
    manquantes = [nom for nom in FEUILLES_MODELE if nom not in feuilles]
    if manquantes:
        raise ValueError(
            "Le modèle chargé n'est pas un modèle image économique : feuilles absentes "
            + ", ".join(f"« {nom} »" for nom in manquantes) + "."
        )


def require_sheet(workbook, sheet_name):
    if sheet_name not in workbook.sheetnames:
        raise KeyError(f"La feuille '{sheet_name}' est absente du modèle image économique.")
    return workbook[sheet_name]


def save_workbook_atomic(workbook, path: Path):
    temp_path = path.with_name(f".{path.stem}.tmp{path.suffix}")
    if temp_path.exists():
        temp_path.unlink()
    try:
        workbook.save(temp_path)
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            temp_path.unlink()


def load_target_workbook(template_path: Path, target_path: Path):
    target_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(template_path, target_path)
    try:
        return load_workbook(target_path, keep_links=False)
    except (BadZipFile, KeyError, OSError) as exc:
        raise ValueError(f"Le modèle image économique est invalide: {template_path}") from exc


def unit_prefix(niveau: str) -> str:
    return {"division": "DIVISION", "groupe": "GROUPE", "activite": "ACTIVITE"}[niveau]


def load_labels(niveau: str) -> dict[str, str]:
    sheet = unit_prefix(niveau)
    if DEFAULT_CIAP_PATH.exists():
        labels_df = pd.read_excel(DEFAULT_CIAP_PATH, sheet_name=sheet, usecols=["code", "libelle"])
        labels_df["code"] = labels_df["code"].astype(str).str.strip()
        labels_df["libelle"] = labels_df["libelle"].fillna("").str.replace("\n", " ", regex=False).str.strip()
        return {code: majmin(label) for code, label in zip(labels_df["code"], labels_df["libelle"])}
    return {}


def numeric_expr(column: str) -> str:
    return f"COALESCE(TRY_CAST(REPLACE(REPLACE(CAST({column} AS VARCHAR), ' ', ''), ',', '.') AS DOUBLE), 0)"


def load_enterprises_from_duckdb(database_path: str, niveau: str) -> pd.DataFrame:
    if niveau == "division":
        unit_expr = "e.COD_DIV_ACTI"
        joins = ""
    elif niveau == "groupe":
        unit_expr = "sec.COD_SDIV_ACTI"
        joins = "LEFT JOIN secteur_activite sec ON e.COD_SECT_ACTI = sec.COD_SECT_ACTI"
    else:
        unit_expr = "e.COD_SECT_ACTI"
        joins = ""

    value = numeric_expr("r.MNT_NET_EXO")
    eff_value = numeric_expr("ext.TOT_EFECT_EXT")
    query = f"""
        WITH rn_source AS ({resultats_declares_sql()}), resultat_vars AS (
            SELECT
                r.NCC,
                SUM(CASE WHEN r.CODE = 'XB' THEN {value} ELSE 0 END) AS XB,
                SUM(CASE WHEN r.CODE = 'KA' THEN {value} ELSE 0 END) AS KA,
                SUM(CASE WHEN r.CODE = 'KB' THEN {value} ELSE 0 END) AS KB,
                SUM(CASE WHEN r.CODE = 'XC' THEN {value} ELSE 0 END) AS XC,
                SUM(CASE WHEN r.CODE = 'VA' THEN {value} ELSE 0 END) AS VA,
                SUM(CASE WHEN r.CODE = 'KX' THEN {value} ELSE 0 END) AS KX,
                SUM(CASE WHEN r.CODE = 'JA' THEN {value} ELSE 0 END) AS JA,
                SUM(CASE WHEN r.CODE = 'JB' THEN {value} ELSE 0 END) AS JB,
                SUM(CASE WHEN r.CODE = 'JC' THEN {value} ELSE 0 END) AS JC,
                SUM(CASE WHEN r.CODE = 'JD' THEN {value} ELSE 0 END) AS JD,
                SUM(CASE WHEN r.CODE = 'JE' THEN {value} ELSE 0 END) AS JE,
                SUM(CASE WHEN r.CODE = 'JF' THEN {value} ELSE 0 END) AS JF,
                SUM(CASE WHEN r.CODE = 'JG' THEN {value} ELSE 0 END) AS JG,
                SUM(CASE WHEN r.CODE = 'XI' THEN {value} ELSE 0 END) AS XI,
                SUM(CASE WHEN r.CODE = 'VB' THEN {value} ELSE 0 END) AS VB,
                SUM(CASE WHEN r.CODE = 'VC' THEN {value} ELSE 0 END) AS VC
            FROM resultat r
            GROUP BY r.NCC
        ),
        effectifs AS (
            -- YO = effectif total general (personnel interne + externe). Les autres
            -- categories (YA..YN) se recouvrent : les additionner compterait les
            -- memes salaries plusieurs fois.
            SELECT ext.NCC, SUM({eff_value}) AS Effectif
            FROM effectif_externe_facture ext
            WHERE ext.CODE = 'YO'
            GROUP BY ext.NCC
        )
        SELECT
            CAST({unit_expr} AS VARCHAR) AS Division,
            CAST(e.NCC AS VARCHAR) AS NCC,
            CAST(e.COD_SECT_ACTI AS VARCHAR) AS COD_SECT_ACTI,
            COALESCE(NULLIF(TRIM(CAST(e.RAISON_SOCIALE AS VARCHAR)), ''), CAST(e.NCC AS VARCHAR)) AS RAISON_SOCIALE,
            COALESCE(NULLIF(TRIM(CAST(e.SIGLE_ENT AS VARCHAR)), ''), COALESCE(NULLIF(TRIM(CAST(e.RAISON_SOCIALE AS VARCHAR)), ''), CAST(e.NCC AS VARCHAR))) AS SIGLE_ENT,
            CAST(e.VILLE_ENT AS VARCHAR) AS Ville,
            -- Lignes fixes du tableau 1 de la maquette (LEGAL_ORDER), selon le dictionnaire des formes juridiques.
            {categorie_juridique_sql("e.COD_FRM_JUR")} AS Forme_Juridique,
            COALESCE(rv.XB, 0) + COALESCE(rv.KA, 0) + COALESCE(rv.KB, 0) AS Chiffre_Affaire,
            COALESCE(rv.XC, 0) + COALESCE(rv.VA, 0) + COALESCE(rv.KX, 0)
                - (COALESCE(rv.JA, 0) + COALESCE(rv.JB, 0) + COALESCE(rv.JD, 0) + COALESCE(rv.JE, 0) + COALESCE(rv.JF, 0)) AS Valeur_Ajoutee,
            rn.resultat_net AS Resultat,
            COALESCE(ef.Effectif, 0) AS Effectif
        FROM entreprise e
        {joins}
        LEFT JOIN resultat_vars rv ON e.NCC = rv.NCC
        LEFT JOIN rn_source rn ON e.NCC = rn.identifiant
        LEFT JOIN effectifs ef ON e.NCC = ef.NCC
        WHERE {unit_expr} IS NOT NULL
          AND e.COD_SECT_ACTI <> '{CODE_ACTIVITE_NON_RENSEIGNEE}'
        -- Les classements (tris stables) départagent les ex æquo par cet ordre : raison sociale, puis NCC.
        ORDER BY 4, 2
    """
    with duckdb.connect(database_path, read_only=True) as conn:
        preparer_population(conn)
        enterprises = conn.execute(query).fetchdf()

    enterprises["Division"] = enterprises["Division"].fillna("").astype(str).str.strip()
    enterprises["COD_SECT_ACTI"] = enterprises["COD_SECT_ACTI"].fillna("").astype(str).str.strip()
    enterprises["Ville"] = enterprises["Ville"].apply(normalize_city)
    enterprises["Taille_Entreprise"] = enterprises.apply(classify_size, axis=1)
    return enterprises


def classify_size(row) -> str:
    """Première taille dont le chiffre d'affaires ou l'emploi (effectif total YO) atteint le seuil."""
    ca = zero_if_missing(row.get("Chiffre_Affaire", 0))
    emploi = zero_if_missing(row.get("Effectif", 0))
    if ca > 1_000_000_000 or emploi >= 200:
        return "Grandes Entreprises"
    if ca > 150_000_000 or emploi > 50:
        return "Moyennes Entreprises"
    if ca > 30_000_000 or emploi > 10:
        return "Petites Entreprises"
    return "Micro-entreprises"


def build_legal_table(entd):
    table = pd.crosstab(entd["Forme_Juridique"], entd["Taille_Entreprise"])
    table = table.reindex(index=LEGAL_ORDER, columns=SIZE_LABELS, fill_value=0)
    table["Total"] = table.sum(axis=1)
    table = table.reset_index(names="Code_Juridique")
    size_counts = entd["Taille_Entreprise"].value_counts()
    total_row = pd.DataFrame([{
        "Code_Juridique": "Total",
        **{label: int(size_counts.get(label, 0)) for label in SIZE_LABELS},
        "Total": int(len(entd)),
    }])
    return pd.concat([table, total_row], ignore_index=True)


def villes_principales(villes: pd.Series) -> list[str]:
    """Villes de l'unité qui comptent le plus d'entreprises ; à égalité, par ordre alphabétique."""
    nombres = villes[villes != "AUTRES"].value_counts()
    return sorted(nombres.index, key=lambda ville: (-nombres[ville], ville))[:TOP_CITY_COUNT]


def build_geo_table(entd):
    source = entd.copy()
    source["Ville_geo"] = source["Ville"].apply(normalize_city)
    top_cities = villes_principales(source["Ville_geo"])
    source["Ville_geo"] = source["Ville_geo"].where(source["Ville_geo"].isin(top_cities), "AUTRES")
    geo = source.groupby("Ville_geo", dropna=False).agg(**{
        "Nombre d'entreprises": ("Ville_geo", "size"),
        "Effectif Salarié": ("Effectif", "sum"),
        "CA HT": ("Chiffre_Affaire", "sum"),
        "Résultat net": ("Resultat", lambda valeurs: valeurs.sum(min_count=1)),
    })
    geo = geo.reindex([*top_cities, "AUTRES"], fill_value=0).reset_index(names="Localité")
    total_row = pd.DataFrame([{
        "Localité": "TOTAL",
        "Nombre d'entreprises": int(len(entd)),
        "Effectif Salarié": entd["Effectif"].sum(),
        "CA HT": entd["Chiffre_Affaire"].sum(),
        "Résultat net": entd["Resultat"].sum(min_count=1),
    }])
    return pd.concat([geo, total_row], ignore_index=True)


def build_size_table(entd):
    size = entd.groupby("Taille_Entreprise", dropna=False).agg(**{
        "Nombre d'entreprises": ("Taille_Entreprise", "size"),
        "Effectif Salarié": ("Effectif", "sum"),
        "CA HT": ("Chiffre_Affaire", "sum"),
        "VA HT": ("Valeur_Ajoutee", "sum"),
        "Résultat Net": ("Resultat", lambda valeurs: valeurs.sum(min_count=1)),
    })
    size = size.reindex(SIZE_LABELS, fill_value=0)
    rows = []
    for code, label in SIZE_CODE_TO_LABEL.items():
        current = size.loc[label]
        rows.append({
            "Taille": code,
            "Nombre d'entreprises": int(current["Nombre d'entreprises"]),
            "Effectif Salarié": current["Effectif Salarié"],
            "CA HT": current["CA HT"],
            "VA HT": current["VA HT"],
            "Résultat Net": current["Résultat Net"],
        })
    rows.append({
        "Taille": "TOTAL",
        "Nombre d'entreprises": int(len(entd)),
        "Effectif Salarié": entd["Effectif"].sum(),
        "CA HT": entd["Chiffre_Affaire"].sum(),
        "VA HT": entd["Valeur_Ajoutee"].sum(),
        "Résultat Net": entd["Resultat"].sum(min_count=1),
    })
    return pd.DataFrame(rows)


def appliquer_totaux_centrale(geo_table, size_table, source_totals):
    """Lignes TOTAL des tableaux 2 et 3 : totaux de la centrale. Renvoie aussi les écarts avec la somme des entreprises.

    Un écart n'est attribué à aucune localité ni à aucune taille : il est signalé (voir ``alerte_ecarts``).
    """
    geo_table = geo_table.copy()
    size_table = size_table.copy()
    ecarts = []
    indicateurs = [
        ("effectif", "effectif", "Effectif Salarié", "Effectif Salarié"),
        ("ca", "chiffre d'affaires", "CA HT", "CA HT"),
        ("va", "valeur ajoutée", None, "VA HT"),
        ("resultat", "résultat net", "Résultat net", "Résultat Net"),
    ]
    for cle, libelle, colonne_geo, colonne_taille in indicateurs:
        total = pd.to_numeric(source_totals[cle], errors="coerce")
        somme = pd.to_numeric(size_table.loc[size_table["Taille"] == "TOTAL", colonne_taille].iloc[0], errors="coerce")
        somme = 0 if pd.isna(somme) else somme
        # En dessous du centime : arrondi des sommes, pas un écart entre les déclarations.
        if abs((0 if pd.isna(total) else total) - somme) >= 0.01:
            centrale_texte, ecart_texte = ("N/A", "N/A") if pd.isna(total) else (montant_exact(total), montant_exact(total - somme))
            ecarts.append(f"{libelle} : centrale {centrale_texte}, somme des entreprises {montant_exact(somme)}, écart {ecart_texte}")
        for table, colonne, categorie in ((size_table, colonne_taille, "Taille"), (geo_table, colonne_geo, "Localité")):
            if colonne is None:
                continue
            if pd.isna(total):
                table[colonne] = float("nan")
            else:
                table.loc[table[categorie] == "TOTAL", colonne] = total
    return geo_table, size_table, ecarts


def montant_exact(valeur) -> str:
    return f"{valeur:,.2f}".replace(",", " ").replace(".", ",").removesuffix(",00")


def alerte_ecarts(ecarts: dict[str, list[str]]) -> list[str]:
    """Une ligne par unité en écart, les premières seulement : le journal affiché est limité en taille."""
    lignes = [f"{PREFIXE_ALERTE} {unite} : {' ; '.join(details)}." for unite, details in sorted(ecarts.items())]
    reste = len(lignes) - ALERTES_MAX
    return lignes if reste <= 0 else [*lignes[:ALERTES_MAX], f"{PREFIXE_ALERTE} {reste} autre(s) unité(s) en écart."]


def populate_effectif_sheet(ws, source_ws, label, exercice):
    write_rows_to_columns(ws, 13, EFFECTIF_COLUMNS, read_block(source_ws, 8, 14, "C", "I"))
    write_rows_to_columns(ws, 33, EFFECTIF_SPREAD_COLUMNS, read_block(source_ws, 20, 26, "C", "I"))
    write_rows_to_columns(ws, 50, EFFECTIF_COLUMNS, read_block(source_ws, 31, 38, "C", "I"))
    write_rows_to_columns(ws, 50, EFFECTIF_GENDER_COLUMNS, read_block(source_ws, 31, 37, "J", "K"))
    # Seul un total général « N/A » (aucun effectif déclaré) rend le commentaire indisponible. Le total
    # déclaré, une ligne « N/A » est une ligne qu'aucune entreprise n'a remplie : elle compte pour 0,
    # comme le fait le total (ex. personnel extérieur limité aux cadres).
    total = nombre_disponible(ws["N57"].value)
    if total is None:
        ws["A2"] = f"En {exercice}, l'effectif total de l'activité {label} est indisponible (N/A)."
        return "N/A"

    def declare(*cellules):
        return sum(nombre_disponible(ws[cellule].value) or 0 for cellule in cellules)

    cadres = declare("N13", "N14", "N50", "N51")
    techniciens = declare("N52", "N15")
    ouvriers = declare("N53", "N16")
    femmes = declare("I57", "K57", "M57")
    nationaux = declare("H57", "I57")
    categories = [("Cadres", cadres), ("Techniciens", techniciens), ("Ouvriers", ouvriers)]
    majoritaire = max(categories, key=lambda item: item[1])[0]
    ws["A2"] = (
        f"En {exercice}, l'activité {label} comptait un total de {sepm(total)} employés. "
        f"Les cadres représentaient {sepm(cadres)} soit {safe_pct(cadres, total, 1)}%, les techniciens {sepm(techniciens)} "
        f"soit {safe_pct(techniciens, total, 1)}%, et les {majoritaire.lower()} constituaient la catégorie dominante. "
        f"Les nationaux représentaient {safe_pct(nationaux, total, 1)}% et les femmes {safe_pct(femmes, total, 1)}% de l'effectif."
    )
    return total


def populate_bilan_sheet(ws, source_ws, label, exercice):
    bilan_rows = {row_number: values for row_number, values in enumerate(read_block(source_ws, 46, 74, "C", "J"), start=46)}
    for target_row, source_row in BILAN_HL_MAP.items():
        ws[f"H{target_row}"] = bilan_rows[source_row][0]
        ws[f"L{target_row}"] = bilan_rows[source_row][1]
    for target_row, source_row in BILAN_K_MAP.items():
        ws[f"K{target_row}"] = bilan_rows[source_row][7]
    for target_row, row_values in enumerate(read_block(source_ws, 84, 125, "I", "I"), start=88):
        ws[f"L{target_row}"] = row_values[0]
    bilan_j_rows = {row_number: values[0] for row_number, values in enumerate(read_block(source_ws, 140, 169, "I", "I"), start=140)}
    for target_row in BILAN_J_ROWS:
        ws[f"J{target_row}"] = bilan_j_rows[target_row + 1]
    # Une valeur « N/A » de la centrale (total non déclaré) est rapportée comme telle, sans calcul.
    values = [nombre_disponible(ws[cellule].value) for cellule in ("H29", "H42", "L36", "K72", "K64", "K78")]
    bfr = None if values[2] is None or values[3] is None else values[2] - values[3]
    ws["A1"] = (
        f"En {exercice}, l'activité {label} présente un actif immobilisé de {'N/A' if values[0] is None else mont(values[0])} FCFA, "
        f"soit {part_disponible(values[0], values[1], 2)} de l'actif total. "
    )
    append_text(ws, "A1", f"Le besoin en fonds de roulement ressort à {'N/A' if bfr is None else mont(bfr)} FCFA. ")
    append_text(ws, "A1", f"Le coefficient d'endettement est estimé à {part_disponible(values[4], values[5], 2)}.")
    resultat = pd.to_numeric(ws["L129"].value, errors="coerce")
    resultat = None if pd.isna(resultat) else float(resultat)
    bilan_totals = (
        pd.to_numeric(ws["L95"].value, errors="coerce"),
        pd.to_numeric(ws["L109"].value, errors="coerce"),
        pd.to_numeric(ws["L111"].value, errors="coerce"),
        resultat,
        ws["J139"].value,
        ws["J141"].value,
        ws["J167"].value,
        zero_if_missing(ws["J169"].value),
    )
    ws["A83"] = (
        f"En {exercice}, le chiffre d'affaires de l'activité {label} s'établit à {montant_disponible(bilan_totals[0])} FCFA. "
        f"L'excédent brut d'exploitation est de {montant_disponible(bilan_totals[2])} FCFA. "
    )
    append_text(ws, "A83", "Le résultat net est indisponible (N/A)." if resultat is None
                else f"Le résultat net est de {mont(resultat)} FCFA.")
    tft_comments = []
    for metric, value in zip(
        ("La trésorerie nette initiale", "La capacité d'autofinancement", "Le flux de trésorerie net"),
        bilan_totals[4:7],
    ):
        number = pd.to_numeric(value, errors="coerce")
        if pd.isna(number):
            tft_comments.append(f"{metric} est indisponible (N/A).")
        else:
            tft_comments.append(f"{metric} est de {mont(number)} FCFA.")
    ws["A134"] = " ".join(tft_comments)
    return {"ca": bilan_totals[0], "va": bilan_totals[1], "resultat": bilan_totals[3]}


def populate_ratio_sheet(ws, source_ws, label, exercice):
    ws["A23"] = "Immobilisations nettes"
    ws["G22"] = "(CAF / immobilisations nettes en %)"
    ws["G68"] = "(Productivité par salarié, en million CFA, NORMAL)"
    ratio_rows = {row_number: values for row_number, values in enumerate(read_block(source_ws, 182, 264, "E", "K"), start=182)}
    for target_row, source_row in RATIO_MAP.items():
        write_rows_to_columns(ws, target_row, RATIO_TARGET_COLUMNS, [ratio_rows[source_row]])
    def percentage_text(value):
        if pd.isna(value):
            return "N/A"
        try:
            number = float(str(value).replace(" ", "").replace("\xa0", "").replace(",", "."))
        except (TypeError, ValueError):
            return "N/A"
        if pd.isna(number):
            return "N/A"
        number = round(number, 2)
        return f"{int(number) if number.is_integer() else number}%"

    values = [percentage_text(ws[cell].value) for cell in ("P11", "R11", "Z11", "P13", "P15", "R15", "Z15", "P80")]
    ws["A2"] = (
        f"Le tableau fournit les principaux ratios financiers de l'activité {label} en {exercice}. "
        f"Le coefficient d'immobilisation moyen est de {values[0]}, avec des extrêmes de {values[1]} à {values[2]}. "
        f"Le coefficient d'indépendance financière moyen est de {values[3]} et le coefficient d'endettement de {values[4]}. "
        f"La proportion moyenne du personnel ivoirien est de {values[7]}."
    )


def populate_analyse_sheet(ws, label, legal_table, geo_table, size_table, source_totals, exercice) -> list[str]:
    """Remplit la feuille Analyse et renvoie les écarts entre les totaux de la centrale et la somme des entreprises."""
    write_rows_to_columns(ws, 10, list(LEGAL_COLUMNS.values()), legal_table[list(LEGAL_COLUMNS)].values.tolist())
    for ligne in range(10, 16):  # G et H, défusionnées dans la maquette, y ont perdu le centrage des autres colonnes
        for colonne in ("G", "H"):
            ws[f"{colonne}{ligne}"].alignment = copy(ws[f"E{ligne}"].alignment)
    geo_table, size_table, ecarts = appliquer_totaux_centrale(geo_table, size_table, source_totals)
    for table, colonnes in ((geo_table, ("Effectif Salarié", "CA HT", "Résultat net")),
                            (size_table, ("Effectif Salarié", "CA HT", "VA HT", "Résultat Net"))):
        for colonne in colonnes:
            table[colonne] = table[colonne].astype(object).where(table[colonne].notna(), "N/A")
    geo_columns = ["Localité", "Nombre d'entreprises", "Effectif Salarié", "CA HT", "Résultat net"]
    clear_range(ws, 25, 39, "A", "G")
    named_cities = geo_table.loc[~geo_table["Localité"].isin(["AUTRES", "TOTAL"])]
    write_rows_to_columns(ws, 25, ["A", "C", "D", "E", "G"], named_cities[geo_columns].values.tolist())
    for ligne in range(25, 38):  # unité de moins de 13 villes : pas de lignes vides avant AUTRES
        ws.row_dimensions[ligne].hidden = ligne >= 25 + len(named_cities)
    for label_geo, target_row in (("AUTRES", 38), ("TOTAL", 39)):
        write_rows_to_columns(ws, target_row, ["A", "C", "D", "E", "G"], geo_table.loc[geo_table["Localité"] == label_geo, geo_columns].values.tolist())
    ws.page_setup.fitToHeight = 1  # le sommaire prévoit la feuille sur une seule page
    write_rows_to_columns(ws, 49, ["B", "C", "D", "F", "H"], size_table[["Nombre d'entreprises", "Effectif Salarié", "CA HT", "VA HT", "Résultat Net"]].values.tolist())
    total_mask = legal_table["Code_Juridique"].astype(str).str.strip().str.upper().eq("TOTAL")
    legal_sorted = legal_table.loc[~total_mask & legal_table["Total"].gt(0)].sort_values(by="Total", ascending=False, kind="stable")
    top_forms = legal_sorted.head(3)["Code_Juridique"].tolist()
    enterprise_count = int(legal_table.loc[total_mask, "Total"].iloc[0]) if total_mask.any() else int(legal_sorted["Total"].sum())
    ws["A1"] = f"En {exercice}, l'activité {label} compte {enterprise_count} entreprises."
    if top_forms:
        forms_text = top_forms[0] if len(top_forms) == 1 else f"{', '.join(top_forms[:-1])} et {top_forms[-1]}"
        append_text(ws, "A1", f" Les formes juridiques les plus représentées sont : {forms_text}.")
    else:
        append_text(ws, "A1", " Aucune forme juridique n'est renseignée.")
    size_distribution = legal_table.iloc[-1][SIZE_LABELS].astype(int).sort_values(ascending=False, kind="stable")
    effectifs_tailles = [f"{nombre} {taille}" for taille, nombre in size_distribution.items()]
    ws["A17"] = f"Par taille, on observe {', '.join(effectifs_tailles[:-1])} et {effectifs_tailles[-1]}."
    geo_ranked = geo_table.loc[~geo_table["Localité"].isin(["AUTRES", "TOTAL"]) & geo_table["Nombre d'entreprises"].gt(0)].sort_values(by="Nombre d'entreprises", ascending=False, kind="stable")
    if geo_ranked.empty:
        ws["A41"] = "La répartition disponible ne permet pas d'identifier une localité dominante."
    else:
        nombres = geo_ranked["Nombre d'entreprises"]
        premieres = geo_ranked.loc[nombres == nombres.iloc[0], "Localité"].tolist()
        if len(premieres) == 1:
            ws["A41"] = f"La localité qui regroupe le plus d'entreprises renseignées est {premieres[0]}."
        else:
            ws["A41"] = f"Les localités qui regroupent le plus d'entreprises renseignées sont, à égalité, {', '.join(premieres[:-1])} et {premieres[-1]}."
    if pd.isna(pd.to_numeric(source_totals["resultat"], errors="coerce")):
        append_text(ws, "A41", " Le résultat net agrégé est indisponible (N/A).")
    else:
        append_text(ws, "A41", f" Le résultat net agrégé est de {mont(source_totals['resultat'])} FCFA.")
    size_detail = size_table.loc[size_table["Taille"] != "TOTAL"]
    present_sizes = size_detail.loc[size_detail["Nombre d'entreprises"].gt(0)]
    va_source = pd.to_numeric(source_totals["va"], errors="coerce")
    if pd.isna(va_source):
        ws["A55"] = "La valeur ajoutée agrégée est indisponible (N/A)."
    elif va_source < 0:
        ws["A55"] = f"La valeur ajoutée agrégée est négative et s'élève à {mont(source_totals['va'])} FCFA."
        if not present_sizes.empty:
            contributions = [
                f"les {SIZE_CODE_TO_LABEL[row['Taille']]} affichent {mont(row['VA HT'])} FCFA"
                for _, row in present_sizes.iterrows()
            ]
            append_text(ws, "A55", f" Par taille, {', '.join(contributions)}.")
    elif source_totals["va"] == 0 or present_sizes.empty:
        ws["A55"] = f"La valeur ajoutée agrégée s'élève à {mont(source_totals['va'])} FCFA."
    else:
        top_size = present_sizes.sort_values(by="VA HT", ascending=False, kind="stable").iloc[0]
        ws["A55"] = (
            f"La valeur ajoutée de {mont(source_totals['va'])} FCFA est réalisée à {safe_pct(top_size['VA HT'], source_totals['va'], 1)}% "
            f"par les {SIZE_CODE_TO_LABEL[top_size['Taille']]}."
        )
    pme_rows = present_sizes.loc[present_sizes["Taille"].isin(SIZE_CODES_PME)]
    if not pme_rows.empty and pd.notna(pd.to_numeric(source_totals["ca"], errors="coerce")):
        pme_ca = pme_rows["CA HT"].sum()
        append_text(ws, "A55", f" Les PME (micro, petites et moyennes entreprises) contribuent à {safe_pct(pme_ca, size_detail['CA HT'].sum(), 1)}% du chiffre d'affaires.")
    return ecarts


def populate_classement_va(ws, entd, label, exercice):
    entd_va = entd.sort_values(by="Valeur_Ajoutee", ascending=False, kind="stable")
    va_rows = [[row.RAISON_SOCIALE, row.SIGLE_ENT, row.COD_SECT_ACTI, row.Ville, row.Valeur_Ajoutee] for row in entd_va.itertuples(index=False)]
    clear_range(ws, 6, max(ws.max_row, 5 + len(va_rows)), "A", "E")
    write_rows_to_columns(ws, 6, ["A", "B", "C", "D", "E"], va_rows)
    ws.print_area = f"A1:E{5 + len(va_rows)}"
    top_limit = min(10, len(entd_va))
    abidjan_count = int((entd_va.head(top_limit)["Ville"] == "ABIDJAN").sum())
    ws["A1"] = (
        f"En {exercice}, le classement des entreprises selon la valeur ajoutée dans l'activité {label} montre que "
        f"{NUMBER_WORDS.get(abidjan_count, abidjan_count)} des {top_limit} premières entreprises sont implantées à Abidjan."
    )


def part_marche_top(series, limit):
    total = series.sum()
    if total == 0:
        return 0
    return round(series.head(limit).sum() / total * 100, 2)


def populate_classement_ca(ws, entd):
    entd_ca = entd.sort_values(by="Chiffre_Affaire", ascending=False, kind="stable")
    ca_rows = [[index, row.RAISON_SOCIALE, row.SIGLE_ENT, row.COD_SECT_ACTI, row.Ville, row.Chiffre_Affaire] for index, row in enumerate(entd_ca.itertuples(index=False), start=1)]
    clear_range(ws, 14, max(ws.max_row, 13 + len(ca_rows)), "A", "F")
    write_rows_to_columns(ws, 14, ["A", "B", "C", "D", "E", "F"], ca_rows)
    ws.print_area = f"A1:F{13 + len(ca_rows)}"
    ca_series = entd_ca["Chiffre_Affaire"].fillna(0)
    ws["C3"] = part_marche_top(ca_series, 3)
    ws["C5"] = part_marche_top(ca_series, 5)
    ws["C7"] = part_marche_top(ca_series, 10)
    ws["C9"] = part_marche_top(ca_series, 20)


def generate_centrale_sources(database_path: str, niveau: str, codes: list[str], source_path: Path) -> None:
    """Tableaux de la centrale de toutes les unités, calculés en une seule passe : une feuille par unité."""
    source_workbook = Workbook()
    source_workbook.remove(source_workbook.active)
    for code in codes:
        source_workbook.create_sheet(f"{unit_prefix(niveau)} {code}")
    source_workbook.save(source_path)
    source_workbook.close()

    if niveau == "activite":
        ok = centrale.centrale_secteur(database_path, "", "", database_path, str(source_path), secteurs_selectionnes=codes)
    else:
        ok = centrale.centrale_division(database_path, "", "", database_path, str(source_path), divisions_selectionnees=codes, niveau_agregation=niveau)
    if not ok:
        raise RuntimeError(f"La génération interne des tableaux source a échoué ({len(codes)} unité(s), niveau {niveau}).")


def lire_sources(source_path: Path, niveau: str, codes: list[str]) -> dict[str, dict]:
    """Cellules remplies {(ligne, colonne): valeur} de la feuille de chaque unité."""
    source_wb = load_workbook(source_path, data_only=True, keep_links=False, read_only=True)
    try:
        noms = {code: f"{unit_prefix(niveau)} {code}" for code in codes}
        absentes = [nom for nom in noms.values() if nom not in source_wb.sheetnames]
        if absentes:
            raise KeyError(f"Feuilles source absentes du classeur temporaire : {', '.join(absentes)}.")
        return {
            code: {
                (ligne, colonne): valeur
                for ligne, valeurs in enumerate(source_wb[nom].iter_rows(values_only=True), start=1)
                for colonne, valeur in enumerate(valeurs, start=1)
                if valeur is not None
            }
            for code, nom in noms.items()
        }
    finally:
        source_wb.close()


def infer_exercice(database_path: str) -> str:
    with duckdb.connect(database_path, read_only=True) as conn:
        row = conn.execute(
            """
            SELECT EXERCICE
            FROM resultat
            WHERE EXERCICE IS NOT NULL
            GROUP BY EXERCICE
            ORDER BY COUNT(*) DESC
            LIMIT 1
            """
        ).fetchone()
    return str(row[0]) if row and row[0] is not None else ""


def output_path_for(output_dir: Path, niveau: str, code: str, exercice: str, size: int) -> Path:
    suffix = "_PT" if size < 3 else ""
    return output_dir / f"Image Economique({unit_prefix(niveau)} {code}) {exercice}{suffix}.xlsx"


def package_outputs(outputs: list[Path], output_dir: Path, niveau: str, exercice: str) -> Path:
    if len(outputs) == 1:
        return outputs[0]
    zip_path = output_dir / f"Images_Economiques_{unit_prefix(niveau)}_{exercice}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in outputs:
            archive.write(path, arcname=path.name)
    return zip_path


def remplir_image(travail: dict, commun: dict) -> list[str]:
    """Remplit et enregistre le classeur d'une unité, à partir de ses tableaux déjà calculés. Renvoie ses écarts."""
    entd, label, exercice = travail["entreprises"], travail["label"], commun["exercice"]
    source_ws = Workbook().active
    for (ligne, colonne), valeur in travail["cellules"].items():
        source_ws.cell(row=ligne, column=colonne, value=valeur)

    target_wb = load_target_workbook(commun["template"], travail["target_path"])
    try:
        analyse_ws, effectif_ws, bilan_ws, ratio_ws, classement_va_ws, classement_ca_ws = (
            require_sheet(target_wb, nom) for nom in FEUILLES_MODELE
        )
        legal_table = build_legal_table(entd)
        geo_table = build_geo_table(entd)
        size_table = build_size_table(entd)
        source_totals = populate_bilan_sheet(bilan_ws, source_ws, label, exercice)
        source_totals["effectif"] = populate_effectif_sheet(effectif_ws, source_ws, label, exercice)
        populate_ratio_sheet(ratio_ws, source_ws, label, exercice)
        ecarts = populate_analyse_sheet(analyse_ws, label, legal_table, geo_table, size_table, source_totals, exercice)
        populate_classement_va(classement_va_ws, entd, label, exercice)
        populate_classement_ca(classement_ca_ws, entd)
        save_workbook_atomic(target_wb, travail["target_path"])
        return ecarts
    finally:
        target_wb.close()


def nombre_processus(nombre_images: int) -> int:
    return max(1, min(PROCESSUS_MAX, (os.cpu_count() or 1) // 2, nombre_images // 2))


def remplir_images(travaux: list[dict], commun: dict, work_dir: Path):
    """Remplit toutes les images et renvoie (code, écarts) de chacune dès qu'elle est enregistrée.

    Avec plusieurs processus, chacun relance ce fichier (voir ``remplir_lot``) au lieu de passer par
    ``multiprocessing`` : sous Windows, celui-ci relancerait toute l'application Streamlit dans chaque processus.
    """
    processus_utiles = nombre_processus(len(travaux))
    if processus_utiles == 1:
        for travail in travaux:
            yield travail["code"], remplir_image(travail, commun)
        return

    # Les plus grosses unités sont réparties entre les lots, qui durent ainsi à peu près le même temps.
    par_taille = sorted(travaux, key=lambda travail: len(travail["entreprises"]), reverse=True)
    messages: queue.Queue = queue.Queue()

    def lire(numero: int, sortie):
        try:
            for ligne in sortie:
                if ligne.startswith("{"):
                    messages.put((numero, json.loads(ligne)))
        finally:
            messages.put((numero, None))

    lances: list[subprocess.Popen] = []
    lecteurs: list[threading.Thread] = []
    with tempfile.TemporaryDirectory(prefix="lots_", dir=work_dir, ignore_cleanup_errors=True) as dossier:
        journaux = [Path(dossier) / f"journal_{numero}.txt" for numero in range(processus_utiles)]
        try:
            for numero, journal in enumerate(journaux):
                lot = Path(dossier) / f"lot_{numero}.pkl"
                lot.write_bytes(pickle.dumps((par_taille[numero::processus_utiles], commun)))
                with journal.open("w", encoding="utf-8") as erreurs:
                    processus = subprocess.Popen(
                        [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), str(lot)],
                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=erreurs, text=True, encoding="utf-8",
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                lances.append(processus)
                lecteurs.append(threading.Thread(target=lire, args=(numero, processus.stdout), daemon=True))
                lecteurs[-1].start()
            en_cours = len(lances)
            while en_cours:
                numero, message = messages.get()
                if message is None:
                    en_cours -= 1
                    if lances[numero].wait() != 0:
                        fin = journaux[numero].read_text(encoding="utf-8", errors="replace")[-2000:]
                        raise RuntimeError(f"Un processus de remplissage des images s'est arrêté avant la fin.\n{fin}")
                elif "erreur" in message:
                    raise RuntimeError(f"Le remplissage de l'image {message['code']} a échoué : {message['erreur']}\n{message['detail']}")
                else:
                    yield message["code"], message["ecarts"]
        finally:
            for processus in lances:
                if processus.poll() is None:
                    processus.kill()
                processus.wait()
            for lecteur in lecteurs:
                lecteur.join()
            for processus in lances:
                processus.stdout.close()


def remplir_lot(chemin: str) -> None:
    """Programme d'un processus de remplissage : une ligne JSON sur la sortie standard par image."""
    sortie = sys.stdout
    with redirect_stdout(sys.stderr):  # la sortie standard est réservée aux messages
        travaux, commun = pickle.loads(Path(chemin).read_bytes())
        for travail in travaux:
            message = {"code": travail["code"]}
            try:
                message["ecarts"] = remplir_image(travail, commun)
            except Exception as err:
                message.update(erreur=f"{type(err).__name__} : {err}", detail=traceback.format_exc())
            print(json.dumps(message), file=sortie, flush=True)
            if "erreur" in message:
                return


def produire_images_economiques(
    database_path: str,
    template_path: str,
    niveau: str,
    codes_selectionnes: list[str] | None = None,
    work_dir: Path | None = None,
) -> Path:
    niveau = niveau.lower().strip()
    if niveau not in {"division", "groupe", "activite"}:
        raise ValueError("niveau doit être 'division', 'groupe' ou 'activite'.")

    template = Path(template_path)
    if not template.exists():
        raise FileNotFoundError(f"Modèle image économique introuvable: {template}")
    verifier_modele(template)

    exercice = infer_exercice(database_path)
    labels = load_labels(niveau)
    enterprises = load_enterprises_from_duckdb(database_path, niveau)
    groups = {code: group.copy() for code, group in enterprises.groupby("Division", sort=False) if str(code).strip()}
    codes = [str(code).strip() for code in (codes_selectionnes or sorted(groups.keys())) if str(code).strip()]
    if not codes:
        raise ValueError("Aucune unité disponible pour la production des images économiques.")

    owns_work_dir = work_dir is None
    work_dir = Path(tempfile.mkdtemp(prefix="image_eco_")) if owns_work_dir else Path(work_dir)
    output_dir = work_dir / "sorties"
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        prefixe = unit_prefix(niveau)
        for code in codes:
            if code not in groups:
                print(f"{prefixe} {code}: aucune entreprise dans la base, image ignorée.")
        codes = [code for code in dict.fromkeys(codes) if code in groups]
        if not codes:
            raise ValueError("Aucune image économique n'a été produite.")

        print(f"Calcul des tableaux de {len(codes)} unité(s) en cours...")
        source_path = work_dir / f"source_centrale_{niveau}.xlsx"
        try:
            generate_centrale_sources(database_path, niveau, codes, source_path)
            cellules = lire_sources(source_path, niveau, codes)
        finally:
            source_path.unlink(missing_ok=True)

        commun = {"template": template, "exercice": exercice}
        travaux = [
            {
                "code": code,
                "label": labels.get(code, code),
                "cellules": cellules[code],
                "entreprises": groups[code],
                "target_path": output_path_for(output_dir, niveau, code, exercice, len(groups[code])),
            }
            for code in codes
        ]
        print(f"Production image économique en cours : {len(travaux)} classeur(s), {nombre_processus(len(travaux))} processus...")
        terminees, ecarts = set(), {}
        for code, details in remplir_images(travaux, commun, work_dir):
            terminees.add(code)
            if details:
                ecarts[f"{prefixe} {code}"] = details
            print(f"Image économique {prefixe} {code} terminée ({len(terminees)}/{len(travaux)})")
        if terminees != set(codes):
            raise RuntimeError(f"Images économiques non confirmées : {', '.join(sorted(set(codes) - terminees))}.")
        for ligne in alerte_ecarts(ecarts):
            print(ligne)
        outputs = [travail["target_path"] for travail in travaux]
        return package_outputs(outputs, output_dir, niveau, exercice)
    except BaseException:
        if owns_work_dir:
            shutil.rmtree(work_dir, ignore_errors=True)
        raise


if __name__ == "__main__":
    remplir_lot(sys.argv[1])
