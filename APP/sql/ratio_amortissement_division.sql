select distinct b.CODE as variable,b.secteur,b.NCC as code_entreprise,sum(try_convert(float,ltrim(rtrim(replace(replace(b.AMORT_TOT,' ',''),' ',''))))) as montant_net,'pas concerné' as brut,'pas concerné' as effectif,'pas concerné' as personnel_ivoirien from (select distinct note.NCC,concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur
,note.MNT_AMORT_DEB_EXO,note.AMORT_TOT,note.COD_SYST,note.CODE from  
(SELECT distinct * FROM note_03c_t3 where CODE=13 or CODE=14) as note 
inner join entreprise on note.NCC=entreprise.NCC inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite
on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI where activites.COD_SECT_ACTI LIKE 'code_division%') as b group by b.secteur,NCC,b.CODE