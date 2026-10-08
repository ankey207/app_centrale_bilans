select distinct b.REF_LIG as variable,b.secteur,b.GREF_REGCOM as code_entreprise,sum(try_convert(float,ltrim(rtrim(replace(replace(b.MNT_NET_EXO,' ',''),' ',''))))) as montant_net,sum(try_convert(float,ltrim(rtrim(replace(replace(b.MNT_BRUT_EXO,' ',''),' ',''))))) as brut,'pas concerné' as effectif,'pas concerné' as personnel_ivoirien from 
(select distinct acti.REF_LIG,concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur
,acti.GREF_REGCOM,acti.MNT_NET_EXO,acti.MNT_NET_EXO_PRE,acti.CODE_NOTE,acti.COD_SYST,acti.MNT_AMORT_DEPR_EXO,acti.MNT_BRUT_EXO from actif as acti
inner join entreprise on acti.GREF_REGCOM=entreprise.GREF_REGCOM inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite 
on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI where activites.COD_SECT_ACTI LIKE 'code_division%') as b group by  b.secteur,b.GREF_REGCOM,b.REF_LIG