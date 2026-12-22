select b.CODE,b.M_nat,b.F_nat,b.M_autre_reg,b.F_autre_reg,b.M_hors_reg,b.F_hors_reg,b.total_eff_int,
b.M_nat_sal,b.F_nat_sal,b.M_autre_reg_sal,b.F_autre_reg_sal,b.M_hors_reg_sal,b.F_hors_reg_sal,b.total_sal_int
from ligne_cat_prof as l inner join 
(SELECT interne.CODE,sum({{nombre:interne.EFECT_NAT_M_INT}}) as M_nat,sum({{nombre:interne.EFECT_NAT_F_INT}}) as F_nat,
sum({{nombre:interne.EFECT_UEMOA_M_INT}}) as M_autre_reg,sum({{nombre:interne.EFECT_UEMOA_F_INT}}) as F_autre_reg
,sum({{nombre:interne.EFECT_HORS_UEMOA_M_INT}}) as M_hors_reg ,sum({{nombre:interne.EFECT_HORS_UEMOA_F_INT}}) as F_hors_reg,
sum({{nombre:interne.TOT_EFECT_INT}}) as total_eff_int,
sum({{nombre:interne.SAL_NAT_M}}) as M_nat_sal,sum({{nombre:interne.SAL_NAT_F}}) as F_nat_sal,
sum({{nombre:interne.SAL_UEMOA_M}})  as M_autre_reg_sal,sum({{nombre:interne.SAL_UEMOA_F}}) as F_autre_reg_sal
,sum({{nombre:interne.SAL_HORS_UEMOA_M}}) as M_hors_reg_sal ,sum({{nombre:interne.SAL_HORS_UEMOA_F}}) as F_hors_reg_sal,
sum({{nombre:interne.TOT_SAL}}) as total_sal_int
FROM (select distinct effectif_interne_salaire.NCC,effectif_interne_salaire.EXERCICE,effectif_interne_salaire.CODE,effectif_interne_salaire.EFECT_HORS_UEMOA_F_INT
,effectif_interne_salaire.EFECT_HORS_UEMOA_M_INT,effectif_interne_salaire.EFECT_NAT_F_INT,effectif_interne_salaire.EFECT_NAT_M_INT
,effectif_interne_salaire.EFECT_UEMOA_F_INT,effectif_interne_salaire.EFECT_UEMOA_M_INT
,effectif_interne_salaire.SAL_HORS_UEMOA_F,effectif_interne_salaire.SAL_HORS_UEMOA_M
,effectif_interne_salaire.SAL_NAT_F,effectif_interne_salaire.SAL_NAT_M
,effectif_interne_salaire.SAL_UEMOA_F,effectif_interne_salaire.SAL_UEMOA_M,effectif_interne_salaire.TOT_EFECT_INT
,effectif_interne_salaire.TOT_SAL,entreprise.CTROL_ENT
from effectif_interne_salaire  inner join 
entreprise on effectif_interne_salaire.NCC=entreprise.NCC where effectif_interne_salaire.CODE in ('YA','YB','YC','YD','YE','YF','YG') and entreprise.CTROL_ENT='type_controle_entreprise')
as interne group by interne.CODE) as b on l.CODE=b.CODE order by b.CODE asc;


