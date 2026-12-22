select b.code,b.NET from
(select a.CODE as code,sum({{nombre:a.MNT_NET_EXO}}) as NET from
(select  a1.CODE,a1.MNT_NET_EXO,a1.COD_SYST,a1.NCC,a1.MNT_NET_EXO_PRE,a1.CODE_NOTE,entreprise.CTROL_ENT from (select distinct pas.CODE,pas.MNT_NET_EXO,pas.COD_SYST,pas.NCC
,pas.MNT_NET_EXO_PRE,pas.CODE_NOTE from PASSIF as pas inner join
ligne_passifs on pas.CODE=ligne_passifs.CODE) as a1 inner join  entreprise
on a1.NCC=entreprise.NCC where entreprise.CTROL_ENT='type_controle_entreprise') as a group by a.CODE) as b order by b.code asc;
