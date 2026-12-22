select distinct b.CODE as variable,b.secteur,b.NCC as code_entreprise,sum(try_convert(float,ltrim(rtrim(replace(replace(b.MNT_NET_EXO,' ',''),' ',''))))) as montant_net,'pas concerné' as brut,'pas concerné' as effectif,'pas concerné' as  personnel_ivoirien 
from (select distinct pas.CODE,concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur
,pas.NCC,pas.MNT_NET_EXO,pas.MNT_NET_EXO_PRE,pas.CODE_NOTE,pas.COD_SYST from passif  as pas
inner join entreprise on pas.NCC=entreprise.NCC inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite 
on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI where activites.COD_SECT_ACTI LIKE 'code_division%') as b group by b.secteur,b.NCC,b.CODE