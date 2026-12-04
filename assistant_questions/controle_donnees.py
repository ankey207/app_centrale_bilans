"""Contrôles locaux de qualité : aucune correction ni transmission au modèle."""

from dataclasses import dataclass
from pathlib import Path

import duckdb

from configurer_slayer import num
from APP.declarations_comptables import inspecter_coherence_declarations, messages_coherence_declarations


@dataclass(frozen=True)
class ControleCharges:
    nombre: int
    maximum: float | None
    comptes: tuple[str, ...]


def inspecter_charges(base: str | Path, seuil: float = 1e18) -> ControleCharges:
    """Signale les charges extrêmes ; le seuil est une alerte, pas une norme comptable.

    Les montants restent intégralement présents dans les modèles et les calculs.
    L'ouverture en lecture seule empêche aussi la création d'une base absente.
    """
    with duckdb.connect(str(base), read_only=True) as con:
        lignes = con.execute(f"""
            WITH charges AS (
                SELECT trim(NO_CPTE) AS compte, {num('MNT_CHRG_EXO')} AS montant
                FROM (SELECT DISTINCT * FROM comp_charges)
            )
            SELECT compte, count(*), max(abs(montant))
            FROM charges WHERE abs(montant) > ? GROUP BY compte ORDER BY compte
        """, [seuil]).fetchall()
    return ControleCharges(
        nombre=sum(ligne[1] for ligne in lignes),
        maximum=max((ligne[2] for ligne in lignes), default=None),
        comptes=tuple(ligne[0] or "Non renseigné" for ligne in lignes),
    )




@dataclass(frozen=True)
class ControleExercices:
    lignes: int
    entreprises: int
    tables: tuple[str, ...]


def inspecter_exercices(base: str | Path) -> ControleExercices:
    """Lignes dont l'exercice (AN_EXO) est absent ou n'est pas une année plausible : l'assistant les ignore."""
    from configurer_slayer import TABLES_MILLESIMEES, annee_valide
    with duckdb.connect(str(base), read_only=True) as con:
        presentes = {ligne[0] for ligne in con.execute(
            "SELECT table_name FROM information_schema.columns WHERE column_name = 'AN_EXO'").fetchall()}
        tables = [t for t in TABLES_MILLESIMEES if t in presentes]
        if not tables:
            return ControleExercices(0, 0, ())
        union = " UNION ALL ".join(f"SELECT '{t}' AS source, GREF_REGCOM FROM {t} WHERE ({annee_valide('AN_EXO')}) IS NULL"
                                   for t in tables)
        lignes, entreprises = con.execute(f"SELECT count(*), count(DISTINCT GREF_REGCOM) FROM ({union})").fetchone()
        sources = tuple(r[0] for r in con.execute(f"SELECT DISTINCT source FROM ({union}) ORDER BY 1").fetchall())
    return ControleExercices(lignes, entreprises, sources)


def inspecter_ca_negatifs(base: str | Path) -> list[tuple[int, int]]:
    """CA déclarés négatifs par exercice : conservés dans les totaux, exclus des répartitions par tranche de CA."""
    from configurer_slayer import chiffres_affaires_negatifs
    return chiffres_affaires_negatifs(base)
