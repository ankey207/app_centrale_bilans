select d.secteur,count(*) from (select b.CODE,b.secteur,b.Valeur,ligne_tft.RANG from ligne_tft inner join
(select a1.CODE,a1.secteur,sum(try_convert(float,ltrim(rtrim(replace(replace(a1.MNT_EXO,' ',''),' ',''))))) as Valeur from (select t.CODE,t.MNT_EXO,t.COD_SYST,t.NCC,
t.MNT_EXO_PRE,t.CODE_NOTE,concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur 
from tft as t inner join entreprise
on entreprise.NCC=t.NCC inner join activites on activites.COD_CLS_ACTI=entreprise.COD_CLS_ACTI inner join
secteur_activite on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI) as a1
 group by a1.CODE,a1.secteur) as b on ligne_tft.CODE=b.CODE) as d
group by d.secteur order by d.secteur asc;