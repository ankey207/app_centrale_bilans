"""Liasses synthétiques, sans accès aux données réelles ni au modèle de langage."""

from pathlib import Path
import sys

import duckdb
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import configurer_slayer as connaissances


SCHEMA = {
    "entreprise": "NCC SYS_PRAT RAISON_SOCIALE SIGLE_ENT VILLE_ENT CTROL_ENT COD_FRM_JUR COD_REGIM_FISC COD_PAYS PRE_AN_EXO NBR_ETS_PAYS NBR_ETS_HPAYS COD_CLS_ACTI COD_SECT_ACTI LIBELLE_ACTIVITE",
    "actif": "NCC CODE MNT_NET_EXO MNT_BRUT_EXO MNT_AMORT_DEPR_EXO MNT_NET_EXO_PRE CODE_NOTE COD_SYST",
    "passif": "NCC CODE MNT_NET_EXO MNT_NET_EXO_PRE CODE_NOTE COD_SYST",
    "resultat": "NCC CODE MNT_NET_EXO MNT_NET_EXO_PRE CODE_NOTE COD_SYST",
    "tft": "NCC CODE MNT_EXO MNT_EXO_PRE CODE_NOTE COD_SYST",
    "effectif_interne_salaire": "NCC CODE TOT_EFECT_INT TOT_SAL EFECT_NAT_M_INT EFECT_NAT_F_INT EFECT_UEMOA_M_INT EFECT_UEMOA_F_INT EFECT_HORS_UEMOA_M_INT EFECT_HORS_UEMOA_F_INT SAL_NAT_M SAL_NAT_F SAL_UEMOA_M SAL_UEMOA_F SAL_HORS_UEMOA_M SAL_HORS_UEMOA_F",
    "effectif_externe_facture": "NCC CODE TOT_EFECT_EXT EFECT_NAT_M_EXT EFECT_NAT_F_EXT EFECT_UEMOA_M_EXT EFECT_UEMOA_F_EXT EFECT_HORS_UEMOA_M_EXT EFECT_HORS_UEMOA_F_EXT FACT_M FACT_F",
    "note_13": "NCC CODE ACTIONNAIRE COD_PAYS NBRE_PART MNT_TOT_PART NAT_ACT_PART PAYS_RESIDENCE",
    "pays": "COD_PAYS LIB_PAYS",
    "forme_juridique": "CODE LIBELLE",
    "activites": "COD_CLS_ACTI LIB_CLS_ACTI COD_SECT_ACTI",
    "secteur_activite": "COD_SECT_ACTI LIB_SECT_ACTI COD_SDIV_ACTI",
    "sous_division_activite": "COD_SDIV_ACTI LIB_SDIV_ACTI COD_DIV_ACTI",
    "comp_charges": "NCC CODE MNT_CHRG_EXO MNT_CHRG_EXO_PRE",
    "ligne_comp_charges": "CODE LIB_CHRG CONSO_INTER",
    "note_28": "NCC CODE PROV_DEB_EXO AUG_EXPL AUG_FINAN AUG_HAO DIM_EXPL DIM_FINAN DIM_HAO PROV_FIN_EXO",
    "note_03c_t3": "NCC CODE MNT_AMORT_DEB_EXO AUG_DOTA_EXO DIM_AMORT_ELT_SORTI DIM_REPRISE_AMORT DIM_VIRE_POST AMORT_TOT COD_SYST",
}


# Tables de données millésimées, comme dans la base : EXERCICE vaut l'exercice de test par défaut.
TABLES_MILLESIMEES = {"actif", "passif", "resultat", "tft", "effectif_interne_salaire", "effectif_externe_facture",
                      "note_13", "comp_charges", "note_28", "note_03c_t3"}
EXERCICE_TEST = "2024"

# Dictionnaire des formes juridiques de l'application (référentiel, aucune donnée d'entreprise).
DICTIONNAIRE_FORMES = Path(__file__).resolve().parents[2] / "data" / "reference" / "FORME_JURIDIQUE.xlsx"


def libelles_formes() -> dict[str, str]:
    df = pd.read_excel(DICTIONNAIRE_FORMES, dtype=str)
    return {code.strip(): libelle.strip() for code, libelle in zip(df["CODE"], df["LIBELLE"])}


def base_test(chemin=":memory:", entreprise_millesimee=False):
    con = duckdb.connect(str(chemin))
    for table, champs in SCHEMA.items():
        colonnes = [f'"{c}" VARCHAR' for c in champs.split()]
        if table in TABLES_MILLESIMEES or (table == "entreprise" and entreprise_millesimee):
            colonnes.append(f"\"EXERCICE\" VARCHAR DEFAULT '{EXERCICE_TEST}'")
        con.execute(f"CREATE TABLE {table} (" + ", ".join(colonnes) + ")")
    inserer(con, "activites", COD_CLS_ACTI="A01010101", LIB_CLS_ACTI="Classe test", COD_SECT_ACTI="A010101")
    inserer(con, "secteur_activite", COD_SECT_ACTI="A010101", LIB_SECT_ACTI="Activité test", COD_SDIV_ACTI="A0101")
    inserer(con, "sous_division_activite", COD_SDIV_ACTI="A0101", LIB_SDIV_ACTI="Groupe test", COD_DIV_ACTI="A01")
    for code, libelle in libelles_formes().items():
        inserer(con, "forme_juridique", CODE=code, LIBELLE=libelle)
    return con


def inserer(con, table, **champs):
    colonnes = ", ".join(f'"{c}"' for c in champs)
    marques = ", ".join("?" for _ in champs)
    con.execute(f"INSERT INTO {table} ({colonnes}) VALUES ({marques})",
                [str(v) if v is not None else None for v in champs.values()])


def entreprise(con, identifiant, systeme="NORMAL", nom=None, **autres):
    champs = {"COD_CLS_ACTI": "A01010101", "COD_SECT_ACTI": "A010101", **autres}
    inserer(con, "entreprise", NCC=identifiant, SYS_PRAT=systeme, RAISON_SOCIALE=nom or identifiant, **champs)


def postes(con, identifiant, table, exercice=EXERCICE_TEST, **montants):
    champ = "MNT_EXO" if table == "tft" else "MNT_NET_EXO"
    for code, montant in montants.items():
        inserer(con, table, NCC=identifiant, CODE=code, EXERCICE=exercice, **{champ: montant})


def effectif(con, identifiant, nombre, exercice=EXERCICE_TEST):
    inserer(con, "effectif_externe_facture", NCC=identifiant, EXERCICE=exercice,
            CODE="YO", TOT_EFECT_EXT=nombre)


def indicateurs(con, identifiant, exercice=int(EXERCICE_TEST)):
    cur = con.execute("SELECT * FROM (" + connaissances.modele_indicateurs().sql + ") WHERE identifiant = ? AND exercice = ?", [identifiant, exercice])
    return dict(zip([c[0] for c in cur.description], cur.fetchone()))


def ratios(con, identifiant, exercice=int(EXERCICE_TEST)):
    cur = con.execute("SELECT * FROM (" + connaissances.modele_ratios_centrale().sql + ") WHERE identifiant = ? AND exercice = ?", [identifiant, exercice])
    return dict(zip([c[0] for c in cur.description], cur.fetchone()))


def ligne_entreprise(con, identifiant, exercice=int(EXERCICE_TEST)):
    cur = con.execute("SELECT * FROM (" + connaissances.modele_entreprises().sql + ") WHERE identifiant = ? AND exercice = ?", [identifiant, exercice])
    return dict(zip([c[0] for c in cur.description], cur.fetchone()))
