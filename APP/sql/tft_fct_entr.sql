select b.REF_LIG,ligne_tft.LIB_LIG,ligne_tft.RMQ,b.Valeur,ligne_tft.RANG from ligne_tft inner join
(select t.REF_LIG,sum(try_convert(float,ltrim(rtrim(replace(replace(t.MNT_EXO,' ',''),' ',''))))) as Valeur from 
(select distinct a1.REF_LIG,a1.MNT_EXO,a1.COD_SYST,a1.GREF_REGCOM,
a1.MNT_EXO_PRE,a1.CODE_NOTE,entreprise.CTROL_ENT from (select distinct tft.REF_LIG,tft.MNT_EXO,tft.COD_SYST,tft.GREF_REGCOM,
tft.MNT_EXO_PRE,tft.CODE_NOTE from tft inner join ligne_tft on tft.REF_LIG=ligne_tft.REF_LIG) as a1 inner join entreprise
on a1.GREF_REGCOM=entreprise.GREF_REGCOM where entreprise.CTROL_ENT='type_controle_entreprise') as t group by t.REF_LIG) as b on ligne_tft.REF_LIG=b.REF_LIG  order by try_cast(ligne_tft.RANG as double) asc;