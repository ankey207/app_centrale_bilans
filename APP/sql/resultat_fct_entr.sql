select b.CODE,b.Valeur from ligne_resultat inner join
(select a.CODE,sum(try_convert(float,ltrim(rtrim(replace(replace(a.MNT_NET_EXO,' ',''),' ',''))))) as Valeur from (select distinct a1.CODE,a1.MNT_NET_EXO,a1.COD_SYST,a1.NCC,
a1.MNT_NET_EXO_PRE,a1.CODE_NOTE,entreprise.CTROL_ENT from resultat as a1 inner join 
entreprise on a1.NCC=entreprise.NCC where entreprise.CTROL_ENT='type_controle_entreprise') as a group by a.CODE) as b on ligne_resultat.CODE=b.CODE;