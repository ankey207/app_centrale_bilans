# -*- coding: utf-8 -*-
"""
Agent de questions en langage naturel sur la Centrale des bilans.

Confidentialite : le modele de langage (DeepSeek) ne voit JAMAIS les donnees.
Il ne consulte que la couche semantique SLayer (descriptions des modeles,
regles de calcul, memoires metier, valeurs de nomenclature) et propose des
requetes. SLayer les valide a blanc (compilation SQL sans execution). C'est
l'application qui les execute ensuite et affiche les tableaux a l'utilisateur ;
aucun resultat n'est renvoye au modele ni ajoute a son historique.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import pandas as pd
from openai import OpenAI
from slayer.async_utils import run_sync
from slayer.core.query import SlayerQuery
from slayer.mcp.server import create_mcp_server
from slayer.storage.sqlite_storage import SQLiteStorage

import config
import referentiel as ref

LIMITE_LIGNES = 5000
MAX_ETAPES = 14

# Colonne code -> colonne libelle, pour presenter les valeurs de nomenclature par paires.
PAIRES_CODE_LIBELLE = {
    "activite_code": "activite", "groupe_code": "groupe", "division_code": "division",
    "classe_activite_code": "classe_activite", "forme_juridique_code": "forme_juridique",
    "pays_siege_code": "pays_siege", "pays_controle_code": "pays_controle", "categorie_code": "categorie",
    "pays_code": "pays", "code": "libelle", "compte": "libelle", "ligne": "libelle",
}

INSTRUCTIONS = f"""Tu es l'assistant d'analyse de la Centrale des bilans de Côte d'Ivoire (exercice {config.EXERCICE}).
Tu aides des analystes à interroger les états financiers des entreprises en traduisant leurs questions en requêtes
pour la couche sémantique SLayer.

RÈGLE ABSOLUE DE CONFIDENTIALITÉ
- Tu ne vois jamais les données et tu ne dois jamais en inventer : aucun chiffre, aucun nom d'entreprise, aucun classement.
- Tu proposes des requêtes avec l'outil proposer_requete. SLayer les valide, puis l'application les exécute et affiche
  directement les tableaux à l'utilisateur. Tu ne reçois jamais leur résultat.
- Ta réponse finale résume en français ce que calcule chaque tableau proposé : indicateurs et formules, périmètre
  (système NORMAL/SMT, entreprises retenues), filtres, regroupements, tri, unité (FCFA, %, jours...), et les limites utiles
  (indicateur NULL si ses valeurs requises sont absentes, TFT et productivité réservés au NORMAL...). Elle ne contient aucun résultat.

MÉTHODE
1. Repère les modèles et les règles : outil catalogue, puis rechercher (mémoires métier, requêtes types, colonnes).
2. Lis les règles métier pertinentes avec lire_memoires et la structure exacte avec decrire_modele.
   N'utilise que des colonnes et mesures qui existent réellement.
3. Pour filtrer sur un libellé ou un code (activité, division, type de contrôle, pays...), obtiens l'orthographe
   exacte avec valeurs_possibles ; ne devine jamais un libellé.
4. Appelle proposer_requete. Si SLayer refuse la requête, corrige-la d'après le message et propose-la de nouveau.
   Une question peut demander plusieurs tableaux : propose-les dans l'ordre de lecture.
5. Si la question porte sur une définition ou une méthode (et non sur des chiffres), réponds à partir des mémoires
   sans proposer de requête. Si elle est ambiguë, choisis l'interprétation la plus courante et dis-le dans le résumé.

SYNTAXE DES REQUÊTES SLAYER (objet JSON)
- {{"source_model": "indicateurs_entreprises",
    "measures": [{{"formula": "sum(chiffre_affaires)", "name": "ca_total"}}, {{"formula": "count(chiffre_affaires)", "name": "entreprises_observees"}}],
    "dimensions": ["entreprises.division_code", "entreprises.division"],
    "filters": ["entreprises.systeme_comptable = 'NORMAL'", "a_compte_resultat = true"],
    "order": [{{"column": "ca_total", "direction": "desc"}}], "limit": 20}}
- Les colonnes d'un modèle joint s'écrivent avec son nom : entreprises.activite, entreprises.type_controle...
  Le modèle indicateurs_entreprises (une ligne par entreprise) est le point de départ de la plupart des questions chiffrées.
- Agrégations : sum, avg, min, max, count(*), count(colonne), count_distinct(colonne), percentile(colonne, p=0.5) pour la
  médiane, stddev_pop pour l'écart-type de la population comme dans la maquette. stddev_samp uniquement si l'utilisateur
  demande explicitement un écart-type d'échantillon. Les mesures nommées s'utilisent par leur nom seul (ex. "marge_nette_globale").
- Filtre sur un agrégat : "sum(chiffre_affaires) > 1000000000". Classement : "rank(sum(valeur_ajoutee), direction='desc')" ;
  part d'un total : sum(x, partition_by=colonne). Plusieurs étapes : une liste de requêtes, les premières nommées ("name")
  et réutilisées comme source_model par les suivantes.
- Sans mesure, les dimensions donnent les combinaisons distinctes ; pour lister des entreprises avec leurs indicateurs, mettre
  entreprises.identifiant ET entreprises.raison_sociale en dimensions, avec les indicateurs en mesures sum(...), un tri et une limite.
  Deux entreprises homonymes doivent rester distinctes. Choisis un alias de mesure différent des noms des colonnes existantes.
- Une donnée absente est NULL, jamais zéro. Compte les valeurs disponibles avec count(colonne), pas avec la présence de l'état.
  Si aucune valeur n'est disponible, le tableau correspond à N/A. Les zéros explicitement renseignés restent valides.
- Résultat net : utilise indicateurs_entreprises.resultat_net, issu uniquement de la table resultat.
  NORMAL = XI ; SMT = KZC directement, sans reconstitution ni condition sur KX. KZC égal à zéro reste valide.
  Sans donnée exploitable dans resultat, N/A. Le poste HB du passif ne remplace jamais ce résultat.
- Salariés permanents : catégorie YF dans effectifs_par_categorie ; nationaux = les deux colonnes nationaux,
  non nationaux = les quatre colonnes UEMOA et hors UEMOA. YM désigne les permanents extérieurs, à distinguer.
  Conserve les montants et effectifs déclarés, sans recalculer les totaux ni réaffecter leurs écarts aux permanents.
- Pour reproduire la feuille RepartitionCa, filtre chiffre_affaires >= 0 ; le CA global sans filtre inclut les CA négatifs.
- Productivité : NORMAL seulement, XC observé et YO > 0 ; productivite_par_employe est en FCFA par personne.
  Pour les millions FCFA de la maquette, diviser par 1000000. Pour le ratio des totaux, utiliser productivite_globale.
  Utilise également les mesures nommées marge_nette_globale et taux_valeur_ajoutee_global pour les ratios sur totaux :
  elles retiennent une population commune au numérateur et au dénominateur.
- Documentation SLayer détaillée : lire_memoires(["help.queries", "help.aggregations", "help.transforms", "help.joins"]).

Réponds toujours en français, de façon concise et précise."""

OUTILS = [
    {"type": "function", "function": {
        "name": "catalogue",
        "description": "Liste les modèles de la Centrale des bilans avec leur description, leurs mesures et leurs jointures.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "rechercher",
        "description": "Recherche par le sens dans les mémoires métier, les requêtes types et les entités (modèles, colonnes, mesures). À utiliser avant de construire une requête.",
        "parameters": {"type": "object", "properties": {"question": {"type": "string", "description": "Mots-clés ou question en français."}}, "required": ["question"]}}},
    {"type": "function", "function": {
        "name": "decrire_modele",
        "description": "Structure complète d'un modèle : colonnes (type, description), mesures (formule), jointures. Aucune donnée.",
        "parameters": {"type": "object", "properties": {"modele": {"type": "string"}}, "required": ["modele"]}}},
    {"type": "function", "function": {
        "name": "lire_memoires",
        "description": "Texte complet de mémoires métier ou d'aide SLayer, par identifiant (ex. kb.effectifs, kb.agregats, help.queries).",
        "parameters": {"type": "object", "properties": {"identifiants": {"type": "array", "items": {"type": "string"}}}, "required": ["identifiants"]}}},
    {"type": "function", "function": {
        "name": "valeurs_possibles",
        "description": "Valeurs exactes d'une colonne de nomenclature (codes et libellés d'activités, divisions, types de contrôle, pays, catégories d'effectifs, postes...). Refusé pour les colonnes contenant des données d'entreprise.",
        "parameters": {"type": "object", "properties": {"modele": {"type": "string"}, "colonne": {"type": "string"}}, "required": ["modele", "colonne"]}}},
    {"type": "function", "function": {
        "name": "proposer_requete",
        "description": "Propose une requête SLayer qui sera validée puis exécutée par l'application ; le tableau est affiché à l'utilisateur et tu ne vois pas son résultat.",
        "parameters": {"type": "object", "properties": {
            "titre": {"type": "string", "description": "Titre court du tableau."},
            "resume": {"type": "string", "description": "Ce que calcule la requête, en langage naturel : indicateurs, formules, périmètre, filtres, tri, unité."},
            "requete": {"type": ["object", "array"], "description": "Objet requête SLayer, ou liste d'objets pour une requête en plusieurs étapes."}},
            "required": ["titre", "resume", "requete"]}}},
]


@dataclass
class RequeteProposee:
    titre: str
    resume: str
    requete: Any


@dataclass
class Reponse:
    texte: str
    requetes: list[RequeteProposee]
    historique: list[dict]  # echanges avec le modele, sans aucune donnee
    trace: list[dict] = field(default_factory=list)


@dataclass
class Resultat:
    tableau: pd.DataFrame | None
    sql: str | None
    erreur: str | None
    tronque: bool = False


class Assistant:
    def __init__(self):
        if not config.STOCKAGE_SLAYER.exists():
            raise RuntimeError("La base de connaissances SLayer n'existe pas : lancer d'abord configurer_slayer.py.")
        if not config.DEEPSEEK_API_KEY:
            raise RuntimeError("Clé DEEPSEEK_API_KEY absente du fichier .env.")
        self.storage = SQLiteStorage(db_path=str(config.STOCKAGE_SLAYER))
        self.mcp = create_mcp_server(storage=self.storage, _seed_help=False)
        self.engine = self.mcp._slayer_engine
        self.client = OpenAI(api_key=config.DEEPSEEK_API_KEY, base_url=config.DEEPSEEK_BASE_URL)

    # ------------------------------------------------------------------ outils SLayer (metadonnees seulement)
    def _outil_slayer(self, nom: str, arguments: dict) -> str:
        retour = run_sync(self.mcp.call_tool(nom, arguments))
        return retour[1]["result"] if isinstance(retour, tuple) else str(retour)

    def catalogue(self) -> str:
        return self._outil_slayer("models_summary", {"datasource_name": config.DATASOURCE})

    def rechercher(self, question: str) -> str:
        # L'analyseur plein texte de SLayer echoue sans message sur une apostrophe.
        question = question.replace("'", " ").replace("’", " ")
        brut = json.loads(self._outil_slayer("search", {"question": question, "max_results": 12, "compact": True}))
        utiles = ("kind", "id", "description", "text", "query")
        return json.dumps({"resultats": [{k: v for k, v in r.items() if k in utiles and v} for r in brut.get("results", [])]},
                          ensure_ascii=False, indent=1)

    def decrire_modele(self, modele: str) -> str:
        m = run_sync(self.storage.get_model(modele, data_source=config.DATASOURCE))
        if m is None:
            return f"Modèle inconnu : {modele}."
        listables = ref.COLONNES_NOMENCLATURE.get(m.name, [])
        lignes = [f"# {m.name}", m.description or "", "", "## Colonnes (nom | type | description)"]
        lignes += [f"- {c.name} | {getattr(c.type, 'value', c.type)} | {c.description or ''}"
                   + (" [valeurs_possibles disponible]" if c.name in listables else "")
                   for c in m.columns if not c.hidden]
        if m.measures:
            lignes += ["", "## Mesures (nom = formule : description)"]
            lignes += [f"- {mm.name} = {mm.formula} : {mm.description or ''}" for mm in m.measures]
        if m.joins:
            lignes += ["", "## Jointures"]
            lignes += [f"- vers {j.target_model} sur {j.join_pairs} ({getattr(j.cardinality, 'value', j.cardinality)})" for j in m.joins]
        return "\n".join(lignes)

    def lire_memoires(self, identifiants: list[str]) -> str:
        references = [i if i.startswith("memory:") else f"memory:{i}" for i in identifiants]
        return self._outil_slayer("inspect", {"entity_type": "memory", "reference": references, "compact": False})

    def valeurs_possibles(self, modele: str, colonne: str) -> str:
        if colonne not in ref.COLONNES_NOMENCLATURE.get(modele, []):
            return (f"Refusé : {modele}.{colonne} n'est pas une colonne de nomenclature. Ses valeurs sont des données "
                    "d'entreprise et ne te sont pas communiquées. Utilise un filtre générique (ex. upper(colonne) like '%MOT%').")
        dimensions = [colonne] + ([PAIRES_CODE_LIBELLE[colonne]] if colonne in PAIRES_CODE_LIBELLE
                                  and PAIRES_CODE_LIBELLE[colonne] in ref.COLONNES_NOMENCLATURE[modele] else [])
        requete = {"source_model": modele, "dimensions": dimensions,
                   "order": [{"column": colonne, "direction": "asc"}], "limit": 500}
        r = run_sync(self.engine.execute(query=requete))
        valeurs = [" — ".join(str(ligne.get(f"{modele}.{d}")) for d in dimensions) for ligne in r.data]
        return f"{len(valeurs)} valeurs de {modele}.{colonne} :\n" + "\n".join(valeurs)

    def valider(self, requete: Any) -> str | None:
        """Compile la requete sans l'executer ; renvoie le message d'erreur, ou None si elle est valide."""
        try:
            if isinstance(requete, str):
                requete = json.loads(requete)
            for etape in (requete if isinstance(requete, list) else [requete]):
                SlayerQuery.model_validate(etape)
            run_sync(self.engine.execute(query=requete, dry_run=True))
        except Exception as err:  # message de compilation : aucune donnee n'a ete lue
            return f"{type(err).__name__}: {str(err)[:1500]}"
        return None

    # ------------------------------------------------------------------ dialogue avec le modele
    def _executer_outil(self, nom: str, arguments: dict, requetes: list[RequeteProposee]) -> str:
        if nom == "catalogue":
            return self.catalogue()
        if nom == "rechercher":
            return self.rechercher(arguments.get("question", ""))
        if nom == "decrire_modele":
            return self.decrire_modele(arguments.get("modele", ""))
        if nom == "lire_memoires":
            return self.lire_memoires(arguments.get("identifiants", []))
        if nom == "valeurs_possibles":
            return self.valeurs_possibles(arguments.get("modele", ""), arguments.get("colonne", ""))
        if nom == "proposer_requete":
            requete = arguments.get("requete")
            if isinstance(requete, str):
                try:
                    requete = json.loads(requete)
                except json.JSONDecodeError as err:
                    return f"Requête refusée : JSON invalide ({err})."
            erreur = self.valider(requete)
            if erreur:
                return f"Requête refusée par SLayer, corrige-la : {erreur}"
            requetes.append(RequeteProposee(arguments.get("titre", "Résultat"), arguments.get("resume", ""), requete))
            return (f"Requête n°{len(requetes)} validée par SLayer. L'application l'exécutera et affichera le tableau à "
                    "l'utilisateur ; tu n'en verras pas le résultat.")
        return f"Outil inconnu : {nom}."

    def repondre(self, question: str, historique: list[dict] | None = None, suivi=None) -> Reponse:
        """Fait travailler le modele sur la question ; renvoie son resume et les requetes validees (non executees)."""
        historique = list(historique or [])
        messages = [{"role": "system", "content": INSTRUCTIONS}, *historique, {"role": "user", "content": question}]
        requetes: list[RequeteProposee] = []
        trace: list[dict] = []
        texte = ""
        for _ in range(MAX_ETAPES):
            reponse = self.client.chat.completions.create(model=config.DEEPSEEK_MODEL, messages=messages, tools=OUTILS)
            message = reponse.choices[0].message
            messages.append(message.model_dump(exclude_none=True))
            if not message.tool_calls:
                texte = message.content or ""
                break
            for appel in message.tool_calls:
                try:
                    arguments = json.loads(appel.function.arguments or "{}")
                except json.JSONDecodeError:
                    arguments = {}
                if suivi:
                    suivi(appel.function.name, arguments)
                try:
                    retour = self._executer_outil(appel.function.name, arguments, requetes)
                except Exception as err:
                    retour = f"Erreur de l'outil : {type(err).__name__}: {str(err)[:500]}"
                trace.append({"outil": appel.function.name, "arguments": arguments, "retour": retour})
                messages.append({"role": "tool", "tool_call_id": appel.id, "content": retour})
        else:
            texte = "Je n'ai pas réussi à construire une requête valide en un nombre raisonnable d'étapes. Reformulez la question."
        return Reponse(texte=texte, requetes=requetes, historique=messages[1:], trace=trace)

    # ------------------------------------------------------------------ execution (hors modele de langage)
    def executer(self, requete: Any) -> Resultat:
        """Execute une requete validee pour l'affichage ; le resultat ne repart jamais vers le modele."""
        requete = json.loads(json.dumps(requete))
        derniere = requete[-1] if isinstance(requete, list) else requete
        sans_limite = not derniere.get("limit")
        if sans_limite:
            derniere["limit"] = LIMITE_LIGNES + 1
        try:
            r = run_sync(self.engine.execute(query=requete))
        except Exception as err:
            return Resultat(None, None, f"{type(err).__name__}: {err}")
        lignes = r.data[:LIMITE_LIGNES] if sans_limite else r.data
        tableau = pd.DataFrame(lignes, columns=r.columns)
        noms = [c.split(".")[-1] for c in r.columns]
        tableau.columns = noms if len(set(noms)) == len(noms) else r.columns
        return Resultat(tableau, r.sql, None, tronque=sans_limite and len(r.data) > LIMITE_LIGNES)
