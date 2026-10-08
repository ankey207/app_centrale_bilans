select distinct b.variable as variable,b.secteur,b.GREF_REGCOM as code_entreprise,sum(try_convert(float,ltrim(rtrim(replace(replace(b.MNT_CHRG_EXO,' ',''),' ',''))))) as montant_net
, 'pas concerné' as brut,'pas concerné' as effectif,'pas concerné' as  personnel_ivoirien from 
(select distinct concat('frais','_',charge.NO_CPTE) as variable,concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur,charge.GREF_REGCOM,charge.MNT_CHRG_EXO,charge.MNT_CHRG_EXO_PRE
from (SELECT distinct * FROM comp_charges where COMP_CHARGES.NO_CPTE in ('JE','RM')) as charge 
inner join entreprise on charge.GREF_REGCOM=entreprise.GREF_REGCOM inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite
on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI where activites.COD_SECT_ACTI LIKE 'code_division%') as b group by b.secteur,b.GREF_REGCOM,b.variable