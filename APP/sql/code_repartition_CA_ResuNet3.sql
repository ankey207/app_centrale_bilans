select d.iden,d.secteur, count(*) from (select concat('XB','+','KA','+','KB') as iden,b.secteur,b.GREF_REGCOM as code_ent,sum(try_convert(float,ltrim(rtrim(replace(replace(b.MNT_NET_EXO,' ',''),' ',''))))) as montant from (select distinct resu.REF_LIG,concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur
,resu.GREF_REGCOM,resu.MNT_NET_EXO,resu.MNT_NET_EXO_PRE,resu.CODE_NOTE,resu.COD_SYST
from (select distinct * from resultat  where resultat.REF_LIG in ('XB','KA','KB')) as resu 
inner join entreprise on resu.GREF_REGCOM=entreprise.GREF_REGCOM inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite
on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI) as b group by b.secteur,b.GREF_REGCOM
union
select distinct concat('resu_net','_','id') as iden,resu.secteur,resu.code_ent,resu.VA as montant from 
(select distinct c3.secteur,c3.GREF_REGCOM as code_ent,sum(try_convert(float,ltrim(rtrim(replace(replace(c3.MNT_NET_EXO,' ',''),' ',''))))) as VA from (select distinct a3.REF_LIG,concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur
, a3.GREF_REGCOM,a3.MNT_NET_EXO,a3.MNT_NET_EXO_PRE,a3.CODE_NOTE,a3.COD_SYST from 
(SELECT distinct * FROM resultat where resultat.REF_LIG='XI') as a3 
inner join entreprise on a3.GREF_REGCOM=entreprise.GREF_REGCOM inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite
on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI) as c3 group by c3.secteur,c3.GREF_REGCOM
union
select distinct b2.secteur as secteur,b2.code_ent as code_ent,(b1.VA_KX-b2.VA_JABDFCE) as VA from
(select distinct c1.secteur,c1.GREF_REGCOM as code_ent,sum(try_convert(float,ltrim(rtrim(replace(replace(c1.MNT_NET_EXO,' ',''),' ',''))))) as VA_KX from (select distinct a1.REF_LIG,concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur
, a1.GREF_REGCOM,a1.MNT_NET_EXO,a1.MNT_NET_EXO_PRE,a1.CODE_NOTE,a1.COD_SYST from
(SELECT distinct * FROM resultat where REF_LIG='KX') as a1
inner join entreprise on a1.GREF_REGCOM=entreprise.GREF_REGCOM inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite
on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI) as c1 group by c1.secteur,c1.GREF_REGCOM) as b1 inner join
(select distinct c2.secteur,c2.GREF_REGCOM as code_ent,sum(try_convert(float,ltrim(rtrim(replace(replace(c2.MNT_NET_EXO,' ',''),' ',''))))) as VA_JABDFCE from (select distinct a2.REF_LIG,concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur
, a2.GREF_REGCOM,a2.MNT_NET_EXO,a2.MNT_NET_EXO_PRE,a2.CODE_NOTE,a2.COD_SYST from
(SELECT distinct * FROM resultat where REF_LIG in ('JA','JB','JD','JF','JC','JE')) as a2
inner join entreprise on a2.GREF_REGCOM=entreprise.GREF_REGCOM inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite
on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI) as c2 group by c2.secteur,c2.GREF_REGCOM) as b2  
on b1.code_ent=b2.code_ent) as resu) as d group by d.secteur,d.iden order by d.secteur,d.iden collate nocase;

