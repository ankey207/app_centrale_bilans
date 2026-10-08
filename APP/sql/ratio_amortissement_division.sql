select distinct b.REF_LIG as variable,b.secteur,b.GREF_REGCOM as code_entreprise,sum(try_convert(float,ltrim(rtrim(replace(replace(b.AMORT_TOT,' ',''),' ',''))))) as montant_net,'pas concerné' as brut,'pas concerné' as effectif,'pas concerné' as personnel_ivoirien from (select distinct note.GREF_REGCOM,concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur
,note.MNT_AMORT_DEB_EXO,note.AMORT_TOT,note.COD_SYST,note.REF_LIG from  
(SELECT distinct * FROM note_03c_t3 where REF_LIG=13 or REF_LIG=14) as note 
inner join entreprise on note.GREF_REGCOM=entreprise.GREF_REGCOM inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite
on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI where activites.COD_SECT_ACTI LIKE 'code_division%') as b group by b.secteur,GREF_REGCOM,b.REF_LIG