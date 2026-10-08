select distinct 'YA' as variable,b.secteur,b.GREF_REGCOM as code_entreprise,'pas concerné' as montant_net,'pas concerné' as brut,sum(try_convert(float,ltrim(rtrim(replace(replace(b.TOT_EFECT_INT,' ',''),' ',''))))) as effectif,sum(try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_NAT_F_INT,' ',''),' ',''))))+try_convert(float,ltrim(rtrim(replace(replace(b.EFECT_NAT_M_INT,' ',''),' ',''))))) as personnel_ivoirien from
(select distinct concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur,
effectif.GREF_REGCOM,effectif.COD_CAT,effectif.EFECT_HORS_UEMOA_F_INT
,effectif.EFECT_HORS_UEMOA_M_INT,effectif.EFECT_NAT_F_INT,effectif.EFECT_NAT_M_INT
,effectif.EFECT_UEMOA_F_INT,effectif.EFECT_UEMOA_M_INT
,effectif.SAL_HORS_UEMOA_F,effectif.SAL_HORS_UEMOA_M
,effectif.SAL_NAT_F,effectif.SAL_NAT_M
,effectif.SAL_UEMOA_F,effectif.SAL_UEMOA_M,effectif.TOT_EFECT_INT
,effectif.TOT_SAL from effectif_interne_salaire as effectif
inner join entreprise on effectif.GREF_REGCOM=entreprise.GREF_REGCOM inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite
on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI where effectif.COD_CAT='YA' and activites.COD_SECT_ACTI LIKE 'code_division%') as b group by b.secteur,b.GREF_REGCOM