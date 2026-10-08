select b.code ,b.BRUT,b.NET from
(select a.REF_LIG as code,sum(try_convert(float,ltrim(rtrim(replace(replace(a.MNT_BRUT_EXO,' ',''),' ',''))))) as BRUT,sum(try_convert(float,ltrim(rtrim(replace(replace(a.MNT_NET_EXO,' ',''),' ',''))))) as NET from 
(select  a1.REF_LIG,a1.MNT_BRUT_EXO,a1.MNT_NET_EXO,a1.COD_SYST,a1.GREF_REGCOM,
a1.MNT_AMORT_DEPR_EXO,a1.MNT_NET_EXO_PRE,a1.CODE_NOTE,entreprise.CTROL_ENT from (select distinct actif.REF_LIG,actif.MNT_BRUT_EXO,actif.MNT_NET_EXO,actif.COD_SYST,actif.GREF_REGCOM,
actif.MNT_AMORT_DEPR_EXO,actif.MNT_NET_EXO_PRE,actif.CODE_NOTE from actif inner join
ligne_actifs on actif.REF_LIG=ligne_actifs.REF_LIG) as a1 inner join  entreprise
on a1.GREF_REGCOM=entreprise.GREF_REGCOM where entreprise.CTROL_ENT='type_controle_entreprise') as a group by a.REF_LIG ) as b order by b.code asc;
