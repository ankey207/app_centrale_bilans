select e.secteur,count(*) from (select distinct b.REF_LIG,b.secteur,sum(try_convert(float,ltrim(rtrim(replace(replace(b.MNT_NET_EXO,' ',''),' ',''))))) as net,sum(try_convert(float,ltrim(rtrim(replace(replace(b.MNT_BRUT_EXO,' ',''),' ',''))))) as brut,'actif' as var_type 
from (select distinct acti.REF_LIG,concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur
,acti.GREF_REGCOM,acti.MNT_NET_EXO,acti.MNT_NET_EXO_PRE,acti.CODE_NOTE,acti.COD_SYST,acti.MNT_AMORT_DEPR_EXO,acti.MNT_BRUT_EXO
from (select actif.REF_LIG,actif.GREF_REGCOM,actif.MNT_NET_EXO,actif.MNT_NET_EXO_PRE,actif.CODE_NOTE,actif.COD_SYST,actif.MNT_AMORT_DEPR_EXO,actif.MNT_BRUT_EXO from actif inner join
ligne_actifs on ligne_actifs.REF_LIG=actif.REF_LIG) as acti
inner join entreprise on acti.GREF_REGCOM=entreprise.GREF_REGCOM inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI) as b group by  b.REF_LIG,b.secteur
union
select distinct b.REF_LIG,b.secteur,sum(try_convert(float,ltrim(rtrim(replace(replace(b.MNT_NET_EXO,' ',''),' ',''))))) as net,0 as brut,'passif' as var_type from 
(select distinct pas.REF_LIG,concat(activites.COD_SECT_ACTI,':',SECTEUR_ACTIVITE.LIB_SECT_ACTI) as secteur
,pas.GREF_REGCOM,pas.MNT_NET_EXO,pas.MNT_NET_EXO_PRE,pas.CODE_NOTE,pas.COD_SYST
from (select passif.REF_LIG,passif.GREF_REGCOM,passif.MNT_NET_EXO,passif.MNT_NET_EXO_PRE,passif.CODE_NOTE,passif.COD_SYST from passif inner join
ligne_passifs on ligne_passifs.REF_LIG=passif.REF_LIG) as pas
inner join entreprise on pas.GREF_REGCOM=entreprise.GREF_REGCOM inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join SECTEUR_ACTIVITE on SECTEUR_ACTIVITE.COD_SECT_ACTI=activites.COD_SECT_ACTI) as b
group by  b.REF_LIG,b.secteur) as e group by e.secteur order by e.secteur asc;