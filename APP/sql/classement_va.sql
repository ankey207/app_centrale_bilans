select distinct e.VA,f.SIGLE_ENT,f.NOM_ENT,rank() over(order by e.VA desc) rang_global ,f.COD_SECT_ACTI, rank() over(partition by f.COD_SECT_ACTI order by e.VA desc) rang_sect,
sum(e.VA) over(partition by f.COD_SECT_ACTI) sum_sect from
(select distinct ent.SIGLE_ENT,ent.NOM_ENT,ent.COD_SECT_ACTI,ent.GREF_REGCOM from entreprise as ent) as f,
(select a.GREF_REGCOM as code_ent,sum(try_convert(float,ltrim(rtrim(replace(replace(a.MNT_NET_EXO,' ',''),' ',''))))) as VA from (SELECT distinct * FROM resultat where resultat.REF_LIG='XC') as a group by a.GREF_REGCOM
union
select b2.code_ent as code_ent,(b1.VA_KX-b2.VA_JABDF) as VA from
(select a1.GREF_REGCOM as "code_ent",sum(try_convert(float,ltrim(rtrim(replace(replace(a1.MNT_NET_EXO,' ',''),' ',''))))) as VA_KX from (SELECT distinct * FROM resultat where resultat.REF_LIG='KX') as a1 group by a1.GREF_REGCOM) as b1 inner join
(select a2.GREF_REGCOM as code_ent,sum(try_convert(float,ltrim(rtrim(replace(replace(a2.MNT_NET_EXO,' ',''),' ',''))))) as VA_JABDF from (SELECT distinct *  FROM resultat where resultat.REF_LIG in ('JA','JB','JD','JF')) as a2 group by a2.GREF_REGCOM) as b2  on b1.code_ent=b2.code_ent) as e
 where f.GREF_REGCOM=e.code_ent order by e.VA desc;
 
 
