import unittest

from fixtures import base_test, connaissances, effectif, entreprise, indicateurs, postes


class CalculsFinanciers(unittest.TestCase):
    def setUp(self):
        self.con = base_test()
        self.addCleanup(self.con.close)

    def test_rn_normal_ne_cumule_pas_les_lignes_smt(self):
        entreprise(self.con, "mixte")
        postes(self.con, "mixte", "resultat", XI=10, KX=100, JA=20)
        self.assertEqual(indicateurs(self.con, "mixte")["resultat_net"], 10)

    def test_rn_smt_utilise_resultat_malgre_hb_different(self):
        entreprise(self.con, "smt", "SMT")
        postes(self.con, "smt", "resultat", KX=100, JA=70, XI=999, KZC=-13)
        postes(self.con, "smt", "passif", HB=5)
        self.assertEqual(indicateurs(self.con, "smt")["resultat_net"], -13)

    def test_rn_smt_sans_compte_resultat_reste_indisponible_malgre_hb(self):
        entreprise(self.con, "smt", "SMT")
        postes(self.con, "smt", "passif", HB=12)
        self.assertIsNone(indicateurs(self.con, "smt")["resultat_net"])

    def test_rn_smt_hb_zero_ne_remplace_pas_le_resultat_calcule(self):
        entreprise(self.con, "smt", "S.M.T")
        postes(self.con, "smt", "passif", HB=0)
        postes(self.con, "smt", "resultat", KX=100, JA=70, KZC=30)
        self.assertEqual(indicateurs(self.con, "smt")["resultat_net"], 30)

    def test_rn_normal_ignore_xi_place_dans_le_passif(self):
        entreprise(self.con,"normal")
        postes(self.con,"normal","resultat",XI=10)
        postes(self.con,"normal","passif",XI=999)
        self.assertEqual(indicateurs(self.con,"normal")["resultat_net"],10)

    def test_rn_smt_ignore_kzc_place_dans_le_bilan(self):
        entreprise(self.con,"smt","SMT")
        postes(self.con,"smt","resultat",KX=100,JA=70,KZC=30)
        postes(self.con,"smt","passif",KX=900,KZC=900,HB=5)
        self.assertEqual(indicateurs(self.con,"smt")["resultat_net"],30)

    def test_rn_smt_zero_dans_resultat_conserve_malgre_hb_positif(self):
        entreprise(self.con,"smt","SMT")
        postes(self.con,"smt","resultat",KX=100,KZC=0)
        postes(self.con,"smt","passif",HB=123)
        self.assertEqual(indicateurs(self.con,"smt")["resultat_net"],0)

    def test_rn_smt_kzc_prioritaire_sur_variations_et_amortissements(self):
        entreprise(self.con, "smt", "SMT")
        postes(self.con, "smt", "resultat", KX=100, JA=30, JC=10, VA=5, VB=3, VC=2, JG=4, KZC=17)
        self.assertEqual(indicateurs(self.con, "smt")["resultat_net"], 17)

    def test_rn_smt_kzc_seul_sans_recettes(self):
        entreprise(self.con,"smt","SMT")
        postes(self.con,"smt","resultat",KZC=25)
        self.assertEqual(indicateurs(self.con,"smt")["resultat_net"],25)

    def test_rn_smt_absence_kzc_ne_declenche_pas_reconstitution(self):
        entreprise(self.con,"smt","SMT")
        postes(self.con,"smt","resultat",KX=100,JA=70,XI=999)
        postes(self.con,"smt","passif",HB=5)
        self.assertIsNone(indicateurs(self.con,"smt")["resultat_net"])

    def test_depenses_seules_ne_creent_pas_des_indicateurs_de_recettes(self):
        entreprise(self.con, "smt", "SMT")
        postes(self.con, "smt", "resultat", JA=20)
        r = indicateurs(self.con, "smt")
        for nom in ["chiffre_affaires", "resultat_net", "valeur_ajoutee", "excedent_brut_exploitation"]:
            with self.subTest(indicateur=nom):
                self.assertIsNone(r[nom])

    def test_ca_absent_reste_null_malgre_un_resultat_disponible(self):
        entreprise(self.con, "normal")
        postes(self.con, "normal", "resultat", XI=10)
        self.assertIsNone(indicateurs(self.con, "normal")["chiffre_affaires"])

    def test_ca_cumule_les_codes_disponibles_meme_si_xb_est_declare_en_smt(self):
        entreprise(self.con, "smt", "SMT")
        postes(self.con, "smt", "resultat", XB=40, KA=20, KB=5)
        self.assertEqual(indicateurs(self.con, "smt")["chiffre_affaires"], 65)

    def test_zeros_observes_restent_valides(self):
        entreprise(self.con, "zero")
        postes(self.con, "zero", "resultat", XB=0, XI=0, XC=0)
        postes(self.con, "zero", "tft", FA=0, FN=0)
        postes(self.con, "zero", "actif", AZ=100)
        effectif(self.con, "zero", 5)
        r = indicateurs(self.con, "zero")
        for nom in ["chiffre_affaires", "resultat_net", "capacite_autofinancement", "caf_sur_immobilisations", "dividendes_verses", "productivite_par_employe"]:
            with self.subTest(indicateur=nom):
                self.assertEqual(r[nom], 0)

    def test_ratio_independance_inclut_hb(self):
        entreprise(self.con, "smt", "SMT")
        postes(self.con, "smt", "passif", HA=10, HB=5, HC=10, HD=5, HZ=30)
        self.assertEqual(indicateurs(self.con, "smt")["independance_financiere"], 60)

    def test_ratio_endettement_inclut_hc(self):
        entreprise(self.con, "smt", "SMT")
        postes(self.con, "smt", "passif", HA=10, HB=5, HC=10, HD=5, HZ=30)
        self.assertEqual(indicateurs(self.con, "smt")["endettement_global"], 50)

    def test_total_actif_absent_ne_devient_pas_zero_si_seul_le_passif_existe(self):
        entreprise(self.con, "smt", "SMT")
        postes(self.con, "smt", "passif", HA=10, HZ=10)
        self.assertIsNone(indicateurs(self.con, "smt")["total_bilan"])

    def test_dividende_absent_reste_null_si_la_caf_est_disponible(self):
        entreprise(self.con, "normal")
        postes(self.con, "normal", "tft", FA=50)
        r = indicateurs(self.con, "normal")
        self.assertIsNone(r["dividendes_verses"])
        self.assertIsNone(r["investissements"])
        self.assertIsNone(r["remboursements_emprunts"])

    def test_tft_parasite_smt_est_ignore(self):
        entreprise(self.con, "smt", "SMT")
        postes(self.con, "smt", "actif", GA=100)
        postes(self.con, "smt", "tft", FA=60, FN=-10, FF=-20, FQ=-5)
        r = indicateurs(self.con, "smt")
        self.assertFalse(r["a_tft"])
        for nom in ["capacite_autofinancement", "caf_sur_immobilisations", "dividendes_verses", "investissements", "remboursements_emprunts"]:
            with self.subTest(indicateur=nom):
                self.assertIsNone(r[nom])

    def test_caf_sur_immobilisations_et_signe_des_dividendes(self):
        entreprise(self.con, "normal")
        postes(self.con, "normal", "actif", AZ=200)
        postes(self.con, "normal", "tft", FA=50, FN=-12)
        r = indicateurs(self.con, "normal")
        self.assertEqual(r["caf_sur_immobilisations"], 25)
        self.assertEqual(r["dividendes_verses"], 12)

    def test_productivite_smt_indisponible_meme_avec_xc(self):
        entreprise(self.con, "smt", "SMT")
        postes(self.con, "smt", "resultat", XC=200, KX=100, JA=20)
        effectif(self.con, "smt", 10)
        self.assertIsNone(indicateurs(self.con, "smt")["productivite_par_employe"])

    def test_productivite_normal_utilise_xc_seul_en_fcfa(self):
        entreprise(self.con, "mixte")
        postes(self.con, "mixte", "resultat", XC=100000000, KX=50000000, JA=10000000)
        effectif(self.con, "mixte", 10)
        self.assertEqual(indicateurs(self.con, "mixte")["productivite_par_employe"], 10000000)

    def test_productivite_exige_un_effectif_strictement_positif(self):
        for i, n in [("absent", None), ("nul", 0), ("negatif", -2)]:
            entreprise(self.con, i)
            postes(self.con, i, "resultat", XC=20)
            if n is not None:
                effectif(self.con, i, n)
            with self.subTest(effectif=n):
                self.assertIsNone(indicateurs(self.con, i)["productivite_par_employe"])

    def test_productivite_exige_xc_observe(self):
        entreprise(self.con, "normal")
        postes(self.con, "normal", "resultat", XI=10)
        effectif(self.con, "normal", 5)
        self.assertIsNone(indicateurs(self.con, "normal")["productivite_par_employe"])

    def test_montants_a_virgule_espaces_et_espaces_insecables(self):
        for ident, montant in [("espace", "1 234,50"), ("insecable", "1\u00a0234,50"), ("fine", "1\u202f234,50")]:
            entreprise(self.con, ident)
            postes(self.con, ident, "resultat", XB=montant)
            with self.subTest(montant=montant):
                self.assertEqual(indicateurs(self.con, ident)["chiffre_affaires"], 1234.5)

    def test_montant_inexploitable_reste_null(self):
        entreprise(self.con, "normal")
        postes(self.con, "normal", "resultat", XB="non renseigné")
        self.assertIsNone(indicateurs(self.con, "normal")["chiffre_affaires"])

    def test_valeurs_non_finies_ne_sont_pas_des_montants(self):
        for i, valeur in [("nan", "NaN"), ("inf", "Infinity"), ("moins_inf", "-Infinity"), ("depassement", "1e309")]:
            entreprise(self.con, i)
            postes(self.con, i, "resultat", XB=valeur)
            with self.subTest(valeur=valeur):
                self.assertIsNone(indicateurs(self.con, i)["chiffre_affaires"])

    def test_kzc_non_fini_reste_indisponible_malgre_recettes(self):
        entreprise(self.con, "smt", "SMT")
        postes(self.con, "smt", "resultat", KZC="NaN", KX=100, JA=10)
        self.assertIsNone(indicateurs(self.con, "smt")["resultat_net"])

    def test_variante_smt_publiee_sous_le_code_canonique(self):
        entreprise(self.con, "smt", " S.M.T. ")
        cur = self.con.execute("SELECT systeme_comptable FROM (" + connaissances.modele_entreprises().sql + ")")
        self.assertEqual(cur.fetchone()[0], "SMT")


if __name__ == "__main__":
    unittest.main()
