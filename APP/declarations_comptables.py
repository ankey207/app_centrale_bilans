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
    pivot = ", ".join(f"sum(montant) FILTER(WHERE REF_LIG='{c}') AS \"{c}\"" for c in codes)
    return f"""
        WITH lignes AS (
            SELECT GREF_REGCOM, REF_LIG, {nombre_sql('MNT_NET_EXO')} AS montant
            FROM (SELECT DISTINCT GREF_REGCOM,REF_LIG,MNT_NET_EXO,MNT_NET_EXO_PRE,CODE_NOTE,COD_SYST FROM resultat)
        ), w AS (SELECT GREF_REGCOM, {pivot} FROM lignes GROUP BY 1)
        SELECT e.GREF_REGCOM AS identifiant, e.COD_SECT_ACTI AS activite_code,
               e.CTROL_ENT AS controle, {resultat_net_sql()} AS resultat_net,
               {somme_observee_sql(('XB','KA','KB'))} AS chiffre_affaires
        FROM entreprise e LEFT JOIN w ON e.GREF_REGCOM=w.GREF_REGCOM
    """


def rentabilite_declaree_sql() -> str:
    """CA, EBE, RN et total actif déclarés par entreprise, aux conventions de la maquette.

    EBE = XD + VA + KX - (JA + JB + JC + JD + JE + JF) : XD en NORMAL, recettes
    moins charges en SMT. Total actif = BZ + GZ. Sans XD ni KX, l'EBE reste NULL.
    """
    codes = ("XD","VA","KX","JA","JB","JC","JD","JE","JF","BZ","GZ")
    pivot = ", ".join(f"sum(montant) FILTER(WHERE REF_LIG='{c}') AS \"{c}\"" for c in codes)
    z = lambda c: f'coalesce(w."{c}", 0)'  # noqa: E731
    charges = " + ".join(z(c) for c in ("JA","JB","JC","JD","JE","JF"))
    return f"""
        WITH lignes AS (
            SELECT GREF_REGCOM, REF_LIG, {nombre_sql('MNT_NET_EXO')} AS montant
            FROM (SELECT DISTINCT REF_LIG,GREF_REGCOM,MNT_BRUT_EXO,MNT_AMORT_DEPR_EXO,MNT_NET_EXO,MNT_NET_EXO_PRE,CODE_NOTE,COD_SYST FROM actif)
            UNION ALL
            SELECT GREF_REGCOM, REF_LIG, {nombre_sql('MNT_NET_EXO')} AS montant
            FROM (SELECT DISTINCT GREF_REGCOM,REF_LIG,MNT_NET_EXO,MNT_NET_EXO_PRE,CODE_NOTE,COD_SYST FROM resultat)
        ), w AS (SELECT GREF_REGCOM, {pivot} FROM lignes GROUP BY 1),
        declares AS ({resultats_declares_sql()})
        SELECT d.identifiant, d.activite_code, d.chiffre_affaires, d.resultat_net,
               CASE WHEN w."XD" IS NOT NULL OR w."KX" IS NOT NULL
                    THEN {z('XD')} + {z('VA')} + {z('KX')} - ({charges}) END AS excedent_brut_exploitation,
               {bilan_declare_sql('BZ')} AS total_actif
        FROM declares d LEFT JOIN w ON w.GREF_REGCOM=d.identifiant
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
                    SELECT GREF_REGCOM, AN_EXO, sum({nombre_sql(colonne)}) FILTER(WHERE COD_CAT='{parent}') AS declare,
                        sum({nombre_sql(colonne)}) FILTER(WHERE COD_CAT IN ({liste})) AS detail
                    FROM (SELECT DISTINCT * FROM {table})
                    WHERE GREF_REGCOM IN (SELECT GREF_REGCOM FROM entreprise) GROUP BY 1, 2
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
            SELECT count(*) FROM (SELECT DISTINCT GREF_REGCOM, AN_EXO FROM effectif_interne_salaire
            WHERE GREF_REGCOM IN (SELECT GREF_REGCOM FROM entreprise)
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
        pivot = ",".join(f"sum(montant) FILTER(WHERE REF_LIG='{c}') AS \"{c}\"" for c in codes)
        conditions = []
        for parent, enfants in relations.items():
            detail = " + ".join(f'coalesce("{c}",0)' for c in enfants)
            observe = " OR ".join(f'"{c}" IS NOT NULL' for c in enfants)
            conditions.append(f'("{parent}" IS NOT NULL AND ({observe}) AND abs("{parent}"-({detail}))>.01)')
        nombre = connection.execute(f"""
            WITH lignes AS (
                SELECT GREF_REGCOM,AN_EXO,REF_LIG,{nombre_sql('MNT_NET_EXO')} AS montant
                FROM (SELECT DISTINCT GREF_REGCOM,AN_EXO,REF_LIG,MNT_NET_EXO,MNT_NET_EXO_PRE,CODE_NOTE,COD_SYST,MNT_BRUT_EXO,MNT_AMORT_DEPR_EXO FROM actif)
            ), p AS (SELECT GREF_REGCOM,AN_EXO,{pivot} FROM lignes
                      WHERE GREF_REGCOM IN (SELECT GREF_REGCOM FROM entreprise) GROUP BY 1, 2)
            SELECT count(*) FROM p WHERE {' OR '.join(conditions)}
        """).fetchone()[0]
        if nombre:
            alertes.append({"type":"bilan","libelle":"totaux et composants du bilan actif","entreprises":nombre})
    return alertes


def messages_coherence_declarations(alertes) -> list[str]:
    messages = []
    for alerte in alertes:
        message = f"{alerte['entreprises']:,} entreprise(s) à vérifier : {alerte['libelle']}. "
        if alerte.get("sans_detail"):
            message += f"Dont {alerte['sans_detail']:,} total(aux) non nul(s) sans ventilation exploitable. "
        message += "Les valeurs déclarées sont conservées ; aucune correction automatique n'est imputée aux postes."
        messages.append(message.replace(",", " "))
    return messages
