"""Les 25 ratios de l'assistant (modèle ratios_centrale) sont ceux du moteur de la Centrale.

Base jetable au schéma de l'application, liasses NORMAL et SMT variées (charges négatives,
variations de stocks, composantes absentes, notes annexes, effectifs) : le moteur et SLayer
doivent donner, ratio par ratio, exactement les mêmes valeurs individuelles.
"""

import contextlib
import io
import math
from pathlib import Path
import sys
import tempfile
import unittest

import duckdb

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE / "APP"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import Acces_duckdb  # noqa: E402
import configurer_slayer as connaissances  # noqa: E402
import module_centrale_bilan_web as moteur  # noqa: E402

NORMAL = {
    "resultat": {"XB": 1000, "TA": 480, "RA": -300, "RB": 20, "XA": 200, "RC": -100, "RD": -10, "RE": -50,
                 "RH": -40, "RI": -30, "RJ": -20, "RK": -150, "XC": 400, "XI": 60},
    "actif": {"AZ": 500, "AI": 300, "BB": 90, "BI": 120, "BK": 260, "BZ": 900},
    "passif": {"CA": 200, "CP": 350, "DD": 150, "DF": 520, "DJ": 60, "DP": 300, "DZ": 900},
    "tft": {"FA": 110, "FN": -25},
}
SMT = {
    "resultat": {"KA": 500, "KB": 20, "KX": 520, "JA": 200, "JB": 30, "JC": 60, "JD": 10, "JE": 5, "JF": 15, "VA": 8, "KZC": 150},
    "actif": {"GA": 80, "GB": 40, "GC": 30, "GZ": 190},
    "passif": {"HA": 50, "HB": 30, "HC": 40, "HD": 20, "HZ": 190},
}


class ConcordanceRatios(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory(prefix="concordance_ratios_")
        self.addCleanup(dossier.cleanup)
        self.base = str(Path(dossier.name) / "base.duckdb")
        with duckdb.connect(self.base) as con:
            con.execute((RACINE / "preparer_base_duckdb/create_required_duckdb_tables.sql").read_text(encoding="utf-8"))
            # Comme dans une base migrée, chaque ligne de données porte son exercice.
            for (table,) in con.execute("SELECT table_name FROM information_schema.columns WHERE column_name = 'AN_EXO'").fetchall():
                con.execute(f"ALTER TABLE {table} ALTER COLUMN AN_EXO SET DEFAULT '2024'")
            con.execute("INSERT INTO activites VALUES ('A01010101', 'Classe test', 'A010101')")
            con.execute("INSERT INTO secteur_activite VALUES ('A010101', 'Activité test', 'A0101')")
            con.execute("INSERT INTO sous_division_activite VALUES ('A0101', 'Groupe test', 'A01')")
            con.execute("INSERT INTO ligne_comp_charges (NO_CPTE, CONSO_INTER) VALUES ('6051', '1.0'), ('6011', '0.0')")
            self.entreprise(con, "N1", "NORMAL", NORMAL)
            self.entreprise(con, "S1", "SMT", SMT)
            # Charges de personnel non déclarées (case vide) : comptées 0 comme dans les tableaux.
            self.entreprise(con, "N2", "NORMAL", {"resultat": {"XB": 400, "RK": "", "RA": -100, "XI": -10}, "passif": {"CA": 0}})
            # CA nul : exclu des ratios rapportés au CA.
            self.entreprise(con, "N3", "NORMAL", {"resultat": {"XB": 0, "RK": -50, "XC": 30}})
            con.execute("""INSERT INTO comp_charges (NO_CPTE, GREF_REGCOM, MNT_CHRG_EXO, COD_SYST)
                           VALUES ('6051', 'N1', '25', 'N'), ('6011', 'N1', '999', 'N'), ('RM', 'N1', '12', 'N'), ('6051', 'S1', '7', 'S')""")
            con.execute("""INSERT INTO note_03c_t3 (REF_LIG, GREF_REGCOM, AMORT_TOT) VALUES ('13', 'N1', '120'), ('14', 'N1', '180')""")
            con.execute("""INSERT INTO note_28 (REF_LIG, GREF_REGCOM, PROV_FIN_EXO, PROV_DEB_EXO, AUG_EXPL)
                           VALUES ('1', 'N1', '30', '0', '0'), ('15', 'N1', '10', '0', '1'), ('4', 'N1', '999', '0', '0')""")
            con.execute("UPDATE actif SET MNT_BRUT_EXO = '500' WHERE GREF_REGCOM = 'N1' AND REF_LIG = 'AI'")
            for code, categorie, total, nat_h, nat_f in [("N1", "YO", 40, 30, 6), ("N1", "YH", 4, 1, 1), ("S1", "YO", 5, 5, None)]:
                con.execute("""INSERT INTO effectif_externe_facture (GREF_REGCOM, COD_CAT, TOT_EFECT_EXT, EFECT_NAT_M_EXT, EFECT_NAT_F_EXT)
                               VALUES (?, ?, ?, ?, ?)""", [code, categorie, str(total), str(nat_h), None if nat_f is None else str(nat_f)])
            con.execute("""INSERT INTO effectif_interne_salaire (GREF_REGCOM, COD_CAT, TOT_EFECT_INT, EFECT_NAT_M_INT, EFECT_NAT_F_INT)
                           VALUES ('N1', 'YA', '6', '3', '1')""")

    def entreprise(self, con, code, systeme, etats):
        con.execute("INSERT INTO entreprise (GREF_REGCOM, NOM_ENT, COD_CLS_ACTI, COD_SECT_ACTI, COD_DIV_ACTI, SYS_PRAT) "
                    "VALUES (?, ?, 'A01010101', 'A010101', 'A01', ?)", [code, code, systeme])
        for table, montants in etats.items():
            colonne = "MNT_EXO" if table == "tft" else "MNT_NET_EXO"
            for ligne, montant in montants.items():
                con.execute(f"INSERT INTO {table} (GREF_REGCOM, REF_LIG, {colonne}) VALUES (?, ?, ?)", [code, ligne, str(montant)])

    def moteur(self):
        with contextlib.redirect_stdout(io.StringIO()), Acces_duckdb.session_sql():
            return moteur.ratio(self.base, "", "", self.base, "A010101", None, division_passant_par_secteur=True)

    def assistant(self):
        with duckdb.connect(self.base, read_only=True) as con:
            cur = con.execute(connaissances.modele_ratios_centrale().sql)
            colonnes = [c[0] for c in cur.description]
            return {ligne[0]: dict(zip(colonnes, ligne)) for ligne in cur.fetchall()}

    def test_les_25_ratios_sont_identiques_entreprise_par_entreprise(self):
        listes_moteur = self.moteur()
        lignes = self.assistant()
        self.assertEqual(len(listes_moteur), len(connaissances.RATIOS_CENTRALE))
        for (nom, ligne, _), attendues in zip(connaissances.RATIOS_CENTRALE, listes_moteur):
            obtenues = sorted(v[nom] for v in lignes.values() if v[nom] is not None)
            with self.subTest(ratio=nom, ligne=ligne):
                self.assertEqual(len(obtenues), len(attendues))
                for a, b in zip(sorted(attendues), obtenues):
                    self.assertTrue(math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12), (a, b))

    def test_charges_en_valeur_absolue_et_variations_de_stocks_signees(self):
        n1, s1 = self.assistant()["N1"], self.assistant()["S1"]
        self.assertAlmostEqual(n1["charges_personnel_ca"], 15)
        self.assertAlmostEqual(n1["impots_ca"], 7)
        self.assertAlmostEqual(n1["autres_charges_ca"], 2)
        # 25 (consommations intermédiaires) + 300 + 100 - variations (20 et -10) = 415.
        self.assertAlmostEqual(n1["consommations_intermediaires_ca"], 41.5)
        self.assertAlmostEqual(n1["taux_marge_commerciale"], 100 * 200 / 280)
        self.assertAlmostEqual(n1["duree_stocks_jours"], 360 * 90 / 450)
        self.assertAlmostEqual(n1["duree_credit_fournisseurs_jours"], 360 * 60 / 450)
        self.assertAlmostEqual(n1["frais_financiers_ca"], 1.2)
        self.assertAlmostEqual(n1["amortissements_provisions_ca"], 100 * (180 - 40) / 1000)
        self.assertAlmostEqual(n1["vetuste_appareil"], 120 / 500)
        self.assertAlmostEqual(n1["remuneration_capital"], 12.5)
        self.assertAlmostEqual(n1["productivite_par_employe"], 400 / 40 / 1e6)
        self.assertAlmostEqual(n1["taux_personnel_ivoirien"], 90)
        self.assertAlmostEqual(n1["taux_encadrement_ivoirien"], 60)
        self.assertAlmostEqual(s1["charges_personnel_ca"], 100 * 60 / 520)
        self.assertAlmostEqual(s1["consommations_intermediaires_ca"], 100 * (7 + 200 - 8) / 520)
        self.assertAlmostEqual(s1["duree_credit_fournisseurs_jours"], 360 * 20 / 200)
        for nom in ("caf_sur_immobilisations", "remuneration_capital", "productivite_par_employe"):
            self.assertIsNone(s1[nom])

    def test_composante_absente_comptee_zero_et_denominateur_nul_exclu(self):
        lignes = self.assistant()
        self.assertEqual(lignes["N2"]["charges_personnel_ca"], 0)
        self.assertIsNone(lignes["N2"]["rentabilite_capital"])
        self.assertIsNone(lignes["N3"]["charges_personnel_ca"])


if __name__ == "__main__":
    unittest.main()
