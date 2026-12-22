WITH montants AS (
    SELECT r.NCC,
        SUM(CASE
            WHEN r.CODE IN ('XC', 'VA', 'KX') THEN
                try_convert(float, ltrim(rtrim(replace(replace(r.MNT_NET_EXO, ' ', ''), ' ', ''))))
            WHEN r.CODE IN ('JA', 'JB', 'JD', 'JE', 'JF') THEN
                -try_convert(float, ltrim(rtrim(replace(replace(r.MNT_NET_EXO, ' ', ''), ' ', ''))))
            ELSE 0
        END) AS VA
    FROM (SELECT DISTINCT * FROM resultat) r
    WHERE r.CODE IN ('XC', 'VA', 'KX', 'JA', 'JB', 'JD', 'JE', 'JF')
    GROUP BY r.NCC
), entreprises AS (
    SELECT NCC,
        MIN(SIGLE_ENT) AS SIGLE_ENT,
        MIN(RAISON_SOCIALE) AS RAISON_SOCIALE,
        MIN(COD_SECT_ACTI) AS COD_SECT_ACTI
    FROM entreprise
    GROUP BY NCC
)
SELECT m.VA, e.SIGLE_ENT, e.RAISON_SOCIALE,
    RANK() OVER (ORDER BY m.VA DESC) AS rang_global,
    e.COD_SECT_ACTI,
    RANK() OVER (PARTITION BY e.COD_SECT_ACTI ORDER BY m.VA DESC) AS rang_sect,
    SUM(m.VA) OVER (PARTITION BY e.COD_SECT_ACTI) AS sum_sect
FROM montants m
INNER JOIN entreprises e ON e.NCC = m.NCC
ORDER BY m.VA DESC;
 
 
