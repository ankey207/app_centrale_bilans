"""Agent : catalogue dans les instructions, délai et relances, reprise après une panne de DeepSeek.

Aucun appel réseau : le client DeepSeek est remplacé par un faux client.
"""

import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from openai import APITimeoutError, AuthenticationError

from fixtures import base_test, connaissances, entreprise, postes
from slayer.core.models import DatasourceConfig
from slayer.storage.sqlite_storage import SQLiteStorage

import agent
import config


class FauxMessage:
    def __init__(self, contenu=None, appels=None):
        self.content = contenu
        self.tool_calls = appels

    def model_dump(self, exclude_none=True):
        message = {"role": "assistant", "content": self.content}
        if self.tool_calls:
            message["tool_calls"] = [{"id": a.id, "type": "function",
                                      "function": {"name": a.function.name, "arguments": a.function.arguments}}
                                     for a in self.tool_calls]
        return message


class FauxAppel:
    def __init__(self, ident, nom, arguments):
        self.id = ident
        self.function = type("Fonction", (), {"name": nom, "arguments": json.dumps(arguments)})()


class FauxClient:
    """Rejoue une suite de réponses ; une exception de la suite est levée à son tour."""

    def __init__(self, reponses):
        self.reponses = list(reponses)
        self.appels = []
        self.chat = type("Chat", (), {"completions": self})()

    def create(self, **kwargs):
        self.appels.append(kwargs)
        reponse = self.reponses.pop(0)
        if isinstance(reponse, Exception):
            raise reponse
        return type("Reponse", (), {"choices": [type("Choix", (), {"message": reponse})()]})()


REQUETE = {"source_model": "indicateurs_entreprises", "measures": [{"formula": "sum(chiffre_affaires)", "name": "ca_total"}]}


class Agent(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dossier = tempfile.TemporaryDirectory(prefix="test_agent_")
        base = Path(cls.dossier.name) / "source.duckdb"
        con = base_test(base)
        entreprise(con, "a", nom="ENTREPRISE CONFIDENTIELLE")
        postes(con, "a", "resultat", XB=100)
        con.close()
        cls.stockage = Path(cls.dossier.name) / "connaissances.db"
        storage = SQLiteStorage(db_path=str(cls.stockage))

        async def preparer():
            await storage.save_datasource(DatasourceConfig(name=connaissances.DS, type="duckdb",
                                                           connection_string="duckdb:///" + base.as_posix() + "?access_mode=read_only"))
            for modele in connaissances.modeles():
                await storage.save_model(modele)
            await connaissances.enregistrer_connaissances(storage)

        asyncio.run(preparer())

    @classmethod
    def tearDownClass(cls):
        cls.dossier.cleanup()

    def assistant(self):
        with patch.object(config, "STOCKAGE_SLAYER", self.stockage), patch.object(config, "DEEPSEEK_API_KEY", "cle-de-test"):
            a = agent.Assistant()
        self.addCleanup(lambda: asyncio.run(a.engine.aclose()))
        return a

    def test_catalogue_complet_dans_les_instructions_sans_donnees(self):
        a = self.assistant()
        for modele in connaissances.modeles():
            with self.subTest(modele=modele.name):
                self.assertIn(f"- {modele.name} :", a.instructions)
        for colonne in ("ratios_centrale", "charges_personnel_ca", "tranche_chiffre_affaires", "categorie_juridique*"):
            self.assertIn(colonne, a.instructions)
        for identifiant, _, requete in connaissances.REQUETES_TYPES:
            self.assertIn(f"- {identifiant} :", a.instructions)
            self.assertIn(json.dumps(requete, ensure_ascii=False), a.instructions)
        self.assertIn("- kb.ratios :", a.instructions)
        # La requête en deux étapes figure avec les requêtes types, et toute mémoire citée existe.
        requetes_types = a.instructions.split("REQUÊTES TYPES VALIDÉES")[1]
        self.assertIn(json.dumps(connaissances.PART_MARCHE_TOP, ensure_ascii=False), requetes_types)
        identifiants = {ident for ident, _, _, _ in connaissances.MEMOIRES} | {ident for ident, _, _ in connaissances.REQUETES_TYPES}
        for texte in [m[2] for m in connaissances.MEMOIRES] + [agent.INSTRUCTIONS]:
            for cite in __import__("re").findall(r"\bkb\.[a-z.-]*[a-z]", texte):
                with self.subTest(reference=cite):
                    self.assertIn(cite, identifiants)
        self.assertNotIn("ENTREPRISE CONFIDENTIELLE", a.instructions)
        self.assertNotIn("catalogue", [o["function"]["name"] for o in agent.OUTILS])

    def test_delai_et_relances_transmis_au_client(self):
        a = self.assistant()
        self.assertEqual(a.client.timeout, config.DEEPSEEK_DELAI_S)
        self.assertEqual(a.client.max_retries, config.DEEPSEEK_RELANCES)

    def test_decrire_modele_limite_aux_colonnes_demandees(self):
        a = self.assistant()
        texte = a.decrire_modele("ratios_centrale", ["ratios_centrale.charges_personnel_ca", "inexistante"])
        self.assertIn("charges_personnel_ca", texte)
        self.assertNotIn("coefficient_liquidite", texte)
        self.assertIn("inexistante", texte)

    def test_panne_de_deepseek_rend_la_main_avec_les_requetes_validees(self):
        a = self.assistant()
        panne = APITimeoutError(request=httpx.Request("POST", "https://api.deepseek.com/chat/completions"))
        a.client = FauxClient([
            FauxMessage(appels=[FauxAppel("1", "proposer_requete", {"titre": "CA", "resume": "CA total", "requete": REQUETE})]),
            panne,
        ])
        reponse = a.repondre("Quel est le chiffre d'affaires total ?")
        self.assertIn("n'a pas répondu", reponse.texte)
        self.assertEqual(len(reponse.requetes), 1)
        self.assertEqual(reponse.trace[-1]["outil"], "deepseek")
        self.assertEqual(a.client.appels[0]["messages"][0]["content"], a.instructions)

    def test_exercice_affiche_en_annee(self):
        a = self.assistant()
        requete = next(q for ident, _, q in connaissances.REQUETES_TYPES if ident == "kb.ex.evolution-ca")
        resultat = a.executer(requete)
        self.assertIsNone(resultat.erreur)
        self.assertEqual(list(resultat.tableau["exercice"]), [2024])
        self.assertEqual(a.exercices, [2024])

    def test_erreur_de_configuration_remonte(self):
        a = self.assistant()
        refus = AuthenticationError("clé refusée", response=httpx.Response(401, request=httpx.Request("POST", "https://x")), body=None)
        a.client = FauxClient([refus])
        with self.assertRaises(AuthenticationError):
            a.repondre("Quel est le chiffre d'affaires total ?")


if __name__ == "__main__":
    unittest.main()
