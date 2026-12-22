select d.secteur,count(*) from (select b.secteur,b.code_entreprise,sum(try_convert(float,ltrim(rtrim(replace(replace(b.TOT_EFECT_EXT,' ',''),' ',''))))) as efectif_entreprise from (select distinct concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur,
effectif.NCC as code_entreprise,effectif.CODE,effectif.EFECT_HORS_UEMOA_F_EXT
,effectif.EFECT_HORS_UEMOA_M_EXT,effectif.EFECT_NAT_F_EXT,effectif.EFECT_NAT_M_EXT
,effectif.EFECT_UEMOA_F_EXT,effectif.EFECT_UEMOA_M_EXT
,effectif.FACT_F,effectif.FACT_M,effectif.TOT_EFECT_EXT
from effectif_externe_facture as effectif
inner join entreprise on effectif.NCC=entreprise.NCC inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite
on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI where effectif.CODE='YO') as b group by b.secteur,b.code_entreprise) as d group by d.secteur order by d.secteur asc;