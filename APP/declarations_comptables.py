"""Règles partagées de lecture des déclarations, sans redressement des liasses."""

from __future__ import annotations

BILAN_FUSIONS = {
    "actif": {
        "AP": ("AP", "GA"), "BB": ("BB", "GB"), "BI": ("BI", "GC"),
        "BS": ("BS", "GD", "GF"), "AZ": ("AZ", "GA"),
        "BK": ("BK", "GB", "GC"), "BT": ("BT", "GD", "GF"), "BZ": ("BZ", "GZ"),
    },
    "passif": {
        "CA": ("CA", "HA"), "CJ": ("CJ", "HB"), "DA": ("DA", "HC"),
        "DJ": ("DJ", "HD"), "CP": ("CP", "HA", "HB"), "DD": ("DD", "HC"),
        "DF": ("DF", "HA", "HB", "HC"), "DP": ("DP", "HD"), "DZ": ("DZ", "HZ"),
    },
}

# Pays de contrôle (note 13) : à égalité de parts entre pays, le pays le plus proche de la Côte d'Ivoire
# l'emporte, dans cet ordre ; tout autre code (99 Autres pays...) vient en dernier. Dans un continent, un pays
# nommé passe avant le regroupement « Autres pays... », et la France avant les autres pays d'Europe.
# À rang égal : montant des parts, puis premier actionnaire. Ghana et Liberia n'ont pas de code propre (21).
PROXIMITE_PAYS = [
    ("Côte d'Ivoire, capitaux privés", ("03",)),
    ("Côte d'Ivoire, capitaux publics", ("00",)),
    ("Pays voisins", ("02", "05", "16")),
    ("Autres pays de l'UEMOA", ("01", "04", "06", "07", "08")),
    ("Pays d'Afrique nommés", ("09", "10", "11", "12", "13", "14", "15", "20")),
    ("Autres pays africains", ("21",)),
    ("France", ("23",)),
    ("Pays d'Europe nommés", ("22", "24", "25", "26", "27", "60")),
    ("Autres pays européens hors UE", ("30",)),
    ("Autres pays de l'Union européenne", ("39",)),
    ("Pays d'Amérique nommés", ("40", "41", "43")),
    ("Autres pays américains", ("49",)),
    ("Pays d'Asie nommés", ("50", "51", "52", "53", "54", "55")),
    ("Autres pays asiatiques", ("59",)),
]


def proximite_pays_sql(colonne: str = "COD_PAYS") -> str:
    """Rang de proximité avec la Côte d'Ivoire (0 = le plus proche), pour départager une égalité de parts."""
    branches = " ".join(f"WHEN {colonne} IN ({', '.join(repr(c) for c in codes)}) THEN {rang}"
                        for rang, (_, codes) in enumerate(PROXIMITE_PAYS))
    return f"CASE {branches} ELSE {len(PROXIMITE_PAYS)} END"


# Lignes de la note 13 qui ne sont pas des actionnaires.
LIGNE_TOTAL, LIGNE_APPORTEURS = LIGNES_NON_ACTIONNAIRES = ("TOTAL", "APPORTEURS, CAPITAL NON APPELE")


def lignes_actionnaires_sql(exercice: str | None = None) -> str:
    """Actionnaires de la note 13 retenus pour le pays de contrôle : NCC, [exercice,] COD_PAYS, nbre_part, montant, rang_ligne.

    Seules comptent les lignes dont le pays est dans la table pays et dont le nombre de parts est renseigné. Exception :
    si aucun actionnaire de l'entreprise n'a de nombre de parts et que tous ont le même pays (connu), leurs lignes sont
    retenues avec 0 part, et ce pays est attribué. Sans parts et avec plusieurs pays, aucun pays n'est retenu.
    Entreprise sans aucun actionnaire déclaré (ni nom, ni pays, ni parts) : la même règle s'applique à ses lignes
    « Apporteurs, capital non appelé », dont le pays est alors attribué.
    `exercice` : expression de l'exercice (assistant, base de plusieurs exercices) ; None pour la centrale.
    """
    cle = "NCC, exercice" if exercice else "NCC"
    return f"""
        SELECT {cle}, COD_PAYS, coalesce(parts_lues, 0) AS nbre_part, montant, rang_ligne
        FROM (
            SELECT note.NCC{f", {exercice} AS exercice" if exercice else ""}, note.COD_PAYS,
                   try_cast(note.NBRE_PART AS DOUBLE) AS parts_lues,
                   coalesce(try_cast(note.MNT_TOT_PART AS DOUBLE), 0) AS montant,
                   try_cast(note.CODE AS DOUBLE) AS rang_ligne,
                   coalesce(note.COD_PAYS IN (SELECT COD_PAYS FROM pays), false) AS pays_connu,
                   upper(trim(coalesce(note.ACTIONNAIRE, ''))) = '{LIGNE_APPORTEURS}' AS apporteurs,
                   NOT apporteurs AND coalesce(nullif(trim(note.ACTIONNAIRE), ''), note.COD_PAYS, note.NBRE_PART) IS NOT NULL
                       AS actionnaire_declare
            FROM (SELECT DISTINCT CODE, NCC{", EXERCICE" if exercice else ""}, ACTIONNAIRE, COD_PAYS, NBRE_PART, MNT_TOT_PART
                  FROM note_13) AS note
            WHERE upper(trim(coalesce(note.ACTIONNAIRE, ''))) <> '{LIGNE_TOTAL}'
        ) AS actionnaires_declares
        WINDOW entreprise AS (PARTITION BY {cle}, apporteurs)
        QUALIFY pays_connu AND (NOT apporteurs OR NOT bool_or(actionnaire_declare) OVER (PARTITION BY {cle})) AND (parts_lues IS NOT NULL OR (
            count(parts_lues) OVER entreprise = 0
            AND bool_and(pays_connu) OVER entreprise
            AND min(COD_PAYS) OVER entreprise = max(COD_PAYS) OVER entreprise))
    """


# Formes juridiques (NOTE 36) : libellés dans la table de référence forme_juridique, chargée depuis
# data/reference/FORME_JURIDIQUE.xlsx (codes 0 à 12). Le code déclaré est lu en entier ('03', '3' et '3.0' : 3).
# Un code absent du dictionnaire (13, 15, 18, 19 dans la base 2024) est classé « Autre forme juridique »
# en attendant la correction de la base, et signalé par inspecter_coherence_declarations.
CODE_FORME_AUTRE = 9
# Lignes fixes du tableau 1 des images économiques ; tout autre code, ou un code absent, va dans « Autres ».
CATEGORIES_JURIDIQUES = {
    0: "Etablissement public",      # SA à participation publique
    1: "Société Anonyme",           # SA
    2: "Société Anonyme",           # SAS
    3: "SARL",
    10: "Entreprise individuelle",
}
CATEGORIE_JURIDIQUE_AUTRES = "Autres"


def code_forme_juridique_sql(colonne: str = "COD_FRM_JUR") -> str:
    """Code de forme juridique déclaré, en entier ; NULL s'il est vide ou n'est pas un nombre entier."""
    nombre = f"try_cast(trim(CAST({colonne} AS VARCHAR)) AS DOUBLE)"
    return f"(CASE WHEN {nombre} = floor({nombre}) THEN CAST({nombre} AS INTEGER) END)"


def categorie_juridique_sql(colonne: str = "COD_FRM_JUR") -> str:
    """Ligne du tableau 1 des images économiques (CATEGORIES_JURIDIQUES), « Autres » sinon."""
    code = code_forme_juridique_sql(colonne)
    groupes: dict[str, list[int]] = {}
    for valeur, categorie in CATEGORIES_JURIDIQUES.items():
        groupes.setdefault(categorie, []).append(valeur)
    branches = " ".join(f"WHEN {code} IN ({', '.join(map(str, codes))}) THEN '{categorie.replace(chr(39), chr(39) * 2)}'"
                        for categorie, codes in groupes.items())
    return f"(CASE {branches} ELSE '{CATEGORIE_JURIDIQUE_AUTRES}' END)"


CODES_ACTIF = "AD AE AF AG AH AI AJ AK AL AM AN AP AQ AR AS AZ BA BB BG BH BI BJ BK BQ BR BS BT BU BZ GA GB GC GD GF GZ".split()
CODES_PASSIF = "CA CB CD CE CF CG CH CJ CL CM CP DA DB DC DD DF DH DI DJ DK DM DN DP DQ DR DT DV DZ HA HB HC HD HZ".split()


def nombre_sql(colonne: str) -> str:
    valeur = (f"try_cast(nullif(replace(replace(replace(replace(trim(cast({colonne} as varchar)), "
              "' ', ''), chr(160), ''), chr(8239), ''), ',', '.'), '') as double)")
    return f"CASE WHEN isfinite({valeur}) THEN {valeur} END"


def somme_observee_sql(codes, alias="w") -> str:
    references = [f'{alias}."{c}"' for c in codes]
    condition = " OR ".join(f"{r} IS NOT NULL" for r in references)
    somme = " + ".join(f"coalesce({r}, 0)" for r in references)
    return f"CASE WHEN ({condition}) THEN {somme} END"


def bilan_declare_sql(code: str, alias="w") -> str:
    codes = next((m[code] for m in BILAN_FUSIONS.values() if code in m), (code,))
    return somme_observee_sql(codes, alias)


def resultat_net_sql(systeme="e.SYS_PRAT", alias="w") -> str:
    """RN issu du compte de résultat uniquement, dans le pivot fourni."""
    normal = f"upper(trim({systeme})) = 'NORMAL'"
    smt = f"replace(upper(trim({systeme})), '.', '') = 'SMT'"
    return (f'CASE WHEN {normal} THEN {alias}."XI" '
            f'WHEN {smt} THEN {alias}."KZC" END')


def fusion_bilan_declare(valeurs: dict, cote: str) -> dict:
    """Fusionne les postes SMT sans recalculer les sous-totaux déclarés NORMAL."""
    resultat = dict(valeurs)
    for cible, codes in BILAN_FUSIONS[cote].items():
        observes = [valeurs[c] for c in codes if valeurs.get(c) is not None]
        resultat[cible] = sum(observes) if observes else None
    return resultat


def resultats_declares_sql() -> str:
    codes = ("XB","KA","KB","XI","KZC")
    pivot = ", ".join(f"sum(montant) FILTER(WHERE CODE='{c}') AS \"{c}\"" for c in codes)
    return f"""
        WITH lignes AS (
            SELECT NCC, CODE, {nombre_sql('MNT_NET_EXO')} AS montant
            FROM (SELECT DISTINCT NCC,CODE,MNT_NET_EXO,MNT_NET_EXO_PRE,CODE_NOTE,COD_SYST FROM resultat)
        ), w AS (SELECT NCC, {pivot} FROM lignes GROUP BY 1)
        SELECT e.NCC AS identifiant, e.COD_SECT_ACTI AS activite_code,
               e.CTROL_ENT AS controle, {resultat_net_sql()} AS resultat_net,
               {somme_observee_sql(('XB','KA','KB'))} AS chiffre_affaires
        FROM entreprise e LEFT JOIN w ON e.NCC=w.NCC
    """


def rentabilite_declaree_sql() -> str:
    """CA, EBE, RN et total actif déclarés par entreprise, aux conventions de la maquette.

    EBE = XD + VA + KX - (JA + JB + JC + JD + JE + JF) : XD en NORMAL, recettes
    moins charges en SMT. Total actif = BZ + GZ. Sans XD ni KX, l'EBE reste NULL.
    """
    codes = ("XD","VA","KX","JA","JB","JC","JD","JE","JF","BZ","GZ")
    pivot = ", ".join(f"sum(montant) FILTER(WHERE CODE='{c}') AS \"{c}\"" for c in codes)
    z = lambda c: f'coalesce(w."{c}", 0)'  # noqa: E731
    charges = " + ".join(z(c) for c in ("JA","JB","JC","JD","JE","JF"))
    return f"""
        WITH lignes AS (
            SELECT NCC, CODE, {nombre_sql('MNT_NET_EXO')} AS montant
            FROM (SELECT DISTINCT CODE,NCC,MNT_BRUT_EXO,MNT_AMORT_DEPR_EXO,MNT_NET_EXO,MNT_NET_EXO_PRE,CODE_NOTE,COD_SYST FROM actif)
            UNION ALL
            SELECT NCC, CODE, {nombre_sql('MNT_NET_EXO')} AS montant
            FROM (SELECT DISTINCT NCC,CODE,MNT_NET_EXO,MNT_NET_EXO_PRE,CODE_NOTE,COD_SYST FROM resultat)
        ), w AS (SELECT NCC, {pivot} FROM lignes GROUP BY 1),
        declares AS ({resultats_declares_sql()})
        SELECT d.identifiant, d.activite_code, d.chiffre_affaires, d.resultat_net,
               CASE WHEN w."XD" IS NOT NULL OR w."KX" IS NOT NULL
                    THEN {z('XD')} + {z('VA')} + {z('KX')} - ({charges}) END AS excedent_brut_exploitation,
               {bilan_declare_sql('BZ')} AS total_actif
        FROM declares d LEFT JOIN w ON w.NCC=d.identifiant
    """


def contributions_ca_rn_sql() -> str:
    return f"""
        WITH valeurs AS ({resultats_declares_sql()}), contributions AS (
            SELECT 'resu_net_id' AS iden, concat(v.activite_code,':',s.LIB_SECT_ACTI) AS secteur,
                   v.identifiant AS code_ent, v.resultat_net AS montant
            FROM valeurs v JOIN secteur_activite s ON v.activite_code=s.COD_SECT_ACTI
            WHERE v.resultat_net IS NOT NULL
            UNION ALL
            SELECT 'XB+KA+KB', concat(v.activite_code,':',s.LIB_SECT_ACTI), v.identifiant, v.chiffre_affaires
            FROM valeurs v JOIN secteur_activite s ON v.activite_code=s.COD_SECT_ACTI
            WHERE v.chiffre_affaires IS NOT NULL
        ) SELECT * FROM contributions ORDER BY secteur, iden COLLATE NOCASE
    """


def resultat_net_par_activite(connection, controle=None) -> dict:
    requete = f"SELECT activite_code, sum(resultat_net) FROM ({resultats_declares_sql()})"
    arguments = []
    if controle is not None:
        requete += " WHERE controle = ?"
        arguments.append(controle)
    return dict(connection.execute(requete+" GROUP BY activite_code", arguments).fetchall())


def resultat_net_par_entreprise(connection, controle=None) -> dict:
    requete = f"SELECT identifiant, resultat_net FROM ({resultats_declares_sql()})"
    arguments = []
    if controle is not None:
        requete += " WHERE controle = ?"
        arguments.append(controle)
    return dict(connection.execute(requete, arguments).fetchall())


def inspecter_coherence_declarations(chemin: str) -> list[dict]:
    """Contrôles locaux, sans correction, nom d'entreprise ou identifiant retourné.

    Chaque contrôle porte sur une entreprise et un exercice : une base de la BDF peut en contenir plusieurs.
    """
    import duckdb

    alertes = []
    with duckdb.connect(str(chemin), read_only=True) as connection:
        for table, colonne, parent, enfants, libelle in [
            ("effectif_interne_salaire","TOT_EFECT_INT","YE",("YA","YB","YC","YD"),"effectifs internes"),
            ("effectif_externe_facture","TOT_EFECT_EXT","YL",("YH","YI","YJ","YK"),"effectifs extérieurs"),
            ("effectif_interne_salaire","TOT_SAL","YE",("YA","YB","YC","YD"),"salaires par catégorie"),
        ]:
            liste = ",".join("'"+c+"'" for c in enfants)
            nombre, sans_detail = connection.execute(f"""
                WITH x AS (
                    SELECT NCC, EXERCICE, sum({nombre_sql(colonne)}) FILTER(WHERE CODE='{parent}') AS declare,
                        sum({nombre_sql(colonne)}) FILTER(WHERE CODE IN ({liste})) AS detail
                    FROM (SELECT DISTINCT * FROM {table})
                    WHERE NCC IN (SELECT NCC FROM entreprise) GROUP BY 1, 2
                ) SELECT count(*) FILTER(WHERE detail IS NOT NULL AND abs(declare-detail)>.01),
                         count(*) FILTER(WHERE detail IS NULL AND abs(declare)>.01)
                  FROM x WHERE declare IS NOT NULL
            """).fetchone()
            nombre += sans_detail
            if nombre:
                alertes.append({"type":"salaires" if colonne=="TOT_SAL" else "effectifs", "libelle":libelle,
                                "entreprises":nombre,"sans_detail":sans_detail})
        composants = " + ".join(f"coalesce(({nombre_sql(c)}),0)" for c in
                                  ("SAL_NAT_M","SAL_NAT_F","SAL_UEMOA_M","SAL_UEMOA_F","SAL_HORS_UEMOA_M","SAL_HORS_UEMOA_F"))
        nombre = connection.execute(f"""
            SELECT count(*) FROM (SELECT DISTINCT NCC, EXERCICE FROM effectif_interne_salaire
            WHERE NCC IN (SELECT NCC FROM entreprise)
              AND {nombre_sql('TOT_SAL')} IS NOT NULL
              AND abs(({nombre_sql('TOT_SAL')}) - ({composants}))>.01)
        """).fetchone()[0]
        if nombre:
            alertes.append({"type":"salaires","libelle":"salaires par origine et sexe","entreprises":nombre})
        relations = {
            "AD":("AE","AF","AG","AH"), "AI":("AJ","AK","AL","AM","AN"),
            "AQ":("AR","AS"), "AZ":("AD","AI","AP","AQ"), "BG":("BH","BI","BJ"),
            "BK":("BA","BB","BG"), "BT":("BQ","BR","BS"), "BZ":("AZ","BK","BT","BU"),
        }
        codes = sorted(set(relations) | {c for enfants in relations.values() for c in enfants})
        pivot = ",".join(f"sum(montant) FILTER(WHERE CODE='{c}') AS \"{c}\"" for c in codes)
        conditions = []
        for parent, enfants in relations.items():
            detail = " + ".join(f'coalesce("{c}",0)' for c in enfants)
            observe = " OR ".join(f'"{c}" IS NOT NULL' for c in enfants)
            conditions.append(f'("{parent}" IS NOT NULL AND ({observe}) AND abs("{parent}"-({detail}))>.01)')
        nombre = connection.execute(f"""
            WITH lignes AS (
                SELECT NCC,EXERCICE,CODE,{nombre_sql('MNT_NET_EXO')} AS montant
                FROM (SELECT DISTINCT NCC,EXERCICE,CODE,MNT_NET_EXO,MNT_NET_EXO_PRE,CODE_NOTE,COD_SYST,MNT_BRUT_EXO,MNT_AMORT_DEPR_EXO FROM actif)
            ), p AS (SELECT NCC,EXERCICE,{pivot} FROM lignes
                      WHERE NCC IN (SELECT NCC FROM entreprise) GROUP BY 1, 2)
            SELECT count(*) FROM p WHERE {' OR '.join(conditions)}
        """).fetchone()[0]
        if nombre:
            alertes.append({"type":"bilan","libelle":"totaux et composants du bilan actif","entreprises":nombre})
        nombre, codes = formes_juridiques_hors_dictionnaire(connection)
        if nombre:
            alertes.append({"type":"forme_juridique","libelle":"code de forme juridique absent du dictionnaire",
                            "entreprises":nombre,"codes":codes})
    return alertes


def formes_juridiques_hors_dictionnaire(connection) -> tuple[int, list[str]]:
    """(lignes de la table entreprise, codes distincts) dont le code de forme juridique est renseigné mais absent
    du dictionnaire. (0, []) si le dictionnaire n'est pas chargé : controler_base de l'assistant le signale."""
    tables = {ligne[0] for ligne in connection.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    if "forme_juridique" not in tables or not connection.execute("SELECT count(*) FROM forme_juridique").fetchone()[0]:
        return 0, []
    declare = "trim(CAST(COD_FRM_JUR AS VARCHAR))"
    nombre, codes = connection.execute(f"""
        SELECT count(*), list(DISTINCT {declare} ORDER BY {declare})
        FROM entreprise
        WHERE coalesce({declare}, '') <> ''
          AND coalesce({code_forme_juridique_sql()} NOT IN (SELECT try_cast(CODE AS INTEGER) FROM forme_juridique
                                                            WHERE try_cast(CODE AS INTEGER) IS NOT NULL), true)
    """).fetchone()
    return nombre, codes or []


def messages_coherence_declarations(alertes) -> list[str]:
    messages = []
    for alerte in alertes:
        if alerte["type"] == "forme_juridique":
            nombre = f"{alerte['entreprises']:,}".replace(",", " ")
            messages.append(f"{nombre} entreprise(s) à vérifier : {alerte['libelle']} ({', '.join(alerte['codes'])}). "
                            "Elles sont classées dans « Autre forme juridique » en attendant la correction de la base.")
            continue
        message = f"{alerte['entreprises']:,} entreprise(s) à vérifier : {alerte['libelle']}. "
        if alerte.get("sans_detail"):
            message += f"Dont {alerte['sans_detail']:,} total(aux) non nul(s) sans ventilation exploitable. "
        message += "Les valeurs déclarées sont conservées ; aucune correction automatique n'est imputée aux postes."
        messages.append(message.replace(",", " "))
    return messages
