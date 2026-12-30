# -*- coding: utf-8 -*-
"""
Acces DuckDB pour la version web.

Ce module garde volontairement la meme surface que Acces_sql.py afin de
reutiliser le moteur de production existant avec un minimum de changements.
"""

from __future__ import annotations

import gc
import hashlib
import os
import re
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable

import duckdb

from population_entreprises import preparer_population


_SESSION_STATE = threading.local()


class DuckDBQuerySession:
    def __init__(self):
        self.connections: dict[str, duckdb.DuckDBPyConnection] = {}
        self.cache: dict[tuple[str, str, tuple[str, str] | None], list] = {}
        self.ratio_tables: dict[tuple[str, str, tuple[str, str]], str] = {}

    def get_connection(self, database_path: str):
        key = str(Path(database_path).resolve())
        if key not in self.connections:
            connection = duckdb.connect(database_path, read_only=True)
            try:
                preparer_population(connection)
            except Exception:
                connection.close()
                raise
            self.connections[key] = connection
        return self.connections[key]

    def close(self):
        for connection in self.connections.values():
            connection.close()
        self.connections.clear()
        self.cache.clear()
        self.ratio_tables.clear()


@contextmanager
def session_sql():
    """Reutilise les connexions et resultats SQL pendant une production."""
    previous_session = getattr(_SESSION_STATE, "session", None)
    session = DuckDBQuerySession()
    _SESSION_STATE.session = session
    try:
        yield session
    finally:
        session.close()
        _SESSION_STATE.session = previous_session


def _current_session() -> DuckDBQuerySession | None:
    return getattr(_SESSION_STATE, "session", None)


def test_connexion1(database_path: str, user: str = "", password: str = ""):
    """Teste l'ouverture d'une base DuckDB.

    Les arguments user/password sont conserves pour compatibilite avec
    l'ancienne interface SQL Server, mais DuckDB local ne les utilise pas.
    """
    if not database_path:
        return "Aucun fichier DuckDB renseigne"

    try:
        connex = duckdb.connect(database_path, read_only=True)
        connex.close()
        return None
    except Exception as err:
        return str(err)


def test_connexion2(database_path: str, user: str = "", password: str = "", bd_name: str = ""):
    """Compatibilite avec l'ancien test de base SQL Server."""
    return test_connexion1(database_path, user, password)


def connexion_sql(database_path: str, user: str = "", password: str = "", bd_name: str = ""):
    """Retourne une connexion DuckDB et un curseur compatible."""
    try:
        connex = duckdb.connect(database_path, read_only=True)
        curseur = connex.cursor()
        try:
            preparer_population(connex)
            preparer_population(curseur)
        except Exception:
            curseur.close()
            connex.close()
            raise
        return connex, curseur
    except Exception as err:
        print(err)
        raise


def _script_dir() -> Path:
    return Path(__file__).resolve().parent / "sql"


def _read_sql_script(script_path: Path) -> str:
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return script_path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return script_path.read_text(encoding="utf-8", errors="replace")


def _prepare_query(query: str, replace: list | None = None) -> str:
    from declarations_comptables import nombre_sql
    query = re.sub(r"\{\{nombre:([A-Za-z_][A-Za-z0-9_.]*)\}\}", lambda m: nombre_sql(m.group(1)), query)
    if "{{contributions_ca_rn}}" in query:
        from declarations_comptables import contributions_ca_rn_sql
        query = query.replace("{{contributions_ca_rn}}", contributions_ca_rn_sql())
    if "{{proximite_pays}}" in query:
        from declarations_comptables import proximite_pays_sql
        query = query.replace("{{proximite_pays}}", proximite_pays_sql())
    if "{{lignes_actionnaires}}" in query:
        from declarations_comptables import lignes_actionnaires_sql
        query = query.replace("{{lignes_actionnaires}}", lignes_actionnaires_sql())
    if replace:
        search_value = "" if replace[0] is None else str(replace[0])
        replacement_value = "" if replace[1] is None else str(replace[1])
        query = query.replace(search_value, replacement_value)

    # Adaptations T-SQL simples vers DuckDB. Les scripts plus complexes devront
    # etre valides un par un avec les donnees reelles.
    query = query.replace("[", "").replace("]", "")
    query = _convert_try_convert_float(query)
    query = _convert_isnumeric(query)
    return query


def _prepare_ratio_batch_query(query: str) -> str:
    """Retire uniquement le filtre secteur/division des scripts ratio."""
    requete_filtree = query
    replacements = (
        " and activites.COD_SECT_ACTI LIKE 'code_division%'",
        " and activites.COD_SECT_ACTI='code_secteur'",
        " where activites.COD_SECT_ACTI LIKE 'code_division%'",
        " where activites.COD_SECT_ACTI='code_secteur'",
    )
    for pattern in replacements:
        query = query.replace(pattern, "")
    if query == requete_filtree:
        # Sans filtre reconnu, le lot serait limité au code fictif du script, donc vide.
        raise ValueError("Filtre d'unité introuvable dans le script de ratios.")
    return _prepare_query(query)


def _sector_from_ratio_row(row) -> str:
    sector = "" if row[1] is None else str(row[1])
    return sector.split(":", 1)[0].strip()


def lancement_ratio_batch_sql(
    serveur_name: str,
    user: str,
    password: str,
    bd_name: str,
    fichier_script: str,
    mode: str,
    code: str,
):
    """Execute un script ratio une seule fois pour toutes les unites, puis lit celle demandee.

    Les versions _division et _secteur d'un script ne different que par leur filtre (verifie par les tests) :
    elles partagent la meme table temporaire, triee par activite, le temps de la production.
    """
    session = _current_session()
    if session is None:
        if mode == "division":
            return lancement_scripts_sql(
                serveur_name,
                user,
                password,
                bd_name,
                [fichier_script],
                replace=["code_division%", f"{code}%"],
            )
        return lancement_scripts_sql(
            serveur_name,
            user,
            password,
            bd_name,
            [fichier_script],
            replace=["code_secteur", code],
        )

    database_path = serveur_name or bd_name
    connection = session.get_connection(database_path)
    script_path = _script_dir() / fichier_script
    batch_family = (
        fichier_script
        .replace("_division.sql", ".sql")
        .replace("_secteur.sql", ".sql")
    )
    cache_key = (str(Path(database_path).resolve()), batch_family, ("ratio_batch", "all"))

    print(f"Lancement de la requete DuckDB: {fichier_script}")
    if cache_key not in session.ratio_tables:
        req = _prepare_ratio_batch_query(_read_sql_script(script_path)).rstrip().rstrip(";")
        table_hash = hashlib.md5("|".join(cache_key[:2]).encode("utf-8")).hexdigest()[:16]
        table_name = f"tmp_ratio_{table_hash}"
        try:
            connection.execute(
                f"""
                CREATE TEMP TABLE {table_name} AS
                SELECT *, upper(split_part(CAST(secteur AS VARCHAR), ':', 1)) AS code_unite
                FROM ({req}) AS lot
                ORDER BY code_unite, code_entreprise, variable
                """
            )
            session.ratio_tables[cache_key] = table_name
        except Exception as err:
            print(f"La requete a echoue: {fichier_script}")
            print(err)
            raise

    table_name = session.ratio_tables[cache_key]
    code_normalise = str(code).strip().upper()
    condition, valeur = ("LIKE", f"{code_normalise}%") if mode == "division" else ("=", code_normalise)
    resultat_req = connection.execute(
        f"""
        SELECT * EXCLUDE (code_unite)
        FROM {table_name}
        WHERE code_unite {condition} ?
        ORDER BY code_unite, code_entreprise, variable
        """,
        [valeur],
    ).fetchall()
    print("Succes de la requete")
    return [resultat_req]


def _convert_isnumeric(query: str) -> str:
    """Convertit ISNUMERIC(expr)=1 en test DuckDB via try_cast."""
    needle = "isnumeric("
    result = []
    index = 0
    lowered = query.lower()

    while True:
        start = lowered.find(needle, index)
        if start == -1:
            result.append(query[index:])
            break

        result.append(query[index:start])
        expr_start = start + len(needle)
        depth = 1
        pos = expr_start

        while pos < len(query):
            char = query[pos]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    expr = query[expr_start:pos].strip()
                    after = pos + 1
                    while after < len(query) and query[after].isspace():
                        after += 1
                    if query[after : after + 2] == "=1":
                        result.append(f"try_cast({expr} AS DOUBLE) IS NOT NULL")
                        index = after + 2
                    elif query[after : after + 3].replace(" ", "") == "=1":
                        result.append(f"try_cast({expr} AS DOUBLE) IS NOT NULL")
                        index = after + 3
                    else:
                        result.append(f"try_cast({expr} AS DOUBLE) IS NOT NULL")
                        index = pos + 1
                    break
            pos += 1
        else:
            result.append(query[start:])
            break

    return "".join(result)


def _convert_try_convert_float(query: str) -> str:
    """Convertit try_convert(float, expr) en coalesce(try_cast(expr AS DOUBLE), 0).

    Sous SQL Server, TRY_CONVERT(float, '') vaut 0 alors que DuckDB renvoie
    NULL pour une valeur vide. Sans le coalesce, une somme portant uniquement
    sur des montants vides vaut NULL et le moteur Python (qui additionne et
    compare les resultats) echoue.
    """
    needle = "try_convert(float,"
    result = []
    index = 0
    lowered = query.lower()

    while True:
        start = lowered.find(needle, index)
        if start == -1:
            result.append(query[index:])
            break

        result.append(query[index:start])
        expr_start = start + len(needle)
        depth = 1
        pos = expr_start

        while pos < len(query):
            char = query[pos]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    expr = query[expr_start:pos].strip()
                    result.append(f"coalesce(try_cast({expr} AS DOUBLE), 0)")
                    index = pos + 1
                    break
            pos += 1
        else:
            result.append(query[start:])
            break

    return "".join(result)


def lancement_scripts_sql(
    serveur_name: str,
    user: str,
    password: str,
    bd_name: str,
    liste_file_script: list,
    replace: list | None = None,
):
    """Execute une liste de scripts SQL sur DuckDB.

    Par compatibilite, `serveur_name` represente ici le chemin du fichier
    DuckDB. Si `serveur_name` est vide, `bd_name` est utilise comme fallback.
    """
    database_path = serveur_name or bd_name
    liste_resultats = []
    chemin_acces = _script_dir()
    session = _current_session()

    if session is not None:
        connection = session.get_connection(database_path)
        replace_key = None
        if replace:
            replace_key = (
                "" if replace[0] is None else str(replace[0]),
                "" if replace[1] is None else str(replace[1]),
            )

        for fichier_script in liste_file_script:
            script_path = chemin_acces / fichier_script
            cache_key = (str(Path(database_path).resolve()), fichier_script, replace_key)
            cacheable = (
                replace_key is not None
                and replace_key[0] in {"code_secteur", "type_controle_entreprise"}
            )
            print(f"Lancement de la requete DuckDB: {fichier_script}")
            if cacheable and cache_key in session.cache:
                liste_resultats.append(session.cache[cache_key])
                print("Succes de la requete")
                continue

            req = _prepare_query(_read_sql_script(script_path), replace=replace)
            try:
                resultat_req = list(connection.execute(req).fetchall())
                if cacheable:
                    session.cache[cache_key] = resultat_req
                liste_resultats.append(resultat_req)
                print("Succes de la requete")
            except Exception as err:
                print(f"La requete a echoue: {fichier_script}")
                print(err)
                raise
        return liste_resultats

    connex_sql, curseur_sql = connexion_sql(database_path, user, password, bd_name)

    try:
        for fichier_script in liste_file_script:
            script_path = chemin_acces / fichier_script
            req = _prepare_query(_read_sql_script(script_path), replace=replace)

            try:
                print(f"Lancement de la requete DuckDB: {fichier_script}")
                resultat_req = list(curseur_sql.execute(req).fetchall())
                liste_resultats.append(resultat_req)
                print("Succes de la requete")
            except Exception as err:
                print(f"La requete a echoue: {fichier_script}")
                print(err)
                raise
    finally:
        curseur_sql.close()
        connex_sql.close()
        del curseur_sql
        del connex_sql
        gc.collect()

    return liste_resultats
