select d.secteur,count(*) from (select distinct b.COD_CAT,b.secteur,sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_NAT_M_EXT,' ',''),' ',''))))) as eff_M_nat,sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_NAT_F_EXT,' ',''),' ',''))))) as eff_F_nat ,
sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_UEMOA_F_EXT,' ',''),' ',''))))) as eff_F_uemoa,sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_UEMOA_M_EXT,' ',''),' ',''))))) as eff_M_uemoa
,sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_HORS_UEMOA_F_EXT,' ',''),' ',''))))) as eff_F_hors_uemoa,sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_HORS_UEMOA_M_EXT,' ',''),' ',''))))) as eff_M_hors_uemoa,
(sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_NAT_M_EXT,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_NAT_F_EXT,' ',''),' ','')))))+
sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_UEMOA_F_EXT,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_UEMOA_M_EXT,' ',''),' ','')))))+
sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_HORS_UEMOA_F_EXT,' ',''),' ','')))))+sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_HORS_UEMOA_M_EXT,' ',''),' ','')))))) as total_eff
,sum(try_convert(float,ltrim(rtrim(replace(replace(b.FACT_F,' ',''),' ',''))))) as fact_F,sum(try_convert(float,ltrim(rtrim(replace(replace(b.FACT_M,' ',''),' ',''))))) as fact_M from
(select distinct concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur,
effectif.GREF_REGCOM,effectif.COD_CAT,effectif.EFECT_HORS_UEMOA_F_EXT
,effectif.EFECT_HORS_UEMOA_M_EXT,effectif.EFECT_NAT_F_EXT,effectif.EFECT_NAT_M_EXT
,effectif.EFECT_UEMOA_F_EXT,effectif.EFECT_UEMOA_M_EXT
,effectif.TOT_EFECT_EXT,effectif.FACT_F,effectif.FACT_M
from effectif_externe_facture as effectif
inner join entreprise on effectif.GREF_REGCOM=entreprise.GREF_REGCOM inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite
on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI) as b group by  b.COD_CAT,b.secteur) as d group by d.secteur order by d.secteur asc;