select b.code,b.NET from
(select a.REF_LIG as code,sum(try_convert(float,ltrim(rtrim(replace(replace(a.MNT_NET_EXO,' ',''),' ',''))))) as NET from 
(select  a1.REF_LIG,a1.MNT_NET_EXO,a1.COD_SYST,a1.GREF_REGCOM,a1.MNT_NET_EXO_PRE,a1.CODE_NOTE,entreprise.CTROL_ENT from (select distinct pas.REF_LIG,pas.MNT_NET_EXO,pas.COD_SYST,pas.GREF_REGCOM
,pas.MNT_NET_EXO_PRE,pas.CODE_NOTE from PASSIF as pas inner join
ligne_passifs on pas.REF_LIG=ligne_passifs.REF_LIG) as a1 inner join  entreprise
on a1.GREF_REGCOM=entreprise.GREF_REGCOM where entreprise.CTROL_ENT='type_controle_entreprise') as a group by a.REF_LIG) as b order by b.code asc;
