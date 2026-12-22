with lignes as (
select note.NCC,note.COD_PAYS,
try_cast(note.NBRE_PART as double) as nbre_part,
coalesce(try_cast(note.MNT_TOT_PART as double),0) as montant,
try_cast(note.CODE as double) as rang_ligne
from (select distinct note_13.CODE,note_13.NCC,note_13.ACTIONNAIRE,note_13.COD_PAYS,note_13.NBRE_PART,note_13.MNT_TOT_PART from note_13) as note
where note.COD_PAYS in (select COD_PAYS from pays)
and upper(trim(coalesce(note.ACTIONNAIRE,''))) not in ('TOTAL','APPORTEURS, CAPITAL NON APPELE')
and try_cast(note.NBRE_PART as double) is not null),
actionnaires as (
select lignes.*,row_number() over (partition by NCC order by nbre_part desc,rang_ligne asc nulls last,COD_PAYS) as rang_actionnaire
from lignes),
par_pays as (
select NCC,COD_PAYS,sum(nbre_part) as parts,sum(montant) as montant,min(rang_actionnaire) as rang_meilleur_actionnaire
from actionnaires group by NCC,COD_PAYS),
pays_retenu as (
select NCC,COD_PAYS as origine_actionaire_maj from
(select par_pays.*,row_number() over (partition by NCC order by parts desc,
{{proximite_pays}},montant desc,rang_meilleur_actionnaire) as rn
from par_pays) as classement where rn=1)
select d.secteur,count(*) from
(select pr.origine_actionaire_maj as origine_capitaux,a1.secteur,
sum(try_convert(float,ltrim(rtrim(replace(replace(a1.MNT_NET_EXO,' ',''),' ',''))))) as Capital from
(select distinct pas.CODE,concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur,
pas.NCC,pas.MNT_NET_EXO,pas.MNT_NET_EXO_PRE,pas.CODE_NOTE,pas.COD_SYST from passif as pas
inner join entreprise on pas.NCC=entreprise.NCC inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite
on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI where pas.CODE in ('CA','HA')) as a1
inner join pays_retenu as pr on a1.NCC=pr.NCC
group by pr.origine_actionaire_maj,a1.secteur) as d
group by d.secteur order by d.secteur asc;
