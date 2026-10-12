-- Un CA et un resultat net au plus par entreprise, selon le systeme declare.
WITH lignes AS (
    SELECT GREF_REGCOM, REF_LIG, try_cast(nullif(replace(replace(replace(trim(cast(MNT_NET_EXO AS varchar)), ' ', ''), chr(160), ''), ',', '.'), '') AS double) AS montant
    FROM (SELECT DISTINCT GREF_REGCOM, REF_LIG, MNT_NET_EXO, MNT_NET_EXO_PRE, CODE_NOTE, COD_SYST FROM resultat)
    WHERE REF_LIG IN ('XB', 'KA', 'KB', 'XI', 'KX', 'VA', 'VB', 'VC', 'JG', 'JA', 'JB', 'JC', 'JD', 'JE', 'JF')
), comptes AS (
    SELECT GREF_REGCOM,
        sum(montant) FILTER (WHERE REF_LIG IN ('XB', 'KA', 'KB')) AS ca,
        sum(montant) FILTER (WHERE REF_LIG = 'XI') AS rn_normal,
        sum(montant) FILTER (WHERE REF_LIG = 'KX') AS recettes_smt,
        sum(CASE
            WHEN REF_LIG IN ('KX', 'VA', 'VB') THEN coalesce(montant, 0)
            WHEN REF_LIG IN ('JA', 'JB', 'JC', 'JD', 'JE', 'JF', 'VC', 'JG') THEN -coalesce(montant, 0)
            ELSE 0 END) AS rn_smt_reconstitue
    FROM lignes GROUP BY GREF_REGCOM
), bilans AS (
    SELECT GREF_REGCOM, sum(try_cast(nullif(replace(replace(replace(trim(cast(MNT_NET_EXO AS varchar)), ' ', ''), chr(160), ''), ',', '.'), '') AS double)) AS rn_smt_declare
    FROM (SELECT DISTINCT GREF_REGCOM, REF_LIG, MNT_NET_EXO, MNT_NET_EXO_PRE, CODE_NOTE, COD_SYST FROM passif)
    WHERE REF_LIG = 'HB' GROUP BY GREF_REGCOM
), valeurs AS (
    SELECT e.GREF_REGCOM AS code_ent,
        concat(e.COD_SECT_ACTI, ':', s.LIB_SECT_ACTI) AS secteur,
        c.ca,
        CASE
            WHEN upper(trim(e.SYS_PRAT)) = 'NORMAL' THEN c.rn_normal
            WHEN replace(upper(trim(e.SYS_PRAT)), '.', '') = 'SMT' THEN
                coalesce(b.rn_smt_declare,
                    CASE WHEN c.recettes_smt IS NOT NULL THEN c.rn_smt_reconstitue END)
        END AS rn
    FROM entreprise e
    INNER JOIN secteur_activite s ON e.COD_SECT_ACTI = s.COD_SECT_ACTI
    LEFT JOIN comptes c ON e.GREF_REGCOM = c.GREF_REGCOM
    LEFT JOIN bilans b ON e.GREF_REGCOM = b.GREF_REGCOM
), contributions AS (
    SELECT 'resu_net_id' AS iden, secteur, code_ent, rn AS montant FROM valeurs WHERE rn IS NOT NULL
    UNION ALL
    SELECT 'XB+KA+KB' AS iden, secteur, code_ent, ca AS montant FROM valeurs WHERE ca IS NOT NULL
)
SELECT iden, secteur, count(*) FROM contributions
GROUP BY secteur, iden ORDER BY secteur, iden COLLATE NOCASE;

