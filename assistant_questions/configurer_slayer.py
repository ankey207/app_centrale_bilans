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
from APP.declarations_comptables import nombre_sql, resultats_declares_sql, bilan_declare_sql

DS = config.DATASOURCE


# --------------------------------------------------------------------------- outils SQL
def num(colonne: str) -> str:
    """Montant texte -> nombre ; séparateurs français acceptés, absence -> NULL."""
    return nombre_sql(colonne)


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


# Lignes des quatre etats, dedoublonnees comme dans l'application (SELECT DISTINCT).
LIGNES_ETATS = f"""
    SELECT GREF_REGCOM, REF_LIG, {num('MNT_NET_EXO')} AS net, {num('MNT_BRUT_EXO')} AS brut,
           {num('MNT_AMORT_DEPR_EXO')} AS amort, {num('MNT_NET_EXO_PRE')} AS prec
    FROM (SELECT DISTINCT REF_LIG, GREF_REGCOM, MNT_BRUT_EXO, MNT_AMORT_DEPR_EXO, MNT_NET_EXO, MNT_NET_EXO_PRE, CODE_NOTE, COD_SYST FROM actif)
    UNION ALL
    SELECT GREF_REGCOM, REF_LIG, {num('MNT_NET_EXO')}, NULL, NULL, {num('MNT_NET_EXO_PRE')}
    FROM (SELECT DISTINCT REF_LIG, GREF_REGCOM, MNT_NET_EXO, MNT_NET_EXO_PRE, CODE_NOTE, COD_SYST FROM passif)
    UNION ALL
    SELECT GREF_REGCOM, REF_LIG, {num('MNT_NET_EXO')}, NULL, NULL, {num('MNT_NET_EXO_PRE')}
    FROM (SELECT DISTINCT REF_LIG, GREF_REGCOM, MNT_NET_EXO, MNT_NET_EXO_PRE, CODE_NOTE, COD_SYST FROM resultat)
    UNION ALL
    SELECT GREF_REGCOM, REF_LIG, {num('MNT_EXO')}, NULL, NULL, {num('MNT_EXO_PRE')}
    FROM (SELECT DISTINCT REF_LIG, GREF_REGCOM, MNT_EXO, MNT_EXO_PRE, CODE_NOTE, COD_SYST FROM tft)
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
    forme = cas("right(trim(e.COD_FRM_JUR), 1)", ref.FORMES_JURIDIQUES)
    regime = cas("trim(e.COD_REGIM_FISC)", ref.REGIMES_FISCAUX)
    sql = f"""
    WITH secteurs AS (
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
    ), libelles_pays AS (SELECT COD_PAYS AS code, min(LIB_PAYS) AS libelle FROM pays GROUP BY 1)
    SELECT
        e.GREF_REGCOM AS identifiant,
        trim(e.NOM_ENT) AS raison_sociale,
        nullif(trim(e.SIGLE_ENT), '') AS sigle,
        nullif(upper(trim(e.VILLE_ENT)), '') AS ville,
        CASE WHEN replace(upper(trim(e.SYS_PRAT)), '.', '') = 'SMT' THEN 'SMT'
             ELSE upper(trim(e.SYS_PRAT)) END AS systeme_comptable,
        {controle} AS type_controle,
        trim(e.COD_FRM_JUR) AS forme_juridique_code,
        {forme} AS forme_juridique,
        coalesce(left(trim(e.COD_FRM_JUR), 1) = '1', false) AS agrement_prioritaire,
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
        nullif(trim(e.LIB_ACTI), '') AS activite_declaree
    FROM entreprise e
    LEFT JOIN classes cl ON trim(e.COD_CLS_ACTI) = cl.code
    LEFT JOIN secteurs s_direct ON trim(e.COD_SECT_ACTI) = s_direct.code
    LEFT JOIN secteurs sa ON sa.code = coalesce(cl.activite_code, s_direct.code)
    LEFT JOIN groupes g ON g.code = sa.groupe_code
    LEFT JOIN divisions d ON d.code = g.division_code
    LEFT JOIN libelles_pays p ON p.code = e.COD_PAYS
    """
    s, n, b = "string", "number", "boolean"
    return SlayerModel(
        name="entreprises", data_source=DS, sql=sql,
        description=(
            f"Une ligne par entreprise de la Centrale des bilans (exercice {config.EXERCICE}) : identité, système comptable, "
            "type de contrôle, forme juridique et rattachement à la nomenclature d'activités (activité > groupe > division). "
            "Point d'entrée pour compter les entreprises (count(*)) et pour ventiler toute mesure des autres modèles."
        ),
        columns=[
            Column(name="identifiant", type=s, primary_key=True, description="Identifiant unique de l'entreprise (numéro du registre / compte contribuable, colonne GREF_REGCOM)."),
            Column(name="raison_sociale", type=s, description="Dénomination sociale de l'entreprise."),
            Column(name="sigle", type=s, description="Sigle usuel (souvent vide)."),
            Column(name="ville", type=s, description="Ville du siège, telle que déclarée (en majuscules)."),
            Column(name="systeme_comptable", type=s, description="NORMAL = système normal SYSCOHADA (bilan, compte de résultat et TFT complets) ; SMT = système minimal de trésorerie des petites entreprises (états simplifiés, pas de TFT)."),
            Column(name="type_controle", type=s, description="Type de contrôle du capital : Privé national, Privé étranger, Public, ou Non renseigné."),
            Column(name="forme_juridique_code", type=s, description="Code de forme juridique (NOTE 36 de la liasse) ; un premier chiffre à 1 signale un agrément prioritaire."),
            Column(name="forme_juridique", type=s, description="Forme juridique en clair (SA, SAS, SARL, SNC, GIE, Association, Autre forme juridique...)."),
            Column(name="agrement_prioritaire", type=b, description="Vrai si l'entreprise bénéficie d'un agrément prioritaire (code de forme juridique commençant par 1)."),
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
    return [ModelJoin(target_model="entreprises", join_pairs=[["identifiant", "identifiant"]], cardinality=cardinalite)]


def modele_postes() -> SlayerModel:
    sql = f"""
    WITH lignes AS ({LIGNES_ETATS}), ref AS (SELECT * FROM {REF_POSTES})
    SELECT l.GREF_REGCOM AS identifiant, r.etat, r.systeme, l.REF_LIG AS code, r.libelle, try_cast(r.ordre AS integer) AS ordre,
           sum(l.net) AS montant, sum(l.brut) AS montant_brut, sum(l.amort) AS amortissements_depreciations,
           sum(l.prec) AS montant_exercice_precedent
    FROM lignes l JOIN ref r ON r.code = l.REF_LIG
    GROUP BY l.GREF_REGCOM, r.etat, r.systeme, l.REF_LIG, r.libelle, r.ordre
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
            Column(name="etat", type=s, description="État financier : Actif, Passif, Compte de résultat ou TFT."),
            Column(name="systeme", type=s, description="Système auquel appartient le poste : NORMAL ou SMT (les postes G*, H*, J*, K*, VA, VB, VC, KZC sont SMT)."),
            Column(name="code", type=s, description="Code de ligne de la liasse (REF_LIG), ex. XB, BZ, CP, KA. Attention : VA est la « variation des stocks sur achats » du SMT, PAS la valeur ajoutée (qui est XC)."),
            Column(name="libelle", type=s, description="Libellé officiel du poste."),
            Column(name="ordre", type=n, description="Ordre d'affichage du poste dans la liasse."),
            Column(name="montant", type=n, description="Montant net de l'exercice en FCFA. Convention de signe : charges du système NORMAL (codes R*) négatives, dépenses du SMT (codes J*) positives, décaissements du TFT négatifs."),
            Column(name="montant_brut", type=n, description="Montant brut (Actif uniquement), en FCFA."),
            Column(name="amortissements_depreciations", type=n, description="Amortissements et dépréciations (Actif uniquement), en FCFA."),
            Column(name="montant_exercice_precedent", type=n, description="Montant net de l'exercice précédent (N-1) tel que déclaré, en FCFA."),
        ],
        measures=[ModelMeasure(name="montant_total", formula="sum(montant)", description="Somme des montants nets (FCFA) du ou des postes filtrés.")],
        joins=jointure_entreprises(),
    )


# Codes pivotes en colonnes pour le calcul des indicateurs par entreprise.
CODES_PIVOT = [
    "XB", "KA", "KB", "KX", "XC", "VA", "VB", "VC", "JA", "JB", "JC", "JD", "JE", "JF", "JG", "XD", "XE", "XF", "XG", "XH", "XI", "XA",
    "RA", "RC", "RI", "RK", "RL", "RM", "RS",
    "BZ", "GZ", "AZ", "GA", "AI", "AD", "AQ", "BK", "GB", "GC", "BB", "BI", "BT", "GD", "GF", "BU",
    "CP", "HA", "HB", "CA", "DD", "HC", "DF", "DP", "HD", "DJ", "DK", "DT", "DV", "DZ", "HZ",
    "FA", "ZA", "ZB", "ZC", "ZF", "ZG", "ZH", "FN", "FF", "FG", "FH", "FO", "FQ",
]
CODES_PAR_ETAT = {etat: [c for c, (e, _, _) in ref.POSTES.items() if e == etat] for etat in ("Actif", "Passif", "Compte de résultat", "TFT")}


def z(code: str) -> str:
    return f'coalesce(w."{code}", 0)'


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
    WITH lignes AS ({LIGNES_ETATS}),
    rn_source AS ({resultats_declares_sql()}),
    m AS (SELECT GREF_REGCOM AS identifiant, REF_LIG AS code, sum(net) AS v FROM lignes GROUP BY 1, 2),
    w AS (
        SELECT identifiant,
               {pivot},
               bool_or(code IN ({liste(CODES_PAR_ETAT['Actif'] + CODES_PAR_ETAT['Passif'])})) AS a_bilan,
               bool_or(code IN ({liste(CODES_PAR_ETAT['Compte de résultat'])})) AS a_compte_resultat,
               bool_or(code IN ({liste(CODES_PAR_ETAT['TFT'])})) AS a_tft
        FROM m GROUP BY identifiant
    ),
    eff_int AS (
        SELECT GREF_REGCOM AS identifiant,
               sum({num('TOT_EFECT_INT')}) FILTER (WHERE COD_CAT = 'YE') AS ye,
               sum({num('TOT_EFECT_INT')}) FILTER (WHERE COD_CAT = 'YF') AS yf,
               sum({num('TOT_EFECT_INT')}) FILTER (WHERE COD_CAT = 'YG') AS yg,
               sum({num('TOT_EFECT_INT')}) FILTER (WHERE COD_CAT = 'YA') AS ya,
               sum({num('TOT_SAL')}) FILTER (WHERE COD_CAT = 'YE') AS masse_salariale
        FROM (SELECT DISTINCT * FROM effectif_interne_salaire) GROUP BY 1
    ),
    eff_ext AS (
        SELECT GREF_REGCOM AS identifiant,
               sum({num('TOT_EFECT_EXT')}) FILTER (WHERE COD_CAT = 'YO') AS yo,
               sum({num('TOT_EFECT_EXT')}) FILTER (WHERE COD_CAT = 'YL') AS yl,
               sum({num('TOT_EFECT_EXT')}) FILTER (WHERE COD_CAT = 'YH') AS yh,
               sum(coalesce({num('EFECT_NAT_M_EXT')}, 0) + coalesce({num('EFECT_NAT_F_EXT')}, 0)) FILTER (WHERE COD_CAT = 'YO') AS nationaux,
               sum(coalesce({num('EFECT_NAT_F_EXT')}, 0) + coalesce({num('EFECT_UEMOA_F_EXT')}, 0) + coalesce({num('EFECT_HORS_UEMOA_F_EXT')}, 0)) FILTER (WHERE COD_CAT = 'YO') AS femmes
        FROM (SELECT DISTINCT * FROM effectif_externe_facture) GROUP BY 1
    ),
    actionnaires AS (
        SELECT GREF_REGCOM, COD_PAYS, try_cast(NBRE_PART AS double) AS nbre_part,
               coalesce(try_cast(MNT_TOT_PART AS double), 0) AS montant, try_cast(REF_LIG AS double) AS rang_ligne
        FROM (SELECT DISTINCT REF_LIG, GREF_REGCOM, RAISON_SOCIALE, COD_PAYS, NBRE_PART, MNT_TOT_PART FROM note_13)
        WHERE COD_PAYS IN (SELECT COD_PAYS FROM pays)
          AND upper(trim(coalesce(RAISON_SOCIALE, ''))) NOT IN ('TOTAL', 'APPORTEURS, CAPITAL NON APPELE')
          AND try_cast(NBRE_PART AS double) IS NOT NULL
    ),
    classes_actionnaires AS (
        SELECT *, row_number() OVER (PARTITION BY GREF_REGCOM ORDER BY nbre_part DESC, rang_ligne ASC NULLS LAST, COD_PAYS) AS rang_actionnaire
        FROM actionnaires
    ),
    par_pays AS (
        SELECT GREF_REGCOM, COD_PAYS, sum(nbre_part) AS parts, sum(montant) AS montant, min(rang_actionnaire) AS meilleur
        FROM classes_actionnaires GROUP BY 1, 2
    ),
    pays_retenu AS (
        SELECT GREF_REGCOM, COD_PAYS FROM (
            SELECT *, row_number() OVER (PARTITION BY GREF_REGCOM ORDER BY parts DESC,
                   CASE WHEN COD_PAYS IN ('00', '03') THEN 0 ELSE 1 END, montant DESC, meilleur) AS rn
            FROM par_pays) WHERE rn = 1
    ),
    libelles_pays AS (SELECT COD_PAYS AS code, min(LIB_PAYS) AS libelle FROM pays GROUP BY 1),
    zones AS (SELECT * FROM {zones}),
    base AS (
        SELECT e.GREF_REGCOM AS identifiant,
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
               {somme('DD', 'DP', 'HC', 'HD')} AS dettes_totales_ratio,
               {somme('CP', 'HA', 'HB')} AS fonds_propres_ratio,
               {somme('DF', 'HA', 'HB', 'HC')} AS ressources_ratio,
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
        FROM entreprise e
        LEFT JOIN w ON w.identifiant = e.GREF_REGCOM
        LEFT JOIN rn_source rn ON rn.identifiant = e.GREF_REGCOM
        LEFT JOIN eff_int i ON i.identifiant = e.GREF_REGCOM
        LEFT JOIN eff_ext ext ON ext.identifiant = e.GREF_REGCOM
        LEFT JOIN pays_retenu pr ON pr.GREF_REGCOM = e.GREF_REGCOM
        LEFT JOIN libelles_pays lp ON lp.code = pr.COD_PAYS
        LEFT JOIN zones zp ON zp.code = pr.COD_PAYS
    )
    SELECT *,
        100 * resultat_net / nullif(chiffre_affaires, 0) AS marge_nette,
        100 * valeur_ajoutee / nullif(chiffre_affaires, 0) AS taux_valeur_ajoutee,
        100 * excedent_brut_exploitation / nullif(chiffre_affaires, 0) AS taux_marge_ebe,
        100 * charges_personnel / nullif(chiffre_affaires, 0) AS part_charges_personnel,
        100 * resultat_net / nullif(capitaux_propres, 0) AS rentabilite_capitaux_propres,
        100 * actif_immobilise / nullif(total_bilan, 0) AS coefficient_immobilisation,
        100 * fonds_propres_ratio / nullif(ressources_ratio, 0) AS independance_financiere,
        100 * dettes_totales_ratio / nullif(total_passif, 0) AS endettement_global,
        100 * passif_circulant / nullif(total_passif, 0) AS endettement_court_terme,
        100 * fonds_de_roulement / nullif(actif_circulant, 0) AS coefficient_liquidite,
        100 * capacite_autofinancement / nullif(actif_immobilise, 0) AS caf_sur_immobilisations,
        360 * creances_clients / nullif(chiffre_affaires * 1.18, 0) AS duree_credit_clients_jours,
        CASE WHEN {productivite} THEN valeur_ajoutee_normal / effectif_total END AS productivite_par_employe,
        100 * effectif_nationaux / nullif(effectif_total, 0) AS taux_personnel_national,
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

    pct = " En pourcentage, calculé entreprise par entreprise (NULL si le dénominateur est nul) : pour une statistique sectorielle comme dans les tableaux de ratios de l'application, prendre la médiane percentile(…, p=0.5) ou la moyenne."
    return SlayerModel(
        name="indicateurs_entreprises", data_source=DS, sql=sql,
        description=(
            "Une ligne par entreprise : indicateurs financiers de l'exercice (FCFA) calculés selon les conventions de la Centrale "
            "des bilans, pour les systèmes NORMAL et SMT (lignes G/H/J/K du SMT intégrées), effectifs, pays de contrôle du capital "
            "et ratios. Modèle principal pour toute question chiffrée ; joindre entreprises pour ventiler par activité, groupe, "
            "division, type de contrôle, forme juridique, ville ou système comptable. Un indicateur est NULL si ses valeurs "
            "requises sont absentes ou inexploitables, même si l'état est présent. Les zéros observés sont conservés."
        ),
        columns=[
            c("identifiant", "Identifiant de l'entreprise (jointure vers entreprises).", s),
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
            c("dettes_totales_ratio", "Intermédiaire de calcul (DD + DP + HC + HD).", cache=True),
            c("fonds_propres_ratio", "Intermédiaire de calcul (CP + HA + HB).", cache=True),
            c("ressources_ratio", "Intermédiaire de calcul (DF + HA + HB + HC).", cache=True),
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
            c("marge_nette", "Marge nette = résultat net / chiffre d'affaires." + pct),
            c("taux_valeur_ajoutee", "Taux de valeur ajoutée = valeur ajoutée / chiffre d'affaires." + pct),
            c("taux_marge_ebe", "Taux de marge brute d'exploitation = EBE / chiffre d'affaires." + pct),
            c("part_charges_personnel", "Charges de personnel / chiffre d'affaires." + pct),
            c("rentabilite_capitaux_propres", "Rentabilité des capitaux propres = résultat net / capitaux propres." + pct),
            c("coefficient_immobilisation", "Coefficient d'immobilisation = actif immobilisé / total bilan (ratio de l'application)." + pct),
            c("independance_financiere", "Coefficient d'indépendance financière = (CP + HA + HB) / (DF + HA + HB + HC) (ratio de la maquette)." + pct),
            c("endettement_global", "Coefficient d'endettement général = (DD + DP + HC + HD) / (DZ + HZ) (ratio de la maquette)." + pct),
            c("endettement_court_terme", "Coefficient d'endettement à court terme = (DP + HD) / total passif (ratio de l'application)." + pct),
            c("coefficient_liquidite", "Coefficient de liquidité = fonds de roulement / actif circulant hors trésorerie (ratio de l'application)." + pct),
            c("caf_sur_immobilisations", "CAF / immobilisations nettes = FA / (AZ + GA) (ratio de l'application, NORMAL uniquement)." + pct),
            c("duree_credit_clients_jours", "Durée moyenne du crédit clients en jours = 360 x (BI + GC) / (CA x 1,18) (ratio de l'application). Calculé par entreprise."),
            c("productivite_par_employe", "NORMAL uniquement : XC observé / YO strictement positif, en FCFA par personne. SMT exclus ; NULL si les conditions ne sont pas remplies. Diviser par 1 000 000 pour les millions FCFA de la maquette."),
            c("taux_personnel_national", "Part du personnel ivoirien dans l'effectif total." + pct),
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
        ],
        joins=jointure_entreprises("one_to_one"),
    )


def modele_effectifs() -> SlayerModel:
    categories = valeurs([(c, p, l) for c, (p, l) in ref.CATEGORIES_EFFECTIF.items()], ["code", "personnel", "libelle"], "cat")
    sql = f"""
    WITH interne AS (
        SELECT GREF_REGCOM, COD_CAT,
               sum({num('EFECT_NAT_M_INT')}) AS nh, sum({num('EFECT_NAT_F_INT')}) AS nf,
               sum({num('EFECT_UEMOA_M_INT')}) AS uh, sum({num('EFECT_UEMOA_F_INT')}) AS uf,
               sum({num('EFECT_HORS_UEMOA_M_INT')}) AS hh, sum({num('EFECT_HORS_UEMOA_F_INT')}) AS hf,
               sum({num('TOT_EFECT_INT')}) AS total,
               sum({num('TOT_SAL')}) AS salaires,
               sum(coalesce({num('SAL_NAT_M')}, 0) + coalesce({num('SAL_NAT_F')}, 0)) AS salaires_nationaux,
               NULL::double AS fact_h, NULL::double AS fact_f
        FROM (SELECT DISTINCT * FROM effectif_interne_salaire)
        WHERE COD_CAT IN ('YA', 'YB', 'YC', 'YD', 'YE', 'YF', 'YG') GROUP BY 1, 2
    ), exterieur AS (
        SELECT GREF_REGCOM, COD_CAT,
               sum({num('EFECT_NAT_M_EXT')}), sum({num('EFECT_NAT_F_EXT')}),
               sum({num('EFECT_UEMOA_M_EXT')}), sum({num('EFECT_UEMOA_F_EXT')}),
               sum({num('EFECT_HORS_UEMOA_M_EXT')}), sum({num('EFECT_HORS_UEMOA_F_EXT')}),
               sum({num('TOT_EFECT_EXT')}), NULL::double, NULL::double,
               sum({num('FACT_M')}), sum({num('FACT_F')})
        FROM (SELECT DISTINCT * FROM effectif_externe_facture)
        WHERE COD_CAT IN ('YH', 'YI', 'YJ', 'YK', 'YL', 'YM', 'YN', 'YO') GROUP BY 1, 2
    ), cat AS (SELECT * FROM {categories})
    SELECT t.GREF_REGCOM AS identifiant, t.COD_CAT AS categorie_code, cat.libelle AS categorie, cat.personnel,
           nh AS nationaux_hommes, nf AS nationaux_femmes, uh AS uemoa_hommes, uf AS uemoa_femmes,
           hh AS hors_uemoa_hommes, hf AS hors_uemoa_femmes, total AS effectif,
           salaires AS masse_salariale, salaires_nationaux AS masse_salariale_nationaux,
           fact_h AS facturation_hommes, fact_f AS facturation_femmes
    FROM (SELECT * FROM interne UNION ALL SELECT * FROM exterieur) t JOIN cat ON cat.code = t.COD_CAT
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
            Column(name="masse_salariale_nationaux", type=n, description="Masse salariale versée aux nationaux (personnel interne), en FCFA."),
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
    SELECT n.GREF_REGCOM AS identifiant, try_cast(n.REF_LIG AS integer) AS rang, trim(n.RAISON_SOCIALE) AS actionnaire,
           n.COD_PAYS AS pays_code, lp.libelle AS pays, zp.zone, zp.continent,
           nullif(trim(n.NAT_ACT_PART), '') AS nature_parts, try_cast(n.NBRE_PART AS double) AS nombre_parts,
           try_cast(n.MNT_TOT_PART AS double) AS montant_parts, nullif(trim(n.PAYS_RESIDENCE), '') AS pays_residence
    FROM (SELECT DISTINCT REF_LIG, GREF_REGCOM, RAISON_SOCIALE, COD_PAYS, NAT_ACT_PART, NBRE_PART, MNT_TOT_PART, PAYS_RESIDENCE FROM note_13) n
    LEFT JOIN libelles_pays lp ON lp.code = n.COD_PAYS
    LEFT JOIN zones zp ON zp.code = n.COD_PAYS
    WHERE upper(trim(coalesce(n.RAISON_SOCIALE, ''))) NOT IN ('TOTAL', 'APPORTEURS, CAPITAL NON APPELE')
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
    SELECT c.GREF_REGCOM AS identifiant, trim(c.NO_CPTE) AS compte, l.LIB_CHRG AS libelle,
           sum({num('c.MNT_CHRG_EXO')}) AS montant, sum({num('c.MNT_CHRG_EXO_PRE')}) AS montant_exercice_precedent,
           coalesce(try_cast(l.CONSO_INTER AS double) = 1, false) AS consommation_intermediaire
    FROM (SELECT DISTINCT * FROM comp_charges) c
    LEFT JOIN (SELECT NO_CPTE, min(LIB_CHRG) AS LIB_CHRG, min(CONSO_INTER) AS CONSO_INTER FROM ligne_comp_charges GROUP BY 1) l
           ON l.NO_CPTE = c.NO_CPTE
    GROUP BY 1, 2, 3, 6
    """
    s, n, b = "string", "number", "boolean"
    return SlayerModel(
        name="charges_detaillees", data_source=DS, sql=sql,
        description="Une ligne par entreprise et par compte de charges (état complémentaire des charges, comptes SYSCOHADA à 4 chiffres) : détail des achats, services extérieurs, impôts, etc.",
        columns=[
            Column(name="identifiant", type=s, description="Identifiant de l'entreprise (jointure vers entreprises)."),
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
    SELECT n.GREF_REGCOM AS identifiant, try_cast(n.REF_LIG AS integer) AS ligne, lib.libelle, {champs}
    FROM (SELECT DISTINCT * FROM {table}) n LEFT JOIN lib ON lib.ligne = trim(n.REF_LIG)
    GROUP BY 1, 2, 3
    """
    return SlayerModel(
        name=nom, data_source=DS, sql=sql, description=description,
        columns=[
            Column(name="identifiant", type="string", description="Identifiant de l'entreprise (jointure vers entreprises)."),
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
MEMOIRES = [
    ("kb.perimetre", "Périmètre de la base",
     f"Base de la Centrale des bilans de Côte d'Ivoire, exercice {config.EXERCICE} : états financiers SYSCOHADA déposés par les entreprises. "
     "Tous les montants sont en FCFA (francs CFA), valeurs nettes de l'exercice. Une entreprise = un identifiant. "
     "Deux systèmes comptables : NORMAL (entreprises importantes : bilan, compte de résultat, TFT et notes annexes complets) "
     "et SMT (système minimal de trésorerie, petites entreprises : bilan et compte de recettes-dépenses simplifiés, sans TFT ni notes). "
     "Pour compter des entreprises : count(*) sur entreprises (ou indicateurs_entreprises), jamais sur les modèles de détail.",
     ["entreprises", "entreprises.systeme_comptable", "indicateurs_entreprises"]),
    ("kb.signes", "Conventions de signe des montants",
     "Dans les postes bruts (postes_etats_financiers.montant) : les charges du système NORMAL (codes R*, ex. RK charges de personnel) sont "
     "stockées en NÉGATIF ; les dépenses du SMT (codes J*) sont en POSITIF ; les décaissements du TFT (FF, FG, FH, FN, FQ) sont NÉGATIFS. "
     "Les indicateurs de indicateurs_entreprises sont déjà remis en montants positifs pour les charges (charges_personnel, impots_et_taxes, "
     "dividendes_verses, investissements...). Préférer ces indicateurs aux postes bruts.",
     ["postes_etats_financiers.montant", "indicateurs_entreprises.charges_personnel"]),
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
     "La feuille RepartitionCa retient uniquement les CA >= 0 : ajouter ce filtre pour reproduire cette répartition. "
     "Le CA global sans filtre inclut les CA négatifs déclarés ; il peut donc différer de la somme des tranches. "
     "Un total déclaré peut aussi différer de la somme des ventilations par nationalité ou sexe : ne pas les remplacer mutuellement.",
     ["indicateurs_entreprises.chiffre_affaires", "indicateurs_entreprises.resultat_net", "effectifs_par_categorie.effectif"]),
    ("kb.activites", "Nomenclature d'activités (CIAP)",
     "Hiérarchie : division (ex. G47 commerce de détail) > groupe (ex. G4702) > activité (ex. G470202, appelée « secteur » dans les "
     "anciennes tables) > classe (9 caractères). Le rattachement suit la règle de l'application : classe déclarée si elle désigne une "
     "seule activité, sinon activité déclarée ; à défaut l'entreprise est rangée dans NR00000 « Activité non renseignée », sans division. "
     "Les productions « Activités », « Groupes » et « Divisions » de la Centrale correspondent à ces trois niveaux.",
     ["entreprises.activite", "entreprises.groupe", "entreprises.division", "entreprises.activite_code"]),
    ("kb.ratios", "Ratios : médiane des entreprises ou ratio des totaux",
     "Les tableaux de ratios de l'application calculent chaque ratio entreprise par entreprise, puis en donnent des statistiques "
     "(moyenne, minimum, 1er quartile, médiane, 3e quartile, maximum, écart-type). Pour reproduire un ratio sectoriel, utiliser la "
     "colonne de ratio de indicateurs_entreprises avec percentile(colonne, p=0.5) pour la médiane. La moyenne est souvent tirée par "
     "des valeurs extrêmes : privilégier la médiane. L'écart-type des tableaux est stddev_pop (population), pas stddev_samp. "
     "Le ratio des totaux est une autre notion, à nommer comme telle : utiliser les mesures nommées marge_nette_globale, "
     "taux_valeur_ajoutee_global et productivite_globale, qui imposent une population commune au numérateur et au dénominateur. "
     "La rentabilité du capital de la maquette est 100 * resultat_net / capital_social (CA + HA). "
     "La rentabilité des capitaux propres utilise CP + HA + HB : c'est un ratio distinct, à nommer explicitement.",
     ["indicateurs_entreprises.marge_nette", "indicateurs_entreprises.coefficient_liquidite", "indicateurs_entreprises.marge_nette_globale"]),
    ("kb.controle", "Contrôle du capital : deux notions distinctes",
     "entreprises.type_controle est la déclaration de l'entreprise (Privé national, Privé étranger, Public, Non renseigné). "
     "indicateurs_entreprises.pays_controle est calculé à partir de l'actionnariat (note 13, système NORMAL) : pays qui cumule le plus "
     "de parts ; en cas d'égalité la Côte d'Ivoire est prioritaire, puis le montant des parts, puis le premier actionnaire. "
     "Les tableaux « Contrôle financier » attribuent tout le capital (CA + HA) de l'entreprise à ce pays, regroupé par zone_controle. "
     "Codes Côte d'Ivoire : 00 capitaux publics, 03 capitaux privés.",
     ["entreprises.type_controle", "indicateurs_entreprises.pays_controle", "indicateurs_entreprises.zone_controle", "actionnaires.pays"]),
    ("kb.disponibilite", "Indicateurs absents et filtres de disponibilité",
     "Un indicateur NULL signifie qu'aucune valeur exploitable n'est disponible pour cet indicateur, pas qu'il vaut zéro. "
     "Un état peut être présent mais incomplet : a_bilan, a_compte_resultat et a_tft ne suffisent pas à compter les valeurs observées. "
     "Pour une moyenne ou une médiane, les NULL sont ignorés automatiquement. Pour un comptage d'entreprises disposant d'une donnée, "
     "utiliser count(colonne) ou filtrer colonne IS NOT NULL. Zéro observé reste valide et compté. Sans valeur disponible, N/A. "
     "Toujours fournir dans le tableau le nombre de valeurs observées ; le modèle de langage ne reçoit jamais le résultat.",
     ["indicateurs_entreprises.a_bilan", "indicateurs_entreprises.a_compte_resultat"]),
    ("kb.productivite", "Productivité : NORMAL, XC observé et YO positif",
     "La productivité par employé exclut les SMT, même si une ligne XC parasite existe. Pour NORMAL : XC observé / YO strictement "
     "positif, en FCFA par personne, à diviser par 1 000 000 pour les millions FCFA de la maquette. Utiliser productivite_par_employe "
     "pour les statistiques individuelles, ou productivite_globale pour le ratio des totaux sur une population commune. Sans valeur éligible, N/A.",
     ["indicateurs_entreprises.productivite_par_employe", "indicateurs_entreprises.productivite_globale"]),
    ("kb.formes", "Formes juridiques et régimes fiscaux",
     "Codes de forme juridique (NOTE 36) : 00 SA à participation publique, 01 SA, 02 SAS, 03 SARL, 04 SCS, 05 SNC, 06 SP, 07 GIE, "
     "08 Association, 09 Autre forme juridique (souvent des entreprises individuelles). Un premier chiffre à 1 (ex. 13) indique un "
     "agrément prioritaire. Régimes fiscaux : Réel normal, Réel simplifié, Synthétique, Forfait.",
     ["entreprises.forme_juridique", "entreprises.regime_fiscal"]),
]

REQUETES_TYPES = [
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
    ("kb.ex.stats-productivite", "Statistiques de productivité NORMAL par activité, en FCFA par personne",
     {"source_model": "indicateurs_entreprises", "dimensions": ["entreprises.activite_code", "entreprises.activite"],
      "measures": [{"formula": "count(productivite_par_employe)", "name": "entreprises_observees"},
                   {"formula": "avg(productivite_par_employe)", "name": "moyenne"},
                   {"formula": "min(productivite_par_employe)", "name": "minimum"},
                   {"formula": "percentile(productivite_par_employe, p=0.25)", "name": "premier_quartile"},
                   {"formula": "percentile(productivite_par_employe, p=0.5)", "name": "mediane"},
                   {"formula": "percentile(productivite_par_employe, p=0.75)", "name": "troisieme_quartile"},
                   {"formula": "max(productivite_par_employe)", "name": "maximum"},
                   {"formula": "stddev_pop(productivite_par_employe)", "name": "ecart_type"}]}),
]


# --------------------------------------------------------------------------- construction
async def enregistrer_connaissances(storage) -> None:
    mcp = create_mcp_server(storage=storage)
    for identifiant, resume, texte_memoire, entites in MEMOIRES:
        await mcp.call_tool("save_memory", {"learning": texte_memoire, "linked_entities": entites, "id": identifiant, "description": resume})
    for identifiant, resume, requete in REQUETES_TYPES:
        await mcp.call_tool("save_memory", {"learning": resume, "linked_entities": requete, "id": identifiant, "description": resume})
    # Releve des valeurs (sampled values) limite aux colonnes de nomenclature :
    # aucun nom d'entreprise ni montant n'est conserve dans le stockage SLayer.
    engine = mcp._slayer_engine
    for modele in all_or_raise(await storage.load_models(data_source=DS)):
        colonnes = [c for c in modele.columns if c.name in ref.COLONNES_NOMENCLATURE.get(modele.name, [])]
        resultat = await ensure_samples_fresh(model=modele, columns=colonnes, engine=engine, storage=storage, force=True)
        if resultat.errors:
            print(f"  profilage de {modele.name} : {len(resultat.errors)} erreur(s)")
    await engine.aclose()


def construire() -> None:
    if not config.BASE_SOURCE.exists():
        raise SystemExit(f"Base introuvable : {config.BASE_SOURCE}")
    config.STOCKAGE_SLAYER.parent.mkdir(parents=True, exist_ok=True)
    for fichier in config.STOCKAGE_SLAYER.parent.glob(config.STOCKAGE_SLAYER.name + "*"):
        fichier.unlink()
    storage = SQLiteStorage(db_path=str(config.STOCKAGE_SLAYER))
    chemin = config.BASE_SOURCE.as_posix()
    run_sync(storage.save_datasource(DatasourceConfig(
        name=DS, type="duckdb", connection_string=f"duckdb:///{chemin}?access_mode=read_only",
        description=f"Base DuckDB de la Centrale des bilans, exercice {config.EXERCICE}, ouverte en lecture seule.",
    )))
    for modele in modeles():
        run_sync(storage.save_model(modele))
        print(f"modèle enregistré : {modele.name} ({len(modele.columns)} colonnes, {len(modele.measures)} mesures)")
    asyncio.run(enregistrer_connaissances(storage))
    print(f"{len(MEMOIRES)} mémoires et {len(REQUETES_TYPES)} requêtes types enregistrées dans {config.STOCKAGE_SLAYER}")


if __name__ == "__main__":
    construire()
