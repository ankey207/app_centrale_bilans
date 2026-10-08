select distinct 'YO' as variable,b.secteur,b.code_entreprise,'pas concerné' as montant_net,'pas concerné' as brut,sum(try_convert(float,ltrim(rtrim(replace(replace(b.TOT_EFECT_EXT,' ',''),' ',''))))) as effectif,
sum(try_convert(float,ltrim(rtrim(replace(replace(EFECT_NAT_F_EXT,' ',''),' ',''))))+try_convert(float,ltrim(rtrim(replace(replace(EFECT_NAT_M_EXT,' ',''),' ',''))))) as personnel_ivoirien
from (select distinct concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur,
effectif.GREF_REGCOM as code_entreprise,effectif.COD_CAT,effectif.EFECT_HORS_UEMOA_F_EXT
,effectif.EFECT_HORS_UEMOA_M_EXT,effectif.EFECT_NAT_F_EXT,effectif.EFECT_NAT_M_EXT
,effectif.EFECT_UEMOA_F_EXT,effectif.EFECT_UEMOA_M_EXT
,effectif.FACT_F,effectif.FACT_M,effectif.TOT_EFECT_EXT from effectif_externe_facture as effectif
inner join entreprise on effectif.GREF_REGCOM=entreprise.GREF_REGCOM inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite
on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI where effectif.COD_CAT='YO' and activites.COD_SECT_ACTI LIKE 'code_division%') as b where ISNUMERIC(ltrim(rtrim(replace(replace(b.TOT_EFECT_EXT,' ',''),' ',''))))=1 group by b.secteur,b.code_entreprise 


