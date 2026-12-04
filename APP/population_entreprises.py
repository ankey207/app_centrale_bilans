"""Rattachement exhaustif des entreprises, sans modifier les bases sources."""

from __future__ import annotations


CODE_ACTIVITE_NON_RENSEIGNEE = "NR00000"
LIBELLE_ACTIVITE_NON_RENSEIGNEE = "Activité non renseignée"

# Libellés de CTROL_ENT attendus par les productions par type de contrôle. La source
# change selon l'exercice (« ENTREPRISE SOUS CONTROLE ... » en 2023, « ENTITE SOUS
# CONTROLE ... » en 2024, parfois accentué) : la vue entreprise les y ramène par mot-clé.
CONTROLES_ENTREPRISE = {
    "PUBLIC": "ENTREPRISE SOUS CONTROLE PUBLIC",
    "ETRANGER": "ENTREPRISE SOUS CONTROLE PRIVE ETRANGER",
    "NATIONAL": "ENTREPRISE SOUS CONTROLE PRIVE NATIONAL",
}


def _identifiant(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def preparer_population(connection) -> None:
    """Masque les trois tables sources par des vues temporaires de connexion.

    Une classe connue avec un seul secteur référencé est prioritaire. Sinon,
    seul un secteur explicitement présent dans le référentiel est conservé.
    Les autres entreprises sont rattachées à NR00000, sans division inventée.
    Les classes de secours commencent par le secteur pour les filtres LIKE.

    DuckDB conserve ses vues temporaires par connexion : un curseur obtenu
    via ``connection.cursor()`` doit donc être préparé séparément.
    """
    catalogue = _identifiant(connection.execute("SELECT current_database()").fetchone()[0])

    def source(table: str) -> str:
        return f"{catalogue}.main.{_identifiant(table)}"

    # La qualification du catalogue vise les tables persistantes même après
    # création des vues homonymes ; une deuxième préparation reste identique.
    connection.execute(f"""
        CREATE OR REPLACE TEMP VIEW _population_secteurs AS
        SELECT trim(COD_SECT_ACTI) AS COD_SECT_ACTI,
               min(LIB_SECT_ACTI) AS LIB_SECT_ACTI,
               CASE WHEN count(DISTINCT coalesce(nullif(trim(COD_SDIV_ACTI), ''), '')) = 1
                    THEN min(nullif(trim(COD_SDIV_ACTI), '')) END AS COD_SDIV_ACTI
        FROM {source('secteur_activite')}
        WHERE nullif(trim(COD_SECT_ACTI), '') IS NOT NULL
          AND trim(COD_SECT_ACTI) <> '{CODE_ACTIVITE_NON_RENSEIGNEE}'
        GROUP BY trim(COD_SECT_ACTI)
    """)
    connection.execute(f"""
        CREATE OR REPLACE TEMP VIEW _population_classes AS
        SELECT a.COD_CLS_ACTI, a.LIB_CLS_ACTI, a.COD_SECT_ACTI
        FROM (
            SELECT trim(COD_CLS_ACTI) AS COD_CLS_ACTI,
                   min(LIB_CLS_ACTI) AS LIB_CLS_ACTI,
                   min(nullif(trim(COD_SECT_ACTI), '')) AS COD_SECT_ACTI
            FROM {source('activites')}
            WHERE nullif(trim(COD_CLS_ACTI), '') IS NOT NULL
            GROUP BY trim(COD_CLS_ACTI)
            HAVING count(DISTINCT coalesce(nullif(trim(COD_SECT_ACTI), ''), '')) = 1
        ) a
        INNER JOIN _population_secteurs s USING (COD_SECT_ACTI)
    """)
    connection.execute(f"""
        CREATE OR REPLACE TEMP VIEW secteur_activite AS
        SELECT * FROM _population_secteurs
        UNION ALL
        SELECT '{CODE_ACTIVITE_NON_RENSEIGNEE}',
               '{LIBELLE_ACTIVITE_NON_RENSEIGNEE}', CAST(NULL AS VARCHAR)
    """)
    connection.execute(f"""
        CREATE OR REPLACE TEMP VIEW activites AS
        SELECT * FROM _population_classes
        UNION ALL
        SELECT COD_SECT_ACTI || '__NR' AS COD_CLS_ACTI,
               '{LIBELLE_ACTIVITE_NON_RENSEIGNEE}' AS LIB_CLS_ACTI,
               COD_SECT_ACTI
        FROM secteur_activite
    """)
    colonnes = {ligne[0].upper() for ligne in connection.execute(f"DESCRIBE {source('entreprise')}").fetchall()}
    controle = ""
    if "CTROL_ENT" in colonnes:
        texte = "strip_accents(upper(CAST(e.CTROL_ENT AS VARCHAR)))"
        cas = " ".join(f"WHEN {texte} LIKE '%{mot}%' THEN '{libelle}'" for mot, libelle in CONTROLES_ENTREPRISE.items())
        controle = f",\n            CASE {cas} ELSE e.CTROL_ENT END AS CTROL_ENT"
    connection.execute(f"""
        CREATE OR REPLACE TEMP VIEW entreprise AS
        SELECT e.* REPLACE (
            coalesce(a.COD_CLS_ACTI,
                coalesce(a.COD_SECT_ACTI, s.COD_SECT_ACTI,
                    '{CODE_ACTIVITE_NON_RENSEIGNEE}') || '__NR') AS COD_CLS_ACTI,
            coalesce(a.COD_SECT_ACTI, s.COD_SECT_ACTI,
                '{CODE_ACTIVITE_NON_RENSEIGNEE}') AS COD_SECT_ACTI,
            d.COD_DIV_ACTI AS COD_DIV_ACTI{controle}
        )
        FROM {source('entreprise')} e
        LEFT JOIN _population_classes a ON trim(e.COD_CLS_ACTI) = a.COD_CLS_ACTI
        LEFT JOIN _population_secteurs s ON trim(e.COD_SECT_ACTI) = s.COD_SECT_ACTI
        LEFT JOIN _population_secteurs secteur
            ON coalesce(a.COD_SECT_ACTI, s.COD_SECT_ACTI) = secteur.COD_SECT_ACTI
        LEFT JOIN (
            SELECT trim(COD_SDIV_ACTI) AS COD_SDIV_ACTI,
                   CASE WHEN count(DISTINCT coalesce(nullif(trim(COD_DIV_ACTI), ''), '')) = 1
                        THEN min(nullif(trim(COD_DIV_ACTI), '')) END AS COD_DIV_ACTI
            FROM {source('sous_division_activite')}
            GROUP BY trim(COD_SDIV_ACTI)
        ) d ON secteur.COD_SDIV_ACTI = d.COD_SDIV_ACTI
    """)
