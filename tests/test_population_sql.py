import sys
import tempfile
import unittest
from pathlib import Path

import duckdb


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "APP"))
import Acces_duckdb as access


class PopulationSQLTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.database = str(Path(self.directory.name) / "population.duckdb")
        with duckdb.connect(self.database) as connection:
            connection.execute("""
                CREATE TABLE entreprise (
                    GREF_REGCOM VARCHAR, NOM_ENT VARCHAR, SIGLE_ENT VARCHAR,
                    COD_CLS_ACTI VARCHAR, COD_SECT_ACTI VARCHAR,
                    COD_DIV_ACTI VARCHAR, SYS_PRAT VARCHAR
                );
                CREATE TABLE activites (
                    COD_CLS_ACTI VARCHAR, LIB_CLS_ACTI VARCHAR, COD_SECT_ACTI VARCHAR
                );
                CREATE TABLE secteur_activite (
                    COD_SECT_ACTI VARCHAR, LIB_SECT_ACTI VARCHAR, COD_SDIV_ACTI VARCHAR
                );
                CREATE TABLE sous_division_activite (
                    COD_SDIV_ACTI VARCHAR, LIB_SDIV_ACTI VARCHAR, COD_DIV_ACTI VARCHAR
                );
                CREATE TABLE resultat (
                    GREF_REGCOM VARCHAR, REF_LIG VARCHAR,
                    MNT_NET_EXO VARCHAR, COD_SYST VARCHAR
                );
                INSERT INTO activites VALUES
                    ('A01010101', 'Classe A', 'A010101'),
                    ('A01010101', 'Autre libelle A', 'A010101'),
                    ('AMB', 'Ambigue A', 'A010101'),
                    ('AMB', 'Ambigue B', 'B020101');
                INSERT INTO secteur_activite VALUES
                    ('A010101', 'Activite A', 'A0101'),
                    ('B020101', 'Activite B', 'B0201');
                INSERT INTO sous_division_activite VALUES
                    ('A0101', 'Sous-division A', 'A01'),
                    ('B0201', 'Sous-division B', 'B02');
                INSERT INTO entreprise VALUES
                    ('K', 'Connue', 'K', 'A01010101', 'B020101', 'FAUX', 'NORMAL'),
                    ('F', 'Secours', 'F', 'INCONNUE', 'B020101', 'FAUX', 'SMT'),
                    ('N', 'Manquante', 'N', NULL, NULL, NULL, 'NORMAL'),
                    ('U', 'Inconnue', 'U', 'INVALIDE', 'INVALIDE', 'FAUX', 'SMT'),
                    ('C', 'Ambigue avec secours', 'C', 'AMB', 'B020101', 'FAUX', 'NORMAL'),
                    ('D', 'Ambigue sans secours', 'D', 'AMB', NULL, 'FAUX', 'NORMAL');
            """)

    def joined_population(self, connection):
        return connection.execute("""
            SELECT e.GREF_REGCOM, e.COD_SECT_ACTI, e.COD_DIV_ACTI,
                   a.COD_SECT_ACTI, s.LIB_SECT_ACTI
            FROM entreprise e
            INNER JOIN activites a ON e.COD_CLS_ACTI = a.COD_CLS_ACTI
            INNER JOIN secteur_activite s ON a.COD_SECT_ACTI = s.COD_SECT_ACTI
            ORDER BY e.GREF_REGCOM
        """).fetchall()

    def test_class_mapping_priority_fallback_and_no_loss_or_double_count(self):
        connection, cursor = access.connexion_sql(self.database)
        try:
            expected = [
                ('C', 'B020101', 'B02', 'B020101', 'Activite B'),
                ('D', 'NR00000', None, 'NR00000', 'Activité non renseignée'),
                ('F', 'B020101', 'B02', 'B020101', 'Activite B'),
                ('K', 'A010101', 'A01', 'A010101', 'Activite A'),
                ('N', 'NR00000', None, 'NR00000', 'Activité non renseignée'),
                ('U', 'NR00000', None, 'NR00000', 'Activité non renseignée'),
            ]
            self.assertEqual(self.joined_population(connection), expected)
            self.assertEqual(self.joined_population(cursor), expected)
        finally:
            cursor.close()
            connection.close()

    def test_session_population_is_included_in_existing_count_queries(self):
        with access.session_sql():
            result = access.lancement_scripts_sql(
                self.database, '', '', '', ['nbr_entr_grp.sql'],
                replace=['code%', 'NR00000%'],
            )
            self.assertEqual([row[1] for row in result[0]], [3, 2, 1])

    def test_preparation_is_idempotent_and_original_database_is_intact(self):
        with access.session_sql() as session:
            connection = session.get_connection(self.database)
            first = self.joined_population(connection)
            self.assertEqual([row[0] for row in first], ['C', 'D', 'F', 'K', 'N', 'U'])
            access.preparer_population(connection)
            self.assertEqual(self.joined_population(connection), first)
        with duckdb.connect(self.database, read_only=True) as original:
            self.assertEqual(original.execute(
                "SELECT COD_CLS_ACTI, COD_SECT_ACTI, COD_DIV_ACTI "
                "FROM entreprise WHERE GREF_REGCOM = 'K'"
            ).fetchone(), ('A01010101', 'B020101', 'FAUX'))
            self.assertEqual(original.execute("SELECT COUNT(*) FROM activites").fetchone()[0], 4)
            self.assertEqual(original.execute("SELECT COUNT(*) FROM secteur_activite").fetchone()[0], 2)

    def test_type_de_controle_ramene_aux_libelles_des_productions(self):
        # 2023 : « ENTREPRISE SOUS CONTROLE ... » ; 2024 : « ENTITE SOUS CONTROLE ... ».
        with duckdb.connect(self.database) as connection:
            connection.execute("ALTER TABLE entreprise ADD COLUMN CTROL_ENT VARCHAR")
            connection.execute("""
                UPDATE entreprise SET CTROL_ENT = CASE GREF_REGCOM
                    WHEN 'K' THEN 'ENTITE SOUS CONTROLE PRIVE NATIONAL'
                    WHEN 'F' THEN 'ENTREPRISE SOUS CONTROLE PRIVE NATIONAL'
                    WHEN 'N' THEN 'Entité sous contrôle privé étranger'
                    WHEN 'U' THEN 'ENTITE SOUS CONTROLE PUBLIC'
                    WHEN 'C' THEN 'AUTRE' END
            """)
        connection, cursor = access.connexion_sql(self.database)
        try:
            self.assertEqual(connection.execute("SELECT GREF_REGCOM, CTROL_ENT FROM entreprise ORDER BY 1").fetchall(), [
                ('C', 'AUTRE'), ('D', None),
                ('F', 'ENTREPRISE SOUS CONTROLE PRIVE NATIONAL'), ('K', 'ENTREPRISE SOUS CONTROLE PRIVE NATIONAL'),
                ('N', 'ENTREPRISE SOUS CONTROLE PRIVE ETRANGER'), ('U', 'ENTREPRISE SOUS CONTROLE PUBLIC'),
            ])
        finally:
            cursor.close()
            connection.close()
        # Le filtre des productions par type de contrôle retrouve les deux libellés sources.
        rows = access.lancement_scripts_sql(self.database, '', '', '', ['lt_ent_ctrl1.sql'],
                                            replace=['type_controle_entreprise', 'ENTREPRISE SOUS CONTROLE PRIVE NATIONAL'])[0]
        self.assertEqual(sorted(row[0] for row in rows), ['F', 'K'])

    def test_va_ranking_combines_all_lines_once_per_enterprise(self):
        with duckdb.connect(self.database) as connection:
            connection.execute("""
                INSERT INTO resultat VALUES
                    ('K', 'XC', '100.25', 'NORMAL'),
                    ('K', 'XC', '100.25', 'NORMAL'),
                    ('K', 'VA', '10.25', 'SMT'),
                    ('K', 'KX', '30.5', 'SMT'),
                    ('K', 'JA', '1', 'SMT'),
                    ('K', 'JB', '2', 'SMT'),
                    ('K', 'JD', '3', 'SMT'),
                    ('K', 'JE', '4', 'SMT'),
                    ('K', 'JF', '5', 'SMT'),
                    ('F', 'VA', '200.5', 'SMT'),
                    ('N', 'XC', NULL, 'NORMAL'),
                    ('U', 'KX', '20.25', 'SMT');
            """)
        rows = access.lancement_scripts_sql(
            self.database, '', '', '', ['classement_va.sql']
        )[0]
        self.assertEqual(rows, [
            (200.5, 'F', 'Secours', 1, 'B020101', 1, 200.5),
            (126.0, 'K', 'Connue', 2, 'A010101', 1, 126.0),
            (20.25, 'U', 'Inconnue', 3, 'NR00000', 1, 20.25),
            (0.0, 'N', 'Manquante', 4, 'NR00000', 2, 20.25),
        ])


if __name__ == '__main__':
    unittest.main()
