select b.COD_CAT,b.M_nat,b.F_nat,b.M_autre_reg,b.F_autre_reg,b.M_hors_reg,b.F_hors_reg,b.total_eff_ext,
b.fact_M,b.fact_F from ligne_cat_prof as l inner join 
(SELECT externe.COD_CAT,sum(try_convert(float,ltrim(rtrim(replace(replace(externe.EFECT_NAT_M_EXT,' ',''),' ',''))))) as M_nat,sum(try_convert(float,ltrim(rtrim(replace(replace(externe.EFECT_NAT_F_EXT,' ',''),' ',''))))) as F_nat,
sum(try_convert(float,ltrim(rtrim(replace(replace(externe.EFECT_UEMOA_M_EXT,' ',''),' ',''))))) as M_autre_reg,sum(try_convert(float,ltrim(rtrim(replace(replace(externe.EFECT_UEMOA_F_EXT,' ',''),' ',''))))) as F_autre_reg
,sum(try_convert(float,ltrim(rtrim(replace(replace(externe.EFECT_HORS_UEMOA_M_EXT,' ',''),' ',''))))) as M_hors_reg ,sum(try_convert(float,ltrim(rtrim(replace(replace(externe.EFECT_HORS_UEMOA_F_EXT,' ',''),' ',''))))) as F_hors_reg,
(sum(try_convert(float,ltrim(rtrim(replace(replace(externe.EFECT_NAT_M_EXT,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(externe.EFECT_NAT_F_EXT,' ',''),' ','')))))+
sum(try_convert(float,ltrim(rtrim(replace(replace(externe.EFECT_UEMOA_M_EXT,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(externe.EFECT_UEMOA_F_EXT,' ',''),' ','')))))
+sum(try_convert(float,ltrim(rtrim(replace(replace(externe.EFECT_HORS_UEMOA_M_EXT,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(externe.EFECT_HORS_UEMOA_F_EXT,' ',''),' ','')))))) as total_eff_ext,
sum(try_convert(float,ltrim(rtrim(replace(replace(externe.FACT_M,' ',''),' ',''))))) as fact_M,sum(try_convert(float,ltrim(rtrim(replace(replace(externe.FACT_F,' ',''),' ',''))))) as fact_F
FROM (select distinct effectif_externe_facture.GREF_REGCOM,effectif_externe_facture.AN_EXO,effectif_externe_facture.COD_CAT,effectif_externe_facture.EFECT_HORS_UEMOA_F_EXT
,effectif_externe_facture.EFECT_HORS_UEMOA_M_EXT,effectif_externe_facture.EFECT_NAT_F_EXT,effectif_externe_facture.EFECT_NAT_M_EXT
,effectif_externe_facture.EFECT_UEMOA_F_EXT,effectif_externe_facture.EFECT_UEMOA_M_EXT
,effectif_externe_facture.TOT_EFECT_EXT,effectif_externe_facture.FACT_F,effectif_externe_facture.FACT_M,entreprise.CTROL_ENT
from effectif_externe_facture  inner join entreprise on effectif_externe_facture.GREF_REGCOM=entreprise.GREF_REGCOM
where effectif_externe_facture.COD_CAT in ('YH','YI','YJ','YK','YL','YM','YN','YO') and entreprise.CTROL_ENT='type_controle_entreprise') 
as externe group by externe.COD_CAT) as b on l.COD_CAT=b.COD_CAT order by b.COD_CAT asc;



