# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import re
import shutil
import tempfile
import zipfile
from contextlib import ExitStack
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
from declarations_comptables import resultats_declares_sql


APP_DIR = Path(__file__).resolve().parent
DEFAULT_CIAP_PATH = APP_DIR / "CIAP_demantele.xlsx"

LEGAL_ORDER = [
    "Etablissement public",
    "Société Anonyme",
    "SARL",
    "Entreprise individuelle",
    "Autres",
]
SIZE_LABELS = ["Grandes Entreprises", "Petites Entreprises", "P.M.E."]
SIZE_CODE_TO_LABEL = {"GE": "Grandes Entreprises", "PE": "Petites Entreprises", "PME": "P.M.E."}
TOP_CITY_COUNT = 13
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
    # Seul le dernier chiffre du code de forme juridique (NOTE 36) compte :
    # 13 designe la meme forme que 03 (SARL).
    forme_chiffre = "CAST(TRY_CAST(e.COD_FRM_JUR AS DOUBLE) AS BIGINT) % 10"
    query = f"""
        WITH rn_source AS ({resultats_declares_sql()}), resultat_vars AS (
            SELECT
                r.GREF_REGCOM,
                SUM(CASE WHEN r.REF_LIG = 'XB' THEN {value} ELSE 0 END) AS XB,
                SUM(CASE WHEN r.REF_LIG = 'KA' THEN {value} ELSE 0 END) AS KA,
                SUM(CASE WHEN r.REF_LIG = 'KB' THEN {value} ELSE 0 END) AS KB,
                SUM(CASE WHEN r.REF_LIG = 'XC' THEN {value} ELSE 0 END) AS XC,
                SUM(CASE WHEN r.REF_LIG = 'VA' THEN {value} ELSE 0 END) AS VA,
                SUM(CASE WHEN r.REF_LIG = 'KX' THEN {value} ELSE 0 END) AS KX,
                SUM(CASE WHEN r.REF_LIG = 'JA' THEN {value} ELSE 0 END) AS JA,
                SUM(CASE WHEN r.REF_LIG = 'JB' THEN {value} ELSE 0 END) AS JB,
                SUM(CASE WHEN r.REF_LIG = 'JC' THEN {value} ELSE 0 END) AS JC,
                SUM(CASE WHEN r.REF_LIG = 'JD' THEN {value} ELSE 0 END) AS JD,
                SUM(CASE WHEN r.REF_LIG = 'JE' THEN {value} ELSE 0 END) AS JE,
                SUM(CASE WHEN r.REF_LIG = 'JF' THEN {value} ELSE 0 END) AS JF,
                SUM(CASE WHEN r.REF_LIG = 'JG' THEN {value} ELSE 0 END) AS JG,
                SUM(CASE WHEN r.REF_LIG = 'XI' THEN {value} ELSE 0 END) AS XI,
                SUM(CASE WHEN r.REF_LIG = 'VB' THEN {value} ELSE 0 END) AS VB,
                SUM(CASE WHEN r.REF_LIG = 'VC' THEN {value} ELSE 0 END) AS VC
            FROM resultat r
            GROUP BY r.GREF_REGCOM
        ),
        effectifs AS (
            -- YO = effectif total general (personnel interne + externe). Les autres
            -- categories (YA..YN) se recouvrent : les additionner compterait les
            -- memes salaries plusieurs fois.
            SELECT ext.GREF_REGCOM, SUM({eff_value}) AS Effectif
            FROM effectif_externe_facture ext
            WHERE ext.COD_CAT = 'YO'
            GROUP BY ext.GREF_REGCOM
        )
        SELECT
            CAST({unit_expr} AS VARCHAR) AS Division,
            CAST(e.COD_SECT_ACTI AS VARCHAR) AS COD_SECT_ACTI,
            COALESCE(NULLIF(TRIM(CAST(e.NOM_ENT AS VARCHAR)), ''), CAST(e.GREF_REGCOM AS VARCHAR)) AS NOM_ENT,
            COALESCE(NULLIF(TRIM(CAST(e.SIGLE_ENT AS VARCHAR)), ''), COALESCE(NULLIF(TRIM(CAST(e.NOM_ENT AS VARCHAR)), ''), CAST(e.GREF_REGCOM AS VARCHAR))) AS SIGLE_ENT,
            CAST(e.VILLE_ENT AS VARCHAR) AS Ville,
            -- Regroupement fixe impose par les lignes du tableau 1 de la maquette (LEGAL_ORDER).
            CASE
                WHEN {forme_chiffre} = 0 THEN 'Etablissement public'
                WHEN {forme_chiffre} IN (1, 2) THEN 'Société Anonyme'
                WHEN {forme_chiffre} = 3 THEN 'SARL'
                WHEN {forme_chiffre} = 9 THEN 'Entreprise individuelle'
                ELSE 'Autres'
            END AS Forme_Juridique,
            COALESCE(rv.XB, 0) + COALESCE(rv.KA, 0) + COALESCE(rv.KB, 0) AS Chiffre_Affaire,
            COALESCE(rv.XC, 0) + COALESCE(rv.VA, 0) + COALESCE(rv.KX, 0)
                - (COALESCE(rv.JA, 0) + COALESCE(rv.JB, 0) + COALESCE(rv.JD, 0) + COALESCE(rv.JE, 0) + COALESCE(rv.JF, 0)) AS Valeur_Ajoutee,
            rn.resultat_net AS Resultat,
            COALESCE(ef.Effectif, 0) AS Effectif
        FROM entreprise e
        {joins}
        LEFT JOIN resultat_vars rv ON e.GREF_REGCOM = rv.GREF_REGCOM
        LEFT JOIN rn_source rn ON e.GREF_REGCOM = rn.identifiant
        LEFT JOIN effectifs ef ON e.GREF_REGCOM = ef.GREF_REGCOM
        WHERE {unit_expr} IS NOT NULL
          AND e.COD_SECT_ACTI <> '{CODE_ACTIVITE_NON_RENSEIGNEE}'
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
    ca = zero_if_missing(row.get("Chiffre_Affaire", 0))
    if ca >= 1_000_000_000:
        return "Grandes Entreprises"
    if ca < 30_000_000:
        return "Petites Entreprises"
    return "P.M.E."


def build_legal_table(entd):
    table = pd.crosstab(entd["Forme_Juridique"], entd["Taille_Entreprise"])
    table = table.reindex(index=LEGAL_ORDER, columns=SIZE_LABELS, fill_value=0)
    table["Total"] = table.sum(axis=1)
    table = table.reset_index(names="Code_Juridique")
    size_counts = entd["Taille_Entreprise"].value_counts()
    total_row = pd.DataFrame([{
        "Code_Juridique": "Total",
        "Grandes Entreprises": int(size_counts.get("Grandes Entreprises", 0)),
        "Petites Entreprises": int(size_counts.get("Petites Entreprises", 0)),
        "P.M.E.": int(size_counts.get("P.M.E.", 0)),
        "Total": int(len(entd)),
    }])
    return pd.concat([table, total_row], ignore_index=True)


def determine_global_city_order(database_path: str) -> list[str]:
    with duckdb.connect(database_path, read_only=True) as conn:
        rows = conn.execute(
            """
            SELECT CAST(VILLE_ENT AS VARCHAR) AS ville
            FROM entreprise
            """
        ).fetchall()
    cities = pd.Series([row[0] for row in rows]).apply(normalize_city)
    city_counts = cities.value_counts(sort=False)
    city_counts = city_counts.sort_values(ascending=False, kind="stable")
    top_cities = [city for city in city_counts.index.tolist() if city != "AUTRES"][:TOP_CITY_COUNT]
    return top_cities + ["AUTRES"]


def build_geo_table(entd, city_order: list[str]):
    source = entd.copy()
    source["Ville_geo"] = source["Ville"].apply(normalize_city)
    top_cities = [city for city in city_order if city != "AUTRES"]
    source["Ville_geo"] = source["Ville_geo"].where(source["Ville_geo"].isin(top_cities), "AUTRES")
    geo = source.groupby("Ville_geo", dropna=False).agg(**{
        "Nombre d'entreprises": ("Ville_geo", "size"),
        "Effectif Salarié": ("Effectif", "sum"),
        "CA HT": ("Chiffre_Affaire", "sum"),
        "Résultat net": ("Resultat", lambda valeurs: valeurs.sum(min_count=1)),
    })
    geo = geo.reindex(city_order, fill_value=0).reset_index(names="Localité")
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
    for code in ("GE", "PE", "PME"):
        label = SIZE_CODE_TO_LABEL[code]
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


def adjust_analyse_tables(geo_table, size_table, source_totals):
    geo_table = geo_table.copy()
    size_table = size_table.copy()
    indicateurs = [
        ("effectif", "Effectif Salarié", "Effectif Salarié"),
        ("ca", "CA HT", "CA HT"),
        ("va", None, "VA HT"),
        ("resultat", "Résultat net", "Résultat Net"),
    ]
    for cle, colonne_geo, colonne_taille in indicateurs:
        total = pd.to_numeric(source_totals[cle], errors="coerce")
        if pd.isna(total):
            size_table[colonne_taille] = float("nan")
            if colonne_geo:
                geo_table[colonne_geo] = float("nan")
            continue
        base = size_table.loc[size_table["Taille"] == "TOTAL", colonne_taille].iloc[0]
        base = pd.to_numeric(base, errors="coerce")
        delta = total - (0 if pd.isna(base) else base)
        for table, colonne, categorie, cible in [
            (size_table, colonne_taille, "Taille", "GE"),
            (geo_table, colonne_geo, "Localité", "ABIDJAN"),
        ]:
            if colonne is None:
                continue
            if delta != 0:
                masque = table[categorie] == cible
                table.loc[masque, colonne] = table.loc[masque, colonne].fillna(0) + delta
            table.loc[table[categorie] == "TOTAL", colonne] = total
    return geo_table, size_table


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


def populate_analyse_sheet(ws, label, legal_table, geo_table, size_table, source_totals, exercice):
    write_rows_to_columns(ws, 10, ["C", "E", "G", "I"], legal_table[["Grandes Entreprises", "Petites Entreprises", "P.M.E.", "Total"]].values.tolist())
    geo_table, size_table = adjust_analyse_tables(geo_table, size_table, source_totals)
    for table, colonnes in ((geo_table, ("Effectif Salarié", "CA HT", "Résultat net")),
                            (size_table, ("Effectif Salarié", "CA HT", "VA HT", "Résultat Net"))):
        for colonne in colonnes:
            table[colonne] = table[colonne].astype(object).where(table[colonne].notna(), "N/A")
    geo_columns = ["Localité", "Nombre d'entreprises", "Effectif Salarié", "CA HT", "Résultat net"]
    clear_range(ws, 25, 39, "A", "G")
    named_cities = geo_table.loc[~geo_table["Localité"].isin(["AUTRES", "TOTAL"])]
    write_rows_to_columns(ws, 25, ["A", "C", "D", "E", "G"], named_cities[geo_columns].values.tolist())
    for label_geo, target_row in (("AUTRES", 38), ("TOTAL", 39)):
        write_rows_to_columns(ws, target_row, ["A", "C", "D", "E", "G"], geo_table.loc[geo_table["Localité"] == label_geo, geo_columns].values.tolist())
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
    size_distribution = pd.Series({
        "Grandes Entreprises": int(legal_table.iloc[-1]["Grandes Entreprises"]),
        "Petites Entreprises": int(legal_table.iloc[-1]["Petites Entreprises"]),
        "P.M.E.": int(legal_table.iloc[-1]["P.M.E."]),
    }).sort_values(ascending=False, kind="stable")
    ws["A17"] = (
        f"Par taille, on observe {int(size_distribution.iloc[0])} {size_distribution.index[0]}, "
        f"{int(size_distribution.iloc[1])} {size_distribution.index[1]} et {int(size_distribution.iloc[2])} {size_distribution.index[2]}."
    )
    geo_ranked = geo_table.loc[~geo_table["Localité"].isin(["AUTRES", "TOTAL"]) & geo_table["Nombre d'entreprises"].gt(0)].sort_values(by="Nombre d'entreprises", ascending=False, kind="stable")
    if geo_ranked.empty:
        ws["A41"] = "La répartition disponible ne permet pas d'identifier une localité dominante."
    else:
        top_city = geo_ranked.iloc[0]
        ws["A41"] = f"La localité qui regroupe le plus d'entreprises renseignées est {top_city['Localité']}."
    if pd.isna(pd.to_numeric(source_totals["resultat"], errors="coerce")):
        append_text(ws, "A41", " Le résultat net agrégé est indisponible (N/A).")
    else:
        append_text(ws, "A41", f" Le résultat net agrégé est de {mont(source_totals['resultat'])} FCFA.")
    size_detail = size_table.loc[size_table["Taille"] != "TOTAL"]
    present_sizes = size_detail.loc[size_detail["Nombre d'entreprises"].gt(0)]
    va_source = pd.to_numeric(source_totals["va"], errors="coerce")
    if pd.isna(va_source):
        ws["A54"] = "La valeur ajoutée agrégée est indisponible (N/A)."
    elif va_source < 0:
        ws["A54"] = f"La valeur ajoutée agrégée est négative et s'élève à {mont(source_totals['va'])} FCFA."
        if not present_sizes.empty:
            contributions = [
                f"les {SIZE_CODE_TO_LABEL[row['Taille']]} affichent {mont(row['VA HT'])} FCFA"
                for _, row in present_sizes.iterrows()
            ]
            append_text(ws, "A54", f" Par taille, {', '.join(contributions)}.")
    elif source_totals["va"] == 0 or present_sizes.empty:
        ws["A54"] = f"La valeur ajoutée agrégée s'élève à {mont(source_totals['va'])} FCFA."
    else:
        top_size = present_sizes.sort_values(by="VA HT", ascending=False, kind="stable").iloc[0]
        ws["A54"] = (
            f"La valeur ajoutée de {mont(source_totals['va'])} FCFA est réalisée à {safe_pct(top_size['VA HT'], source_totals['va'], 1)}% "
            f"par les {SIZE_CODE_TO_LABEL[top_size['Taille']]}."
        )
    pme_rows = present_sizes.loc[present_sizes["Taille"] == "PME"]
    if not pme_rows.empty:
        pme_ca = pme_rows.iloc[0]["CA HT"]
        append_text(ws, "A54", f" Les PME contribuent à {safe_pct(pme_ca, size_detail['CA HT'].sum(), 1)}% du chiffre d'affaires.")


def populate_classement_va(ws, entd, label, exercice):
    entd_va = entd.sort_values(by="Valeur_Ajoutee", ascending=False, kind="stable")
    va_rows = [[row.NOM_ENT, row.SIGLE_ENT, row.COD_SECT_ACTI, row.Ville, row.Valeur_Ajoutee] for row in entd_va.itertuples(index=False)]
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
    ca_rows = [[index, row.NOM_ENT, row.SIGLE_ENT, row.COD_SECT_ACTI, row.Ville, row.Chiffre_Affaire] for index, row in enumerate(entd_ca.itertuples(index=False), start=1)]
    clear_range(ws, 14, max(ws.max_row, 13 + len(ca_rows)), "A", "F")
    write_rows_to_columns(ws, 14, ["A", "B", "C", "D", "E", "F"], ca_rows)
    ws.print_area = f"A1:F{13 + len(ca_rows)}"
    ca_series = entd_ca["Chiffre_Affaire"].fillna(0)
    ws["C3"] = part_marche_top(ca_series, 3)
    ws["C5"] = part_marche_top(ca_series, 5)
    ws["C7"] = part_marche_top(ca_series, 10)
    ws["C9"] = part_marche_top(ca_series, 20)


def generate_centrale_source(database_path: str, niveau: str, code: str, work_dir: Path) -> Path:
    source_path = work_dir / f"source_centrale_{niveau}_{code}.xlsx"
    source_workbook = Workbook()
    source_sheet = source_workbook.active
    source_sheet.title = f"{unit_prefix(niveau)} {code}"
    source_workbook.save(source_path)
    source_workbook.close()

    if niveau == "activite":
        ok = centrale.centrale_secteur(database_path, "", "", database_path, str(source_path), secteurs_selectionnes=[code])
    elif niveau == "groupe":
        ok = centrale.centrale_division(database_path, "", "", database_path, str(source_path), divisions_selectionnees=[code], niveau_agregation="groupe")
    else:
        ok = centrale.centrale_division(database_path, "", "", database_path, str(source_path), divisions_selectionnees=[code])
    if not ok:
        raise RuntimeError(f"La génération interne des tableaux source a échoué pour {niveau} {code}.")
    return source_path


def infer_exercice(database_path: str) -> str:
    with duckdb.connect(database_path, read_only=True) as conn:
        row = conn.execute(
            """
            SELECT AN_EXO
            FROM resultat
            WHERE AN_EXO IS NOT NULL
            GROUP BY AN_EXO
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
    city_order = determine_global_city_order(database_path)
    groups = {code: group.copy() for code, group in enterprises.groupby("Division", sort=False) if str(code).strip()}
    codes = [str(code).strip() for code in (codes_selectionnes or sorted(groups.keys())) if str(code).strip()]
    if not codes:
        raise ValueError("Aucune unité disponible pour la production des images économiques.")

    owns_work_dir = work_dir is None
    work_dir = Path(tempfile.mkdtemp(prefix="image_eco_")) if owns_work_dir else Path(work_dir)
    output_dir = work_dir / "sorties"
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        outputs: list[Path] = []
        for index, code in enumerate(codes, start=1):
            if code not in groups:
                print(f"{unit_prefix(niveau)} {code}: aucune entreprise dans la base, image ignorée.")
                continue
            entd = groups[code]
            print(f"Production image économique {unit_prefix(niveau)} {code} en cours...")
            with ExitStack() as resources:
                source_path = work_dir / f"source_centrale_{niveau}_{code}.xlsx"
                resources.callback(lambda: source_path.unlink(missing_ok=True))
                source_path = generate_centrale_source(database_path, niveau, code, work_dir)
                source_wb = load_workbook(source_path, data_only=True, keep_links=False, read_only=True)
                resources.callback(source_wb.close)
                source_sheet_name = f"{unit_prefix(niveau)} {code}"
                if source_sheet_name not in source_wb.sheetnames:
                    raise KeyError(f"La feuille source '{source_sheet_name}' est absente du classeur temporaire.")
                source_ws = source_wb[source_sheet_name]

                target_path = output_path_for(output_dir, niveau, code, exercice, len(entd))
                target_wb = load_target_workbook(template, target_path)
                resources.callback(target_wb.close)
                analyse_ws = require_sheet(target_wb, "Analyse")
                effectif_ws = require_sheet(target_wb, "EffectifSalaire")
                bilan_ws = require_sheet(target_wb, "BilanTFT")
                ratio_ws = require_sheet(target_wb, "Ratio (2)")
                classement_va_ws = require_sheet(target_wb, "ClassementVA")
                classement_ca_ws = require_sheet(target_wb, "ClassementCA")

                label = labels.get(code, code)
                legal_table = build_legal_table(entd)
                geo_table = build_geo_table(entd, city_order)
                size_table = build_size_table(entd)
                source_totals = populate_bilan_sheet(bilan_ws, source_ws, label, exercice)
                source_totals["effectif"] = populate_effectif_sheet(effectif_ws, source_ws, label, exercice)
                populate_ratio_sheet(ratio_ws, source_ws, label, exercice)
                populate_analyse_sheet(analyse_ws, label, legal_table, geo_table, size_table, source_totals, exercice)
                populate_classement_va(classement_va_ws, entd, label, exercice)
                populate_classement_ca(classement_ca_ws, entd)

                save_workbook_atomic(target_wb, target_path)
                outputs.append(target_path)
            print(f"Image économique {unit_prefix(niveau)} {code} terminée ({index}/{len(codes)})")

        if not outputs:
            raise ValueError("Aucune image économique n'a été produite.")
        return package_outputs(outputs, output_dir, niveau, exercice)
    except BaseException:
        if owns_work_dir:
            shutil.rmtree(work_dir, ignore_errors=True)
        raise
