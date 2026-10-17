-- Comptages issus de la definition RN partagee : table resultat uniquement.
WITH valeurs AS ({{contributions_ca_rn}})
SELECT secteur, count(*) FROM valeurs GROUP BY secteur ORDER BY secteur;
