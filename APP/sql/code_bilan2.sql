select e.secteur,count(*) from (select distinct b.CODE,b.secteur,sum(try_convert(float,ltrim(rtrim(replace(replace(b.MNT_NET_EXO,' ',''),' ',''))))) as net,sum(try_convert(float,ltrim(rtrim(replace(replace(b.MNT_BRUT_EXO,' ',''),' ',''))))) as brut,'actif' as var_type 
from (select distinct acti.CODE,concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur
,acti.NCC,acti.MNT_NET_EXO,acti.MNT_NET_EXO_PRE,acti.CODE_NOTE,acti.COD_SYST,acti.MNT_AMORT_DEPR_EXO,acti.MNT_BRUT_EXO
from (select actif.CODE,actif.NCC,actif.MNT_NET_EXO,actif.MNT_NET_EXO_PRE,actif.CODE_NOTE,actif.COD_SYST,actif.MNT_AMORT_DEPR_EXO,actif.MNT_BRUT_EXO from actif inner join
ligne_actifs on ligne_actifs.CODE=actif.CODE) as acti
inner join entreprise on acti.NCC=entreprise.NCC inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI) as b group by  b.CODE,b.secteur
union
select distinct b.CODE,b.secteur,sum(try_convert(float,ltrim(rtrim(replace(replace(b.MNT_NET_EXO,' ',''),' ',''))))) as net,0 as brut,'passif' as var_type from 
(select distinct pas.CODE,concat(activites.COD_SECT_ACTI,':',SECTEUR_ACTIVITE.LIB_SECT_ACTI) as secteur
,pas.NCC,pas.MNT_NET_EXO,pas.MNT_NET_EXO_PRE,pas.CODE_NOTE,pas.COD_SYST
from (select passif.CODE,passif.NCC,passif.MNT_NET_EXO,passif.MNT_NET_EXO_PRE,passif.CODE_NOTE,passif.COD_SYST from passif inner join
ligne_passifs on ligne_passifs.CODE=passif.CODE) as pas
inner join entreprise on pas.NCC=entreprise.NCC inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join SECTEUR_ACTIVITE on SECTEUR_ACTIVITE.COD_SECT_ACTI=activites.COD_SECT_ACTI) as b
group by  b.CODE,b.secteur) as e group by e.secteur order by e.secteur asc;