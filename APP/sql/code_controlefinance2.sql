select d.secteur ,count(*) from
(select distinct b.origine_actionaire_maj as origine_capitaux,b.secteur,sum(try_convert(float,ltrim(rtrim(replace(replace(b.MNT_NET_EXO,' ',''),' ',''))))) over(partition by b.origine_actionaire_maj,b.secteur) Capital from
(select distinct a1.REF_LIG,a1.secteur,a1.GREF_REGCOM,a1.MNT_NET_EXO,a1.MNT_NET_EXO_PRE,a1.CODE_NOTE,a1.COD_SYST, 
a2.origine_actionaire_maj,a2.part_action_maj from
(select distinct pas.REF_LIG,concat(activites.COD_SECT_ACTI,':',secteur_activite.LIB_SECT_ACTI) as secteur,
pas.GREF_REGCOM,pas.MNT_NET_EXO,pas.MNT_NET_EXO_PRE,pas.CODE_NOTE,pas.COD_SYST from passif as pas
inner join entreprise on pas.GREF_REGCOM=entreprise.GREF_REGCOM inner join activites
on entreprise.COD_CLS_ACTI=activites.COD_CLS_ACTI inner join secteur_activite
on secteur_activite.COD_SECT_ACTI=activites.COD_SECT_ACTI where pas.REF_LIG in ('CA','HA')) as a1 inner join
(select distinct actionnaire.GREF_REGCOM,actionnaire.origine_actionaire_maj,actionnaire.part_action_maj from
(select distinct note.GREF_REGCOM,note.COD_PAYS as origine_actionaire_maj,max(note.NBRE_PART) over(partition by note.GREF_REGCOM) part_action_maj from
(SELECT distinct note_13.REF_LIG,note_13.GREF_REGCOM,note_13.RAISON_SOCIALE,note_13.COD_PAYS,note_13.COD_PAYS_AUTRE
,note_13.PAYS_RESIDENCE,note_13.NAT_ACT_PART,note_13.NBRE_PART,note_13.VALNOMI_PART,note_13.MNT_TOT_PART
,note_13.CESSION_REMB_EXO,note_13.COD_SYST FROM note_13 inner join pays on pays.COD_PAYS=note_13.COD_PAYS
inner join ligne_note_13
on note_13.REF_LIG=ligne_note_13.REF_LIG) as note WHERE ISNUMERIC(note.NBRE_PART)=1) as actionnaire) as a2
on a1.GREF_REGCOM=a2.GREF_REGCOM) as b WHERE ISNUMERIC(ltrim(rtrim(replace(replace(b.MNT_NET_EXO,' ',''),' ',''))))=1) as d group by d.secteur order by d.secteur asc;


