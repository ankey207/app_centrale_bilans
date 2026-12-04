from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import duckdb
from streamlit.testing.v1 import AppTest

from fixtures import base_test, connaissances, inserer, entreprise


class AvertissementInterface(unittest.TestCase):
    def test_coherence_effectifs_signalee_localement_sans_historique_llm(self):
        with tempfile.TemporaryDirectory(prefix="test_coherence_interface_") as dossier:
            base=Path(dossier)/"source.duckdb"
            con=base_test(base)
            entreprise(con,"test")
            for cat,nombre in [("YA",5),("YB",5),("YC",5),("YD",5),("YE",30),("YF",25),("YG",5)]:
                inserer(con,"effectif_interne_salaire",GREF_REGCOM="test",COD_CAT=cat,TOT_EFECT_INT=nombre)
            con.close()
            app=Path(__file__).resolve().parents[1]/"app.py"
            with patch.object(connaissances.config,"BASE_SOURCE",base):
                at=AppTest.from_file(str(app),default_timeout=30).run()
                self.assertFalse(at.exception)
                self.assertTrue(any("effectifs internes" in w.value for w in at.warning))
                self.assertEqual(at.session_state["historique_llm"],[])
                self.assertEqual(at.session_state["conversation"],[])

    def test_avertissement_local_hors_historique_et_actualise_apres_correction_source(self):
        with tempfile.TemporaryDirectory(prefix="test_interface_charges_") as dossier:
            base = Path(dossier) / "source.duckdb"
            con = base_test(base)
            inserer(con, "comp_charges", GREF_REGCOM="test", NO_CPTE="RM", MNT_CHRG_EXO="3e24")
            con.close()
            app = Path(__file__).resolve().parents[1] / "app.py"
            with patch.object(connaissances.config, "BASE_SOURCE", base):
                at = AppTest.from_file(str(app), default_timeout=30).run()
                self.assertFalse(at.exception)
                self.assertEqual(len(at.warning), 1)
                self.assertIn("3,00e+24", at.warning[0].value)
                self.assertIn("RM", at.warning[0].value)
                self.assertEqual(at.session_state["historique_llm"], [])
                self.assertEqual(at.session_state["conversation"], [])
                with duckdb.connect(str(base)) as con:
                    con.execute("UPDATE comp_charges SET MNT_CHRG_EXO='100'")
                at.run()
                self.assertFalse(at.exception)
                self.assertFalse(at.warning)

    def test_ca_negatif_signale_sans_correction(self):
        from fixtures import postes
        with tempfile.TemporaryDirectory(prefix="test_interface_ca_") as dossier:
            base = Path(dossier) / "source.duckdb"
            con = base_test(base)
            entreprise(con, "a")
            postes(con, "a", "resultat", XB=-500)
            con.close()
            app = Path(__file__).resolve().parents[1] / "app.py"
            with patch.object(connaissances.config, "BASE_SOURCE", base):
                at = AppTest.from_file(str(app), default_timeout=30).run()
                self.assertFalse(at.exception)
                alertes = [w for w in at.warning if w.proto.title == "Chiffres d'affaires négatifs"]
                self.assertEqual(len(alertes), 1)
                self.assertIn("1 en 2024", alertes[0].value)

    def test_controle_indisponible_affiche_une_alerte_sans_creer_la_base(self):
        with tempfile.TemporaryDirectory(prefix="test_interface_absente_") as dossier:
            base = Path(dossier) / "absente.duckdb"
            app = Path(__file__).resolve().parents[1] / "app.py"
            with patch.object(connaissances.config, "BASE_SOURCE", base):
                at = AppTest.from_file(str(app), default_timeout=30).run()
                self.assertFalse(at.exception)
                self.assertEqual(len(at.warning), 1)
                self.assertFalse(base.exists())


class FauxAssistant:
    """Remplace l'assistant : aucun appel à DeepSeek ni à SLayer."""
    panne = False

    def repondre(self, question, historique, suivi=None):
        import agent
        if self.panne:
            raise RuntimeError("service indisponible")
        appels = [("lire_memoires", {"identifiants": ["kb.agregats"]}),
                  ("proposer_requete", {"titre": "Chiffre d'affaires total"})]
        for outil, arguments in appels:
            if suivi:
                suivi(outil, arguments)
        trace = [{"outil": appels[0][0], "arguments": appels[0][1], "retour": "règles"},
                 {"outil": appels[1][0], "arguments": appels[1][1], "retour": "Requête n°1 validée par SLayer."}]
        requete = {"source_model": "indicateurs_entreprises", "measures": [{"formula": "sum(chiffre_affaires)", "name": "ca"}]}
        return agent.Reponse("Le tableau donne le chiffre d'affaires total.",
                             [agent.RequeteProposee("Chiffre d'affaires total", "Somme du CA", requete)],
                             [{"role": "user", "content": question}], trace)

    def executer(self, requete):
        import agent
        import pandas as pd
        return agent.Resultat(pd.DataFrame({"ca": [1234.5]}), "SELECT 'SQL très long'", None)


class ParcoursInterface(unittest.TestCase):
    def setUp(self):
        import streamlit as st
        st.cache_resource.clear()
        dossier = tempfile.TemporaryDirectory(prefix="test_interface_parcours_")
        self.addCleanup(dossier.cleanup)
        base = Path(dossier.name) / "source.duckdb"
        base_test(base).close()
        for cible in (patch.object(connaissances.config, "BASE_SOURCE", base), patch("agent.Assistant", FauxAssistant)):
            cible.start()
            self.addCleanup(cible.stop)
        FauxAssistant.panne = False
        self.at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=30).run()

    def test_barre_laterale_trois_exemples_et_accueil(self):
        boutons = self.at.sidebar.button
        self.assertEqual(len(boutons), 4)  # « Nouvelle conversation » et trois exemples
        self.assertTrue(boutons[0].disabled)
        self.assertTrue(any("25 ratios" in m.value for m in self.at.markdown))

    def test_exemple_affiche_demarche_tableau_et_requete_slayer_sans_sql(self):
        self.at.sidebar.button[2].click().run()
        self.assertFalse(self.at.exception)
        self.assertEqual(len(self.at.session_state["conversation"]), 1)
        self.assertEqual(len(self.at.chat_message), 2)
        self.assertEqual(len(self.at.dataframe), 1)
        self.assertFalse(any("25 ratios" in m.value for m in self.at.markdown))  # accueil masqué
        self.assertTrue(any("sum(chiffre_affaires)" in c.value for c in self.at.code))  # requête SLayer affichée
        self.assertFalse(any("SQL très long" in c.value for c in self.at.code))  # SQL jamais affiché
        self.assertNotIn("sql", self.at.session_state["conversation"][0]["requetes"][0]["resultat"])
        self.assertFalse(self.at.sidebar.button[0].disabled)
        self.at.sidebar.button[0].click().run()
        self.assertEqual(self.at.session_state["conversation"], [])

    def test_question_saisie_et_erreur_affichee(self):
        FauxAssistant.panne = True
        self.at.chat_input[0].set_value("Quel est le chiffre d'affaires total ?").run()
        self.assertFalse(self.at.exception)
        self.assertEqual(self.at.error[0].proto.title, "L'assistant n'a pas pu répondre")
        self.assertIn("service indisponible", self.at.error[0].value)


if __name__ == "__main__":
    unittest.main()
