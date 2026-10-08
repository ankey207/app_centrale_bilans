SELECT concat('Entreprises concernées','') as type ,count(*) as nombre FROM (SELECT distinct GREF_REGCOM FROM entreprise where SYS_PRAT!='') as ent
union
SELECT concat('Entreprises utilisant le système comptable normal','') as type ,count(*) as nombre FROM ( SELECT distinct GREF_REGCOM FROM entreprise where entreprise.SYS_PRAT='NORMAL') as ent
union
SELECT concat('Entreprises utilisant le système comptable SMT','') as type ,count(*) as nombre FROM (SELECT distinct GREF_REGCOM FROM entreprise  where entreprise.SYS_PRAT in ('S.M.T.','SMT')) as ent;