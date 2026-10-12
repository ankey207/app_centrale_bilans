WITH montants AS (
    SELECT r.GREF_REGCOM,
        SUM(CASE
            WHEN r.REF_LIG IN ('XC', 'VA', 'KX') THEN
                try_convert(float, ltrim(rtrim(replace(replace(r.MNT_NET_EXO, ' ', ''), ' ', ''))))
            WHEN r.REF_LIG IN ('JA', 'JB', 'JD', 'JE', 'JF') THEN
                -try_convert(float, ltrim(rtrim(replace(replace(r.MNT_NET_EXO, ' ', ''), ' ', ''))))
            ELSE 0
        END) AS VA
    FROM (SELECT DISTINCT * FROM resultat) r
    WHERE r.REF_LIG IN ('XC', 'VA', 'KX', 'JA', 'JB', 'JD', 'JE', 'JF')
    GROUP BY r.GREF_REGCOM
), entreprises AS (
    SELECT GREF_REGCOM,
        MIN(SIGLE_ENT) AS SIGLE_ENT,
        MIN(NOM_ENT) AS NOM_ENT,
        MIN(COD_SECT_ACTI) AS COD_SECT_ACTI
    FROM entreprise
    GROUP BY GREF_REGCOM
)
SELECT m.VA, e.SIGLE_ENT, e.NOM_ENT,
    RANK() OVER (ORDER BY m.VA DESC) AS rang_global,
    e.COD_SECT_ACTI,
    RANK() OVER (PARTITION BY e.COD_SECT_ACTI ORDER BY m.VA DESC) AS rang_sect,
    SUM(m.VA) OVER (PARTITION BY e.COD_SECT_ACTI) AS sum_sect
FROM montants m
INNER JOIN entreprises e ON e.GREF_REGCOM = m.GREF_REGCOM
ORDER BY m.VA DESC;
 
 
