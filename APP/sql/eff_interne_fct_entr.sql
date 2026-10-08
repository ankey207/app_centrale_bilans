select b.COD_CAT,b.M_nat,b.F_nat,b.M_autre_reg,b.F_autre_reg,b.M_hors_reg,b.F_hors_reg,b.total_eff_int,
b.M_nat_sal,b.F_nat_sal,b.M_autre_reg_sal,b.F_autre_reg_sal,b.M_hors_reg_sal,b.F_hors_reg_sal,b.total_sal_int
from ligne_cat_prof as l inner join 
(SELECT interne.COD_CAT,sum(try_convert(float,ltrim(rtrim(replace(replace(interne.EFECT_NAT_M_INT,' ',''),' ',''))))) as M_nat,sum(try_convert(float,ltrim(rtrim(replace(replace(interne.EFECT_NAT_F_INT,' ',''),' ',''))))) as F_nat,
sum(try_convert(float,ltrim(rtrim(replace(replace(interne.EFECT_UEMOA_M_INT,' ',''),' ',''))))) as M_autre_reg,sum(try_convert(float,ltrim(rtrim(replace(replace(interne.EFECT_UEMOA_F_INT,' ',''),' ',''))))) as F_autre_reg
,sum(try_convert(float,ltrim(rtrim(replace(replace(interne.EFECT_HORS_UEMOA_M_INT,' ',''),' ',''))))) as M_hors_reg ,sum(try_convert(float,ltrim(rtrim(replace(replace(interne.EFECT_HORS_UEMOA_F_INT,' ',''),' ',''))))) as F_hors_reg,
(sum(try_convert(float,ltrim(rtrim(replace(replace(interne.EFECT_UEMOA_M_INT,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(interne.EFECT_UEMOA_F_INT,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(interne.EFECT_HORS_UEMOA_M_INT,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(interne.EFECT_HORS_UEMOA_F_INT,' ',''),' ','')))))+
sum(try_convert(float,ltrim(rtrim(replace(replace(interne.EFECT_NAT_M_INT,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(interne.EFECT_NAT_F_INT,' ',''),' ','')))))) as total_eff_int,
sum(try_convert(float,ltrim(rtrim(replace(replace(interne.SAL_NAT_M,' ',''),' ',''))))) as M_nat_sal,sum(try_convert(float,ltrim(rtrim(replace(replace(interne.SAL_NAT_F,' ',''),' ',''))))) as F_nat_sal,
sum(try_convert(float,ltrim(rtrim(replace(replace(interne.SAL_UEMOA_M,' ',''),' ','')))))  as M_autre_reg_sal,sum(try_convert(float,ltrim(rtrim(replace(replace(interne.SAL_UEMOA_F,' ',''),' ',''))))) as F_autre_reg_sal
,sum(try_convert(float,ltrim(rtrim(replace(replace(interne.SAL_HORS_UEMOA_M,' ',''),' ',''))))) as M_hors_reg_sal ,sum(try_convert(float,ltrim(rtrim(replace(replace(interne.SAL_HORS_UEMOA_F,' ',''),' ',''))))) as F_hors_reg_sal,
(sum(try_convert(float,ltrim(rtrim(replace(replace(interne.SAL_NAT_M,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(interne.SAL_NAT_F,' ',''),' ','')))))+
sum(try_convert(float,ltrim(rtrim(replace(replace(interne.SAL_UEMOA_M,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(interne.SAL_UEMOA_F,' ',''),' ','')))))+
sum(try_convert(float,ltrim(rtrim(replace(replace(interne.SAL_HORS_UEMOA_M,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(interne.SAL_HORS_UEMOA_F,' ',''),' ','')))))) as total_sal_int 
FROM (select distinct effectif_interne_salaire.GREF_REGCOM,effectif_interne_salaire.AN_EXO,effectif_interne_salaire.COD_CAT,effectif_interne_salaire.EFECT_HORS_UEMOA_F_INT
,effectif_interne_salaire.EFECT_HORS_UEMOA_M_INT,effectif_interne_salaire.EFECT_NAT_F_INT,effectif_interne_salaire.EFECT_NAT_M_INT
,effectif_interne_salaire.EFECT_UEMOA_F_INT,effectif_interne_salaire.EFECT_UEMOA_M_INT
,effectif_interne_salaire.SAL_HORS_UEMOA_F,effectif_interne_salaire.SAL_HORS_UEMOA_M
,effectif_interne_salaire.SAL_NAT_F,effectif_interne_salaire.SAL_NAT_M
,effectif_interne_salaire.SAL_UEMOA_F,effectif_interne_salaire.SAL_UEMOA_M,effectif_interne_salaire.TOT_EFECT_INT
,effectif_interne_salaire.TOT_SAL,entreprise.CTROL_ENT
from effectif_interne_salaire  inner join 
entreprise on effectif_interne_salaire.GREF_REGCOM=entreprise.GREF_REGCOM where effectif_interne_salaire.COD_CAT in ('YA','YB','YC','YD','YE','YF','YG') and entreprise.CTROL_ENT='type_controle_entreprise')
as interne group by interne.COD_CAT) as b on l.COD_CAT=b.COD_CAT order by b.COD_CAT asc;


