select d.secteur,count(*) from (select distinct b.COD_CAT,b.secteur,sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_NAT_M_INT,' ',''),' ',''))))) as eff_M_nat,sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_NAT_F_INT,' ',''),' ',''))))) as eff_F_nat ,
sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_UEMOA_F_INT,' ',''),' ',''))))) as eff_F_uemoa,sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_UEMOA_M_INT,' ',''),' ',''))))) as eff_M_uemoa
,sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_HORS_UEMOA_F_INT,' ',''),' ',''))))) as eff_F_hors_uemoa,sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_HORS_UEMOA_M_INT,' ',''),' ',''))))) as eff_M_hors_uemoa,(sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_NAT_M_INT,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_NAT_F_INT,' ',''),' ','')))))+
sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_UEMOA_F_INT,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_UEMOA_M_INT,' ',''),' ','')))))+
sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_HORS_UEMOA_F_INT,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_HORS_UEMOA_M_INT,' ',''),' ','')))))) as total_eff
,sum(try_convert(float,ltrim(rtrim(replace(replace(b.SAL_NAT_F,' ',''),' ',''))))) as sal_F_nat,sum(try_convert(float,ltrim(rtrim(replace(replace(b.SAL_NAT_M,' ',''),' ',''))))) as sal_M_nat,
sum(try_convert(float,ltrim(rtrim(replace(replace(b.SAL_UEMOA_F,' ',''),' ',''))))) as sal_F_uemoa,sum(try_convert(float,ltrim(rtrim(replace(replace(b.SAL_UEMOA_M,' ',''),' ',''))))) as sal_M_uemoa,sum(try_convert(float,ltrim(rtrim(replace(replace(b.SAL_HORS_UEMOA_F,' ',''),' ',''))))) as sal_F_hors_uemoa
,sum(try_convert(float,ltrim(rtrim(replace(replace(b.SAL_HORS_UEMOA_M,' ',''),' ',''))))) as sal_M_hors_uemoa,(sum(try_convert(float,ltrim(rtrim(replace(replace(b.SAL_UEMOA_M,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(b.SAL_UEMOA_F,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(b.SAL_HORS_UEMOA_M,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(b.SAL_HORS_UEMOA_F,' ',''),' ','')))))+
sum(try_convert(float,ltrim(rtrim(replace(replace(b.SAL_NAT_M,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(b.SAL_NAT_F,' ',''),' ','')))))) as sal_total from
(select distinct concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur,
effectif.GREF_REGCOM,effectif.COD_CAT,effectif.EFECT_HORS_UEMOA_F_INT
,effectif.EFECT_HORS_UEMOA_M_INT,effectif.EFECT_NAT_F_INT,effectif.EFECT_NAT_M_INT
,effectif.EFECT_UEMOA_F_INT,effectif.EFECT_UEMOA_M_INT
,effectif.SAL_HORS_UEMOA_F,effectif.SAL_HORS_UEMOA_M
,effectif.SAL_NAT_F,effectif.SAL_NAT_M
,effectif.SAL_UEMOA_F,effectif.SAL_UEMOA_M,effectif.TOT_EFECT_INT
,effectif.TOT_SAL
from effectif_interne_salaire as effectif
inner join entreprise on effectif.GREF_REGCOM=entreprise.GREF_REGCOM inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite
on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI) as b group by  b.COD_CAT,b.secteur) as d group by d.secteur order by d.secteur asc;