import asyncio
import copy
from pathlib import Path
import tempfile
import unittest

from fixtures import base_test, connaissances, effectif, entreprise, postes
from slayer.core.models import Column, DatasourceConfig, SlayerModel
from slayer.mcp.server import create_mcp_server
from slayer.storage.sqlite_storage import SQLiteStorage


class RequetesSlayer(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        asyncio.get_running_loop().set_debug(False)
        asyncio.get_running_loop().slow_callback_duration = 10
        self.temp = tempfile.TemporaryDirectory(prefix="test_centrale_slayer_")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name) / "source.duckdb"
        con = base_test(self.base)
        entreprise(con, "a", nom="Homonyme")
        entreprise(con, "b", nom="Homonyme")
        entreprise(con, "sans_effectif")
        entreprise(con, "sans_xc")
        entreprise(con, "smt", "SMT")
        postes(con, "a", "resultat", XB=100, XI=10, XC=100)
        postes(con, "b", "resultat", XB=100, XI=20, XC=400)
        postes(con, "sans_effectif", "resultat", XI=500, XC=1000)
        postes(con, "sans_xc", "resultat", XB=1000)
        postes(con, "smt", "resultat", KA=100, KX=100, JA=20, KZC=80)
        effectif(con, "a", 10)
        effectif(con, "b", 20)
        effectif(con, "sans_xc", 100)
        effectif(con, "smt", 10)
        con.close()
        self.storage = SQLiteStorage(db_path=str(Path(self.temp.name) / "connaissances.db"))
        await self.storage.save_datasource(DatasourceConfig(name=connaissances.DS, type="duckdb",
            connection_string="duckdb:///" + self.base.as_posix() + "?access_mode=read_only"))
        for modele in connaissances.modeles():
            await self.storage.save_model(modele)
        self.engine = create_mcp_server(storage=self.storage, _seed_help=False)._slayer_engine
        self.addAsyncCleanup(self.engine.aclose)

    async def mesure(self, nom):
        r = await self.engine.execute(query={"source_model": "indicateurs_entreprises", "measures": [nom]})
        return next(iter(r.data[0].values()))

    async def test_productivite_globale_normal_population_commune(self):
        # (100 + 400) / (10 + 20) ; différent de la moyenne individuelle (15).
        self.assertAlmostEqual(await self.mesure("productivite_globale"), 50 / 3)

    async def test_marge_globale_exige_ca_et_rn_disponibles(self):
        # NORMAL a/b + SMT : (10 + 20 + 80) / (100 + 100 + 100).
        self.assertAlmostEqual(await self.mesure("marge_nette_globale"), 110 / 3)

    async def test_taux_va_global_exige_va_et_ca_disponibles(self):
        # (100 + 400 + 80) / (100 + 100 + 100).
        self.assertAlmostEqual(await self.mesure("taux_valeur_ajoutee_global"), 580 / 3)

    async def test_requete_type_top_va_compile_et_separe_les_homonymes(self):
        query = next(q for ident, _, q in connaissances.REQUETES_TYPES if ident == "kb.ex.top-va")
        try:
            await self.engine.execute(query=query, dry_run=True)
        except Exception as err:
            self.fail(f"La requête de classement ne compile pas : {err}")
        r = await self.engine.execute(query=query)
        homonymes = [row for row in r.data if "Homonyme" in row.values()]
        self.assertEqual(len(homonymes), 2)
        self.assertEqual(sorted(next(v for k, v in row.items() if k.endswith("valeur_ajoutee_totale")) for row in homonymes), [100, 400])

    async def test_toutes_les_requetes_types_compilent_et_sexecutent(self):
        for ident, _, query in connaissances.REQUETES_TYPES:
            with self.subTest(requete=ident):
                try:
                    await self.engine.execute(query=query, dry_run=True)
                    await self.engine.execute(query=query)
                except Exception as err:
                    self.fail(f"La requête {ident} échoue : {err}")

    async def test_statistiques_productivite_ecart_type_population(self):
        query = next((q for ident, _, q in connaissances.REQUETES_TYPES if ident == "kb.ex.stats-productivite"), None)
        self.assertIsNotNone(query, "La requête de statistiques NORMAL manque")
        r = await self.engine.execute(query=query)
        row = {k.split(".")[-1]: v for k, v in r.data[0].items()}
        self.assertEqual(row["entreprises_observees"], 2)
        # En millions de FCFA par personne, comme la maquette : 100 / 10 et 400 / 20 FCFA.
        for nom, attendu in [("moyenne", 15), ("mediane", 15), ("premier_quartile", 12.5), ("troisieme_quartile", 17.5), ("ecart_type", 5)]:
            with self.subTest(statistique=nom):
                self.assertAlmostEqual(row[nom] * 1e6, attendu)

    async def test_exemple_permanents_conserve_la_nationalite_de_yf(self):
        con=__import__("duckdb").connect(str(self.base))
        con.execute("""INSERT INTO effectif_interne_salaire
            (GREF_REGCOM,COD_CAT,TOT_EFECT_INT,EFECT_NAT_M_INT,EFECT_NAT_F_INT,
             EFECT_UEMOA_M_INT,EFECT_UEMOA_F_INT,EFECT_HORS_UEMOA_M_INT,EFECT_HORS_UEMOA_F_INT)
            VALUES ('a','YF','25','22','0','3','0','0','0')""")
        con.close()
        query=next((q for ident,_,q in connaissances.REQUETES_TYPES if ident=="kb.ex.permanents-nationaux"),None)
        self.assertIsNotNone(query,"La requete des permanents doit etre fournie")
        r=await self.engine.execute(query=query)
        row={k.split(".")[-1]:v for k,v in r.data[0].items()}
        self.assertEqual(row["nationaux"],22)
        self.assertEqual(row["non_nationaux"],3)
        self.assertEqual(row["permanents"],25)

    async def test_exemple_permanents_ventilation_partielle(self):
        con=__import__("duckdb").connect(str(self.base))
        con.execute("""INSERT INTO effectif_interne_salaire
            (GREF_REGCOM,COD_CAT,TOT_EFECT_INT,EFECT_NAT_M_INT,EFECT_UEMOA_M_INT)
            VALUES ('a','YF','25','22','3')""")
        con.close()
        query=next(q for ident,_,q in connaissances.REQUETES_TYPES if ident=="kb.ex.permanents-nationaux")
        r=await self.engine.execute(query=query)
        row={k.split(".")[-1]:v for k,v in r.data[0].items()}
        self.assertEqual(row["nationaux"],22)
        self.assertEqual(row["non_nationaux"],3)

    async def test_exemple_permanents_sans_ventilation_reste_indisponible(self):
        con=__import__("duckdb").connect(str(self.base))
        con.execute("INSERT INTO effectif_interne_salaire (GREF_REGCOM,COD_CAT,TOT_EFECT_INT) VALUES ('a','YF','25')")
        con.close()
        query=next(q for ident,_,q in connaissances.REQUETES_TYPES if ident=="kb.ex.permanents-nationaux")
        r=await self.engine.execute(query=query)
        row={k.split(".")[-1]:v for k,v in r.data[0].items()}
        self.assertIsNone(row["nationaux"])
        self.assertIsNone(row["non_nationaux"])

    async def test_statistiques_une_entreprise_ecart_type_zero(self):
        query = copy.deepcopy(next(q for ident, _, q in connaissances.REQUETES_TYPES if ident == "kb.ex.stats-productivite"))
        query["filters"] = ["entreprises.identifiant = 'a'"]
        r = await self.engine.execute(query=query)
        row = {k.split(".")[-1]: v for k, v in r.data[0].items()}
        self.assertEqual(row["entreprises_observees"], 1)
        self.assertAlmostEqual(row["moyenne"] * 1e6, 10)
        self.assertEqual(row["ecart_type"], 0)

    async def test_statistiques_smt_seules_indisponibles(self):
        query = copy.deepcopy(next(q for ident, _, q in connaissances.REQUETES_TYPES if ident == "kb.ex.stats-productivite"))
        query["filters"] = ["entreprises.systeme_comptable = 'SMT'"]
        r = await self.engine.execute(query=query)
        row = {k.split(".")[-1]: v for k, v in r.data[0].items()}
        self.assertEqual(row["entreprises_observees"], 0)
        for nom in ["moyenne", "mediane", "minimum", "maximum", "ecart_type"]:
            self.assertIsNone(row[nom])

    async def test_part_de_marche_du_top_n_en_deux_etapes(self):
        con = __import__("duckdb").connect(str(self.base))
        con.execute("UPDATE resultat SET MNT_NET_EXO = '300' WHERE GREF_REGCOM = 'b' AND REF_LIG = 'XB'")
        con.execute("UPDATE resultat SET MNT_NET_EXO = '60' WHERE GREF_REGCOM = 'smt' AND REF_LIG = 'KA'")
        con.close()
        # CA : 1000, 300, 100, 60 ; l'entreprise sans CA ne compte pas.
        r = await self.engine.execute(query=connaissances.PART_MARCHE_TOP)
        row = {k.split(".")[-1]: v for k, v in r.data[0].items()}
        self.assertAlmostEqual(row["part_top_3"], 100 * 1400 / 1460)
        self.assertAlmostEqual(row["part_top_5"], 100)
        self.assertEqual(row["entreprises"], 5)

    async def test_evolution_d_un_exercice_a_l_autre(self):
        con = __import__("duckdb").connect(str(self.base))
        for ident, ca in [("a", 50), ("b", 50), ("sans_xc", 500)]:
            postes(con, ident, "resultat", exercice="2023", XB=ca)
        con.close()
        query = next(q for ident, _, q in connaissances.REQUETES_TYPES if ident == "kb.ex.evolution-ca")
        r = await self.engine.execute(query=query)
        lignes = [{k.split(".")[-1]: v for k, v in ligne.items()} for ligne in r.data]
        self.assertEqual([ligne["ca"] for ligne in lignes], [600, 1300])  # 2023 puis 2024 (dont la SMT)
        self.assertIsNone(lignes[0]["evolution_ca_pct"])
        self.assertAlmostEqual(lignes[1]["evolution_ca_pct"], 100 * (1300 / 600 - 1))

    async def test_requetes_types_filtrees_sur_l_exercice(self):
        for ident, _, query in connaissances.REQUETES_TYPES:
            with self.subTest(requete=ident):
                if ident in connaissances.EVOLUTIONS:
                    self.assertNotIn("filters", query)
                else:
                    self.assertEqual(query["filters"][0], f"exercice = {connaissances.EXERCICE_EXEMPLE}")

    async def test_ratios_globaux_denominateur_nul_restent_indisponibles(self):
        # Exerce les vraies formules enregistrées, avec des contributions contrôlées.
        colonnes = ["rn_marge_globale", "ca_marge_globale", "va_taux_global", "ca_taux_global",
                    "va_productivite_globale", "effectif_productivite_globale"]
        cas = ["(10, 0, 10, 0, 10, 1)", "(0, 0, 0, 0, 0, 1)",
               "(10, 100, 10, 100, 10, 1), (10, -100, 10, -100, 10, 1)"]
        for n, lignes in enumerate(cas):
            modele = SlayerModel(name=f"limite_{n}", data_source=connaissances.DS,
                sql=f"SELECT * FROM (VALUES {lignes}) t({', '.join(colonnes)})",
                columns=[Column(name=c, type="number") for c in colonnes],
                measures=connaissances.modele_indicateurs().measures)
            await self.storage.save_model(modele)
            for mesure in ["marge_nette_globale", "taux_valeur_ajoutee_global"]:
                with self.subTest(cas=n, mesure=mesure):
                    r = await self.engine.execute(query={"source_model": modele.name, "measures": [mesure]})
                    self.assertIsNone(next(iter(r.data[0].values())))


if __name__ == "__main__":
    unittest.main()
