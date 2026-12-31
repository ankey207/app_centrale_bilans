# -*- coding: utf-8 -*-
"""
Construit la base de connaissances SLayer de la Centrale des bilans.

Tout est enregistre dans le stockage de SLayer (config.STOCKAGE_SLAYER), par son
API : source de donnees (la base DuckDB de l'application, en lecture seule),
modeles et jointures (le graphe), colonnes calculees et mesures (les regles de
calcul), memoires et requetes types (les connaissances metier).

Le stockage est recree entierement a chaque execution :
    .venv\\Scripts\\python.exe configurer_slayer.py
"""

from __future__ import annotations

import asyncio
import copy
import json
import sys

import pandas as pd
from slayer.async_utils import run_sync
from slayer.core.models import Column, DatasourceConfig, ModelJoin, ModelMeasure, SlayerModel
from slayer.engine.profiling import ensure_samples_fresh
from slayer.mcp.server import create_mcp_server
from slayer.storage.document_loading import all_or_raise
from slayer.storage.sqlite_storage import SQLiteStorage

import config
import referentiel as ref

sys.path.insert(0, str(config.PROJET))
from APP.declarations_comptables import (resultat_net_sql, bilan_declare_sql, proximite_pays_sql, CODE_FORME_AUTRE,
                                         lignes_actionnaires_sql,
                                         categorie_juridique_sql, code_forme_juridique_sql,
                                         formes_juridiques_hors_dictionnaire)

DS = config.DATASOURCE


# --------------------------------------------------------------------------- outils SQL
def num(colonne: str) -> str:
    """Montant -> nombre, sans aucune correction : la base reçue est déjà apurée en amont.

    Une valeur qui n'est pas un nombre (espace ou virgule dans le nombre, texte, NaN...) n'est pas réinterprétée :
    controler_base() la signale et arrête la construction. Une case vide reste NULL.
    """
    return f"try_cast({colonne} AS DOUBLE)"


def texte(valeur) -> str:
    return "NULL" if valeur is None else "'" + str(valeur).replace("'", "''") + "'"


def valeurs(lignes: list[tuple], colonnes: list[str], alias: str) -> str:
    corps = ", ".join("(" + ", ".join(texte(v) for v in ligne) + ")" for ligne in lignes)
    return f"(VALUES {corps}) AS {alias}({', '.join(colonnes)})"


def cas(expression: str, correspondances: dict, sinon: str = "NULL") -> str:
    branches = " ".join(f"WHEN {texte(k)} THEN {texte(v)}" for k, v in correspondances.items())
    return f"CASE {expression} {branches} ELSE {sinon} END"


def libelles_ciap(feuille: str) -> list[tuple]:
    df = pd.read_excel(config.FICHIER_CIAP, sheet_name=feuille, dtype=str)
    df["code"] = df["code"].str.strip()
    df["libelle"] = df["libelle"].fillna("").str.replace(r"\s+", " ", regex=True).str.strip()
    return list(df[["code", "libelle"]].itertuples(index=False, name=None))


# --------------------------------------------------------------------------- exercices
# La BDF peut contenir plusieurs exercices comptables : chaque table de données porte EXERCICE,
# et chaque modèle est à la maille entreprise x exercice.
def annee_valide(expression: str) -> str:
    """Exercice = année plausible ; une valeur aberrante (ex. 748365386 saisi à la place de l'année) donne NULL."""
    return f"CASE WHEN try_cast({expression} AS integer) BETWEEN 1960 AND 2100 THEN try_cast({expression} AS integer) END"


EX = "try_cast(EXERCICE AS integer)"  # base apurée : une année invalide arrête la construction (controler_base)
EXERCICE_EXEMPLE = int(config.EXERCICE)  # exercice des requêtes types ; construire() prend le dernier de la base


# Forme de la table entreprise, détectée par construire() pour enregistrer le SQL le plus simple qui convient :
# « millesimee » (EXERCICE renseigné partout), « unique » (un seul exercice dans la base) ou « generique ».
STRUCTURE_ENTREPRISE = {"forme": "generique", "exercice": None}


def detecter_structure(chemin=None) -> dict:
    import duckdb
    with duckdb.connect(str(chemin or config.BASE_SOURCE), read_only=True) as con:
        colonnes = {ligne[0].upper() for ligne in con.execute("DESCRIBE entreprise").fetchall()}
        if "EXERCICE" in colonnes:
            sans_annee = con.execute(f"SELECT count(*) FILTER (WHERE ({annee_valide('EXERCICE')}) IS NULL) FROM entreprise").fetchone()[0]
            if sans_annee == 0:
                return {"forme": "millesimee", "exercice": None}
    exercices = exercices_de_la_base(chemin)
    if len(exercices) <= 1:
        return {"forme": "unique", "exercice": exercices[0] if exercices else EXERCICE_EXEMPLE}
    return {"forme": "generique", "exercice": None}


COLONNES_FICHE = "COLUMNS(c -> upper(c) <> 'EXERCICE')"  # colonnes de la table entreprise, sauf EXERCICE


def entreprise_exercice_sql() -> str:
    """Une ligne par entreprise et par exercice, avec toutes les colonnes de la table entreprise.

    Les formes « millesimee » et « unique » donnent exactement le résultat de la forme générique, sans parcourir
    les états financiers (test_calculs.PlusieursExercices.test_formes_simplifiees_equivalentes).

    Fiche millésimée (colonne EXERCICE présente et renseignée) : son exercice. Sinon, la fiche vaut pour
    chaque exercice où l'entreprise a déposé un bilan ou un compte de résultat ; une entreprise sans
    dépôt est rattachée au dernier exercice de la base. to_json lit EXERCICE sans erreur si la colonne
    n'existe pas (base d'un seul exercice).

    La colonne EXERCICE de la fiche est remplacée par l'exercice entier : DuckDB ne distingue pas la casse,
    un second « exercice » serait renommé exercice_1 et les jointures liraient le texte de la fiche.
    """
    forme = STRUCTURE_ENTREPRISE["forme"]
    if forme == "millesimee":
        return f"SELECT {COLONNES_FICHE}, try_cast(e.EXERCICE AS integer) AS exercice, e.rowid AS rang_ligne FROM entreprise e"
    if forme == "unique":
        return f"SELECT {COLONNES_FICHE}, {int(STRUCTURE_ENTREPRISE['exercice'])} AS exercice, e.rowid AS rang_ligne FROM entreprise e"
    return f"""
        WITH depots AS (
            SELECT DISTINCT NCC, {EX} AS exercice FROM resultat
            UNION SELECT DISTINCT NCC, {EX} FROM actif
            UNION SELECT DISTINCT NCC, {EX} FROM passif
        ), dernier AS (
            SELECT coalesce(max(exercice), {EXERCICE_EXEMPLE}) AS exercice FROM depots
        ), fiches AS (
            SELECT {COLONNES_FICHE}, try_cast(to_json(e) ->> 'EXERCICE' AS integer) AS exercice_fiche, e.rowid AS rang_ligne
            FROM entreprise e
        )
        SELECT f.*, f.exercice_fiche AS exercice FROM fiches f WHERE f.exercice_fiche IS NOT NULL
        UNION ALL BY NAME
        SELECT f.*, coalesce(d.exercice, (SELECT exercice FROM dernier)) AS exercice
        FROM fiches f LEFT JOIN depots d ON d.NCC = f.NCC AND d.exercice IS NOT NULL
        WHERE f.exercice_fiche IS NULL
    """


# Lignes des quatre etats, dedoublonnees comme dans l'application (SELECT DISTINCT), par exercice.
LIGNES_ETATS = f"""
    SELECT NCC, {EX} AS exercice, CODE, {num('MNT_NET_EXO')} AS net, {num('MNT_BRUT_EXO')} AS brut,
           {num('MNT_AMORT_DEPR_EXO')} AS amort, {num('MNT_NET_EXO_PRE')} AS prec
    FROM (SELECT DISTINCT CODE, NCC, EXERCICE, MNT_BRUT_EXO, MNT_AMORT_DEPR_EXO, MNT_NET_EXO, MNT_NET_EXO_PRE, CODE_NOTE, COD_SYST FROM actif)
    UNION ALL
    SELECT NCC, {EX}, CODE, {num('MNT_NET_EXO')}, NULL, NULL, {num('MNT_NET_EXO_PRE')}
    FROM (SELECT DISTINCT CODE, NCC, EXERCICE, MNT_NET_EXO, MNT_NET_EXO_PRE, CODE_NOTE, COD_SYST FROM passif)
    UNION ALL
    SELECT NCC, {EX}, CODE, {num('MNT_NET_EXO')}, NULL, NULL, {num('MNT_NET_EXO_PRE')}
    FROM (SELECT DISTINCT CODE, NCC, EXERCICE, MNT_NET_EXO, MNT_NET_EXO_PRE, CODE_NOTE, COD_SYST FROM resultat)
    UNION ALL
    SELECT NCC, {EX}, CODE, {num('MNT_EXO')}, NULL, NULL, {num('MNT_EXO_PRE')}
    FROM (SELECT DISTINCT CODE, NCC, EXERCICE, MNT_EXO, MNT_EXO_PRE, CODE_NOTE, COD_SYST FROM tft)
"""

def resultat_net_exercice_sql(entreprises: str = "ent") -> str:
    """Résultat net déclaré par entreprise et exercice : table resultat uniquement, XI pour le NORMAL,
    KZC pour le SMT (règle de declarations_comptables.resultats_declares_sql, par exercice).
    `entreprises` nomme le CTE entreprise x exercice déjà défini dans la requête."""
    return f"""
        WITH lignes AS (
            SELECT NCC, {EX} AS exercice, CODE, {num('MNT_NET_EXO')} AS montant
            FROM (SELECT DISTINCT NCC, EXERCICE, CODE, MNT_NET_EXO, MNT_NET_EXO_PRE, CODE_NOTE, COD_SYST FROM resultat)
            WHERE CODE IN ('XI', 'KZC')
        ), w AS (
            SELECT NCC, exercice, sum(montant) FILTER (WHERE CODE = 'XI') AS "XI",
                   sum(montant) FILTER (WHERE CODE = 'KZC') AS "KZC"
            FROM lignes GROUP BY 1, 2
        )
        SELECT w.NCC AS identifiant, w.exercice, {resultat_net_sql()} AS resultat_net
        FROM w JOIN {entreprises} e ON e.NCC = w.NCC AND e.exercice = w.exercice
    """

REF_POSTES = valeurs(
    [(code, etat, systeme, libelle, str(i)) for i, (code, (etat, systeme, libelle)) in enumerate(ref.POSTES.items(), start=1)],
    ["code", "etat", "systeme", "libelle", "ordre"], "ref_postes",
)


# --------------------------------------------------------------------------- modeles
def modele_entreprises() -> SlayerModel:
    divisions = valeurs(libelles_ciap("DIVISION"), ["code", "libelle"], "d")
    controle = ("CASE " + " ".join(
        f"WHEN strip_accents(upper(e.CTROL_ENT)) LIKE {texte('%' + mot + '%')} THEN {texte(libelle)}"
        for mot, libelle in ref.TYPES_CONTROLE.items()) + " ELSE 'Non renseigné' END")
    # Forme juridique : libellé du dictionnaire (table forme_juridique). Un code renseigné mais absent du
    # dictionnaire prend le libellé « Autre forme juridique » (code 9) en attendant la correction de la base.
    code_forme = code_forme_juridique_sql("e.COD_FRM_JUR")
    forme_declaree = "nullif(trim(CAST(e.COD_FRM_JUR AS VARCHAR)), '')"
    forme = (f"CASE WHEN {forme_declaree} IS NOT NULL THEN coalesce(fj.libelle, "
             f"(SELECT libelle FROM formes WHERE code = {CODE_FORME_AUTRE})) END")
    # Regroupement fixe du tableau 1 des images économiques (même règle que module_image_economique).
    categorie = categorie_juridique_sql("e.COD_FRM_JUR")
    regime = cas("trim(e.COD_REGIM_FISC)", ref.REGIMES_FISCAUX)
    sql = f"""
    WITH ent AS ({entreprise_exercice_sql()}
    ), secteurs AS (
        SELECT trim(COD_SECT_ACTI) AS code,
               min(regexp_replace(trim(LIB_SECT_ACTI), '\\s+', ' ', 'g')) AS libelle,
               CASE WHEN count(DISTINCT coalesce(nullif(trim(COD_SDIV_ACTI), ''), '')) = 1
                    THEN min(nullif(trim(COD_SDIV_ACTI), '')) END AS groupe_code
        FROM secteur_activite WHERE nullif(trim(COD_SECT_ACTI), '') IS NOT NULL GROUP BY 1
    ), classes AS (
        SELECT c.* FROM (
            SELECT trim(COD_CLS_ACTI) AS code, min(regexp_replace(trim(LIB_CLS_ACTI), '\\s+', ' ', 'g')) AS libelle,
                   min(nullif(trim(COD_SECT_ACTI), '')) AS activite_code
            FROM activites WHERE nullif(trim(COD_CLS_ACTI), '') IS NOT NULL GROUP BY 1
            HAVING count(DISTINCT coalesce(nullif(trim(COD_SECT_ACTI), ''), '')) = 1
        ) c JOIN secteurs s ON s.code = c.activite_code
    ), groupes AS (
        SELECT trim(COD_SDIV_ACTI) AS code, min(regexp_replace(trim(LIB_SDIV_ACTI), '\\s+', ' ', 'g')) AS libelle,
               CASE WHEN count(DISTINCT coalesce(nullif(trim(COD_DIV_ACTI), ''), '')) = 1
                    THEN min(nullif(trim(COD_DIV_ACTI), '')) END AS division_code
        FROM sous_division_activite GROUP BY 1
    ), divisions AS (SELECT * FROM {divisions}
    ), libelles_pays AS (SELECT COD_PAYS AS code, min(LIB_PAYS) AS libelle FROM pays GROUP BY 1
    ), formes AS (SELECT try_cast(CODE AS integer) AS code, min(trim(LIBELLE)) AS libelle FROM forme_juridique GROUP BY 1
    )
    SELECT
        e.NCC AS identifiant,
        e.exercice,
        trim(e.RAISON_SOCIALE) AS raison_sociale,
        nullif(trim(e.SIGLE_ENT), '') AS sigle,
        CASE WHEN trim(e.VILLE_ENT) <> '' THEN e.VILLE_ENT END AS ville,
        CASE WHEN replace(upper(trim(e.SYS_PRAT)), '.', '') = 'SMT' THEN 'SMT'
             ELSE upper(trim(e.SYS_PRAT)) END AS systeme_comptable,
        {controle} AS type_controle,
        coalesce(lpad(CAST({code_forme} AS varchar), 2, '0'), {forme_declaree}) AS forme_juridique_code,
        {forme} AS forme_juridique,
        {categorie} AS categorie_juridique,
        {regime} AS regime_fiscal,
        e.COD_PAYS AS pays_siege_code,
        p.libelle AS pays_siege,
        try_cast(try_cast(e.PRE_AN_EXO AS double) AS integer) AS annee_premier_exercice,
        try_cast(try_cast(e.NBR_ETS_PAYS AS double) AS integer) AS etablissements_dans_le_pays,
        try_cast(try_cast(e.NBR_ETS_HPAYS AS double) AS integer) AS etablissements_hors_pays,
        cl.code AS classe_activite_code,
        cl.libelle AS classe_activite,
        coalesce(sa.code, 'NR00000') AS activite_code,
        coalesce(sa.libelle, 'Activité non renseignée') AS activite,
        sa.groupe_code AS groupe_code,
        g.libelle AS groupe,
        g.division_code AS division_code,
        d.libelle AS division,
        nullif(trim(e.LIBELLE_ACTIVITE), '') AS activite_declaree
    FROM ent e
    LEFT JOIN classes cl ON trim(e.COD_CLS_ACTI) = cl.code
    LEFT JOIN secteurs s_direct ON trim(e.COD_SECT_ACTI) = s_direct.code
    LEFT JOIN secteurs sa ON sa.code = coalesce(cl.activite_code, s_direct.code)
    LEFT JOIN groupes g ON g.code = sa.groupe_code
    LEFT JOIN divisions d ON d.code = g.division_code
    LEFT JOIN libelles_pays p ON p.code = e.COD_PAYS
    LEFT JOIN formes fj ON fj.code = {code_forme}
    """
    s, n = "string", "number"
    return SlayerModel(
        name="entreprises", data_source=DS, sql=sql,
        description=(
            "Une ligne par entreprise et par exercice de la BDF : identité, système comptable, type de contrôle, forme "
            "juridique et rattachement à la nomenclature d'activités (activité > groupe > division) de l'exercice. "
            "Point d'entrée pour compter les entreprises (count(*), toujours pour un exercice donné ou par exercice) et pour "
            "ventiler toute mesure des autres modèles."
        ),
        columns=[
            Column(name="identifiant", type=s, primary_key=True, description="Identifiant unique de l'entreprise (numéro du registre / compte contribuable, colonne NCC)."),
            Column(name="exercice", type=n, primary_key=True, description="Exercice comptable (année, ex. 2024). La base peut en contenir plusieurs : filtrer sur un exercice ou le mettre en dimension."),
            Column(name="raison_sociale", type=s, description="Dénomination sociale de l'entreprise."),
            Column(name="sigle", type=s, description="Sigle usuel (souvent vide)."),
            Column(name="ville", type=s, description="Ville du siège telle que déclarée, sans correction ni regroupement (« ABJ » et « ABIDJAN » restent distincts). NULL si non renseignée."),
            Column(name="systeme_comptable", type=s, description="NORMAL = système normal SYSCOHADA (bilan, compte de résultat et TFT complets) ; SMT = système minimal de trésorerie des petites entreprises (états simplifiés, pas de TFT)."),
            Column(name="type_controle", type=s, description="Type de contrôle du capital : Privé national, Privé étranger, Public, ou Non renseigné."),
            Column(name="forme_juridique_code", type=s, description="Code de forme juridique déclaré (NOTE 36 de la liasse), sur deux chiffres. Le dictionnaire va de 00 à 12 ; un code absent du dictionnaire est conservé tel que déclaré."),
            Column(name="forme_juridique", type=s, description="Forme juridique en clair, selon le dictionnaire des formes juridiques (SA, SAS, SARL, SNC, GIE, Association, Entreprise individuelle, Société coopérative, Société civile, Autre forme juridique...). Un code absent du dictionnaire est classé Autre forme juridique."),
            Column(name="categorie_juridique", type=s, description="Regroupement juridique des images économiques (tableau 1 de la feuille Analyse) : Etablissement public (code 00), Société Anonyme (01 et 02), SARL (03), Entreprise individuelle (10), Autres (tous les autres codes, codes hors dictionnaire et code absent)."),
            Column(name="regime_fiscal", type=s, description="Régime d'imposition : Réel normal, Réel simplifié, Synthétique ou Forfait."),
            Column(name="pays_siege_code", type=s, description="Code pays du siège social (2 chiffres, NOTE 36)."),
            Column(name="pays_siege", type=s, description="Pays du siège social en clair."),
            Column(name="annee_premier_exercice", type=n, description="Année du premier exercice déclarée dans la fiche d'identification (approximation de l'année de début d'activité)."),
            Column(name="etablissements_dans_le_pays", type=n, description="Nombre d'établissements de l'entreprise en Côte d'Ivoire."),
            Column(name="etablissements_hors_pays", type=n, description="Nombre d'établissements hors de Côte d'Ivoire."),
            Column(name="classe_activite_code", type=s, description="Code de la classe d'activité CIAP déclarée (niveau le plus fin, 9 caractères)."),
            Column(name="classe_activite", type=s, description="Libellé de la classe d'activité CIAP."),
            Column(name="activite_code", type=s, description="Code de l'activité (secteur CIAP, 7 caractères, ex. G470202). NR00000 = activité non renseignée (entreprise sans activité exploitable)."),
            Column(name="activite", type=s, description="Libellé de l'activité (secteur CIAP). C'est le niveau « Activités » des productions de la Centrale."),
            Column(name="groupe_code", type=s, description="Code du groupe d'activités (sous-division CIAP, 5 caractères, ex. G4702)."),
            Column(name="groupe", type=s, description="Libellé du groupe d'activités."),
            Column(name="division_code", type=s, description="Code de la division CIAP (3 caractères, ex. G47)."),
            Column(name="division", type=s, description="Libellé de la division CIAP (niveau le plus agrégé de la nomenclature)."),
            Column(name="activite_declaree", type=s, description="Libellé d'activité saisi librement par l'entreprise (texte non normalisé)."),
        ],
        measures=[ModelMeasure(name="nombre_entreprises", formula="count(*)", description="Nombre d'entreprises.")],
    )


def jointure_entreprises(cardinalite: str = "many_to_one") -> list[ModelJoin]:
    """Jointure vers la fiche de la même entreprise pour le même exercice."""
    return [ModelJoin(target_model="entreprises", join_pairs=[["identifiant", "identifiant"], ["exercice", "exercice"]],
                      cardinality=cardinalite)]


def colonne_exercice() -> Column:
    return Column(name="exercice", type="number", description="Exercice comptable (année). Filtrer sur un exercice ou le mettre en dimension.")


def modele_postes() -> SlayerModel:
    sql = f"""
    WITH lignes AS ({LIGNES_ETATS}), ref AS (SELECT * FROM {REF_POSTES})
    SELECT l.NCC AS identifiant, l.exercice, r.etat, r.systeme, l.CODE AS code, r.libelle, try_cast(r.ordre AS integer) AS ordre,
           sum(l.net) AS montant, sum(l.brut) AS montant_brut, sum(l.amort) AS amortissements_depreciations,
           sum(l.prec) AS montant_exercice_precedent
    FROM lignes l JOIN ref r ON r.code = l.CODE
    GROUP BY l.NCC, l.exercice, r.etat, r.systeme, l.CODE, r.libelle, r.ordre
    """
    s, n = "string", "number"
    return SlayerModel(
        name="postes_etats_financiers", data_source=DS, sql=sql,
        description=(
            "Une ligne par entreprise et par poste (code de ligne) des états financiers SYSCOHADA : Actif, Passif, "
            "Compte de résultat et TFT, pour les systèmes NORMAL et SMT. Sert au détail d'un poste précis "
            "(ex. stocks, clients, achats de marchandises). Pour les grands agrégats (chiffre d'affaires, valeur ajoutée, "
            "résultat net, capitaux propres...), utiliser plutôt le modèle indicateurs_entreprises."
        ),
        columns=[
            Column(name="identifiant", type=s, description="Identifiant de l'entreprise (jointure vers entreprises)."),
            colonne_exercice(),
            Column(name="etat", type=s, description="État financier : Actif, Passif, Compte de résultat ou TFT."),
            Column(name="systeme", type=s, description="Système auquel appartient le poste : NORMAL ou SMT (les postes G*, H*, J*, K*, VA, VB, VC, KZC sont SMT)."),
            Column(name="code", type=s, description="Code de ligne de la liasse (CODE), ex. XB, BZ, CP, KA. Attention : VA est la « variation des stocks sur achats » du SMT, PAS la valeur ajoutée (qui est XC)."),
            Column(name="libelle", type=s, description="Libellé officiel du poste."),
            Column(name="ordre", type=n, description="Ordre d'affichage du poste dans la liasse."),
            Column(name="montant", type=n, description="Montant net de l'exercice en FCFA. Convention de signe : charges du système NORMAL (codes R*) négatives, dépenses du SMT (codes J*) positives, décaissements du TFT négatifs."),
            Column(name="montant_brut", type=n, description="Montant brut (Actif uniquement), en FCFA."),
            Column(name="amortissements_depreciations", type=n, description="Amortissements et dépréciations (Actif uniquement), en FCFA."),
            Column(name="montant_exercice_precedent", type=n, description="Montant N-1 tel que déclaré dans la liasse de l'exercice, en FCFA (peut différer du montant déposé pour l'exercice précédent)."),
        ],
        measures=[ModelMeasure(name="montant_total", formula="sum(montant)", description="Somme des montants nets (FCFA) du ou des postes filtrés.")],
        joins=jointure_entreprises(),
    )


# Codes pivotes en colonnes pour le calcul des indicateurs par entreprise.
CODES_PIVOT = [
    "XB", "KA", "KB", "KX", "XC", "VA", "VB", "VC", "JA", "JB", "JC", "JD", "JE", "JF", "JG", "XD", "XE", "XF", "XG", "XH", "XI", "XA",
    "RA", "RC", "RI", "RK", "RL", "RM", "RS", "RO", "RP", "RQ",
    "TA", "TB", "TC", "TD", "TE", "TF", "TI", "TJ", "TL", "TM", "TN", "TO",
    "BZ", "GZ", "AZ", "GA", "AI", "AD", "AQ", "BK", "GB", "GC", "BB", "BI", "BT", "GD", "GF", "BU",
    "CP", "HA", "HB", "CA", "DD", "HC", "DF", "DP", "HD", "DJ", "DK", "DT", "DV", "DZ", "HZ",
    "FA", "ZA", "ZB", "ZC", "ZF", "ZG", "ZH", "FN", "FF", "FG", "FH", "FO", "FQ",
]
CODES_PAR_ETAT = {etat: [c for c, (e, _, _) in ref.POSTES.items() if e == etat] for etat in ("Actif", "Passif", "Compte de résultat", "TFT")}


def z(code: str) -> str:
    return f'coalesce(w."{code}", 0)'


# Tranches des feuilles RepartitionCa, RepartitionEffectif et RepartitionResultat (libellés de la maquette) :
# intervalles ]bas ; haut], la première tranche part de 0 inclus (CA, effectif) ou de -infini (résultat net).
TRANCHES = {
    "tranche_chiffre_affaires": ("chiffre_affaires", 0, [25e6, 50e6, 100e6, 250e6, 500e6, 1e9, 5e9],
                                 ["[0;25 000 000]", "]25 000 000;50 000 000]", "]50 000 000;100 000 000]",
                                  "]100 000 000;250 000 000]", "]250 000 000;500 000 000]", "]500 000 000;1 000 000 000]",
                                  "]1 000 000 000;5 000 000 000]", "+5 000 000 000"]),
    "tranche_effectif": ("effectif_total", 0, [10, 25, 50, 100, 250, 500, 1000],
                         ["0/10", "11/25", "26/50", "51/100", "101/250", "251/500", "501/1000", "+1000"]),
    "tranche_resultat_net": ("resultat_net", None, [-1e8, 0, 1e6, 1e7, 25e6, 1e8, 25e7],
                             ["]-∞;-100 000 000]", "]-100 000 000;0]", "]0;1 000 000]", "]1 000 000;10 000 000]",
                              "]10 000 000;25 000 000]", "]25 000 000;100 000 000]", "]100 000 000;250 000 000]",
                              "]250 000 000;+∞["]),
}


def tranche_sql(colonne: str, minimum, bornes: list, libelles: list[str]) -> str:
    """Libellé numéroté (« 1. [0;25 000 000] ») pour que le tri alphabétique suive l'ordre des tranches."""
    branches, bas = [], minimum
    for numero, (haut, libelle) in enumerate(zip([*bornes, None], libelles), start=1):
        if numero == 1:
            conditions = [f"{colonne} >= {minimum:.0f}" if minimum is not None else f"{colonne} IS NOT NULL"]
        else:
            conditions = [f"{colonne} > {bas:.0f}"]
        if haut is not None:
            conditions.append(f"{colonne} <= {haut:.0f}")
        branches.append(f"WHEN {' AND '.join(conditions)} THEN {texte(f'{numero}. {libelle}')}")
        bas = haut
    return "CASE " + " ".join(branches) + " END"


def modele_indicateurs() -> SlayerModel:
    pivot = ",\n               ".join(f'sum(v) FILTER (WHERE code = {texte(c)}) AS "{c}"' for c in CODES_PIVOT)
    liste = lambda codes: ", ".join(texte(c) for c in codes)  # noqa: E731
    zones = valeurs([(c, zone, cont) for c, (zone, cont) in ref.ZONES_PAYS.items()], ["code", "zone", "continent"], "zp")
    normal = "upper(trim(e.SYS_PRAT)) = 'NORMAL'"
    smt = "replace(upper(trim(e.SYS_PRAT)), '.', '') = 'SMT'"

    def present(*codes):
        return "(" + " OR ".join(f'w."{code}" IS NOT NULL' for code in codes) + ")"

    def observe(expr, *codes):
        # L'existence de l'état ne suffit pas : au moins une valeur requise doit être observée.
        return f"CASE WHEN {present(*codes)} THEN {expr} END"

    def somme(*codes):
        return observe(" + ".join(z(code) for code in codes), *codes)

    def tft(expr):
        return f"CASE WHEN {normal} THEN {expr} END"

    productivite = "valeur_ajoutee_normal IS NOT NULL AND effectif_total > 0"
    sql = f"""
    WITH ent AS NOT MATERIALIZED ({entreprise_exercice_sql()}),  -- CTE matérialisé = colonnes du pivot non élaguées (x10 en durée)
    lignes AS ({LIGNES_ETATS}),
    rn_source AS ({resultat_net_exercice_sql('ent')}),
    m AS (SELECT NCC AS identifiant, exercice, CODE AS code, sum(net) AS v FROM lignes GROUP BY 1, 2, 3),
    w AS (
        SELECT identifiant, exercice,
               {pivot},
               bool_or(code IN ({liste(CODES_PAR_ETAT['Actif'] + CODES_PAR_ETAT['Passif'])})) AS a_bilan,
               bool_or(code IN ({liste(CODES_PAR_ETAT['Compte de résultat'])})) AS a_compte_resultat,
               bool_or(code IN ({liste(CODES_PAR_ETAT['TFT'])})) AS a_tft
        FROM m GROUP BY identifiant, exercice
    ),
    eff_int AS (
        SELECT NCC AS identifiant, {EX} AS exercice,
               sum({num('TOT_EFECT_INT')}) FILTER (WHERE CODE = 'YE') AS ye,
               sum({num('TOT_EFECT_INT')}) FILTER (WHERE CODE = 'YF') AS yf,
               sum({num('TOT_EFECT_INT')}) FILTER (WHERE CODE = 'YG') AS yg,
               sum({num('TOT_EFECT_INT')}) FILTER (WHERE CODE = 'YA') AS ya,
               sum({num('TOT_SAL')}) FILTER (WHERE CODE = 'YE') AS masse_salariale
        FROM (SELECT DISTINCT * FROM effectif_interne_salaire) GROUP BY 1, 2
    ),
    eff_ext AS (
        SELECT NCC AS identifiant, {EX} AS exercice,
               sum({num('TOT_EFECT_EXT')}) FILTER (WHERE CODE = 'YO') AS yo,
               sum({num('TOT_EFECT_EXT')}) FILTER (WHERE CODE = 'YL') AS yl,
               sum({num('TOT_EFECT_EXT')}) FILTER (WHERE CODE = 'YH') AS yh,
               sum(coalesce({num('EFECT_NAT_M_EXT')}, 0) + coalesce({num('EFECT_NAT_F_EXT')}, 0)) FILTER (WHERE CODE = 'YO') AS nationaux,
               sum(coalesce({num('EFECT_NAT_F_EXT')}, 0) + coalesce({num('EFECT_UEMOA_F_EXT')}, 0) + coalesce({num('EFECT_HORS_UEMOA_F_EXT')}, 0)) FILTER (WHERE CODE = 'YO') AS femmes
        FROM (SELECT DISTINCT * FROM effectif_externe_facture) GROUP BY 1, 2
    ),
    actionnaires AS ({lignes_actionnaires_sql(EX)}
    ),
    classes_actionnaires AS (
        SELECT *, row_number() OVER (PARTITION BY NCC, exercice ORDER BY nbre_part DESC, rang_ligne ASC NULLS LAST, COD_PAYS) AS rang_actionnaire
        FROM actionnaires
    ),
    par_pays AS (
        SELECT NCC, exercice, COD_PAYS, sum(nbre_part) AS parts, sum(montant) AS montant, min(rang_actionnaire) AS meilleur
        FROM classes_actionnaires GROUP BY 1, 2, 3
    ),
    pays_retenu AS (
        SELECT NCC, exercice, COD_PAYS FROM (
            SELECT *, row_number() OVER (PARTITION BY NCC, exercice ORDER BY parts DESC,
                   {proximite_pays_sql()}, montant DESC, meilleur) AS rn
            FROM par_pays) WHERE rn = 1
    ),
    libelles_pays AS (SELECT COD_PAYS AS code, min(LIB_PAYS) AS libelle FROM pays GROUP BY 1),
    zones AS (SELECT * FROM {zones}),
    base AS (
        SELECT e.NCC AS identifiant, e.exercice,
               coalesce(w.a_bilan, false) AS a_bilan,
               coalesce(w.a_compte_resultat, false) AS a_compte_resultat,
               coalesce({normal}, false) AND coalesce(w.a_tft, false) AS a_tft,
               {somme('XB', 'KA', 'KB')} AS chiffre_affaires,
               {observe(f"{z('XC')} + {z('VA')} + {z('KX')} - ({z('JA')} + {z('JB')} + {z('JD')} + {z('JE')} + {z('JF')})", 'XC', 'KX')} AS valeur_ajoutee,
               {observe(f"{z('XD')} + {z('VA')} + {z('KX')} - ({z('JA')} + {z('JB')} + {z('JC')} + {z('JD')} + {z('JE')} + {z('JF')})", 'XD', 'KX')} AS excedent_brut_exploitation,
               rn.resultat_net AS resultat_net,
               CASE WHEN {normal} THEN w."XC" END AS valeur_ajoutee_normal,
               CASE WHEN {normal} THEN w."XA" END AS marge_commerciale,
               CASE WHEN {normal} THEN w."XE" END AS resultat_exploitation,
               CASE WHEN {normal} THEN w."XF" END AS resultat_financier,
               CASE WHEN {normal} THEN w."XG" END AS resultat_activites_ordinaires,
               CASE WHEN {normal} THEN w."XH" END AS resultat_hors_activites_ordinaires,
               {observe(f"-{z('RK')} + {z('JC')}", 'RK', 'JC')} AS charges_personnel,
               {observe(f"-{z('RI')} + {z('JD')}", 'RI', 'JD')} AS impots_et_taxes,
               CASE WHEN {normal} THEN -w."RS" END AS impot_sur_resultat,
               {observe(f"-{z('RL')} + {z('JG')}", 'RL', 'JG')} AS dotations_amortissements_provisions,
               {observe(f"-{z('RM')} + {z('JE')}", 'RM', 'JE')} AS frais_financiers,
               {observe(f"-({z('RA')} + {z('RC')}) + {z('JA')}", 'RA', 'RC', 'JA')} AS achats_marchandises_et_matieres,
               {somme('TA', 'KA', 'KB')} AS ventes_marchandises,
               {somme('TB')} AS ventes_produits,
               {somme('TC', 'TD')} AS travaux_services,
               {somme('TE', 'TF')} AS production_stockee_immobilisee,
               w."XB" AS chiffre_affaires_xb,
               w."XC" AS valeur_ajoutee_xc,
               {observe(f"abs({z('RK')}) + abs({z('JC')})", 'RK', 'JC')} AS repartition_va_travail,
               {observe(f"abs({z('RS')})", 'RS')} AS repartition_va_etat,
               {observe(f"abs({z('RM')})", 'RM')} AS repartition_va_capital,
               {observe(f"abs({z('RL')}) + abs({z('JG')}) - {z('VB')} + {z('VC')}", 'RL', 'JG', 'VB', 'VC')} AS repartition_va_reconstitution,
               {observe(" + ".join(f"abs({z(c)})" for c in ('RO', 'RP', 'RQ', 'JE', 'JF')), 'RO', 'RP', 'RQ', 'JE', 'JF')} AS repartition_va_divers,
               {somme('TJ', 'TL', 'TM', 'TI', 'TN', 'TO', 'RO', 'RP')} AS ressources_hors_va,
               {bilan_declare_sql('BZ')} AS total_bilan,
               {bilan_declare_sql('AZ')} AS actif_immobilise,
               CASE WHEN {normal} THEN w."AD" END AS immobilisations_incorporelles,
               CASE WHEN {normal} THEN w."AI" END AS immobilisations_corporelles,
               CASE WHEN {normal} THEN w."AQ" END AS immobilisations_financieres,
               {bilan_declare_sql('BK')} AS actif_circulant,
               {bilan_declare_sql('BB')} AS stocks,
               {bilan_declare_sql('BI')} AS creances_clients,
               {bilan_declare_sql('BT')} AS tresorerie_actif,
               {bilan_declare_sql('CP')} AS capitaux_propres,
               {bilan_declare_sql('CA')} AS capital_social,
               {bilan_declare_sql('DD')} AS dettes_financieres,
               {bilan_declare_sql('DF')} AS ressources_stables,
               {bilan_declare_sql('DP')} AS passif_circulant,
               {bilan_declare_sql('DJ')} AS dettes_fournisseurs,
               CASE WHEN {normal} THEN w."DK" END AS dettes_fiscales_et_sociales,
               CASE WHEN {normal} THEN w."DT" END AS tresorerie_passif,
               {bilan_declare_sql('DZ')} AS total_passif,
               CASE WHEN {present('DF', 'HA', 'HB', 'HC')} AND {present('AZ', 'GA')}
                    THEN {z('DF')} - {z('AZ')} + {z('HA')} + {z('HB')} + {z('HC')} - {z('GA')}
               END AS fonds_de_roulement,
               CASE WHEN {present('BK', 'GB', 'GC')} AND {present('DP', 'HD')}
                    THEN {z('BK')} + {z('BU')} + {z('GB')} + {z('GC')} - ({z('DP')} + {z('DV')} + {z('HD')})
               END AS besoin_fonds_de_roulement,
               {observe(f"{z('BT')} + {z('GD')} + {z('GF')} - {z('DT')}", 'BT', 'GD', 'GF', 'DT')} AS tresorerie_nette,
               w."BU" AS ecart_conversion_actif,
               w."DV" AS ecart_conversion_passif,
               {tft('w."FA"')} AS capacite_autofinancement,
               {tft('w."ZB"')} AS flux_tresorerie_operationnels,
               {tft('w."ZC"')} AS flux_tresorerie_investissement,
               {tft('w."ZF"')} AS flux_tresorerie_financement,
               {tft('w."ZG"')} AS variation_tresorerie,
               {tft('w."ZA"')} AS tresorerie_debut_exercice,
               {tft('w."ZH"')} AS tresorerie_fin_exercice,
               {tft('-w."FN"')} AS dividendes_verses,
               {tft(observe(f"-({z('FF')} + {z('FG')} + {z('FH')})", 'FF', 'FG', 'FH'))} AS investissements,
               {tft('w."FO"')} AS nouveaux_emprunts,
               {tft('-w."FQ"')} AS remboursements_emprunts,
               ext.yo AS effectif_total,
               i.ye AS effectif_interne,
               ext.yl AS effectif_exterieur,
               i.yf AS effectif_permanent,
               i.yg AS effectif_saisonnier,
               CASE WHEN i.ya IS NOT NULL OR ext.yh IS NOT NULL THEN coalesce(i.ya, 0) + coalesce(ext.yh, 0) END AS effectif_cadres_superieurs,
               ext.nationaux AS effectif_nationaux,
               ext.femmes AS effectif_femmes,
               i.masse_salariale AS masse_salariale,
               pr.COD_PAYS AS pays_controle_code,
               lp.libelle AS pays_controle,
               zp.zone AS zone_controle,
               zp.continent AS continent_controle
        FROM ent e
        LEFT JOIN w ON w.identifiant = e.NCC AND w.exercice = e.exercice
        LEFT JOIN rn_source rn ON rn.identifiant = e.NCC AND rn.exercice = e.exercice
        LEFT JOIN eff_int i ON i.identifiant = e.NCC AND i.exercice = e.exercice
        LEFT JOIN eff_ext ext ON ext.identifiant = e.NCC AND ext.exercice = e.exercice
        LEFT JOIN pays_retenu pr ON pr.NCC = e.NCC AND pr.exercice = e.exercice
        LEFT JOIN libelles_pays lp ON lp.code = pr.COD_PAYS
        LEFT JOIN zones zp ON zp.code = pr.COD_PAYS
    )
    SELECT *,
        make_date(exercice, 12, 31) AS date_exercice,
        100 * resultat_net / nullif(chiffre_affaires, 0) AS marge_nette,
        100 * valeur_ajoutee / nullif(chiffre_affaires, 0) AS taux_valeur_ajoutee,
        100 * excedent_brut_exploitation / nullif(chiffre_affaires, 0) AS taux_marge_ebe,
        100 * resultat_net / nullif(capitaux_propres, 0) AS rentabilite_capitaux_propres,
        CASE WHEN coalesce(chiffre_affaires, 0) > 1000000000 OR coalesce(effectif_total, 0) >= 200 THEN 'Grandes Entreprises'
             WHEN coalesce(chiffre_affaires, 0) > 150000000 OR coalesce(effectif_total, 0) > 50 THEN 'Moyennes Entreprises'
             WHEN coalesce(chiffre_affaires, 0) > 30000000 OR coalesce(effectif_total, 0) > 10 THEN 'Petites Entreprises'
             ELSE 'Micro-entreprises' END AS taille_entreprise,
        {(",\n        ").join(f"{tranche_sql(*definition)} AS {nom}" for nom, definition in TRANCHES.items())},
        CASE WHEN excedent_brut_exploitation IS NOT NULL AND total_bilan IS NOT NULL THEN excedent_brut_exploitation END AS ebe_rentabilite_globale,
        CASE WHEN excedent_brut_exploitation IS NOT NULL AND total_bilan IS NOT NULL THEN total_bilan END AS actif_rentabilite_globale,
        CASE WHEN excedent_brut_exploitation IS NOT NULL AND chiffre_affaires IS NOT NULL THEN excedent_brut_exploitation END AS ebe_profitabilite_globale,
        CASE WHEN excedent_brut_exploitation IS NOT NULL AND chiffre_affaires IS NOT NULL THEN chiffre_affaires END AS ca_profitabilite_globale,
        CASE WHEN {productivite} THEN valeur_ajoutee_normal END AS va_productivite_globale,
        CASE WHEN {productivite} THEN effectif_total END AS effectif_productivite_globale,
        CASE WHEN resultat_net IS NOT NULL AND chiffre_affaires IS NOT NULL THEN resultat_net END AS rn_marge_globale,
        CASE WHEN resultat_net IS NOT NULL AND chiffre_affaires IS NOT NULL THEN chiffre_affaires END AS ca_marge_globale,
        CASE WHEN valeur_ajoutee IS NOT NULL AND chiffre_affaires IS NOT NULL THEN valeur_ajoutee END AS va_taux_global,
        CASE WHEN valeur_ajoutee IS NOT NULL AND chiffre_affaires IS NOT NULL THEN chiffre_affaires END AS ca_taux_global
    FROM base
    """
    n, s, b = "number", "string", "boolean"

    def c(nom, desc, typ=n, cache=False):
        return Column(name=nom, type=typ, description=desc, hidden=cache)

    pct = " En %, par entreprise (NULL si le dénominateur est nul)."
    return SlayerModel(
        name="indicateurs_entreprises", data_source=DS, sql=sql,
        description=(
            "Une ligne par entreprise et par exercice : indicateurs financiers (FCFA) calculés selon les conventions de la Centrale "
            "des bilans, pour les systèmes NORMAL et SMT (lignes G/H/J/K du SMT intégrées), effectifs, pays de contrôle du capital, "
            "tranches et tailles, quelques ratios hors tableau (les 25 ratios du tableau de la Centrale sont dans ratios_centrale). "
            "Modèle principal pour toute question chiffrée ; joindre entreprises pour ventiler par activité, groupe, "
            "division, type de contrôle, forme juridique, ville ou système comptable. Un indicateur est NULL si ses valeurs "
            "requises sont absentes ou inexploitables, même si l'état est présent. Les zéros observés sont conservés."
        ),
        columns=[
            Column(name="identifiant", type=s, primary_key=True, description="Identifiant de l'entreprise (jointure vers entreprises)."),
            Column(name="exercice", type=n, primary_key=True, description="Exercice comptable (année). Filtrer sur un exercice ou le mettre en dimension."),
            c("date_exercice", "31 décembre de l'exercice : dimension de temps (granularité year) pour les évolutions d'un exercice à l'autre avec change, change_pct ou time_shift.", "date"),
            c("a_bilan", "Vrai si l'entreprise a déposé un bilan (actif/passif).", b),
            c("a_compte_resultat", "Vrai si l'entreprise a déposé un compte de résultat.", b),
            c("a_tft", "Vrai si l'entreprise a déposé un tableau des flux de trésorerie (système NORMAL uniquement).", b),
            c("chiffre_affaires", "Chiffre d'affaires (FCFA) = XB (NORMAL) + KA + KB (recettes SMT)."),
            c("valeur_ajoutee", "Valeur ajoutée (FCFA) = XC + VA + KX - (JA + JB + JD + JE + JF) ; pour le SMT : recettes + variation des stocks sur achats - dépenses hors salaires et amortissements."),
            c("excedent_brut_exploitation", "Excédent brut d'exploitation (FCFA) = XD + VA + KX - (JA + JB + JC + JD + JE + JF)."),
            c("resultat_net", "RN déclaré (FCFA), table resultat exclusivement : XI pour NORMAL, KZC pour SMT. Lecture directe sans reconstitution. Un zéro déclaré est conservé ; poste absent ou inexploitable : NULL, sans remplacement par HB ou par une formule."),
            c("valeur_ajoutee_normal", "XC observé du système NORMAL ; base de la productivité.", cache=True),
            c("marge_commerciale", "Marge commerciale XA (NORMAL uniquement, NULL pour le SMT)."),
            c("resultat_exploitation", "Résultat d'exploitation XE (NORMAL uniquement)."),
            c("resultat_financier", "Résultat financier XF (NORMAL uniquement)."),
            c("resultat_activites_ordinaires", "Résultat des activités ordinaires XG (NORMAL uniquement)."),
            c("resultat_hors_activites_ordinaires", "Résultat hors activités ordinaires XH (NORMAL uniquement)."),
            c("charges_personnel", "Charges de personnel en montant positif (FCFA) = -RK + JC (salaires SMT)."),
            c("impots_et_taxes", "Impôts et taxes en montant positif = -RI + JD."),
            c("impot_sur_resultat", "Impôt sur le résultat en montant positif = -RS (NORMAL)."),
            c("dotations_amortissements_provisions", "Dotations aux amortissements et provisions en montant positif = -RL + JG."),
            c("frais_financiers", "Frais financiers en montant positif = -RM + JE (charges d'intérêts SMT)."),
            c("achats_marchandises_et_matieres", "Achats de marchandises et de matières en montant positif = -(RA + RC) + JA."),
            c("ventes_marchandises", "Ventes de marchandises = TA + KA + KB (feuille CaStockageProduit : part sur le CA total XB + KA + KB)."),
            c("ventes_produits", "Ventes de produits fabriqués TB (NORMAL ; feuille CaStockageProduit : part sur XB)."),
            c("travaux_services", "Travaux et services vendus + produits accessoires = TC + TD (NORMAL ; feuille CaStockageProduit : part sur XB)."),
            c("production_stockee_immobilisee", "Production stockée (ou déstockage) + production immobilisée = TE + TF (feuille CaStockageProduit)."),
            c("chiffre_affaires_xb", "Chiffre d'affaires XB du compte de résultat NORMAL, tel que déclaré : dénominateur des parts de ventes de produits et de travaux de la feuille CaStockageProduit."),
            c("valeur_ajoutee_xc", "Valeur ajoutée XC telle que déclarée : dénominateur des parts « Rémunération de l'État » et « Rémunération du capital » de la feuille RepartionVA."),
            c("repartition_va_travail", "Répartition de la VA — rémunération du travail = |RK| + |JC| (montant positif)."),
            c("repartition_va_etat", "Répartition de la VA — rémunération de l'État (impôt sur le résultat, BIC) = |RS| (NORMAL)."),
            c("repartition_va_capital", "Répartition de la VA — rémunération du capital = frais financiers |RM| (NORMAL ; les intérêts SMT JE sont dans « Divers »)."),
            c("repartition_va_reconstitution", "Répartition de la VA — reconstitution du capital = dotations |RL| + |JG| - variation des créances VB + variation des dettes VC (SMT), comme l'application."),
            c("repartition_va_divers", "Répartition de la VA — divers = |RO| + |RP| + |RQ| + |JE| + |JF|."),
            c("ressources_hors_va", "Ressources hors VA = TJ + TL + TM + TI + TN + TO + RO + RP, comme la feuille RepartionVA (RO et RP négatifs dans la liasse)."),
            c("total_bilan", "Total du bilan (FCFA) = BZ + GZ (total actif net)."),
            c("actif_immobilise", "Actif immobilisé net = AZ + GA."),
            c("immobilisations_incorporelles", "Immobilisations incorporelles nettes AD (NORMAL)."),
            c("immobilisations_corporelles", "Immobilisations corporelles nettes AI (NORMAL)."),
            c("immobilisations_financieres", "Immobilisations financières nettes AQ (NORMAL)."),
            c("actif_circulant", "Actif circulant hors trésorerie = BK + GB + GC (« valeurs de roulement »)."),
            c("stocks", "Stocks et encours = BB + GB."),
            c("creances_clients", "Créances clients = BI + GC."),
            c("tresorerie_actif", "Trésorerie-actif = BT + GD + GF."),
            c("capitaux_propres", "Capitaux propres et ressources assimilées = CP + HA + HB."),
            c("capital_social", "Capital social = CA + HA."),
            c("dettes_financieres", "Dettes financières et ressources assimilées = DD + HC."),
            c("ressources_stables", "Ressources stables (capitaux permanents) = DF + HA + HB + HC."),
            c("passif_circulant", "Passif circulant hors trésorerie = DP + HD."),
            c("dettes_fournisseurs", "Dettes fournisseurs = DJ + HD."),
            c("dettes_fiscales_et_sociales", "Dettes fiscales et sociales DK (NORMAL)."),
            c("tresorerie_passif", "Trésorerie-passif DT (concours bancaires)."),
            c("total_passif", "Total du passif = DZ + HZ."),
            c("fonds_de_roulement", "Fonds de roulement = ressources stables - actif immobilisé (DF - AZ + HA + HB + HC - GA)."),
            c("besoin_fonds_de_roulement", "Besoin en fonds de roulement = (BK + BU + GB + GC) - (DP + DV + HD)."),
            c("tresorerie_nette", "Trésorerie nette = trésorerie-actif - trésorerie-passif."),
            c("ecart_conversion_actif", "Écart de conversion-actif BU (« Autre actif » de la feuille StructureBilan)."),
            c("ecart_conversion_passif", "Écart de conversion-passif DV (« Autre passif » de la feuille StructureBilan)."),
            c("capacite_autofinancement", "Capacité d'autofinancement globale FA (TFT, NORMAL uniquement)."),
            c("flux_tresorerie_operationnels", "Flux de trésorerie des activités opérationnelles ZB (TFT)."),
            c("flux_tresorerie_investissement", "Flux de trésorerie des activités d'investissement ZC (TFT)."),
            c("flux_tresorerie_financement", "Flux de trésorerie des activités de financement ZF (TFT)."),
            c("variation_tresorerie", "Variation de la trésorerie nette de l'exercice ZG (TFT)."),
            c("tresorerie_debut_exercice", "Trésorerie nette au 1er janvier ZA (TFT)."),
            c("tresorerie_fin_exercice", "Trésorerie nette au 31 décembre ZH (TFT)."),
            c("dividendes_verses", "Dividendes versés en montant positif = -FN (TFT)."),
            c("investissements", "Acquisitions d'immobilisations en montant positif = -(FF + FG + FH) (TFT)."),
            c("nouveaux_emprunts", "Emprunts nouveaux FO (TFT)."),
            c("remboursements_emprunts", "Remboursements d'emprunts en montant positif = -FQ (TFT)."),
            c("effectif_total", "Effectif total = catégorie YO (personnel interne + extérieur). C'est l'effectif de référence de la Centrale (images économiques, répartition par effectif)."),
            c("effectif_interne", "Effectif du personnel interne (salariés) = catégorie YE."),
            c("effectif_exterieur", "Effectif du personnel extérieur facturé = catégorie YL."),
            c("effectif_permanent", "Personnel interne permanent = catégorie YF."),
            c("effectif_saisonnier", "Personnel interne saisonnier = catégorie YG."),
            c("effectif_cadres_superieurs", "Cadres supérieurs internes et extérieurs = YA + YH."),
            c("effectif_nationaux", "Effectif ivoirien (nationaux, hommes + femmes) de la catégorie YO."),
            c("effectif_femmes", "Effectif féminin (toutes origines) de la catégorie YO."),
            c("masse_salariale", "Masse salariale du personnel interne (FCFA) = total des salaires de la catégorie YE."),
            c("pays_controle_code", "Code du pays qui contrôle le capital (règle de l'application : pays cumulant le plus de parts dans la note 13).", s),
            c("pays_controle", "Pays qui contrôle le capital de l'entreprise (actionnariat de la note 13, NORMAL uniquement).", s),
            c("zone_controle", "Zone du pays de contrôle, telle que regroupée dans les tableaux « Contrôle financier » (Côte d'Ivoire, UEMOA hors Côte d'Ivoire, France, Chine, Inde-Singapour...).", s),
            c("continent_controle", "Continent du pays de contrôle (Afrique, Europe, Amérique, Asie, Autres).", s),
            c("marge_nette", "Marge nette = résultat net / chiffre d'affaires ; identique à ratios_centrale.rentabilite_activite." + pct),
            c("taux_valeur_ajoutee", "Taux de valeur ajoutée = valeur ajoutée / chiffre d'affaires." + pct),
            c("taux_marge_ebe", "Taux de marge brute d'exploitation = EBE / chiffre d'affaires." + pct),
            c("rentabilite_capitaux_propres", "Rentabilité des capitaux propres = résultat net / capitaux propres (ce n'est pas un ratio du tableau de la Centrale)." + pct),
            c("taille_entreprise", "Taille des images économiques, selon le chiffre d'affaires (CA) ou l'effectif total YO (absents comptés 0) ; première condition remplie : Grandes Entreprises (CA > 1 milliard FCFA ou effectif >= 200), Moyennes Entreprises (CA > 150 millions ou effectif > 50), Petites Entreprises (CA > 30 millions ou effectif > 10), Micro-entreprises (les autres). PME = Moyennes, Petites et Micro-entreprises réunies.", s),
            c("tranche_chiffre_affaires", "Tranche de CA de la feuille RepartitionCa (1. [0;25 000 000] à 8. +5 000 000 000) ; NULL si le CA est absent ou négatif : ces entreprises ne figurent pas dans la feuille.", s),
            c("tranche_effectif", "Tranche d'effectif total YO de la feuille RepartitionEffectif (1. 0/10 à 8. +1000) ; NULL si l'effectif est absent.", s),
            c("tranche_resultat_net", "Tranche de résultat net de la feuille RepartitionResultat (1. ]-∞;-100 000 000] à 8. ]250 000 000;+∞[) ; NULL si le résultat net est absent.", s),
            c("ebe_rentabilite_globale", "EBE des entreprises ayant EBE et total bilan déclarés.", cache=True),
            c("actif_rentabilite_globale", "Total bilan de la même population que ebe_rentabilite_globale.", cache=True),
            c("ebe_profitabilite_globale", "EBE des entreprises ayant EBE et CA déclarés.", cache=True),
            c("ca_profitabilite_globale", "CA de la même population que ebe_profitabilite_globale.", cache=True),
            c("va_productivite_globale", "XC des entreprises NORMAL ayant XC observé et YO positif.", cache=True),
            c("effectif_productivite_globale", "YO de la même population que va_productivite_globale.", cache=True),
            c("rn_marge_globale", "RN des entreprises ayant RN et CA observés.", cache=True),
            c("ca_marge_globale", "CA de la même population que rn_marge_globale.", cache=True),
            c("va_taux_global", "VA des entreprises ayant VA et CA observés.", cache=True),
            c("ca_taux_global", "CA de la même population que va_taux_global.", cache=True),
        ],
        measures=[
            ModelMeasure(name="marge_nette_globale", formula="100 * sum(rn_marge_globale) / nullif(sum(ca_marge_globale), 0)",
                         description="Marge nette sur totaux, en %, sur les seules entreprises ayant RN et CA observés. Différente de la moyenne des ratios individuels."),
            ModelMeasure(name="taux_valeur_ajoutee_global", formula="100 * sum(va_taux_global) / nullif(sum(ca_taux_global), 0)",
                         description="Taux de VA sur totaux, en %, sur les seules entreprises ayant VA et CA observés."),
            ModelMeasure(name="productivite_globale", formula="sum(va_productivite_globale) / nullif(sum(effectif_productivite_globale), 0)",
                         description="Somme de XC / somme de YO sur la même population NORMAL, XC observé et YO positif ; en FCFA par personne. Diviser par 1 000 000 pour les millions FCFA."),
            ModelMeasure(name="taux_rentabilite_economique_global", formula="100 * sum(ebe_rentabilite_globale) / nullif(sum(actif_rentabilite_globale), 0)",
                         description="Taux de rentabilité économique EBE / total actif, en %, ratio des totaux sur les entreprises déclarant les deux termes (feuille FortTauxRentabilite)."),
            ModelMeasure(name="taux_profitabilite_global", formula="100 * sum(ebe_profitabilite_globale) / nullif(sum(ca_profitabilite_globale), 0)",
                         description="Taux de profitabilité EBE / CA, en %, ratio des totaux sur les entreprises déclarant les deux termes (feuille FortTauxRentabilite)."),
            ModelMeasure(name="entreprises_rentabilite_observee", formula="count(ebe_rentabilite_globale)",
                         description="Nombre d'entreprises déclarant l'EBE et le total actif : une activité n'est classée dans FortTauxRentabilite qu'à partir de 5."),
        ],
        joins=jointure_entreprises("one_to_one"),
    )


# Postes des 25 ratios de la maquette (feuilles ACTIVITE / GROUPE / DIVISION, lignes 182 a 264).
CODES_RATIOS = [
    "AZ", "GA", "BZ", "GZ", "BK", "GB", "GC", "BB", "BI", "AI",
    "CP", "HA", "HB", "DF", "HC", "DD", "DP", "HD", "DZ", "HZ", "CA", "DJ",
    "XB", "KA", "KB", "XC", "VA", "KX", "XA", "JA", "JB", "JC", "JD", "JE", "JF",
    "RA", "RB", "RC", "RD", "RE", "RH", "RI", "RJ", "RK", "FA", "FN",
]

# (colonne, ligne de la maquette, description) dans l'ordre du tableau.
RATIOS_CENTRALE = [
    ("coefficient_immobilisation", 182, "Coefficient d'immobilisation = (AZ + GA) / (BZ + GZ), en %."),
    ("independance_financiere", 184, "Coefficient d'indépendance financière = (CP + HA + HB) / (DF + HA + HB + HC), en %."),
    ("endettement_global", 187, "Coefficient d'endettement général = (DD + DP + HC + HD) / (DZ + HZ), en %."),
    ("endettement_court_terme", 189, "Coefficient d'endettement à court terme = (DP + HD) / (DZ + HZ), en %."),
    ("coefficient_liquidite", 191, "Coefficient de liquidité = fonds de roulement (DF - AZ + HA + HB + HC - GA) / valeurs de roulement (BK + GB + GC), en %."),
    ("caf_sur_immobilisations", 196, "Coefficient d'autofinancement des investissements = CAF (FA) / immobilisations nettes (AZ + GA), en %. NORMAL uniquement, CAF déclarée."),
    ("taux_investissement", 199, "Taux d'investissement de l'exercice = immobilisations nettes (AZ + GA) / valeur ajoutée (XC + VA + KX - JA - JB - JD - JE - JF), en %."),
    ("consommations_intermediaires_ca", 204, "(Achats consommés + consommations intermédiaires) / CA HT, en %. Achats consommés = |RA| - RB + |RC| - RD (NORMAL), |JA| - VA (SMT) ; consommations intermédiaires = comptes de l'état complémentaire marqués CONSO_INTER."),
    ("charges_personnel_ca", 207, "Charges de personnel (|RK| + |JC|) / CA HT, en %."),
    ("impots_ca", 210, "Impôts (sauf TVA, FNI et BIC) = (|RI| + |RH| + |JD|) / CA HT, en %. RH (services extérieurs) fait partie de la formule de l'application."),
    ("frais_financiers_ca", 213, "Frais financiers de l'état complémentaire des charges (compte RM) / CA HT, en %."),
    ("amortissements_provisions_ca", 216, "(Amortissements cumulés, ligne 14 de la note 3C - provisions de fin d'exercice, lignes 1, 2, 15, 16, 17 de la note 28) / XB, en %. NORMAL."),
    ("autres_charges_ca", 219, "Autres charges (|RJ| + |JE| + |JB| + |JF|) / CA HT, en %."),
    ("taux_marge_commerciale", 224, "Taux de marge commerciale = (XA + KA + KB - |JA| + VA) / coût des marchandises vendues (|RA| - RB + |JA|), en %."),
    ("duree_stocks_jours", 229, "Importance des stocks en jours d'achats = 360 x (BB + GB) / (|RA| + |RC| + |RE| + |JA|)."),
    ("duree_credit_clients_jours", 232, "Durée moyenne du crédit clients en jours = 360 x (BI + GC) / (CA HT x 1,18)."),
    ("duree_credit_fournisseurs_jours", 235, "Durée moyenne du crédit fournisseurs en jours = 360 x (DJ + HD) / (|RA| + |RC| + |RE| + |JA|)."),
    ("rentabilite_capital", 240, "Rentabilité du capital = résultat net déclaré / capital (CA + HA), en %."),
    ("rentabilite_activite", 243, "Rentabilité de l'activité (marge nette) = résultat net déclaré / CA HT, en %."),
    ("remuneration_capital", 246, "Taux de rémunération du capital = dividendes versés (-FN) / capital (CA + HA), en %. NORMAL uniquement, FN déclaré."),
    ("productivite_par_employe", 251, "Productivité par employé = XC / effectif YO, en MILLIONS de FCFA par personne (unité de la maquette). NORMAL uniquement, XC déclaré et YO > 0."),
    ("productivite_appareil", 254, "Productivité de l'appareil productif = XC / immobilisations corporelles nettes AI (en unité, pas en %)."),
    ("vetuste_appareil", 257, "Vétusté de l'appareil productif = amortissements cumulés des immobilisations corporelles (ligne 13 de la note 3C) / AI brut (en unité, pas en %)."),
    ("taux_personnel_ivoirien", 261, "Personnel ivoirien / effectif total (catégorie YO), en %."),
    ("taux_encadrement_ivoirien", 264, "Personnel ivoirien d'encadrement / personnel d'encadrement total (catégories YA + YH), en %."),
]


def modele_ratios_centrale() -> SlayerModel:
    """Les 25 ratios des tableaux de la Centrale, calculés entreprise par entreprise comme le moteur.

    Mêmes sources et dédoublonnages que les scripts APP/sql/ratio_*.sql et que la fonction ratio()
    de module_centrale_bilan_web ; tests/test_ratios_assistant.py vérifie la concordance.
    """
    pivot = ",\n               ".join(f'sum(net) FILTER (WHERE CODE = {texte(c)}) AS "{c}"' for c in CODES_RATIOS)
    normal = "upper(trim(e.SYS_PRAT)) = 'NORMAL'"

    def v(code):
        return f'coalesce(w."{code}", 0)'

    def a(*codes):
        return "(" + " + ".join(f"abs({v(code)})" for code in codes) + ")"

    def ratio(numerateur, denominateur, facteur="100"):
        return f"{facteur} * ({numerateur}) / nullif({denominateur}, 0)"

    def effectifs(table, categorie, suffixe, colonnes, filtre_numerique):
        filtre = f"WHERE {num('TOT_EFECT_' + suffixe)} IS NOT NULL" if filtre_numerique else ""
        return f"""
        SELECT NCC AS identifiant, {EX} AS exercice,
               sum(coalesce({num('TOT_EFECT_' + suffixe)}, 0)) AS effectif,
               sum(coalesce({num('EFECT_NAT_F_' + suffixe)}, 0) + coalesce({num('EFECT_NAT_M_' + suffixe)}, 0)) AS ivoiriens
        FROM (SELECT DISTINCT NCC, EXERCICE, CODE, {colonnes} FROM {table} WHERE CODE = '{categorie}') {filtre}
        GROUP BY 1, 2"""

    externe = ("EFECT_HORS_UEMOA_F_EXT, EFECT_HORS_UEMOA_M_EXT, EFECT_NAT_F_EXT, EFECT_NAT_M_EXT, "
               "EFECT_UEMOA_F_EXT, EFECT_UEMOA_M_EXT, FACT_F, FACT_M, TOT_EFECT_EXT")
    interne = ("EFECT_HORS_UEMOA_F_INT, EFECT_HORS_UEMOA_M_INT, EFECT_NAT_F_INT, EFECT_NAT_M_INT, EFECT_UEMOA_F_INT, "
               "EFECT_UEMOA_M_INT, SAL_HORS_UEMOA_F, SAL_HORS_UEMOA_M, SAL_NAT_F, SAL_NAT_M, SAL_UEMOA_F, SAL_UEMOA_M, "
               "TOT_EFECT_INT, TOT_SAL")
    ca_ht = f"{v('XB')} + {v('KA')} + {v('KB')}"
    capital = f"{v('CA')} + {v('HA')}"
    achats = a("RA", "RC", "RE", "JA")
    va = f"{v('XC')} + {v('VA')} + {v('KX')} - ({v('JA')} + {v('JB')} + {v('JD')} + {v('JE')} + {v('JF')})"
    immobilisations = f"{v('AZ')} + {v('GA')}"
    formules = {
        "coefficient_immobilisation": ratio(immobilisations, f"{v('BZ')} + {v('GZ')}"),
        "independance_financiere": ratio(f"{v('CP')} + {v('HA')} + {v('HB')}", f"{v('DF')} + {v('HA')} + {v('HB')} + {v('HC')}"),
        "endettement_global": ratio(f"{v('DD')} + {v('DP')} + {v('HC')} + {v('HD')}", f"{v('DZ')} + {v('HZ')}"),
        "endettement_court_terme": ratio(f"{v('DP')} + {v('HD')}", f"{v('DZ')} + {v('HZ')}"),
        "coefficient_liquidite": ratio(f"{v('DF')} - {v('AZ')} + {v('HA')} + {v('HB')} + {v('HC')} - {v('GA')}", f"{v('BK')} + {v('GB')} + {v('GC')}"),
        "caf_sur_immobilisations": f"CASE WHEN {normal} AND w.\"FA\" IS NOT NULL THEN {ratio(v('FA'), immobilisations)} END",
        "taux_investissement": ratio(immobilisations, va),
        "consommations_intermediaires_ca": ratio(f"abs(coalesce(conso.conso_inter, 0)) + {a('RA', 'RC', 'JA')} - {v('RB')} - {v('RD')} - {v('VA')}", ca_ht),
        "charges_personnel_ca": ratio(a("RK", "JC"), ca_ht),
        "impots_ca": ratio(a("RI", "RH", "JD"), ca_ht),
        "frais_financiers_ca": ratio("abs(coalesce(frais.frais_rm, 0)) + abs(coalesce(frais.frais_je, 0))", ca_ht),
        "amortissements_provisions_ca": ratio("coalesce(amort.amort_14, 0) - coalesce(prov.provisions, 0)", v("XB")),
        "autres_charges_ca": ratio(a("RJ", "JE", "JB", "JF"), ca_ht),
        "taux_marge_commerciale": ratio(f"{v('XA')} + {v('KA')} + {v('KB')} - abs({v('JA')}) + {v('VA')}", f"{a('RA', 'JA')} - {v('RB')}"),
        "duree_stocks_jours": ratio(f"{v('BB')} + {v('GB')}", achats, "360"),
        "duree_credit_clients_jours": ratio(f"{v('BI')} + {v('GC')}", f"({ca_ht}) * 1.18", "360"),
        "duree_credit_fournisseurs_jours": ratio(f"{v('DJ')} + {v('HD')}", achats, "360"),
        "rentabilite_capital": f"CASE WHEN rn.resultat_net IS NOT NULL THEN {ratio('rn.resultat_net', capital)} END",
        "rentabilite_activite": f"CASE WHEN rn.resultat_net IS NOT NULL THEN {ratio('rn.resultat_net', ca_ht)} END",
        "remuneration_capital": f"CASE WHEN {normal} AND w.\"FN\" IS NOT NULL THEN {ratio('-' + v('FN'), capital)} END",
        "productivite_par_employe": f"CASE WHEN {normal} AND w.\"XC\" IS NOT NULL AND coalesce(yo.effectif, 0) > 0 THEN {v('XC')} / yo.effectif / 1000000 END",
        "productivite_appareil": ratio(v("XC"), v("AI"), "1"),
        "vetuste_appareil": ratio("coalesce(amort.amort_13, 0)", "coalesce(w.ai_brut, 0)", "1"),
        "taux_personnel_ivoirien": ratio("coalesce(yo.ivoiriens, 0)", "coalesce(yo.effectif, 0)"),
        "taux_encadrement_ivoirien": ratio("coalesce(ya.ivoiriens, 0) + coalesce(yh.ivoiriens, 0)", "coalesce(ya.effectif, 0) + coalesce(yh.effectif, 0)"),
    }
    sql = f"""
    WITH ent AS NOT MATERIALIZED ({entreprise_exercice_sql()}),  -- CTE matérialisé = colonnes du pivot non élaguées (x10 en durée)
    lignes AS ({LIGNES_ETATS}),
    w AS (
        SELECT NCC AS identifiant, exercice,
               {pivot},
               sum(brut) FILTER (WHERE CODE = 'AI') AS ai_brut
        FROM lignes GROUP BY 1, 2
    ),
    conso AS (
        SELECT NCC AS identifiant, {EX} AS exercice, sum({num('MNT_CHRG_EXO')}) AS conso_inter
        FROM (SELECT DISTINCT CODE, NCC, EXERCICE, MNT_CHRG_EXO, MNT_CHRG_EXO_PRE FROM comp_charges
              WHERE CODE IN (SELECT CODE FROM ligne_comp_charges WHERE try_cast(CONSO_INTER AS double) = 1))
        GROUP BY 1, 2
    ),
    frais AS (
        SELECT NCC AS identifiant, {EX} AS exercice,
               sum({num('MNT_CHRG_EXO')}) FILTER (WHERE CODE = 'RM') AS frais_rm,
               sum({num('MNT_CHRG_EXO')}) FILTER (WHERE CODE = 'JE') AS frais_je
        FROM (SELECT DISTINCT CODE, NCC, EXERCICE, MNT_CHRG_EXO, MNT_CHRG_EXO_PRE FROM comp_charges WHERE CODE IN ('RM', 'JE'))
        GROUP BY 1, 2
    ),
    amort AS (
        SELECT NCC AS identifiant, {EX} AS exercice,
               sum({num('AMORT_TOT')}) FILTER (WHERE CODE = '13') AS amort_13,
               sum({num('AMORT_TOT')}) FILTER (WHERE CODE = '14') AS amort_14
        FROM (SELECT DISTINCT NCC, EXERCICE, MNT_AMORT_DEB_EXO, AMORT_TOT, COD_SYST, CODE FROM note_03c_t3 WHERE CODE IN ('13', '14'))
        GROUP BY 1, 2
    ),
    prov AS (
        -- Dédoublonnage du script de l'application : sur l'entreprise et les trois montants, pas sur la ligne.
        SELECT NCC AS identifiant, {EX} AS exercice, sum({num('PROV_FIN_EXO')}) AS provisions
        FROM (SELECT DISTINCT NCC, EXERCICE, PROV_DEB_EXO, PROV_FIN_EXO, AUG_EXPL FROM note_28
              WHERE try_cast(CODE AS integer) IN (1, 2, 15, 16, 17))
        GROUP BY 1, 2
    ),
    yo AS ({effectifs('effectif_externe_facture', 'YO', 'EXT', externe, True)}),
    yh AS ({effectifs('effectif_externe_facture', 'YH', 'EXT', externe, True)}),
    ya AS ({effectifs('effectif_interne_salaire', 'YA', 'INT', interne, False)}),
    rn AS ({resultat_net_exercice_sql('ent')})
    SELECT e.NCC AS identifiant, e.exercice, make_date(e.exercice, 12, 31) AS date_exercice,
           {(",\n           ").join(f"{formules[nom]} AS {nom}" for nom, _, _ in RATIOS_CENTRALE)}
    FROM ent e
    LEFT JOIN w ON w.identifiant = e.NCC AND w.exercice = e.exercice
    LEFT JOIN conso ON conso.identifiant = e.NCC AND conso.exercice = e.exercice
    LEFT JOIN frais ON frais.identifiant = e.NCC AND frais.exercice = e.exercice
    LEFT JOIN amort ON amort.identifiant = e.NCC AND amort.exercice = e.exercice
    LEFT JOIN prov ON prov.identifiant = e.NCC AND prov.exercice = e.exercice
    LEFT JOIN yo ON yo.identifiant = e.NCC AND yo.exercice = e.exercice
    LEFT JOIN yh ON yh.identifiant = e.NCC AND yh.exercice = e.exercice
    LEFT JOIN ya ON ya.identifiant = e.NCC AND ya.exercice = e.exercice
    LEFT JOIN rn ON rn.identifiant = e.NCC AND rn.exercice = e.exercice
    """
    return SlayerModel(
        name="ratios_centrale", data_source=DS, sql=sql,
        description=(
            "Une ligne par entreprise et par exercice : les 25 ratios du tableau « RATIOS » des feuilles ACTIVITE, GROUPE et DIVISION de la Centrale "
            "(lignes 182 à 264 de la maquette), calculés exactement comme l'application. Les tableaux publient, par activité, groupe, "
            "division ou type de contrôle, sept statistiques de chaque ratio sur les entreprises : moyenne avg, minimum min, "
            "1er quartile percentile(p=0.25), médiane percentile(p=0.5), 3e quartile percentile(p=0.75), maximum max et écart-type "
            "stddev_pop. Joindre entreprises pour filtrer ou ventiler (entreprises.division_code, entreprises.activite_code, "
            "entreprises.groupe_code, entreprises.type_controle). Convention de tous ces ratios (celle des tableaux) : calcul "
            "entreprise par entreprise, composante non déclarée comptée 0, ratio NULL quand son dénominateur est nul, charges "
            "prises en valeur absolue."
        ),
        columns=[Column(name="identifiant", type="string", primary_key=True, description="Identifiant de l'entreprise (jointure vers entreprises)."),
                 Column(name="exercice", type="number", primary_key=True, description="Exercice comptable (année). Filtrer sur un exercice ou le mettre en dimension."),
                 Column(name="date_exercice", type="date", description="31 décembre de l'exercice : dimension de temps pour les évolutions d'un exercice à l'autre.")]
        + [Column(name=nom, type="number", description=f"Ligne {ligne} de la maquette. {texte_ratio}")
           for nom, ligne, texte_ratio in RATIOS_CENTRALE],
        joins=jointure_entreprises("one_to_one"),
    )


def modele_effectifs() -> SlayerModel:
    categories = valeurs([(c, p, l) for c, (p, l) in ref.CATEGORIES_EFFECTIF.items()], ["code", "personnel", "libelle"], "cat")
    sql = f"""
    WITH interne AS (
        SELECT NCC, EXERCICE, CODE,
               sum({num('EFECT_NAT_M_INT')}) AS nh, sum({num('EFECT_NAT_F_INT')}) AS nf,
               sum({num('EFECT_UEMOA_M_INT')}) AS uh, sum({num('EFECT_UEMOA_F_INT')}) AS uf,
               sum({num('EFECT_HORS_UEMOA_M_INT')}) AS hh, sum({num('EFECT_HORS_UEMOA_F_INT')}) AS hf,
               sum({num('TOT_EFECT_INT')}) AS total,
               sum({num('TOT_SAL')}) AS salaires,
               sum(coalesce({num('SAL_NAT_M')}, 0) + coalesce({num('SAL_NAT_F')}, 0)) AS salaires_nationaux,
               sum(coalesce({num('SAL_UEMOA_M')}, 0) + coalesce({num('SAL_UEMOA_F')}, 0)) AS salaires_uemoa,
               sum(coalesce({num('SAL_HORS_UEMOA_M')}, 0) + coalesce({num('SAL_HORS_UEMOA_F')}, 0)) AS salaires_hors_uemoa,
               NULL::double AS fact_h, NULL::double AS fact_f
        FROM (SELECT DISTINCT * FROM effectif_interne_salaire)
        WHERE CODE IN ('YA', 'YB', 'YC', 'YD', 'YE', 'YF', 'YG') GROUP BY 1, 2, 3
    ), exterieur AS (
        SELECT NCC, EXERCICE, CODE,
               sum({num('EFECT_NAT_M_EXT')}), sum({num('EFECT_NAT_F_EXT')}),
               sum({num('EFECT_UEMOA_M_EXT')}), sum({num('EFECT_UEMOA_F_EXT')}),
               sum({num('EFECT_HORS_UEMOA_M_EXT')}), sum({num('EFECT_HORS_UEMOA_F_EXT')}),
               sum({num('TOT_EFECT_EXT')}), NULL::double, NULL::double, NULL::double, NULL::double,
               sum({num('FACT_M')}), sum({num('FACT_F')})
        FROM (SELECT DISTINCT * FROM effectif_externe_facture)
        WHERE CODE IN ('YH', 'YI', 'YJ', 'YK', 'YL', 'YM', 'YN', 'YO') GROUP BY 1, 2, 3
    ), cat AS (SELECT * FROM {categories})
    SELECT t.NCC AS identifiant, try_cast(t.EXERCICE AS integer) AS exercice, t.CODE AS categorie_code, cat.libelle AS categorie, cat.personnel,
           nh AS nationaux_hommes, nf AS nationaux_femmes, uh AS uemoa_hommes, uf AS uemoa_femmes,
           hh AS hors_uemoa_hommes, hf AS hors_uemoa_femmes, total AS effectif,
           salaires AS masse_salariale, salaires_nationaux AS masse_salariale_nationaux,
           salaires_uemoa AS masse_salariale_uemoa, salaires_hors_uemoa AS masse_salariale_hors_uemoa,
           fact_h AS facturation_hommes, fact_f AS facturation_femmes
    FROM (SELECT * FROM interne UNION ALL SELECT * FROM exterieur) t JOIN cat ON cat.code = t.CODE
    """
    s, n = "string", "number"
    return SlayerModel(
        name="effectifs_par_categorie", data_source=DS, sql=sql,
        description=(
            "Une ligne par entreprise et par catégorie socioprofessionnelle (YA à YO) : effectifs par origine "
            "(nationaux, UEMOA, hors UEMOA) et par sexe, masse salariale (personnel interne) et facturation (personnel extérieur). "
            "ATTENTION : les catégories se recouvrent (YE = YA+YB+YC+YD, YF+YG = YE, YL = YH+YI+YJ+YK, YO = YE+YL). "
            "Ne jamais additionner toutes les catégories : filtrer UNE catégorie (YO pour le total général, YE pour l'interne) "
            "ou les seules catégories de base YA, YB, YC, YD (et YH à YK pour l'extérieur)."
        ),
        columns=[
            Column(name="identifiant", type=s, description="Identifiant de l'entreprise (jointure vers entreprises)."),
            colonne_exercice(),
            Column(name="categorie_code", type=s, description="Code de catégorie : YA cadres supérieurs, YB techniciens supérieurs et cadres moyens, YC techniciens/agents de maîtrise/ouvriers qualifiés, YD employés/manœuvres/apprentis, YE total interne, YF permanents, YG saisonniers, YH à YN mêmes catégories pour le personnel extérieur, YO total général."),
            Column(name="categorie", type=s, description="Libellé de la catégorie."),
            Column(name="personnel", type=s, description="Interne (salariés de l'entreprise), Extérieur (personnel facturé) ou Ensemble (YO)."),
            Column(name="nationaux_hommes", type=n, description="Effectif ivoirien masculin."),
            Column(name="nationaux_femmes", type=n, description="Effectif ivoirien féminin."),
            Column(name="uemoa_hommes", type=n, description="Effectif masculin originaire d'un autre pays de l'UEMOA."),
            Column(name="uemoa_femmes", type=n, description="Effectif féminin originaire d'un autre pays de l'UEMOA."),
            Column(name="hors_uemoa_hommes", type=n, description="Effectif masculin originaire d'un pays hors UEMOA."),
            Column(name="hors_uemoa_femmes", type=n, description="Effectif féminin originaire d'un pays hors UEMOA."),
            Column(name="effectif", type=n, description="Effectif total de la catégorie."),
            Column(name="masse_salariale", type=n, description="Masse salariale de la catégorie (personnel interne uniquement), en FCFA."),
            Column(name="masse_salariale_nationaux", type=n, description="Masse salariale versée aux nationaux (personnel interne), en FCFA (feuille SalaireIvoirien)."),
            Column(name="masse_salariale_uemoa", type=n, description="Masse salariale versée aux ressortissants des autres pays de l'UEMOA (personnel interne), en FCFA (feuille SalaireRegion)."),
            Column(name="masse_salariale_hors_uemoa", type=n, description="Masse salariale versée aux ressortissants des pays hors UEMOA (personnel interne), en FCFA (feuille SalaireHorsRegion)."),
            Column(name="facturation_hommes", type=n, description="Montant facturé pour le personnel extérieur masculin, en FCFA."),
            Column(name="facturation_femmes", type=n, description="Montant facturé pour le personnel extérieur féminin, en FCFA."),
        ],
        joins=jointure_entreprises(),
    )


def modele_actionnaires() -> SlayerModel:
    zones = valeurs([(c, zone, cont) for c, (zone, cont) in ref.ZONES_PAYS.items()], ["code", "zone", "continent"], "zp")
    sql = f"""
    WITH libelles_pays AS (SELECT COD_PAYS AS code, min(LIB_PAYS) AS libelle FROM pays GROUP BY 1),
    zones AS (SELECT * FROM {zones})
    SELECT n.NCC AS identifiant, try_cast(n.EXERCICE AS integer) AS exercice, try_cast(n.CODE AS integer) AS rang, trim(n.ACTIONNAIRE) AS actionnaire,
           n.COD_PAYS AS pays_code, lp.libelle AS pays, zp.zone, zp.continent,
           nullif(trim(n.NAT_ACT_PART), '') AS nature_parts, try_cast(n.NBRE_PART AS double) AS nombre_parts,
           try_cast(n.MNT_TOT_PART AS double) AS montant_parts, nullif(trim(n.PAYS_RESIDENCE), '') AS pays_residence
    FROM (SELECT DISTINCT CODE, NCC, EXERCICE, ACTIONNAIRE, COD_PAYS, NAT_ACT_PART, NBRE_PART, MNT_TOT_PART, PAYS_RESIDENCE FROM note_13) n
    LEFT JOIN libelles_pays lp ON lp.code = n.COD_PAYS
    LEFT JOIN zones zp ON zp.code = n.COD_PAYS
    WHERE upper(trim(coalesce(n.ACTIONNAIRE, ''))) NOT IN ('TOTAL', 'APPORTEURS, CAPITAL NON APPELE')
    """
    s, n = "string", "number"
    return SlayerModel(
        name="actionnaires", data_source=DS, sql=sql,
        description=(
            "Une ligne par actionnaire déclaré dans la note 13 (capital) des entreprises du système NORMAL : nationalité, "
            "nombre et montant des parts. Les lignes TOTAL et « APPORTEURS, CAPITAL NON APPELE » sont exclues. "
            "Pour le pays qui contrôle chaque entreprise, utiliser indicateurs_entreprises.pays_controle."
        ),
        columns=[
            Column(name="identifiant", type=s, description="Identifiant de l'entreprise (jointure vers entreprises)."),
            colonne_exercice(),
            Column(name="rang", type=n, description="Numéro d'ordre de l'actionnaire dans la déclaration de l'entreprise."),
            Column(name="actionnaire", type=s, description="Nom ou raison sociale de l'actionnaire."),
            Column(name="pays_code", type=s, description="Code pays (2 chiffres) de la nationalité de l'actionnaire (00 = Côte d'Ivoire capitaux publics, 03 = Côte d'Ivoire capitaux privés, 23 = France...)."),
            Column(name="pays", type=s, description="Nationalité de l'actionnaire en clair."),
            Column(name="zone", type=s, description="Zone de regroupement du pays (comme dans les tableaux « Contrôle financier »)."),
            Column(name="continent", type=s, description="Continent de la nationalité de l'actionnaire."),
            Column(name="nature_parts", type=s, description="Nature des actions ou parts (ordinaires, préférences...)."),
            Column(name="nombre_parts", type=n, description="Nombre d'actions ou de parts détenues."),
            Column(name="montant_parts", type=n, description="Montant total des parts détenues, en FCFA."),
            Column(name="pays_residence", type=s, description="Pays de résidence de l'actionnaire."),
        ],
        joins=jointure_entreprises(),
    )


def modele_charges() -> SlayerModel:
    sql = f"""
    SELECT c.NCC AS identifiant, try_cast(c.EXERCICE AS integer) AS exercice, trim(c.CODE) AS compte, l.LIB_CHRG AS libelle,
           sum({num('c.MNT_CHRG_EXO')}) AS montant, sum({num('c.MNT_CHRG_EXO_PRE')}) AS montant_exercice_precedent,
           coalesce(try_cast(l.CONSO_INTER AS double) = 1, false) AS consommation_intermediaire
    FROM (SELECT DISTINCT * FROM comp_charges) c
    LEFT JOIN (SELECT CODE, min(LIB_CHRG) AS LIB_CHRG, min(CONSO_INTER) AS CONSO_INTER FROM ligne_comp_charges GROUP BY 1) l
           ON l.CODE = c.CODE
    GROUP BY 1, 2, 3, 4, 7
    """
    s, n, b = "string", "number", "boolean"
    return SlayerModel(
        name="charges_detaillees", data_source=DS, sql=sql,
        description="Une ligne par entreprise et par compte de charges (état complémentaire des charges, comptes SYSCOHADA à 4 chiffres) : détail des achats, services extérieurs, impôts, etc.",
        columns=[
            Column(name="identifiant", type=s, description="Identifiant de l'entreprise (jointure vers entreprises)."),
            colonne_exercice(),
            Column(name="compte", type=s, description="Numéro de compte SYSCOHADA (ex. 6051 eau, 6052 électricité) ou code de ligne de l'état complémentaire."),
            Column(name="libelle", type=s, description="Libellé du compte (certains accents manquent dans le référentiel source)."),
            Column(name="montant", type=n, description="Montant de la charge de l'exercice, en FCFA."),
            Column(name="montant_exercice_precedent", type=n, description="Montant de l'exercice précédent, en FCFA."),
            Column(name="consommation_intermediaire", type=b, description="Vrai si le compte entre dans les consommations intermédiaires (ratio de l'application)."),
        ],
        joins=jointure_entreprises(),
    )


def modele_note(nom: str, table: str, libelles: dict, colonnes: list[tuple], description: str) -> SlayerModel:
    lib = valeurs([(str(k), v) for k, v in libelles.items()], ["ligne", "libelle"], "lib")
    champs = ", ".join(f"sum({num(source)}) AS {cible}" for source, cible, _ in colonnes)
    sql = f"""
    WITH lib AS (SELECT * FROM {lib})
    SELECT n.NCC AS identifiant, try_cast(n.EXERCICE AS integer) AS exercice, try_cast(n.CODE AS integer) AS ligne, lib.libelle, {champs}
    FROM (SELECT DISTINCT * FROM {table}) n LEFT JOIN lib ON lib.ligne = trim(n.CODE)
    GROUP BY 1, 2, 3, 4
    """
    return SlayerModel(
        name=nom, data_source=DS, sql=sql, description=description,
        columns=[
            Column(name="identifiant", type="string", description="Identifiant de l'entreprise (jointure vers entreprises)."),
            colonne_exercice(),
            Column(name="ligne", type="number", description="Numéro de ligne du tableau de la note."),
            Column(name="libelle", type="string", description="Libellé de la ligne (les lignes TOTAL ne doivent pas être additionnées avec les autres)."),
            *[Column(name=cible, type="number", description=desc) for _, cible, desc in colonnes],
        ],
        joins=jointure_entreprises(),
    )


def modeles() -> list[SlayerModel]:
    return [
        modele_entreprises(),
        modele_indicateurs(),
        modele_ratios_centrale(),
        modele_postes(),
        modele_effectifs(),
        modele_actionnaires(),
        modele_charges(),
        modele_note(
            "provisions_note28", "note_28", ref.NOTE_28,
            [("PROV_DEB_EXO", "provisions_debut_exercice", "Provisions à l'ouverture, en FCFA."),
             ("AUG_EXPL", "dotations_exploitation", "Dotations d'exploitation."),
             ("AUG_FINAN", "dotations_financieres", "Dotations financières."),
             ("AUG_HAO", "dotations_hao", "Dotations hors activités ordinaires."),
             ("DIM_EXPL", "reprises_exploitation", "Reprises d'exploitation."),
             ("DIM_FINAN", "reprises_financieres", "Reprises financières."),
             ("DIM_HAO", "reprises_hao", "Reprises hors activités ordinaires."),
             ("PROV_FIN_EXO", "provisions_fin_exercice", "Provisions à la clôture, en FCFA.")],
            "Note 28 de la liasse (système NORMAL) : provisions et dépréciations par nature, une ligne par entreprise et par ligne du tableau. "
            "Les lignes 4, 18 et 19 sont des totaux.",
        ),
        modele_note(
            "amortissements_note3c", "note_03c_t3", ref.NOTE_3C,
            [("MNT_AMORT_DEB_EXO", "amortissements_debut_exercice", "Amortissements cumulés à l'ouverture, en FCFA."),
             ("AUG_DOTA_EXO", "dotations_exercice", "Dotations de l'exercice."),
             ("DIM_AMORT_ELT_SORTI", "amortissements_elements_sortis", "Amortissements des éléments sortis de l'actif."),
             ("DIM_REPRISE_AMORT", "reprises_amortissements", "Reprises d'amortissements."),
             ("DIM_VIRE_POST", "virements_poste_a_poste", "Virements de poste à poste."),
             ("AMORT_TOT", "amortissements_fin_exercice", "Cumul des amortissements à la clôture, en FCFA.")],
            "Note 3C de la liasse (système NORMAL) : amortissements des immobilisations par rubrique, une ligne par entreprise et par ligne. "
            "Les lignes 5, 13 et 14 sont des totaux.",
        ),
    ]


# --------------------------------------------------------------------------- memoires metier
# Remplacé par construire() par le contenu de la table forme_juridique de la base.
DICTIONNAIRE_FORMES = "{dictionnaire des formes juridiques}"

MEMOIRES = [
    ("kb.perimetre", "Périmètre de la base : la BDF",
     "Base de la Banque des données financières (BDF) de Côte d'Ivoire : états financiers SYSCOHADA déposés par les entreprises, "
     "pour un ou plusieurs exercices comptables. La Centrale des bilans (synthèse, tableaux par activité, groupe et division) "
     "et les images économiques sont des produits issus de la BDF ; l'assistant sait reproduire leurs indicateurs. "
     "Tous les montants sont en FCFA (francs CFA), valeurs nettes de l'exercice. Une entreprise = un identifiant, présent une fois "
     "par exercice déposé. Deux systèmes comptables : NORMAL (entreprises importantes : bilan, compte de résultat, TFT et notes "
     "annexes complets) et SMT (système minimal de trésorerie, petites entreprises : bilan et compte de recettes-dépenses simplifiés, "
     "sans TFT ni notes). Pour compter des entreprises : count(*) sur entreprises (ou indicateurs_entreprises) pour un exercice "
     "donné, jamais sur les modèles de détail. Voir kb.exercices.",
     ["entreprises", "entreprises.systeme_comptable", "indicateurs_entreprises"]),
    ("kb.exercices", "Plusieurs exercices dans la base : filtrer ou ventiler par exercice",
     "La BDF peut contenir plusieurs exercices comptables. Chaque modèle a une colonne exercice (année, ex. 2024) et les jointures "
     "vers entreprises portent sur l'entreprise ET l'exercice. Règles : 1) toute requête filtre un exercice (filtre exercice = 2024) "
     "ou met exercice en dimension ; si l'utilisateur ne précise pas l'exercice, prendre le dernier exercice disponible (indiqué dans "
     "le catalogue) et le dire dans le résumé. 2) Ne jamais additionner des montants ou compter des entreprises sur plusieurs exercices "
     "sans ventiler par exercice : une même entreprise y figure une fois par exercice déposé. 3) Évolution d'un exercice à l'autre : "
     "exercice en dimension, ou time_dimensions date_exercice (granularity year) avec change(...) pour l'écart en montant et "
     "100 * change_pct(...) pour le taux d'évolution en % (change_pct seul renvoie une fraction : 0,074 = 7,4 %), voir kb.ex.evolution-ca ; la population d'entreprises change d'un exercice à l'autre (entrées, sorties), "
     "le signaler. 4) La fiche entreprise (activité, système comptable, contrôle, ville) est celle de chaque exercice. "
     "5) postes_etats_financiers.montant_exercice_precedent est le montant N-1 déclaré dans la liasse N, distinct du montant déposé "
     "pour l'exercice N-1.",
     ["entreprises.exercice", "indicateurs_entreprises.exercice", "indicateurs_entreprises.date_exercice", "ratios_centrale.exercice"]),
    ("kb.signes", "Conventions de signe des montants",
     "Dans les postes bruts (postes_etats_financiers.montant) : les charges du système NORMAL (codes R*, ex. RK charges de personnel) sont "
     "stockées en NÉGATIF ; les dépenses du SMT (codes J*) sont en POSITIF ; les décaissements du TFT (FF, FG, FH, FN, FQ) sont NÉGATIFS. "
     "Les indicateurs de indicateurs_entreprises sont déjà remis en montants positifs pour les charges (charges_personnel, impots_et_taxes, "
     "dividendes_verses, investissements, repartition_va_*...). Préférer ces indicateurs aux postes bruts. "
     "Dans les ratios de la Centrale (ratios_centrale) et la répartition de la VA, chaque charge est prise en valeur absolue : "
     "un ratio de charges négatif n'a pas de sens économique. Les variations de stocks (RB, RD, VA) gardent leur signe.",
     ["postes_etats_financiers.montant", "indicateurs_entreprises.charges_personnel", "ratios_centrale.charges_personnel_ca"]),
    ("kb.code-va", "Piège : le code VA n'est pas la valeur ajoutée",
     "Dans la liasse, le code de ligne VA désigne la « variation des stocks sur les achats » du SMT, PAS la valeur ajoutée. "
     "La valeur ajoutée du système NORMAL est la ligne XC. Utiliser indicateurs_entreprises.valeur_ajoutee, qui combine NORMAL et SMT.",
     ["postes_etats_financiers.code", "indicateurs_entreprises.valeur_ajoutee"]),
    ("kb.agregats", "Calcul des grands agrégats (règles de l'application)",
     "Formules combinées de l'application : chiffre d'affaires = XB + KA + KB ; valeur ajoutée = XC + VA + KX - (JA + JB + JD + JE + JF) ; "
     "EBE = XD + VA + KX - (JA + JB + JC + JD + JE + JF). Ces conventions de VA et d'EBE restent celles de la maquette. "
     "Pour le RN, respecter le système déclaré : ne jamais cumuler XI avec les lignes SMT d'une entreprise NORMAL. "
     "Lecture d'une liasse cohérente, sans codes croisés : "
     "• NORMAL : chiffre d'affaires = XB ; valeur ajoutée = XC ; EBE = XD ; résultat net = XI (lignes du compte de résultat). "
     "• SMT : chiffre d'affaires = KA (recettes sur ventes ou prestations) + KB (autres recettes) = KX (total des recettes) ; "
     "valeur ajoutée = KX + VA (variation des stocks sur achats) - (JA achats + JB loyers + JD impôts et taxes + JE intérêts + JF autres dépenses), "
     "sans déduire les salaires JC ni les amortissements JG ; EBE = valeur ajoutée - JC (salaires) ; "
     "résultat net provenant exclusivement du poste KZC de la table resultat, sans reconstitution et sans condition sur KX. "
     "Un KZC égal à zéro reste valide ; sans KZC exploitable, le résultat net reste NULL. "
     "HB du passif n'est jamais utilisé pour le RN, même s'il est renseigné. "
     "Sans CA observé, le CA reste NULL ; sans XC ou KX observé, la VA reste NULL ; sans XD ou KX, l'EBE reste NULL. "
     "Ces indicateurs sont déjà calculés dans indicateurs_entreprises (chiffre_affaires, valeur_ajoutee, excedent_brut_exploitation, "
     "resultat_net). Les soldes XE, XF, XG, XH n'existent que pour le NORMAL.",
     ["indicateurs_entreprises.chiffre_affaires", "indicateurs_entreprises.valeur_ajoutee",
      "indicateurs_entreprises.excedent_brut_exploitation", "indicateurs_entreprises.resultat_net"]),
    ("kb.tft", "Le TFT ne concerne que le système NORMAL",
     "Le tableau des flux de trésorerie (codes Z* et F*) n'existe que pour les entreprises du système NORMAL. Les indicateurs du TFT "
     "(capacite_autofinancement, flux_tresorerie_*, dividendes_verses, investissements...) sont NULL pour le SMT : ne pas les interpréter comme des zéros. "
     "Le préciser dans la réponse quand on totalise ces indicateurs.",
     ["indicateurs_entreprises.capacite_autofinancement", "indicateurs_entreprises.a_tft"]),
    ("kb.effectifs", "Effectifs : ne jamais additionner les catégories",
     "Les catégories d'effectifs se recouvrent : YE = YA + YB + YC + YD (total interne), YF + YG = YE (permanents + saisonniers), "
     "YL = YH + YI + YJ + YK (total extérieur), YO = YE + YL (total général). Additionner toutes les catégories compte les mêmes "
     "personnes 2 ou 3 fois. Effectif de référence : indicateurs_entreprises.effectif_total (catégorie YO), utilisé par les images "
     "économiques et la répartition des entreprises selon l'effectif. Ces égalités sont des contrôles de cohérence : conserver les "
     "totaux déclarés, même s'ils diffèrent des détails ; ne jamais imputer l'écart aux permanents YF ou YM. "
     "Dans effectifs_par_categorie, filtrer une seule catégorie. Pour les salariés permanents internes : YF ; "
     "nationaux = nationaux_hommes + nationaux_femmes ; non nationaux = uemoa_hommes + uemoa_femmes + hors_uemoa_hommes + hors_uemoa_femmes. "
     "Additionner les composantes observées ; si toutes sont absentes, conserver NULL. Voir kb.ex.permanents-nationaux pour gérer une ventilation partielle. "
     "YM concerne le personnel extérieur permanent, à présenter séparément sauf demande explicite d'inclusion.",
     ["indicateurs_entreprises.effectif_total", "effectifs_par_categorie.categorie_code", "effectifs_par_categorie.effectif"]),
    ("kb.declarations", "Valeurs déclarées et concordance avec les maquettes",
     "Les totaux déclarés d'effectifs, salaires et bilan ont priorité sur une reconstitution à partir des composants. "
     "Les incohérences sont signalées localement, sans corriger automatiquement un poste. "
     "Pour le RN, seule la table resultat est utilisée : NORMAL XI ; SMT KZC directement, sans reconstitution. "
     "Sans valeur exploitable dans resultat, le RN reste NULL, même si HB existe au passif. "
     "Répartitions par tranche (feuilles RepartitionCa, RepartitionEffectif, RepartitionResultat) : utiliser les colonnes "
     "tranche_chiffre_affaires, tranche_effectif et tranche_resultat_net, qui reprennent les bornes de la maquette ; "
     "RepartitionCa ignore les CA négatifs (tranche NULL) : le dire dans le résumé, l'interface signale leur nombre. Ajouter entreprises.activite_code en dimension pour la ventilation par activité. "
     "Le CA global sans filtre inclut les CA négatifs déclarés ; il peut donc différer de la somme des tranches. "
     "Un total déclaré peut aussi différer de la somme des ventilations par nationalité ou sexe : ne pas les remplacer mutuellement.",
     ["indicateurs_entreprises.chiffre_affaires", "indicateurs_entreprises.resultat_net", "effectifs_par_categorie.effectif"]),
    ("kb.activites", "Nomenclature d'activités (CIAP)",
     "Hiérarchie : division (ex. G47 commerce de détail) > groupe (ex. G4702) > activité (ex. G470202, appelée « secteur » dans les "
     "anciennes tables) > classe (9 caractères). Le rattachement suit la règle de l'application : classe déclarée si elle désigne une "
     "seule activité, sinon activité déclarée ; à défaut l'entreprise est rangée dans NR00000 « Activité non renseignée », sans division. "
     "Les productions « Activités », « Groupes » et « Divisions » de la Centrale correspondent à ces trois niveaux.",
     ["entreprises.activite", "entreprises.groupe", "entreprises.division", "entreprises.activite_code"]),
    ("kb.ratios", "Ratios : les 25 ratios de la Centrale sont dans ratios_centrale",
     "Le tableau « RATIOS » des feuilles ACTIVITE, GROUPE et DIVISION (et des images économiques, feuille Ratio) compte 25 ratios, "
     "tous dans le modèle ratios_centrale, calculés entreprise par entreprise exactement comme l'application : coefficient_immobilisation, "
     "independance_financiere, endettement_global, endettement_court_terme, coefficient_liquidite, caf_sur_immobilisations, "
     "taux_investissement, consommations_intermediaires_ca, charges_personnel_ca, impots_ca, frais_financiers_ca, "
     "amortissements_provisions_ca, autres_charges_ca, taux_marge_commerciale, duree_stocks_jours, duree_credit_clients_jours, "
     "duree_credit_fournisseurs_jours, rentabilite_capital, rentabilite_activite, remuneration_capital, productivite_par_employe "
     "(en MILLIONS de FCFA par personne), productivite_appareil, vetuste_appareil, taux_personnel_ivoirien, taux_encadrement_ivoirien. "
     "Le tableau publie sept statistiques par unité : avg (moyenne), min, percentile(p=0.25), percentile(p=0.5) (médiane), "
     "percentile(p=0.75), max et stddev_pop (écart-type de population, jamais stddev_samp). Ventiler ou filtrer par "
     "entreprises.division_code, entreprises.groupe_code, entreprises.activite_code ou entreprises.type_controle. "
     "Convention de ces ratios (celle des tableaux) : une composante non déclarée compte pour 0 ; le ratio est NULL si son "
     "dénominateur est nul. La moyenne est souvent tirée par des valeurs extrêmes : citer aussi la médiane. "
     "Le ratio des totaux est une autre notion, à nommer comme telle : mesures marge_nette_globale, taux_valeur_ajoutee_global, "
     "productivite_globale (FCFA par personne), taux_rentabilite_economique_global et taux_profitabilite_global de indicateurs_entreprises. "
     "La rentabilité des capitaux propres (indicateurs_entreprises.rentabilite_capitaux_propres, CP + HA + HB) n'est pas un ratio du tableau.",
     ["ratios_centrale", "ratios_centrale.charges_personnel_ca", "ratios_centrale.coefficient_liquidite", "indicateurs_entreprises.marge_nette_globale"]),
    ("kb.synthese", "Feuilles de la synthèse : où trouver chaque indicateur",
     "Bilan, CompteResultat, TFT : sommes de indicateurs_entreprises (ou de postes_etats_financiers pour un poste précis). "
     "RepartionVA (par activité) : repartition_va_travail, repartition_va_etat, repartition_va_capital, repartition_va_reconstitution, "
     "repartition_va_divers, resultat_net, valeur_ajoutee et ressources_hors_va ; les parts sont des ratios de sommes de l'activité : "
     "travail, reconstitution, divers et résultat net sur sum(valeur_ajoutee) ; État et capital sur sum(valeur_ajoutee_xc) ; "
     "VA de l'activité sur la VA de toutes les activités ; ressources hors VA sur leur total général. "
     "CaStockageProduit : ventes_marchandises / sum(chiffre_affaires), ventes_produits et travaux_services / sum(chiffre_affaires_xb), "
     "puis part du CA et de production_stockee_immobilisee de l'activité dans le total. "
     "StructureBilan : actif_immobilise, ressources_stables, fonds_de_roulement, actif_circulant, passif_circulant, tresorerie_actif, "
     "tresorerie_passif, ecart_conversion_actif, ecart_conversion_passif, besoin_fonds_de_roulement, avec la part de chaque activité dans le total. "
     "FortTauxRentabilite : par activité (hors NR00000), mesures taux_rentabilite_economique_global (EBE / total actif), "
     "taux_profitabilite_global (EBE / CA), marge_nette_globale, avg(chiffre_affaires) / 1e9 et count(*) ; une activité n'est classée "
     "qu'avec au moins 5 entreprises déclarant l'EBE et le total actif (mesure entreprises_rentabilite_observee) ; top 5 par groupe "
     "sectoriel : Primaire A ; Industrie & Extraction B, C, D, E ; BTP F ; Commerce et réparation d'automobiles G45 ; Commerce de détail G47 ; "
     "Commerce de gros G46 ; Transports et logistique H49 à H53 ; Services à forte valeur ajoutée J et M. La feuille affiche ces taux "
     "en fraction formatée en pourcentage (0,42 = 42 %). "
     "EffectifIvoirien, EffectifRegion, EffectifHorsRegion, SalaireIvoirien, SalaireRegion, SalaireHorsRegion : effectifs_par_categorie, "
     "catégories internes YA à YG, colonnes nationaux_*, uemoa_*, hors_uemoa_* et masse_salariale_nationaux, masse_salariale_uemoa, "
     "masse_salariale_hors_uemoa. ControleFinancier : voir kb.controle. Classement : voir kb.noms.",
     ["indicateurs_entreprises.repartition_va_travail", "indicateurs_entreprises.ventes_marchandises",
      "indicateurs_entreprises.taux_rentabilite_economique_global", "effectifs_par_categorie.masse_salariale_uemoa"]),
    ("kb.image-economique", "Images économiques : population, taille, formes juridiques, localités, classements",
     "Les images économiques (par activité, groupe ou division) excluent les entreprises sans activité (activite_code NR00000). "
     "Taille : indicateurs_entreprises.taille_entreprise (première condition remplie : Grandes Entreprises CA > 1 milliard "
     "ou effectif >= 200, Moyennes Entreprises CA > 150 millions ou effectif > 50, Petites Entreprises CA > 30 millions ou effectif > 10, "
     "Micro-entreprises sinon). Les PME réunissent Moyennes, Petites et Micro-entreprises. "
     "Tableau 1 : nombre d'entreprises par entreprises.categorie_juridique (Etablissement public, Société Anonyme, SARL, Entreprise "
     "individuelle, Autres) et par taille. Tableau des localités : l'image économique normalise et regroupe les villes selon "
     "sa propre règle, que l'assistant n'applique pas ; il ventile par entreprises.ville, la ville telle que déclarée, et doit le dire. "
     "Tableau par taille : nombre, effectif, CA, VA, RN. "
     "Effectifs, bilan, TFT et ratios reprennent les tableaux de la Centrale de la même unité (ratios : voir kb.ratios). "
     "ClassementVA et ClassementCA : toutes les entreprises de l'unité triées par valeur ajoutée ou par CA, avec raison sociale, sigle, "
     "activité et ville (entreprises.ville). Part de marché du TOP N (3, 5, 10, 20) = CA des N premières entreprises / CA total de l'unité, "
     "en % : requête en deux étapes avec rank(sum(chiffre_affaires), partition_by=..., direction='desc'), voir kb.ex.part-marche-top. "
     "En cas d'égalité de CA au rang N, rank peut retenir plus de N entreprises.",
     ["indicateurs_entreprises.taille_entreprise", "entreprises.categorie_juridique", "entreprises.ville"]),
    ("kb.noms", "Nommer les entreprises par leur raison sociale",
     "Pour lister ou classer des entreprises, afficher entreprises.raison_sociale (nom complet), comme les classements de la Centrale, "
     "et garder entreprises.identifiant en dimension pour séparer les homonymes. Le sigle (entreprises.sigle, souvent vide) ne remplace "
     "jamais le nom ; il peut être ajouté en colonne complémentaire, comme dans les images économiques.",
     ["entreprises.raison_sociale", "entreprises.sigle", "entreprises.identifiant"]),
    ("kb.controle", "Contrôle du capital : deux notions distinctes",
     "entreprises.type_controle est la déclaration de l'entreprise (Privé national, Privé étranger, Public, Non renseigné). "
     "indicateurs_entreprises.pays_controle est calculé à partir de l'actionnariat (note 13, système NORMAL) : pays qui cumule le plus "
     "de parts ; en cas d'égalité, le pays le plus proche de la Côte d'Ivoire l'emporte : Côte d'Ivoire capitaux privés (03), "
     "puis capitaux publics (00), pays voisins (Burkina Faso, Mali, Guinée), autres pays de l'UEMOA, autres pays d'Afrique, "
     "Europe (la France d'abord), Amérique, Asie, autres ; dans un continent, un pays nommé passe avant le regroupement "
     "« Autres pays... » (Autres européens hors UE avant Autres pays de l'UE) ; à rang égal, le montant des parts, "
     "puis le premier actionnaire. Si aucun actionnaire n'a de nombre de parts et que tous ont le même pays, ce pays est "
     "retenu ; sans parts et avec plusieurs pays, aucun pays de contrôle. Une entreprise sans aucun actionnaire déclaré prend le pays "
     "de sa ligne « Apporteurs, capital non appelé » (ligne absente du modèle actionnaires). "
     "Les tableaux « Contrôle financier » attribuent tout le capital (CA + HA) de l'entreprise à ce pays, regroupé par zone_controle. "
     "Codes Côte d'Ivoire : 00 capitaux publics, 03 capitaux privés.",
     ["entreprises.type_controle", "indicateurs_entreprises.pays_controle", "indicateurs_entreprises.zone_controle", "actionnaires.pays"]),
    ("kb.disponibilite", "Indicateurs absents et filtres de disponibilité",
     "Un indicateur NULL signifie qu'aucune valeur exploitable n'est disponible pour cet indicateur, pas qu'il vaut zéro. "
     "Un état peut être présent mais incomplet : a_bilan, a_compte_resultat et a_tft ne suffisent pas à compter les valeurs observées. "
     "Pour une moyenne ou une médiane, les NULL sont ignorés automatiquement. Pour un comptage d'entreprises disposant d'une donnée, "
     "utiliser count(colonne) ou filtrer colonne IS NOT NULL. Zéro observé reste valide et compté. Sans valeur disponible, N/A. "
     "Exception : les 25 ratios de ratios_centrale suivent la convention des tableaux de la Centrale (composante non déclarée = 0). "
     "Toujours fournir dans le tableau le nombre de valeurs observées ; le modèle de langage ne reçoit jamais le résultat.",
     ["indicateurs_entreprises.a_bilan", "indicateurs_entreprises.a_compte_resultat"]),
    ("kb.productivite", "Productivité : NORMAL, XC observé et YO positif",
     "La productivité par employé exclut les SMT, même si une ligne XC parasite existe. Pour NORMAL : XC observé / YO strictement "
     "positif. ratios_centrale.productivite_par_employe est en MILLIONS de FCFA par personne, comme la maquette : l'utiliser pour les "
     "statistiques individuelles. La mesure indicateurs_entreprises.productivite_globale (ratio des totaux sur une population commune) "
     "est en FCFA par personne : la diviser par 1 000 000 pour les millions. Sans valeur éligible, N/A.",
     ["ratios_centrale.productivite_par_employe", "indicateurs_entreprises.productivite_globale"]),
    ("kb.formes", "Formes juridiques et régimes fiscaux",
     "Codes de forme juridique (NOTE 36), selon le dictionnaire des formes juridiques : " + DICTIONNAIRE_FORMES + ". "
     "Un code déclaré absent du dictionnaire est classé Autre forme juridique en attendant la correction de la base ; "
     "entreprises.forme_juridique_code garde le code déclaré. Régimes fiscaux : Réel normal, Réel simplifié, Synthétique, Forfait.",
     ["entreprises.forme_juridique", "entreprises.forme_juridique_code", "entreprises.regime_fiscal"]),
]

# Requête en deux étapes (un exemple de requête SLayer ne peut contenir qu'une étape) : elle est
# donnée en clair dans la mémoire kb.ex.part-marche-top, présentée avec les requêtes types.
PART_MARCHE_TOP = [
    {"name": "classement_ca", "source_model": "indicateurs_entreprises",
     "dimensions": ["exercice", "entreprises.activite_code", "entreprises.identifiant"],
     "filters": ["entreprises.activite_code <> 'NR00000'"],
     "measures": [{"formula": "sum(chiffre_affaires)", "name": "ca"},
                  {"formula": "rank(sum(chiffre_affaires), partition_by=[exercice, entreprises.activite_code], direction='desc')", "name": "rang"}]},
    {"source_model": "classement_ca", "dimensions": ["exercice", "entreprises__activite_code"],
     "measures": [{"formula": f"100 * sum(case when rang <= {n} then ca end) / nullif(sum(ca), 0)", "name": f"part_top_{n}"} for n in (3, 5, 10, 20)]
     + [{"formula": "count(*)", "name": "entreprises"}],
     "order": [{"column": "exercice", "direction": "asc"}, {"column": "entreprises__activite_code", "direction": "asc"}], "limit": 500},
]
MEMOIRES.append((
    "kb.ex.part-marche-top", "Part de marché des 3, 5, 10 et 20 premières entreprises (CA) de chaque activité (feuille ClassementCA des images économiques)",
    "Part de marché des 3, 5, 10 et 20 premières entreprises (CA) de chaque activité (feuille ClassementCA des images économiques). "
    "Part du TOP N = 100 x CA des N entreprises au plus fort CA / CA total de l'unité, en deux étapes : la première classe les "
    "entreprises dans l'unité avec rank(..., partition_by=<unité>, direction='desc'), la seconde additionne le CA des rangs <= N. "
    "Pour un autre niveau, remplacer entreprises.activite_code par entreprises.groupe_code ou entreprises.division_code (aussi dans "
    "partition_by et dans la seconde étape) ; pour une seule unité ou un seul exercice, ajouter le filtre à la première étape. "
    "Le classement se fait à l'intérieur de chaque exercice. Dans la seconde étape, une colonne jointe s'écrit avec __ "
    "(entreprises__activite_code).\nRequête : " + json.dumps(PART_MARCHE_TOP, ensure_ascii=False),
    ["indicateurs_entreprises.chiffre_affaires", "entreprises.activite_code", "entreprises.division_code"],
))

_REQUETES_TYPES = [
    ("kb.ex.entreprises-par-systeme", "Nombre d'entreprises par système comptable",
     {"source_model": "entreprises", "measures": [{"formula": "count(*)", "name": "nombre_entreprises"}], "dimensions": ["systeme_comptable"]}),
    ("kb.ex.ca-par-division", "Chiffre d'affaires total par division, du plus grand au plus petit",
     {"source_model": "indicateurs_entreprises", "measures": [{"formula": "sum(chiffre_affaires)", "name": "ca_total"}, {"formula": "count(chiffre_affaires)", "name": "entreprises_observees"}],
      "dimensions": ["entreprises.division_code", "entreprises.division"], "order": [{"column": "ca_total", "direction": "desc"}], "limit": 20}),
    ("kb.ex.top-va", "Les 10 entreprises qui ont la plus forte valeur ajoutée",
     {"source_model": "indicateurs_entreprises", "measures": [{"formula": "sum(valeur_ajoutee)", "name": "valeur_ajoutee_totale"}],
      "dimensions": ["entreprises.identifiant", "entreprises.raison_sociale", "entreprises.activite"],
      "order": [{"column": "valeur_ajoutee_totale", "direction": "desc"}], "limit": 10}),
    ("kb.ex.mediane-marge", "Médiane de la marge nette par activité (comme les tableaux de ratios)",
     {"source_model": "indicateurs_entreprises",
      "measures": [{"formula": "percentile(marge_nette, p=0.5)", "name": "marge_nette_mediane"}, {"formula": "count(marge_nette)", "name": "entreprises"}],
      "dimensions": ["entreprises.activite"], "order": [{"column": "marge_nette_mediane", "direction": "desc"}], "limit": 20}),
    ("kb.ex.effectif-controle", "Effectif total (YO) par type de contrôle",
     {"source_model": "indicateurs_entreprises", "measures": [{"formula": "sum(effectif_total)", "name": "effectif"}],
      "dimensions": ["entreprises.type_controle"]}),
    ("kb.ex.permanents-nationaux", "Salariés permanents internes déclarés (YF), nationaux et non nationaux",
     {"source_model": "effectifs_par_categorie", "filters": ["categorie_code = 'YF'"],
      "measures": [{"formula": "sum(case when nationaux_hommes is not null or nationaux_femmes is not null then coalesce(nationaux_hommes, 0) + coalesce(nationaux_femmes, 0) end)", "name": "nationaux"},
                   {"formula": "sum(case when uemoa_hommes is not null or uemoa_femmes is not null or hors_uemoa_hommes is not null or hors_uemoa_femmes is not null then coalesce(uemoa_hommes, 0) + coalesce(uemoa_femmes, 0) + coalesce(hors_uemoa_hommes, 0) + coalesce(hors_uemoa_femmes, 0) end)", "name": "non_nationaux"},
                   {"formula": "sum(effectif)", "name": "permanents"},
                   {"formula": "count(effectif)", "name": "entreprises_observees"}]}),
    ("kb.ex.poste-detail", "Montant total d'un poste précis du bilan : stocks des entreprises du système NORMAL (code BB)",
     {"source_model": "postes_etats_financiers", "measures": [{"formula": "sum(montant)", "name": "stocks"}], "filters": ["code = 'BB'"]}),
    ("kb.ex.stats-productivite", "Statistiques de productivité NORMAL par activité, en millions de FCFA par personne",
     {"source_model": "ratios_centrale", "dimensions": ["entreprises.activite_code", "entreprises.activite"],
      "measures": [{"formula": "count(productivite_par_employe)", "name": "entreprises_observees"},
                   {"formula": "avg(productivite_par_employe)", "name": "moyenne"},
                   {"formula": "min(productivite_par_employe)", "name": "minimum"},
                   {"formula": "percentile(productivite_par_employe, p=0.25)", "name": "premier_quartile"},
                   {"formula": "percentile(productivite_par_employe, p=0.5)", "name": "mediane"},
                   {"formula": "percentile(productivite_par_employe, p=0.75)", "name": "troisieme_quartile"},
                   {"formula": "max(productivite_par_employe)", "name": "maximum"},
                   {"formula": "stddev_pop(productivite_par_employe)", "name": "ecart_type"}]}),
    ("kb.ex.stats-ratio-division", "Les sept statistiques du ratio charges de personnel / CA de la division C10, comme le tableau des ratios",
     {"source_model": "ratios_centrale", "dimensions": ["entreprises.division_code", "entreprises.division"],
      "filters": ["entreprises.division_code = 'C10'"],
      "measures": [{"formula": "count(charges_personnel_ca)", "name": "entreprises_observees"},
                   {"formula": "avg(charges_personnel_ca)", "name": "moyenne"},
                   {"formula": "min(charges_personnel_ca)", "name": "minimum"},
                   {"formula": "percentile(charges_personnel_ca, p=0.25)", "name": "premier_quartile"},
                   {"formula": "percentile(charges_personnel_ca, p=0.5)", "name": "mediane"},
                   {"formula": "percentile(charges_personnel_ca, p=0.75)", "name": "troisieme_quartile"},
                   {"formula": "max(charges_personnel_ca)", "name": "maximum"},
                   {"formula": "stddev_pop(charges_personnel_ca)", "name": "ecart_type"}]}),
    ("kb.ex.tranches-ca", "Répartition des entreprises par tranche de chiffre d'affaires : nombre et CA moyen par tranche (feuille RepartitionCa)",
     {"source_model": "indicateurs_entreprises", "dimensions": ["tranche_chiffre_affaires"],
      "filters": ["tranche_chiffre_affaires is not null"],
      "measures": [{"formula": "count(chiffre_affaires)", "name": "nombre_entreprises"}, {"formula": "avg(chiffre_affaires)", "name": "ca_moyen"}],
      "order": [{"column": "tranche_chiffre_affaires", "direction": "asc"}]}),
    ("kb.ex.tranches-effectif", "Répartition des entreprises par tranche d'effectif total : nombre et effectif moyen par tranche (feuille RepartitionEffectif)",
     {"source_model": "indicateurs_entreprises", "dimensions": ["tranche_effectif"],
      "filters": ["tranche_effectif is not null"],
      "measures": [{"formula": "count(effectif_total)", "name": "nombre_entreprises"}, {"formula": "avg(effectif_total)", "name": "effectif_moyen"}],
      "order": [{"column": "tranche_effectif", "direction": "asc"}]}),
    ("kb.ex.tranches-resultat", "Répartition des entreprises de la division G47 par tranche de résultat net : nombre et résultat moyen (feuille RepartitionResultat)",
     {"source_model": "indicateurs_entreprises", "dimensions": ["tranche_resultat_net"],
      "filters": ["tranche_resultat_net is not null", "entreprises.division_code = 'G47'"],
      "measures": [{"formula": "count(resultat_net)", "name": "nombre_entreprises"}, {"formula": "avg(resultat_net)", "name": "resultat_moyen"}],
      "order": [{"column": "tranche_resultat_net", "direction": "asc"}]}),
    ("kb.ex.repartition-va", "Répartition de la valeur ajoutée par activité (feuille RepartionVA)",
     {"source_model": "indicateurs_entreprises", "dimensions": ["entreprises.activite_code", "entreprises.activite"],
      "measures": [{"formula": "sum(repartition_va_travail)", "name": "remuneration_travail"},
                   {"formula": "100 * sum(repartition_va_travail) / nullif(sum(valeur_ajoutee), 0)", "name": "part_travail"},
                   {"formula": "sum(repartition_va_etat)", "name": "remuneration_etat"},
                   {"formula": "100 * sum(repartition_va_etat) / nullif(sum(valeur_ajoutee_xc), 0)", "name": "part_etat"},
                   {"formula": "sum(repartition_va_capital)", "name": "remuneration_capital"},
                   {"formula": "100 * sum(repartition_va_capital) / nullif(sum(valeur_ajoutee_xc), 0)", "name": "part_capital"},
                   {"formula": "sum(repartition_va_reconstitution)", "name": "reconstitution_capital"},
                   {"formula": "100 * sum(repartition_va_reconstitution) / nullif(sum(valeur_ajoutee), 0)", "name": "part_reconstitution"},
                   {"formula": "sum(repartition_va_divers)", "name": "divers"},
                   {"formula": "100 * sum(repartition_va_divers) / nullif(sum(valeur_ajoutee), 0)", "name": "part_divers"},
                   {"formula": "sum(resultat_net)", "name": "resultats_nets"},
                   {"formula": "100 * sum(resultat_net) / nullif(sum(valeur_ajoutee), 0)", "name": "part_resultats_nets"},
                   {"formula": "sum(valeur_ajoutee)", "name": "total_va"}],
      "order": [{"column": "entreprises.activite_code", "direction": "asc"}], "limit": 500}),
    ("kb.ex.image-taille-forme", "Image économique de la division G47 : nombre d'entreprises par catégorie juridique et par taille",
     {"source_model": "indicateurs_entreprises", "dimensions": ["entreprises.categorie_juridique", "taille_entreprise"],
      "filters": ["entreprises.division_code = 'G47'", "entreprises.activite_code <> 'NR00000'"],
      "measures": [{"formula": "count(*)", "name": "nombre_entreprises"}]}),
    ("kb.ex.fort-taux", "Activités du commerce de détail (G47) à fort taux de rentabilité économique, comme FortTauxRentabilite",
     {"source_model": "indicateurs_entreprises", "dimensions": ["entreprises.activite_code", "entreprises.activite"],
      "filters": ["entreprises.activite_code like 'G47%'", "entreprises_rentabilite_observee >= 5"],
      "measures": ["taux_rentabilite_economique_global", "taux_profitabilite_global", "marge_nette_globale",
                   "entreprises_rentabilite_observee",
                   {"formula": "avg(chiffre_affaires) / 1000000000", "name": "ca_moyen_milliards"},
                   {"formula": "count(*)", "name": "nombre_entreprises"}],
      "order": [{"column": "taux_rentabilite_economique_global", "direction": "desc"}], "limit": 5}),
    ("kb.ex.evolution-ca", "Évolution du chiffre d'affaires et de la valeur ajoutée d'un exercice à l'autre, en montant et en %",
     {"source_model": "indicateurs_entreprises", "time_dimensions": [{"dimension": "date_exercice", "granularity": "year"}],
      "measures": [{"formula": "sum(chiffre_affaires)", "name": "ca"},
                   {"formula": "100 * change_pct(sum(chiffre_affaires))", "name": "evolution_ca_pct"},
                   {"formula": "sum(valeur_ajoutee)", "name": "va"},
                   {"formula": "100 * change_pct(sum(valeur_ajoutee))", "name": "evolution_va_pct"},
                   {"formula": "count(*)", "name": "entreprises"}],
      "order": [{"column": "date_exercice", "direction": "asc"}]}),
]

# Ces requêtes couvrent tous les exercices ; les autres portent sur un exercice précis.
EVOLUTIONS = {"kb.ex.evolution-ca"}


def requetes_types(exercice: int = EXERCICE_EXEMPLE) -> list[tuple[str, str, dict]]:
    """Requêtes types filtrées sur un exercice (le dernier de la base à la construction), sauf les évolutions."""
    resultat = []
    for identifiant, resume, requete in _REQUETES_TYPES:
        requete = copy.deepcopy(requete)
        if identifiant not in EVOLUTIONS:
            requete["filters"] = [f"exercice = {exercice}", *requete.get("filters", [])]
            resume = f"{resume} (exercice {exercice})"
        resultat.append((identifiant, resume, requete))
    return resultat


REQUETES_TYPES = requetes_types()


# --------------------------------------------------------------------------- construction
async def enregistrer_connaissances(storage, exercice: int = EXERCICE_EXEMPLE) -> None:
    mcp = create_mcp_server(storage=storage)
    for identifiant, resume, texte_memoire, entites in MEMOIRES:
        await mcp.call_tool("save_memory", {"learning": texte_memoire, "linked_entities": entites, "id": identifiant, "description": resume})
    for identifiant, resume, requete in requetes_types(exercice):
        # La requête est aussi gardée telle qu'écrite : le stockage la normalise sous une forme plus verbeuse.
        texte_requete = f"{resume}\nRequête : {json.dumps(requete, ensure_ascii=False)}"
        await mcp.call_tool("save_memory", {"learning": texte_requete, "linked_entities": requete, "id": identifiant, "description": resume})
    # Releve des valeurs (sampled values) limite aux colonnes de nomenclature :
    # aucun nom d'entreprise ni montant n'est conserve dans le stockage SLayer.
    engine = mcp._slayer_engine
    for modele in all_or_raise(await storage.load_models(data_source=DS)):
        colonnes = [c for c in modele.columns if c.name in ref.COLONNES_NOMENCLATURE.get(modele.name, [])]
        resultat = await ensure_samples_fresh(model=modele, columns=colonnes, engine=engine, storage=storage, force=True)
        if resultat.errors:
            print(f"  profilage de {modele.name} : {len(resultat.errors)} erreur(s)")
    await engine.aclose()


def exercices_de_la_base(chemin=None) -> list[int]:
    """Exercices présents dans les états financiers de la base, du plus ancien au plus récent."""
    import duckdb
    with duckdb.connect(str(chemin or config.BASE_SOURCE), read_only=True) as con:
        lignes = con.execute(f"""
            SELECT DISTINCT {EX} AS exercice FROM resultat UNION SELECT DISTINCT {EX} FROM actif
            UNION SELECT DISTINCT {EX} FROM passif ORDER BY 1""").fetchall()
    return [ligne[0] for ligne in lignes if ligne[0] is not None]


# Colonnes de montants lues par les modèles, table par table. La base reçue doit être apurée : une valeur non
# vide qui n'est pas un nombre est « illisible », elle n'est ni corrigée ni ignorée, la construction s'arrête.
MONTANTS = {
    "actif": ["MNT_NET_EXO", "MNT_BRUT_EXO", "MNT_AMORT_DEPR_EXO", "MNT_NET_EXO_PRE"],
    "passif": ["MNT_NET_EXO", "MNT_NET_EXO_PRE"],
    "resultat": ["MNT_NET_EXO", "MNT_NET_EXO_PRE"],
    "tft": ["MNT_EXO", "MNT_EXO_PRE"],
    "comp_charges": ["MNT_CHRG_EXO", "MNT_CHRG_EXO_PRE"],
    "effectif_interne_salaire": ["TOT_EFECT_INT", "TOT_SAL", "EFECT_NAT_M_INT", "EFECT_NAT_F_INT", "EFECT_UEMOA_M_INT",
                                 "EFECT_UEMOA_F_INT", "EFECT_HORS_UEMOA_M_INT", "EFECT_HORS_UEMOA_F_INT", "SAL_NAT_M",
                                 "SAL_NAT_F", "SAL_UEMOA_M", "SAL_UEMOA_F", "SAL_HORS_UEMOA_M", "SAL_HORS_UEMOA_F"],
    "effectif_externe_facture": ["TOT_EFECT_EXT", "EFECT_NAT_M_EXT", "EFECT_NAT_F_EXT", "EFECT_UEMOA_M_EXT",
                                 "EFECT_UEMOA_F_EXT", "EFECT_HORS_UEMOA_M_EXT", "EFECT_HORS_UEMOA_F_EXT", "FACT_M", "FACT_F"],
    "note_13": ["NBRE_PART", "MNT_TOT_PART"],
    "note_28": ["PROV_DEB_EXO", "AUG_EXPL", "AUG_FINAN", "AUG_HAO", "DIM_EXPL", "DIM_FINAN", "DIM_HAO", "PROV_FIN_EXO"],
    "note_03c_t3": ["MNT_AMORT_DEB_EXO", "AUG_DOTA_EXO", "DIM_AMORT_ELT_SORTI", "DIM_REPRISE_AMORT", "DIM_VIRE_POST", "AMORT_TOT"],
}
TABLES_MILLESIMEES = tuple(MONTANTS)


def controler_base(chemin=None) -> list[str]:
    """Anomalies qui arrêtent la construction : montants illisibles et lignes sans exercice valide.

    Aucune correction : la liste décrit ce qu'il faut corriger dans la source avant de relancer.
    """
    import duckdb
    problemes = []
    with duckdb.connect(str(chemin or config.BASE_SOURCE), read_only=True) as con:
        colonnes = {}
        for table, colonne in con.execute("SELECT table_name, upper(column_name) FROM information_schema.columns").fetchall():
            colonnes.setdefault(table, set()).add(colonne)

        def compter(table, colonne, condition):
            return con.execute(f"""SELECT count(*), count(DISTINCT NCC), list(DISTINCT CAST({colonne} AS VARCHAR))[1:3]
                                   FROM {table} WHERE {condition}""").fetchone()

        for table, montants in MONTANTS.items():
            for colonne in [c for c in montants if c in colonnes.get(table, set())]:
                # Non vide et pas un nombre fini (NaN et infini compris) : illisible.
                n, entreprises, exemples = compter(
                    table, colonne, f"{colonne} IS NOT NULL AND trim(CAST({colonne} AS VARCHAR)) <> '' "
                                    f"AND coalesce(NOT isfinite({num(colonne)}), true)")
                if n:
                    problemes.append(f"{table}.{colonne} : {n} montant(s) illisible(s) chez {entreprises} entreprise(s), ex. {exemples}")
        if "forme_juridique" not in colonnes or not con.execute("SELECT count(*) FROM forme_juridique").fetchone()[0]:
            problemes.append("forme_juridique : dictionnaire des formes juridiques absent ou vide ; relancer la migration "
                             "(data/reference/FORME_JURIDIQUE.xlsx)")
        for table in [t for t in (*TABLES_MILLESIMEES, "entreprise") if "EXERCICE" in colonnes.get(t, set())]:
            # La fiche entreprise peut ne pas être millésimée : seule une année renseignée mais invalide y est une anomalie.
            renseigne = "trim(coalesce(EXERCICE, '')) <> '' AND " if table == "entreprise" else ""
            n, entreprises, exemples = compter(table, "EXERCICE", f"{renseigne}({annee_valide('EXERCICE')}) IS NULL")
            if n:
                problemes.append(f"{table}.EXERCICE : {n} ligne(s) sans exercice valide chez {entreprises} entreprise(s), ex. {exemples}")
    return problemes


def chiffres_affaires_negatifs(chemin=None) -> list[tuple[int, int]]:
    """(exercice, nombre d'entreprises) dont le CA déclaré (XB + KA + KB) est négatif : signalés, jamais corrigés."""
    import duckdb
    with duckdb.connect(str(chemin or config.BASE_SOURCE), read_only=True) as con:
        return con.execute(f"""
            SELECT exercice, count(*) FROM (
                SELECT NCC, {EX} AS exercice, sum({num('MNT_NET_EXO')}) AS ca
                FROM (SELECT DISTINCT CODE, NCC, EXERCICE, MNT_NET_EXO, MNT_NET_EXO_PRE, CODE_NOTE, COD_SYST FROM resultat)
                WHERE CODE IN ('XB', 'KA', 'KB') GROUP BY 1, 2
            ) WHERE ca < 0 AND exercice IS NOT NULL GROUP BY 1 ORDER BY 1""").fetchall()


def completer_memoire_formes(chemin=None) -> None:
    """Inscrit dans la mémoire kb.formes le dictionnaire des formes juridiques chargé dans la base."""
    import duckdb
    with duckdb.connect(str(chemin or config.BASE_SOURCE), read_only=True) as con:
        lignes = con.execute("""SELECT lpad(CAST(try_cast(CODE AS integer) AS varchar), 2, '0'), trim(LIBELLE)
                                FROM forme_juridique WHERE try_cast(CODE AS integer) IS NOT NULL
                                ORDER BY try_cast(CODE AS integer)""").fetchall()
    dictionnaire = ", ".join(f"{code} {libelle}" for code, libelle in lignes)
    for i, (identifiant, resume, texte_memoire, entites) in enumerate(MEMOIRES):
        if DICTIONNAIRE_FORMES in texte_memoire:
            MEMOIRES[i] = (identifiant, resume, texte_memoire.replace(DICTIONNAIRE_FORMES, dictionnaire), entites)


def construire() -> None:
    if not config.BASE_SOURCE.exists():
        raise SystemExit(f"Base introuvable : {config.BASE_SOURCE}")
    # Contrôles avant toute modification : en cas d'anomalie, le stockage existant reste intact.
    problemes = controler_base()
    if problemes:
        print("Anomalies dans la base, à corriger dans la source :")
        for probleme in problemes:
            print("  - " + probleme)
        raise SystemExit("Construction interrompue : corrigez ces données, relancez la migration puis configurer_slayer.py. "
                         "La base de connaissances existante n'a pas été modifiée.")
    for exercice, nombre in chiffres_affaires_negatifs():
        print(f"Information : {nombre} entreprise(s) déclarent un chiffre d'affaires négatif en {exercice} "
              "(conservé dans les totaux, exclu de la répartition par tranche de CA).")
    import duckdb
    with duckdb.connect(str(config.BASE_SOURCE), read_only=True) as con:
        nombre, codes = formes_juridiques_hors_dictionnaire(con)
    if nombre:
        print(f"Information : {nombre} entreprise(s) déclarent un code de forme juridique absent du dictionnaire "
              f"({', '.join(codes)}) : classées Autre forme juridique en attendant la correction de la base.")
    completer_memoire_formes()
    config.STOCKAGE_SLAYER.parent.mkdir(parents=True, exist_ok=True)
    for fichier in config.STOCKAGE_SLAYER.parent.glob(config.STOCKAGE_SLAYER.name + "*"):
        fichier.unlink()
    storage = SQLiteStorage(db_path=str(config.STOCKAGE_SLAYER))
    chemin = config.BASE_SOURCE.as_posix()
    exercices = exercices_de_la_base()
    print("exercices de la base :", ", ".join(map(str, exercices)) or "aucun")
    STRUCTURE_ENTREPRISE.update(detecter_structure())
    print("forme de la table entreprise :", STRUCTURE_ENTREPRISE["forme"])
    run_sync(storage.save_datasource(DatasourceConfig(
        name=DS, type="duckdb", connection_string=f"duckdb:///{chemin}?access_mode=read_only",
        description="Base DuckDB de la Banque des données financières (BDF), ouverte en lecture seule.",
    )))
    for modele in modeles():
        run_sync(storage.save_model(modele))
        print(f"modèle enregistré : {modele.name} ({len(modele.columns)} colonnes, {len(modele.measures)} mesures)")
    asyncio.run(enregistrer_connaissances(storage, exercices[-1] if exercices else EXERCICE_EXEMPLE))
    print(f"{len(MEMOIRES)} mémoires et {len(REQUETES_TYPES)} requêtes types enregistrées dans {config.STOCKAGE_SLAYER}")


if __name__ == "__main__":
    construire()
