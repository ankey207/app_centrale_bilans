select distinct 'provision' as variable,b.secteur,b.NCC as code_entreprise,sum(try_convert(float,ltrim(rtrim(replace(replace(b.PROV_FIN_EXO,' ',''),' ',''))))) as montant_net,'pas concerné' as brut,'pas concerné' as effectif,'pas concerné' as  personnel_ivoirien 
from (select distinct note.NCC,concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur
,note.PROV_DEB_EXO,note.PROV_FIN_EXO,note.AUG_EXPL from  
(SELECT distinct * FROM note_28 where CODE in (1,2,15,16,17)) as note 
inner join entreprise on note.NCC=entreprise.NCC inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite
on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI where activites.COD_SECT_ACTI LIKE 'code_division%') as b group by b.secteur,b.NCC


