select 'CONSO_INTER' as variable,b.secteur,b.NCC as code_entreprise,sum(try_convert(float,ltrim(rtrim(replace(replace(b.MNT_CHRG_EXO,' ',''),' ',''))))) as montant_net, 'pas concerné' as brut,'pas concerné' as effectif,'pas concerné' as  personnel_ivoirien from 
(select distinct charge.CODE,concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur,charge.NCC,charge.MNT_CHRG_EXO,charge.MNT_CHRG_EXO_PRE
from (SELECT distinct comp_charges.CODE,comp_charges.COD_SYST,comp_charges.NCC,comp_charges.MNT_CHRG_EXO,comp_charges.MNT_CHRG_EXO_PRE
,comp_charges.VARIA_TX,comp_charges.VARIA_VAL
FROM comp_charges inner join ligne_comp_charges on comp_charges.CODE=ligne_comp_charges.CODE
where ligne_comp_charges.CONSO_INTER=1) as charge 
inner join entreprise on charge.NCC=entreprise.NCC inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite
on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI where activites.COD_SECT_ACTI LIKE 'code_division%') as b group by b.secteur,b.NCC