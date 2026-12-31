import sys
from unittest.mock import patch
import tempfile
from pathlib import Path
import unittest

from fixtures import (base_test, connaissances, effectif, entreprise, indicateurs, inserer, libelles_formes, ligne_entreprise,
                      postes, ratios)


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
        r.update({nom: ratios(self.con, "zero")[nom] for nom in ("caf_sur_immobilisations", "productivite_par_employe")})
        for nom in ["chiffre_affaires", "resultat_net", "capacite_autofinancement", "caf_sur_immobilisations", "dividendes_verses", "productivite_par_employe"]:
            with self.subTest(indicateur=nom):
                self.assertEqual(r[nom], 0)

    def test_ratio_independance_inclut_hb(self):
        entreprise(self.con, "smt", "SMT")
        postes(self.con, "smt", "passif", HA=10, HB=5, HC=10, HD=5, HZ=30)
        self.assertEqual(ratios(self.con, "smt")["independance_financiere"], 60)

    def test_ratio_endettement_inclut_hc(self):
        entreprise(self.con, "smt", "SMT")
        postes(self.con, "smt", "passif", HA=10, HB=5, HC=10, HD=5, HZ=30)
        self.assertEqual(ratios(self.con, "smt")["endettement_global"], 50)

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
        r["caf_sur_immobilisations"] = ratios(self.con, "smt")["caf_sur_immobilisations"]
        self.assertFalse(r["a_tft"])
        for nom in ["capacite_autofinancement", "caf_sur_immobilisations", "dividendes_verses", "investissements", "remboursements_emprunts"]:
            with self.subTest(indicateur=nom):
                self.assertIsNone(r[nom])

    def test_caf_sur_immobilisations_et_signe_des_dividendes(self):
        entreprise(self.con, "normal")
        postes(self.con, "normal", "actif", AZ=200)
        postes(self.con, "normal", "tft", FA=50, FN=-12)
        r = indicateurs(self.con, "normal")
        self.assertEqual(ratios(self.con, "normal")["caf_sur_immobilisations"], 25)
        self.assertEqual(r["dividendes_verses"], 12)

    def test_productivite_smt_indisponible_meme_avec_xc(self):
        entreprise(self.con, "smt", "SMT")
        postes(self.con, "smt", "resultat", XC=200, KX=100, JA=20)
        effectif(self.con, "smt", 10)
        self.assertIsNone(ratios(self.con, "smt")["productivite_par_employe"])

    def test_productivite_normal_utilise_xc_seul_en_millions_fcfa(self):
        entreprise(self.con, "mixte")
        postes(self.con, "mixte", "resultat", XC=100000000, KX=50000000, JA=10000000)
        effectif(self.con, "mixte", 10)
        self.assertEqual(ratios(self.con, "mixte")["productivite_par_employe"], 10)

    def test_productivite_exige_un_effectif_strictement_positif(self):
        for i, n in [("absent", None), ("nul", 0), ("negatif", -2)]:
            entreprise(self.con, i)
            postes(self.con, i, "resultat", XC=20)
            if n is not None:
                effectif(self.con, i, n)
            with self.subTest(effectif=n):
                self.assertIsNone(ratios(self.con, i)["productivite_par_employe"])

    def test_productivite_exige_xc_observe(self):
        entreprise(self.con, "normal")
        postes(self.con, "normal", "resultat", XI=10)
        effectif(self.con, "normal", 5)
        self.assertIsNone(ratios(self.con, "normal")["productivite_par_employe"])

    def test_montant_mal_forme_n_est_pas_corrige(self):
        # La base reçue est apurée en amont : l'assistant ne réinterprète pas un nombre mal écrit.
        for ident, montant in [("espace", "1 234,50"), ("insecable", "1\u00a0234,50"), ("virgule", "1234,5")]:
            entreprise(self.con, ident)
            postes(self.con, ident, "resultat", XB=montant)
            with self.subTest(montant=montant):
                self.assertIsNone(indicateurs(self.con, ident)["chiffre_affaires"])

    def test_nombre_propre_lu_tel_quel(self):
        entreprise(self.con, "propre")
        postes(self.con, "propre", "resultat", XB="1234.5", KA=" 10 ")
        self.assertEqual(indicateurs(self.con, "propre")["chiffre_affaires"], 1244.5)

    def test_montant_inexploitable_reste_null(self):
        entreprise(self.con, "normal")
        postes(self.con, "normal", "resultat", XB="non renseigné")
        self.assertIsNone(indicateurs(self.con, "normal")["chiffre_affaires"])

    def test_variante_smt_publiee_sous_le_code_canonique(self):
        entreprise(self.con, "smt", " S.M.T. ")
        cur = self.con.execute("SELECT systeme_comptable FROM (" + connaissances.modele_entreprises().sql + ")")
        self.assertEqual(cur.fetchone()[0], "SMT")

    def test_forme_juridique_selon_le_dictionnaire(self):
        formes = libelles_formes()
        sarl, autre = formes["3"], formes["9"]
        # Un code absent du dictionnaire (13, 19, texte) garde son code et prend le libellé « Autre forme juridique ».
        attendus = {"03": ("03", sarl), "3": ("03", sarl), "3.0": ("03", sarl), "00": ("00", formes["0"]),
                    "10": ("10", formes["10"]), "11": ("11", formes["11"]), "12": ("12", formes["12"]),
                    "09": ("09", autre), "13": ("13", autre), "19": ("19", autre), "SA": ("SA", autre),
                    None: (None, None), "  ": (None, None)}
        for numero, code in enumerate(attendus):
            entreprise(self.con, f"e{numero}")
            self.con.execute("UPDATE entreprise SET COD_FRM_JUR = ? WHERE NCC = ?", [code, f"e{numero}"])
        lignes = self.con.execute("SELECT identifiant, forme_juridique_code, forme_juridique FROM ("
                                  + connaissances.modele_entreprises().sql + ")").fetchall()
        obtenus = {identifiant: (code, libelle) for identifiant, code, libelle in lignes}
        for numero, (code, attendu) in enumerate(attendus.items()):
            with self.subTest(code=code):
                self.assertEqual(obtenus[f"e{numero}"], attendu)


class ImagesEconomiques(unittest.TestCase):
    def setUp(self):
        self.con = base_test()
        self.addCleanup(self.con.close)

    def test_ville_telle_que_declaree_sans_regroupement(self):
        for ident, ville, attendue in [("a", "abj", "abj"), ("b", "ABIDJAN CEDEX", "ABIDJAN CEDEX"),
                                       ("c", "01 BP 12 Abidjan", "01 BP 12 Abidjan"), ("d", "   ", None), ("e", None, None)]:
            entreprise(self.con, ident)
            self.con.execute("UPDATE entreprise SET VILLE_ENT = ? WHERE NCC = ?", [ville, ident])
            with self.subTest(ville=ville):
                self.assertEqual(ligne_entreprise(self.con, ident)["ville"], attendue)
        self.assertNotIn("localite", ligne_entreprise(self.con, "a"))

    def test_categorie_juridique_des_images_economiques(self):
        attendus = {"00": "Etablissement public", "01": "Société Anonyme", "02": "Société Anonyme", "03": "SARL",
                    "3.0": "SARL", "10": "Entreprise individuelle", "09": "Autres", "9": "Autres", "11": "Autres",
                    "12": "Autres", "13": "Autres", "05": "Autres", None: "Autres"}
        for numero, (code, categorie) in enumerate(attendus.items()):
            entreprise(self.con, f"e{numero}")
            self.con.execute("UPDATE entreprise SET COD_FRM_JUR = ? WHERE NCC = ?", [code, f"e{numero}"])
            with self.subTest(code=code):
                self.assertEqual(ligne_entreprise(self.con, f"e{numero}")["categorie_juridique"], categorie)

    def test_taille_selon_le_chiffre_d_affaires_ou_l_emploi(self):
        for numero, (ca, emploi, taille) in enumerate([
            (0, 0, "Micro-entreprises"), (30_000_000, 10, "Micro-entreprises"),
            (30_000_001, 0, "Petites Entreprises"), (0, 11, "Petites Entreprises"), (150_000_000, 50, "Petites Entreprises"),
            (150_000_001, 0, "Moyennes Entreprises"), (0, 51, "Moyennes Entreprises"), (1_000_000_000, 199, "Moyennes Entreprises"),
            (1_000_000_001, 0, "Grandes Entreprises"), (0, 200, "Grandes Entreprises"),
            (None, None, "Micro-entreprises"),
        ]):
            ident = f"t{numero}"
            entreprise(self.con, ident)
            if ca is not None:
                postes(self.con, ident, "resultat", XB=ca)
                self.con.execute("INSERT INTO effectif_externe_facture (NCC, EXERCICE, CODE, TOT_EFECT_EXT) VALUES (?, '2024', 'YO', ?)",
                                 [ident, str(emploi)])
            with self.subTest(ca=ca, emploi=emploi):
                self.assertEqual(indicateurs(self.con, ident)["taille_entreprise"], taille)

    def test_repartition_va_en_montants_positifs(self):
        entreprise(self.con, "normal")
        postes(self.con, "normal", "resultat", XC=100, RK=-50, RS=-20, RM=-10, RL=-15, RO=-5)
        r = indicateurs(self.con, "normal")
        self.assertEqual([r["repartition_va_travail"], r["repartition_va_etat"], r["repartition_va_capital"],
                          r["repartition_va_reconstitution"], r["repartition_va_divers"]], [50, 20, 10, 15, 5])

class PlusieursExercices(unittest.TestCase):
    """La BDF peut contenir plusieurs exercices : chaque modèle est à la maille entreprise x exercice."""

    def entreprises(self, con):
        cur = con.execute("SELECT identifiant, exercice, activite_code FROM (" + connaissances.modele_entreprises().sql + ") ORDER BY 1, 2")
        return cur.fetchall()

    def test_exercices_separes_sans_double_compte(self):
        con = base_test()
        self.addCleanup(con.close)
        entreprise(con, "a")
        # Mêmes lignes déclarées deux années : elles ne doivent pas être fusionnées par le dédoublonnage.
        postes(con, "a", "resultat", exercice="2023", XB=100, XI=10, RK=-20)
        postes(con, "a", "resultat", exercice="2024", XB=100, XI=10, RK=-20)
        postes(con, "a", "resultat", exercice="2024", KA=50)
        effectif(con, "a", 5, exercice="2023")
        effectif(con, "a", 8, exercice="2024")
        self.assertEqual(self.entreprises(con), [("a", 2023, "A010101"), ("a", 2024, "A010101")])
        r23, r24 = indicateurs(con, "a", 2023), indicateurs(con, "a", 2024)
        self.assertEqual((r23["chiffre_affaires"], r23["resultat_net"], r23["effectif_total"]), (100, 10, 5))
        self.assertEqual((r24["chiffre_affaires"], r24["resultat_net"], r24["effectif_total"]), (150, 10, 8))
        self.assertEqual(ratios(con, "a", 2023)["charges_personnel_ca"], 20)
        self.assertAlmostEqual(ratios(con, "a", 2024)["charges_personnel_ca"], 100 * 20 / 150)

    def test_entreprise_sans_depot_rattachee_au_dernier_exercice(self):
        con = base_test()
        self.addCleanup(con.close)
        entreprise(con, "a")
        entreprise(con, "sans_depot")
        postes(con, "a", "resultat", exercice="2023", XB=1)
        postes(con, "a", "resultat", exercice="2025", XB=1)
        self.assertEqual(self.entreprises(con), [("a", 2023, "A010101"), ("a", 2025, "A010101"), ("sans_depot", 2025, "A010101")])

    def test_formes_simplifiees_equivalentes(self):
        """Le SQL simplifié enregistré pour une base d'un exercice ou millésimée donne le résultat générique."""
        for millesimee, attendue in [(False, "unique"), (True, "millesimee")]:
            with self.subTest(millesimee=millesimee), tempfile.TemporaryDirectory() as dossier:
                base = Path(dossier) / "base.duckdb"
                con = base_test(base, entreprise_millesimee=millesimee)
                entreprise(con, "a")
                entreprise(con, "sans_depot")
                postes(con, "a", "resultat", XB=100, XI=10)
                con.close()
                con = __import__("duckdb").connect(str(base), read_only=True)
                generique = sorted(con.execute("SELECT * FROM (" + connaissances.modele_indicateurs().sql + ")").fetchall(), key=str)
                structure = connaissances.detecter_structure(base)
                self.assertEqual(structure["forme"], attendue)
                with patch.dict(connaissances.STRUCTURE_ENTREPRISE, structure):
                    simplifie = sorted(con.execute("SELECT * FROM (" + connaissances.modele_indicateurs().sql + ")").fetchall(), key=str)
                con.close()
                self.assertEqual(simplifie, generique)

    def test_fiche_entreprise_millesimee(self):
        con = base_test(entreprise_millesimee=True)
        self.addCleanup(con.close)
        inserer(con, "secteur_activite", COD_SECT_ACTI="B020101", LIB_SECT_ACTI="Autre activité", COD_SDIV_ACTI="B0201")
        entreprise(con, "a", EXERCICE="2023")
        entreprise(con, "a", EXERCICE="2024", COD_CLS_ACTI="", COD_SECT_ACTI="B020101")
        postes(con, "a", "resultat", exercice="2023", XB=100)
        postes(con, "a", "resultat", exercice="2024", XB=300)
        self.assertEqual(self.entreprises(con), [("a", 2023, "A010101"), ("a", 2024, "B020101")])
        self.assertEqual(indicateurs(con, "a", 2024)["chiffre_affaires"], 300)


class PaysControle(unittest.TestCase):
    """Même règle que les feuilles ControleFinancier : égalités départagées par la proximité avec la Côte d'Ivoire."""

    def test_egalites_et_parts_a_zero(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
        from test_centrale_calculs import PaysControleTest
        con = base_test()
        self.addCleanup(con.close)
        for code in sorted({p for actionnaires, _ in PaysControleTest.CAS.values() for p, *_ in actionnaires if p}):
            inserer(con, "pays", COD_PAYS=code, LIB_PAYS=f"Pays {code}")
        for ident, (actionnaires, attendu) in PaysControleTest.CAS.items():
            entreprise(con, ident)
            postes(con, ident, "passif", CA=1000)
            for ligne, (pays, parts, montant, *nom) in enumerate(actionnaires, start=1):
                inserer(con, "note_13", NCC=ident, CODE=ligne, ACTIONNAIRE=nom[0] if nom else f"Actionnaire {ligne}",
                        COD_PAYS=pays, NBRE_PART=parts, MNT_TOT_PART=montant, EXERCICE="2024")
            with self.subTest(entreprise=ident):
                self.assertEqual(indicateurs(con, ident)["pays_controle_code"], attendu)

if __name__ == "__main__":
    unittest.main()
