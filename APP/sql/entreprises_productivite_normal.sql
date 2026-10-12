-- Productivite de la maquette : VA XC observee, systeme NORMAL uniquement.
SELECT DISTINCT e.GREF_REGCOM
FROM entreprise e
WHERE upper(trim(e.SYS_PRAT)) = 'NORMAL'
  AND e.COD_SECT_ACTI LIKE 'code%'
  AND EXISTS (
      SELECT 1 FROM resultat r
      WHERE r.GREF_REGCOM = e.GREF_REGCOM AND r.REF_LIG = 'XC'
        AND try_cast(nullif(replace(replace(replace(trim(cast(r.MNT_NET_EXO AS varchar)),
            ' ', ''), chr(160), ''), ',', '.'), '') AS double) IS NOT NULL
  );
