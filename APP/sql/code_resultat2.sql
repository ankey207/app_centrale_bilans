select d.secteur,count(*) from (select a.REF_LIG,a.secteur,sum(try_convert(float,ltrim(rtrim(replace(replace(a.MNT_NET_EXO,' ',''),' ',''))))) as Valeur from (select distinct resu.REF_LIG,resu.MNT_NET_EXO,resu.COD_SYST,resu.GREF_REGCOM,
resu.MNT_NET_EXO_PRE,resu.CODE_NOTE,concat(activites.COD_SECT_ACTi,':',secteur_activite.LIB_SECT_ACTI) as secteur from 
resultat as resu inner join entreprise
on entreprise.GREF_REGCOM=resu.GREF_REGCOM inner join activites on activites.COD_CLS_ACTI=entreprise.COD_CLS_ACTI inner join
secteur_activite on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI) as a group by a.REF_LIG,a.secteur)
as d group by d.secteur order by d.secteur asc;
