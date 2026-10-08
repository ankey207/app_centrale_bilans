select b.COD_DIV_ACTI,count(*) from (SELECT sous_division_activite.COD_DIV_ACTI,secteur_activite.COD_SECT_ACTI FROM secteur_activite inner join 
sous_division_activite on secteur_activite.COD_SDIV_ACTI=sous_division_activite.COD_SDIV_ACTI) as b group by
b.COD_DIV_ACTI order by b.COD_DIV_ACTI asc;