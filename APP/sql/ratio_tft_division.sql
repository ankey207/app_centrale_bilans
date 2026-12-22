select b.CODE as variable,b.secteur,b.NCC as code_entreprise,
sum(try_cast(nullif(replace(replace(replace(trim(cast(b.MNT_EXO as varchar)),' ',''),chr(160),''),',','.'),'') as double)) as montant_net,
'pas concerne' as brut,'pas concerne' as effectif,'pas concerne' as personnel_ivoirien
from (
select distinct t.CODE,t.NCC,t.MNT_EXO,t.MNT_EXO_PRE,t.CODE_NOTE,t.COD_SYST,
concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur
from tft as t
inner join entreprise on t.NCC=entreprise.NCC
inner join activites on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI
inner join secteur_activite on activites.COD_SECT_ACTI=secteur_activite.COD_SECT_ACTI
where t.CODE in ('FA','FN') and upper(trim(entreprise.SYS_PRAT))='NORMAL' and activites.COD_SECT_ACTI LIKE 'code_division%'
) as b group by b.CODE,b.secteur,b.NCC;
