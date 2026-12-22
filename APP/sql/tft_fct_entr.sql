select b.CODE,ligne_tft.LIB_LIG,ligne_tft.RMQ,b.Valeur,ligne_tft.RANG from ligne_tft inner join
(select t.CODE,sum(try_convert(float,ltrim(rtrim(replace(replace(t.MNT_EXO,' ',''),' ',''))))) as Valeur from 
(select distinct a1.CODE,a1.MNT_EXO,a1.COD_SYST,a1.NCC,
a1.MNT_EXO_PRE,a1.CODE_NOTE,entreprise.CTROL_ENT from (select distinct tft.CODE,tft.MNT_EXO,tft.COD_SYST,tft.NCC,
tft.MNT_EXO_PRE,tft.CODE_NOTE from tft inner join ligne_tft on tft.CODE=ligne_tft.CODE) as a1 inner join entreprise
on a1.NCC=entreprise.NCC where entreprise.CTROL_ENT='type_controle_entreprise') as t group by t.CODE) as b on ligne_tft.CODE=b.CODE  order by try_cast(ligne_tft.RANG as double) asc;