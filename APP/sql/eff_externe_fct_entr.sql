select b.CODE,b.M_nat,b.F_nat,b.M_autre_reg,b.F_autre_reg,b.M_hors_reg,b.F_hors_reg,b.total_eff_ext,
b.fact_M,b.fact_F from ligne_cat_prof as l inner join 
(SELECT externe.CODE,sum({{nombre:externe.EFECT_NAT_M_EXT}}) as M_nat,sum({{nombre:externe.EFECT_NAT_F_EXT}}) as F_nat,
sum({{nombre:externe.EFECT_UEMOA_M_EXT}}) as M_autre_reg,sum({{nombre:externe.EFECT_UEMOA_F_EXT}}) as F_autre_reg
,sum({{nombre:externe.EFECT_HORS_UEMOA_M_EXT}}) as M_hors_reg ,sum({{nombre:externe.EFECT_HORS_UEMOA_F_EXT}}) as F_hors_reg,
sum({{nombre:externe.TOT_EFECT_EXT}}) as total_eff_ext,
sum({{nombre:externe.FACT_M}}) as fact_M,sum({{nombre:externe.FACT_F}}) as fact_F
FROM (select distinct effectif_externe_facture.NCC,effectif_externe_facture.EXERCICE,effectif_externe_facture.CODE,effectif_externe_facture.EFECT_HORS_UEMOA_F_EXT
,effectif_externe_facture.EFECT_HORS_UEMOA_M_EXT,effectif_externe_facture.EFECT_NAT_F_EXT,effectif_externe_facture.EFECT_NAT_M_EXT
,effectif_externe_facture.EFECT_UEMOA_F_EXT,effectif_externe_facture.EFECT_UEMOA_M_EXT
,effectif_externe_facture.TOT_EFECT_EXT,effectif_externe_facture.FACT_F,effectif_externe_facture.FACT_M,entreprise.CTROL_ENT
from effectif_externe_facture  inner join entreprise on effectif_externe_facture.NCC=entreprise.NCC
where effectif_externe_facture.CODE in ('YH','YI','YJ','YK','YL','YM','YN','YO') and entreprise.CTROL_ENT='type_controle_entreprise') 
as externe group by externe.CODE) as b on l.CODE=b.CODE order by b.CODE asc;



