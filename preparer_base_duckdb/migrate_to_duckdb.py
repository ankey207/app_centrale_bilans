# -*- coding: utf-8 -*-
"""
Migration ciblee des donnees Centrale de bilans vers DuckDB.

Le script charge uniquement les tables utilisees par les requetes de production
presentes dans `APP/sql`.

La base cible est toujours recreee entierement. La nouvelle base est construite
a cote de l'ancienne, qui n'est remplacee qu'une fois la migration terminee sans
erreur.

Exemple:
    python preparer_base_duckdb/migrate_to_duckdb.py --database centrale.duckdb --source "C:\\data\\bilan" --source "C:\\data\\tables"

Usage avec les chemins configures dans ce fichier:
    python preparer_base_duckdb/migrate_to_duckdb.py
"""

from __future__ import annotations

import argparse
import os
import re
import unicodedata
from pathlib import Path

import duckdb
import pandas as pd


PREPARATION_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PREPARATION_DIR.parent
DDL_PATH = PREPARATION_DIR / "create_required_duckdb_tables.sql"
SUPPORTED_EXTENSIONS = {".csv", ".xlsx", ".xls"}

# ---------------------------------------------------------------------------
# CONFIGURATION DES CHEMINS
# ---------------------------------------------------------------------------
# Ces chemins sont volontairement centralises ici pour permettre les
# modifications futures sans toucher au reste du script.

EXERCICE = "2024"
DATABASE_DIR = PROJECT_DIR / "database"
DEFAULT_DATABASE = DATABASE_DIR / f"centrale_bilans_{EXERCICE}.duckdb"
BASES_2023_DIR = PROJECT_DIR / "data" / "exercice_2024"
DATA_INVARIABLE_DIR = PROJECT_DIR / "data" / "reference"

# Fichiers de donnees dependant de l'exercice 2023.
EXERCICE_SOURCE_FILES = {
    "actif": BASES_2023_DIR / "actif_equilibre_2024.csv",
    "passif": BASES_2023_DIR / "passif_equilibre_2024.csv",
    "tft": BASES_2023_DIR / "tft_2024.csv",
    "resultat": BASES_2023_DIR / "resultat_2024.csv",
    "effectif_interne_salaire": BASES_2023_DIR / "Effectif_interne_salaire_2024.csv",
    "effectif_externe_facture": BASES_2023_DIR / "Effectif_externe_facture_2024.csv",
    "entreprise": BASES_2023_DIR / "entreprise_2024.csv",
    "comp_charges": BASES_2023_DIR / "comp_charges_2024.csv",
    "note_13": BASES_2023_DIR / "note13_2024.csv",
    "note_03c_t3": BASES_2023_DIR / "note03c_2024.csv",
    "note_28": BASES_2023_DIR / "note28_2024.csv",

}

# Fichiers de reference ne dependant pas de l'exercice.
REFERENCE_SOURCE_FILES = {
    "activites": DATA_INVARIABLE_DIR / "ACTIVITES.xlsx",
    "secteur_activite": DATA_INVARIABLE_DIR / "SECTEUR_ACTIVITE.xlsx",
    "sous_division_activite": DATA_INVARIABLE_DIR / "SOUS_DIVISION_ACTIVITE.xlsx",
    "ligne_actifs": DATA_INVARIABLE_DIR / "LIGNE_ACTIFS.xlsx",
    "ligne_passifs": DATA_INVARIABLE_DIR / "LIGNE_PASSIFS.xlsx",
    "ligne_resultat": DATA_INVARIABLE_DIR / "LIGNE_RESULTAT.xlsx",
    "ligne_tft": DATA_INVARIABLE_DIR / "LIGNE_TFT.xlsx",
    "ligne_cat_prof": DATA_INVARIABLE_DIR / "LIGNE_CAT_PROF.xlsx",
    "ligne_comp_charges": DATA_INVARIABLE_DIR / "LIGNE_COMP_CHARGES.xlsx",
    "pays": DATA_INVARIABLE_DIR / "PAYS.xlsx",
}

SOURCE_FILES = {
    **EXERCICE_SOURCE_FILES,
    **REFERENCE_SOURCE_FILES,
}


TABLE_COLUMNS = {
    "actif": ["REF_LIG", "AN_EXO", "GREF_REGCOM1", "MNT_BRUT_EXO", "MNT_AMORT_DEPR_EXO", "MNT_NET_EXO", "MNT_NET_EXO_PRE", "CODE_NOTE", "COD_SYST", "GREF_REGCOM", "NOM_ENT"],
    "passif": ["REF_LIG", "AN_EXO", "GREF_REGCOM1", "MNT_NET_EXO", "MNT_NET_EXO_PRE", "CODE_NOTE", "COD_SYST", "GREF_REGCOM", "NOM_ENT"],
    "tft": ["REF_LIG", "AN_EXO", "GREF_REGCOM1", "MNT_EXO", "MNT_EXO_PRE", "CODE_NOTE", "COD_SYST", "GREF_REGCOM", "NOM_ENT"],
    "resultat": ["REF_LIG", "AN_EXO", "GREF_REGCOM1", "MNT_NET_EXO", "MNT_NET_EXO_PRE", "CODE_NOTE", "COD_SYST", "GREF_REGCOM", "NOM_ENT"],
    "effectif_interne_salaire": ["AN_EXO", "COD_CAT", "GREF_REGCOM1", "EFECT_NAT_M_INT", "EFECT_NAT_F_INT", "EFECT_UEMOA_M_INT", "EFECT_UEMOA_F_INT", "EFECT_HORS_UEMOA_M_INT", "EFECT_HORS_UEMOA_F_INT", "TOT_EFECT_INT", "SAL_NAT_M", "SAL_NAT_F", "SAL_UEMOA_M", "SAL_UEMOA_F", "SAL_HORS_UEMOA_M", "SAL_HORS_UEMOA_F", "TOT_SAL", "GREF_REGCOM", "NOM_ENT", "COD_SYST"],
    "effectif_externe_facture": ["AN_EXO", "COD_CAT", "GREF_REGCOM1", "EFECT_NAT_M_EXT", "EFECT_NAT_F_EXT", "EFECT_UEMOA_M_EXT", "EFECT_UEMOA_F_EXT", "EFECT_HORS_UEMOA_M_EXT", "EFECT_HORS_UEMOA_F_EXT", "TOT_EFECT_EXT", "FACT_M", "FACT_F", "GREF_REGCOM", "NOM_ENT", "COD_SYST"],
    "entreprise": ["GREF_REGCOM1", "RC", "COD_DIV_ACTI", "COD_SECT_ACTI", "COD_CLS_ACTI", "COD_PAYS", "COD_REGIM_FISC", "COD_FRM_JUR", "GREF_REGCOM", "NOM_ENT", "SIGLE_ENT", "NO_CAIS_SOCIAL", "CP_ENT", "BP_ENT", "VILLE_ENT", "ADR_GEO_ENT", "ETAT_FNCE_CERT", "NOM_SIGNA", "QLTE_SIGNA", "CTACT_INFO", "CTACT_CPTA", "PRE_AN_EXO", "CTROL_ENT", "CAPA_PROD_UTIL", "NBR_ETS_PAYS", "NBR_ETS_HPAYS", "SYS_PRAT", "LIB_ACTI", "NUM_CAS", "IDENTIFIANT"],
    "activites": ["COD_CLS_ACTI", "LIB_CLS_ACTI", "COD_SECT_ACTI"],
    "secteur_activite": ["COD_SECT_ACTI", "LIB_SECT_ACTI", "COD_SDIV_ACTI"],
    "sous_division_activite": ["COD_SDIV_ACTI", "LIB_SDIV_ACTI", "COD_DIV_ACTI"],
    "comp_charges": ["NO_CPTE", "AN_EXO", "GREF_REGCOM", "MNT_CHRG_EXO", "MNT_CHRG_EXO_PRE", "VARIA_VAL", "VARIA_TX", "COD_SYST", "NO_CPTE_CTRIB", "UNIT_MESURE_ACTI", "COD_SECT_ACTI"],
    "note_03c_t3": ["REF_LIG", "AN_EXO", "GREF_REGCOM1", "MNT_AMORT_DEB_EXO", "AUG_DOTA_EXO", "DIM_AMORT_ELT_SORTI", "DIM_REPRISE_AMORT", "DIM_VIRE_POST", "AMORT_TOT", "COD_SYST", "GREF_REGCOM", "NOM_ENT"],
    "note_13": ["REF_LIG", "AN_EXO", "GREF_REGCOM1", "RAISON_SOCIALE", "NCC_CAPI", "COD_PAYS", "COD_PAYS_AUTRE", "PAYS_RESIDENCE", "NAT_ACT_PART", "NBRE_PART", "VALNOMI_PART", "MNT_TOT_PART", "CESSION_REMB_EXO", "COD_SYST", "TX_CAPI_ACTION", "GREF_REGCOM", "NOM_ENT"],
    "note_28": ["REF_LIG", "AN_EXO", "GREF_REGCOM1", "PROV_DEB_EXO", "AUG_EXPL", "AUG_FINAN", "AUG_HAO", "DIM_EXPL", "DIM_FINAN", "DIM_HAO", "PROV_FIN_EXO", "COD_SYST", "GREF_REGCOM", "NOM_ENT"],
    "ligne_actifs": ["REF_LIG", "LIB_LIG", "NOTE", "COD_SYST", "REFGRAS", "RANG"],
    "ligne_passifs": ["REF_LIG", "LIB_LIG", "NOTE", "COD_SYST", "REFGRAS", "RANG"],
    "ligne_resultat": ["REF_LIG", "LIB_LIG", "RMQ", "SENS", "NOTE", "COD_SYST", "REFGRAS", "RANG"],
    "ligne_tft": ["REF_LIG", "LIB_LIG", "RMQ", "NOTE", "COD_SYST", "REFGRAS", "RANG"],
    "ligne_cat_prof": ["REF_LIG", "COD_CAT", "NOM_CAT", "PERSONNEL_PROPRE", "COD_SYST", "REFGRAS"],
    "ligne_comp_charges": ["NO_CPTE", "REF_CHRG", "LIB_CHRG", "COD_SYST", "TABLEAU", "REFGRAS", "RANG", "CONSO_INTER", "COMPL_NOTE_33"],
    "pays": ["COD_PAYS", "LIB_PAYS", "ORG_PAYS"],
}


NUMERIC_COLUMNS = {
    "MNT_BRUT_EXO", "MNT_AMORT_DEPR_EXO", "MNT_NET_EXO", "MNT_NET_EXO_PRE",
    "MNT_EXO", "MNT_EXO_PRE", "EFECT_NAT_M_INT", "EFECT_NAT_F_INT",
    "EFECT_UEMOA_M_INT", "EFECT_UEMOA_F_INT", "EFECT_HORS_UEMOA_M_INT",
    "EFECT_HORS_UEMOA_F_INT", "TOT_EFECT_INT", "SAL_NAT_M", "SAL_NAT_F",
    "SAL_UEMOA_M", "SAL_UEMOA_F", "SAL_HORS_UEMOA_M", "SAL_HORS_UEMOA_F",
    "TOT_SAL", "EFECT_NAT_M_EXT", "EFECT_NAT_F_EXT", "EFECT_UEMOA_M_EXT",
    "EFECT_UEMOA_F_EXT", "EFECT_HORS_UEMOA_M_EXT", "EFECT_HORS_UEMOA_F_EXT",
    "TOT_EFECT_EXT", "FACT_M", "FACT_F", "MNT_CHRG_EXO",
    "MNT_CHRG_EXO_PRE", "VARIA_VAL", "VARIA_TX", "MNT_AMORT_DEB_EXO",
    "AUG_DOTA_EXO", "DIM_AMORT_ELT_SORTI", "DIM_REPRISE_AMORT",
    "DIM_VIRE_POST", "AMORT_TOT", "NBRE_PART", "VALNOMI_PART",
    "MNT_TOT_PART", "CESSION_REMB_EXO", "TX_CAPI_ACTION", "PROV_DEB_EXO",
    "AUG_EXPL", "AUG_FINAN", "AUG_HAO", "DIM_EXPL", "DIM_FINAN",
    "DIM_HAO", "PROV_FIN_EXO",
}


# Codes utilises dans les jointures et filtres SQL. SQL Server les comparait
# sans tenir compte de la casse ('k66000201' = 'K66000201'), DuckDB non :
# on les met en majuscules pour conserver le meme resultat.
CODE_COLUMNS = {
    "GREF_REGCOM", "GREF_REGCOM1", "REF_LIG", "COD_CAT", "NO_CPTE",
    "COD_CLS_ACTI", "COD_SECT_ACTI", "COD_SDIV_ACTI", "COD_DIV_ACTI",
    "COD_PAYS", "SYS_PRAT", "CTROL_ENT",
}


COLUMN_ALIASES = {
    "comp_charges": {
        "MNT_CHRG_EXO_EXO": "MNT_CHRG_EXO_PRE",
    },
    "note_13": {
        # Nom de l'actionnaire : sert a ecarter les lignes TOTAL et APPORTEURS.
        "ACTIONNAIRE": "RAISON_SOCIALE",
    },
}


FALLBACK_COLUMNS = {
    "passif": {
        "GREF_REGCOM1": "GREF_REGCOM",
    },
}


DEFAULT_VALUES = {
    "ligne_tft": {
        "COD_SYST": "NORMAL",
    },
}


FILE_ALIASES = {
    "actif_pme": "actif",
    "actif_11_12_2025": "actif",
    "passif_pme": "passif",
    "passif_equilibre_26_11_2025": "passif",
    "tft_pme": "tft",
    "tft_equilibre_26_11_2025": "tft",
    "resultat_pme": "resultat",
    "effectif_interne_corr": "effectif_interne_salaire",
    "effectif_externe_corr": "effectif_externe_facture",
    "entreprise_2021_vf": "entreprise",
    "entreprise_2022_vf": "entreprise",
    "entreprise_2023_vf": "entreprise",
    "entreprise_vf": "entreprise",
    "note_13_v": "note_13",
}


def normalize_name(value: str) -> str:
    text = unicodedata.normalize("NFKD", value)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").lower()
    return text


def configured_files() -> dict[str, Path]:
    files = {}
    for table, path in SOURCE_FILES.items():
        if table not in TABLE_COLUMNS:
            raise ValueError(f"Table configuree inconnue: {table}")
        if path.exists():
            files[table] = path
        else:
            print(f"Fichier configure introuvable pour {table}: {path}")
    return files


def discover_files(source_dirs: list[Path]) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for source_dir in source_dirs:
        if not source_dir.exists():
            print(f"Dossier source introuvable: {source_dir}")
            continue
        for path in source_dir.rglob("*"):
            if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            key = normalize_name(path.stem)
            table = FILE_ALIASES.get(key, key)
            if table in TABLE_COLUMNS and table not in found:
                found[table] = path
    return found


# Lecture en texte brut: sans cela pandas devine des types numeriques et
# transforme les codes ('03' -> '3.0') et les cases vides ('nan').
TEXT_READ_OPTIONS = {"dtype": str, "keep_default_na": False, "na_values": [""]}


def read_source_file(path: Path) -> pd.DataFrame:
    if path.suffix.lower() == ".csv":
        return read_csv(path)
    return pd.read_excel(path, **TEXT_READ_OPTIONS)


def read_csv(path: Path) -> pd.DataFrame:
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin1"):
        try:
            return pd.read_csv(path, sep=None, engine="python", encoding=encoding, **TEXT_READ_OPTIONS)
        except UnicodeDecodeError:
            continue
    return pd.read_csv(path, sep=None, engine="python", encoding="latin1", **TEXT_READ_OPTIONS)


def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    rename = {}
    for col in df.columns:
        cleaned = str(col).strip().replace("\ufeff", "")
        rename[col] = cleaned.upper()
    return df.rename(columns=rename)


def clean_numeric(series: pd.Series) -> pd.Series:
    cleaned = series.astype(str).str.strip()
    cleaned = cleaned.replace({"": None, "nan": None, "None": None, "NULL": None})
    cleaned = cleaned.str.replace("\u00a0", "", regex=False)
    cleaned = cleaned.str.replace(" ", "", regex=False)
    cleaned = cleaned.str.replace(",", ".", regex=False)
    return pd.to_numeric(cleaned, errors="coerce")


def prepare_dataframe(df: pd.DataFrame, table: str) -> pd.DataFrame:
    df = normalize_columns(df)
    expected = TABLE_COLUMNS[table]

    for source, target in COLUMN_ALIASES.get(table, {}).items():
        if target not in df.columns and source in df.columns:
            df[target] = df[source]

    for target, source in FALLBACK_COLUMNS.get(table, {}).items():
        if target not in df.columns and source in df.columns:
            df[target] = df[source]

    for target, value in DEFAULT_VALUES.get(table, {}).items():
        if target not in df.columns:
            df[target] = value

    missing = [col for col in expected if col not in df.columns]
    if missing:
        print(f"  Colonnes absentes completees par NULL pour {table}: {', '.join(missing)}")
    for col in expected:
        if col not in df.columns:
            df[col] = None

    df = df[expected].copy()

    for col in expected:
        if col in NUMERIC_COLUMNS:
            df[col] = clean_numeric(df[col])
        else:
            df[col] = df[col].where(pd.notnull(df[col]), None)
            df[col] = df[col].apply(lambda value: None if value is None else str(value).strip())
            if col in CODE_COLUMNS:
                df[col] = df[col].apply(lambda value: None if value is None else value.upper())

    return df


def create_tables(conn: duckdb.DuckDBPyConnection):
    conn.execute(DDL_PATH.read_text(encoding="utf-8"))


def supprimer_base(path: Path):
    """Supprime une base DuckDB et son journal (.wal) s'ils existent."""
    for fichier in (path, path.with_name(path.name + ".wal")):
        fichier.unlink(missing_ok=True)


def insert_dataframe(conn: duckdb.DuckDBPyConnection, table: str, df: pd.DataFrame):
    temp_name = f"tmp_{table}"
    conn.register(temp_name, df)
    columns = TABLE_COLUMNS[table]
    quoted = ", ".join(f'"{col}"' for col in columns)
    conn.execute(f'INSERT INTO "{table}" ({quoted}) SELECT {quoted} FROM {temp_name}')
    conn.unregister(temp_name)


def migrate(database: Path, source_dirs: list[Path] | None):
    files = discover_files(source_dirs) if source_dirs else configured_files()
    missing = [table for table in TABLE_COLUMNS if table not in files]

    print(f"Exercice: {EXERCICE}")
    print(f"Base cible: {database} (recreee entierement)")
    print("Mode source: " + ("scan de dossiers --source" if source_dirs else "chemins configures dans SOURCE_FILES"))
    print(f"Tables attendues: {len(TABLE_COLUMNS)}")
    print(f"Fichiers trouves: {len(files)}")
    if missing:
        print("Tables sans fichier source: " + ", ".join(missing))

    # La nouvelle base est construite a cote de l'ancienne : en cas d'echec,
    # l'ancienne base reste intacte.
    database.parent.mkdir(parents=True, exist_ok=True)
    base_temporaire = database.with_name(database.name + ".tmp")
    supprimer_base(base_temporaire)
    conn = duckdb.connect(str(base_temporaire))
    try:
        create_tables(conn)
        for table, path in sorted(files.items()):
            print(f"Migration {table:30s} <- {path}")
            df = prepare_dataframe(read_source_file(path), table)
            insert_dataframe(conn, table, df)
            count = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            print(f"  OK: {len(df):,} lignes chargees, total table={count:,}")
        conn.close()
    except BaseException:
        conn.close()
        supprimer_base(base_temporaire)
        raise

    # Le journal (.wal) de l'ancienne base ne doit pas etre rejoue sur la nouvelle.
    database.with_name(database.name + ".wal").unlink(missing_ok=True)
    try:
        os.replace(base_temporaire, database)
    except OSError:
        print(f"La nouvelle base est prete dans {base_temporaire}, mais {database} n'a pas pu etre remplacee "
              "(fichier ouvert par un autre programme ?).")
        raise
    print(f"Base {database} remplacee par la nouvelle migration.")


def parse_args():
    parser = argparse.ArgumentParser(description="Migrer les donnees Centrale de bilans vers DuckDB.")
    parser.add_argument(
        "--database",
        default=DEFAULT_DATABASE,
        type=Path,
        help=f"Chemin de la base DuckDB a creer/remplir. Defaut: {DEFAULT_DATABASE}",
    )
    parser.add_argument(
        "--source",
        action="append",
        type=Path,
        help="Dossier source CSV/XLSX. Si absent, le script utilise SOURCE_FILES.",
    )
    parser.add_argument("--replace", action="store_true", help="Sans effet, conserve pour compatibilite : la base est toujours recreee.")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    migrate(args.database, args.source)
