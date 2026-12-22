select b.code ,b.BRUT,b.NET from
(select a.CODE as code,sum({{nombre:a.MNT_BRUT_EXO}}) as BRUT,sum({{nombre:a.MNT_NET_EXO}}) as NET from
(select  a1.CODE,a1.MNT_BRUT_EXO,a1.MNT_NET_EXO,a1.COD_SYST,a1.NCC,
a1.MNT_AMORT_DEPR_EXO,a1.MNT_NET_EXO_PRE,a1.CODE_NOTE,entreprise.CTROL_ENT from (select distinct actif.CODE,actif.MNT_BRUT_EXO,actif.MNT_NET_EXO,actif.COD_SYST,actif.NCC,
actif.MNT_AMORT_DEPR_EXO,actif.MNT_NET_EXO_PRE,actif.CODE_NOTE from actif inner join
ligne_actifs on actif.CODE=ligne_actifs.CODE) as a1 inner join  entreprise
on a1.NCC=entreprise.NCC where entreprise.CTROL_ENT='type_controle_entreprise') as a group by a.CODE ) as b order by b.code asc;
