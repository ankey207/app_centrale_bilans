-- Comptages par indicateur issus de la definition RN partagee.
WITH valeurs AS ({{contributions_ca_rn}})
SELECT iden, secteur, count(*) FROM valeurs
GROUP BY secteur, iden ORDER BY secteur, iden COLLATE NOCASE;
