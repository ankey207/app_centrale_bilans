select b.REF_LIG,b.Valeur from ligne_resultat inner join
(select a.REF_LIG,sum(try_convert(float,ltrim(rtrim(replace(replace(a.MNT_NET_EXO,' ',''),' ',''))))) as Valeur from (select distinct a1.REF_LIG,a1.MNT_NET_EXO,a1.COD_SYST,a1.GREF_REGCOM,
a1.MNT_NET_EXO_PRE,a1.CODE_NOTE,entreprise.CTROL_ENT from resultat as a1 inner join 
entreprise on a1.GREF_REGCOM=entreprise.GREF_REGCOM where entreprise.CTROL_ENT='type_controle_entreprise') as a group by a.REF_LIG) as b on ligne_resultat.REF_LIG=b.REF_LIG;