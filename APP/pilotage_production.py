# -*- coding: utf-8 -*-
"""Pilotage des productions pour l'interface Streamlit.

Fichiers importés par session, lancement du moteur dans un fil d'exécution, suivi
de l'avancement et préparation du résultat à télécharger. Les pages de
``app_pages/`` n'y ajoutent que l'affichage.
"""
from __future__ import annotations

from datetime import date
import hashlib
import io
import queue
import re
import shutil
import tempfile
import threading
import time
import traceback
import unicodedata
import weakref
from pathlib import Path

import duckdb
from openpyxl import load_workbook
import streamlit as st

import Acces_duckdb
from journal_par_thread import capturer_sorties
import module_image_economique as imageeco
import module_centrale_bilan_web as moteur
from population_entreprises import CODE_ACTIVITE_NON_RENSEIGNEE, preparer_population
from declarations_comptables import inspecter_coherence_declarations, messages_coherence_declarations


MAX_LOG_CHARS = 12000

PRODUCTIONS = [
    "Synthese et analyse",
    "Activites - complet",
    "Groupes - complet",
    "Divisions - complet",
    "Activites - detail",
    "Groupes - detail",
    "Divisions - detail",
    "Image economique - Activites",
    "Image economique - Groupes",
    "Image economique - Divisions",
]
BLOCS_DETAIL = ["effectif", "bilan", "resultat", "tft", "ratio"]

# Feuilles remplies par le moteur, par famille de maquette. Une maquette qui ne les
# contient pas ferait échouer la production après plusieurs minutes de calcul.
FEUILLES_SYNTHESE = (
    "Classement", "EffectifSalaire", "Bilan", "CompteResultat", "TFT", "RepartionVA",
    "CaStockageProduit", "StructureBilan", "ControleFinancierUe", "ControleFinancierAfrik",
    "ControleFinancierAmerik", "ControleFinancierAsie", "EffectifIvoirien", "EffectifRegion",
    "EffectifHorsRegion", "SalaireIvoirien", "SalaireRegion", "SalaireHorsRegion",
    "RepartitionEffectif", "RepartitionCa", "RepartitionResultat", "FortTauxRentabilite",
)
FEUILLES_CONTROLE_DIVISIONS = ("DivisionsEntrepriseEntranger", "DivisionsEntrepriseNational", "DivisionsEntreprisePublic")
PREFIXES_UNITE = {"division": "DIVISION", "groupe": "GROUPE", "activite": "ACTIVITE"}
MAQUETTES = {
    "synthese": "la maquette de synthèse (modele_centrale_synthese.xlsx)",
    "image": "la maquette image économique (modele_imageeco.xlsx)",
    "division": "la maquette Divisions (modele_centrale_division_v2.xlsx)",
    "groupe": "la maquette Groupes (modele_centrale_groupe_v2.xlsx)",
    "activite": "la maquette Activités (modele_centrale_activite_v2.xlsx)",
}
MAX_FEUILLES_CITEES = 8


class SessionUploads:
    """Own imported files for one session, including their final cleanup."""

    def __init__(self):
        self.directory = tempfile.TemporaryDirectory(prefix="centrale_imports_")
        self._cleanup = weakref.finalize(self, self.directory.cleanup)
        self.files: dict[str, tuple[tuple, Path]] = {}

    def save(self, upload, suffix: str) -> Path | None:
        previous = self.files.get(suffix)
        if upload is None:
            if previous is not None:
                previous[1].unlink(missing_ok=True)
                del self.files[suffix]
            return None

        file_id = getattr(upload, "file_id", None)
        if file_id is not None:
            identity = (file_id, upload.name, upload.size)
        else:
            identity = (hashlib.sha256(upload.getbuffer()).digest(),)
        if previous is not None and previous[0] == identity and previous[1].exists():
            return previous[1]

        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix, dir=self.directory.name) as tmp:
            path = Path(tmp.name)
            try:
                tmp.write(upload.getbuffer())
            except Exception:
                tmp.close()
                path.unlink(missing_ok=True)
                raise
        self.files[suffix] = (identity, path)
        if previous is not None:
            previous[1].unlink(missing_ok=True)
        return path


def save_upload(upload, suffix: str) -> Path | None:
    uploads = st.session_state.get("_session_uploads")
    if uploads is None:
        if upload is None:
            return None
        uploads = SessionUploads()
        st.session_state["_session_uploads"] = uploads
    path = uploads.save(upload, suffix)
    if not uploads.files:
        uploads.directory.cleanup()
        del st.session_state["_session_uploads"]
    return path


def fix_mojibake(text: str) -> str:
    if not text:
        return text
    for _ in range(3):
        if not any(marker in text for marker in ("Ã", "Â", "â", "ƒ")):
            break
        try:
            repaired = text.encode("latin-1").decode("utf-8")
        except UnicodeError:
            try:
                repaired = text.encode("cp1252").decode("utf-8")
            except UnicodeError:
                break
        if repaired == text:
            break
        text = repaired
    replacements = {
        "Ã©": "é",
        "Ã¨": "è",
        "Ãª": "ê",
        "Ã«": "ë",
        "Ã ": "à",
        "Ã¢": "â",
        "Ã´": "ô",
        "Ã®": "î",
        "Ã¯": "ï",
        "Ã§": "ç",
        "Ã‰": "É",
        "Ãˆ": "È",
        "ÃŠ": "Ê",
        "â€™": "'",
        "â€œ": '"',
        "â€": '"',
        "Â°": "°",
        "Â": "",
    }
    for bad, good in replacements.items():
        text = text.replace(bad, good)
    return text


def format_ui_text(text: str) -> str:
    text = fix_mojibake(text)
    replacements = {
        r"\bdu secteur\b": "de l'activite",
        r"\bDu secteur\b": "De l'activite",
        r"\bau secteur\b": "a l'activite",
        r"\bAu secteur\b": "A l'activite",
        r"\bun secteur\b": "une activite",
        r"\bUn secteur\b": "Une activite",
        r"\btous les secteurs\b": "toutes les activites",
        r"\bTous les secteurs\b": "Toutes les activites",
        r"\bSecteurs\b": "Activites",
        r"\bSecteur\b": "Activite",
        r"\bsecteurs\b": "activites",
        r"\bsecteur\b": "activite",
        r"\bsectoriels\b": "par activite",
        r"\bsectorielles\b": "par activites",
    }
    for pattern, replacement in replacements.items():
        text = re.sub(pattern, replacement, text)
    return text


class BoundedLog(io.StringIO):
    def write(self, text: str) -> int:
        count = super().write(text)
        value = self.getvalue()
        if len(value) > MAX_LOG_CHARS:
            self.seek(0)
            self.truncate(0)
            super().write(value[-MAX_LOG_CHARS:])
        return count


class QueueLog:
    def __init__(self, output_queue: queue.Queue):
        self.output_queue = output_queue
        self.log = BoundedLog()
        self.pending = ""

    def write(self, text: str) -> int:
        cleaned_text = format_ui_text(text)
        self.log.write(cleaned_text)
        self.pending += cleaned_text
        while "\n" in self.pending:
            line, self.pending = self.pending.split("\n", 1)
            if line.strip():
                self.output_queue.put(("line", line.strip()))
        return len(text)

    def flush(self):
        if self.pending.strip():
            self.output_queue.put(("line", self.pending.strip()))
            self.pending = ""

    def getvalue(self) -> str:
        self.flush()
        return self.log.getvalue()


class ProductionTracker:
    BLOCK_LABELS = {
        "effectif": "Effectifs et salaires",
        "bilan": "Bilan",
        "resultat": "Résultat",
        "tft": "TFT",
        "ratio": "Ratios",
        "image": "Image économique",
        "synthese": "Synthèse et analyse",
    }

    def __init__(self, production: str, unit_codes: list[str] | None, expected_blocks: list[str]):
        self.query_count = 0
        self.production = production
        self.unit_codes = [str(code).upper() for code in unit_codes or []]
        self.unit_total = len(self.unit_codes)
        self.expected_blocks = expected_blocks
        self.unit_label = self.resolve_unit_label(production)
        self.current_block = expected_blocks[0] if expected_blocks else "synthese"
        self.current_step = "Initialisation"
        self.unit_blocks: dict[str, set[str]] = {code: set() for code in self.unit_codes}
        self.block_units: dict[str, set[str]] = {block: set() for block in expected_blocks}
        self.last_lines: list[str] = []
        self.started_at = time.monotonic()
        self.completed_at: float | None = None

    def update(self, line: str):
        line = format_ui_text(line)
        self.last_lines.append(line)
        self.last_lines = self.last_lines[-14:]

        normalized = normalize_text(line)
        self.update_current_block(normalized)
        if "succes de la requete" in normalized:
            self.query_count += 1
        self.update_unit_completion(line, normalized)
        if (
            normalized.startswith("production ")
            or normalized.startswith("lancement de la requete")
            or "en cours" in normalized
        ):
            self.current_step = line

    @staticmethod
    def resolve_unit_label(production: str) -> str:
        unit_kind = production_unit_kind(production)
        if unit_kind == "division":
            return "division"
        if unit_kind == "groupe":
            return "groupe"
        if unit_kind == "activite":
            return "activite"
        return "element"

    def update_current_block(self, normalized: str):
        if "ratio" in normalized:
            self.current_block = "ratio"
        elif "effectif" in normalized or "masse" in normalized:
            self.current_block = "effectif"
        elif "bilan" in normalized:
            self.current_block = "bilan"
        elif "resultat" in normalized or "resultats" in normalized:
            self.current_block = "resultat"
        elif "flux" in normalized or "tft" in normalized:
            self.current_block = "tft"
        elif "image economique" in normalized:
            self.current_block = "image"

    def update_unit_completion(self, line: str, normalized: str):
        ratio_count = self.extract_ratio_count(normalized)
        if ratio_count is not None:
            for code in self.unit_codes[:ratio_count]:
                self.unit_blocks.setdefault(code, set()).add("ratio")
                self.block_units.setdefault("ratio", set()).add(code)
            return

        code = self.extract_unit_code(line)
        block = self.extract_completed_block(normalized, code)
        if not code or not block:
            return
        if image_economique_level(self.production) and (block != "image" or code not in self.unit_blocks):
            return
        self.unit_blocks.setdefault(code, set()).add(block)
        self.block_units.setdefault(block, set()).add(code)

    @staticmethod
    def extract_ratio_count(normalized: str) -> int | None:
        match = re.search(r"les tableaux de ratio de\s+(\d+)\s+(activite|division|groupe)(?:\(s\)|s)?", normalized)
        if match:
            return int(match.group(1))
        return None

    def mark_complete(self):
        expected = set(self.expected_blocks)
        if not image_economique_level(self.production):
            for code in self.unit_codes:
                self.unit_blocks.setdefault(code, set()).update(expected)
                for block in expected:
                    self.block_units.setdefault(block, set()).add(code)
        if self.expected_blocks:
            self.current_block = self.expected_blocks[-1]
        self.current_step = "Production terminée avec succès"
        self.completed_at = time.monotonic()

    def extract_unit_code(self, line: str) -> str | None:
        upper_line = line.upper()
        for code in self.unit_codes:
            if code and code in upper_line:
                return code

        unit_prefix = {
            "division": "DIVISION",
            "groupe": "GROUPE",
            "activite": "ACTIVITE",
        }.get(self.unit_label, self.unit_label.upper())
        patterns = [
            rf"{unit_prefix}\s+([A-Z]\d{{2,6}})\b",
            rf"{self.unit_label}\s+([A-Z]\d{{2,6}})\b",
        ]
        for pattern in patterns:
            match = re.search(pattern, line, flags=re.IGNORECASE)
            if match:
                return match.group(1).upper()
        return None

    def extract_completed_block(self, normalized: str, code: str | None = None) -> str | None:
        if "image economique" in normalized and "termine" in normalized:
            return "image"
        if "ratio" in normalized and ("termine" in normalized or "produits" in normalized or "succes" in normalized):
            return "ratio"
        if "effectif" in normalized and ("pret" in normalized or "termine" in normalized):
            return "effectif"
        if "bilan" in normalized and ("pret" in normalized or "termine" in normalized):
            return "bilan"
        if "resultat" in normalized and ("pret" in normalized or "termine" in normalized):
            return "resultat"
        if ("tft" in normalized or "flux" in normalized) and ("pret" in normalized or "termine" in normalized):
            return "tft"
        if "le tableau activite" in normalized and "pret" in normalized:
            return self.current_block
        if code and "pret" in normalized:
            return self.current_block
        return None

    @property
    def total_work_count(self) -> int:
        return self.unit_total * len(self.expected_blocks)

    @property
    def completed_work_count(self) -> int:
        expected = set(self.expected_blocks)
        return sum(len(blocks.intersection(expected)) for blocks in self.unit_blocks.values())

    @property
    def global_percent(self) -> int:
        if not self.total_work_count:
            return 0
        return round(self.completed_work_count / self.total_work_count * 100)

    @property
    def current_block_processed_count(self) -> int:
        return len(self.block_units.get(self.current_block, set()))

    @property
    def current_block_percent(self) -> int:
        if not self.unit_total:
            return 0
        return round(self.current_block_processed_count / self.unit_total * 100)

    @property
    def elapsed_seconds(self) -> int:
        end_time = self.completed_at or time.monotonic()
        return max(0, round(end_time - self.started_at))

    @staticmethod
    def format_elapsed(seconds: int) -> str:
        hours, remainder = divmod(seconds, 3600)
        minutes, secs = divmod(remainder, 60)
        if hours:
            return f"{hours:02d}:{minutes:02d}:{secs:02d}"
        return f"{minutes:02d}:{secs:02d}"

    def render(self, metrics_placeholder, step_placeholder):
        col1, col2, col3 = metrics_placeholder.columns(3)
        col1.metric(
            "Nombre produit",
            f"{self.completed_work_count}/{self.total_work_count}" if self.total_work_count else "Non applicable",
            f"{self.global_percent}%" if self.total_work_count else None,
            border=True,
        )
        col2.metric("Bloc en cours", self.BLOCK_LABELS.get(self.current_block, self.current_block), border=True)
        col3.metric("Temps écoulé", self.format_elapsed(self.elapsed_seconds), border=True)
        step_placeholder.caption(f"Dernière action : {self.current_step}")


def normalize_text(text: str) -> str:
    text = text.lower()
    text = (
        text.replace("ãª", "e")
        .replace("ã©", "e")
        .replace("ã¨", "e")
        .replace("ê", "e")
        .replace("é", "e")
        .replace("è", "e")
    )
    return "".join(
        char
        for char in unicodedata.normalize("NFKD", text)
        if not unicodedata.combining(char)
    )


def list_divisions_from_db(db_path: str) -> list[str]:
    with duckdb.connect(db_path, read_only=True) as conn:
        preparer_population(conn)
        rows = conn.execute(
            """
            SELECT DISTINCT trim(s.COD_DIV_ACTI) AS COD_DIV_ACTI
            FROM activites a
            INNER JOIN secteur_activite sec
                ON a.COD_SECT_ACTI = sec.COD_SECT_ACTI
            INNER JOIN sous_division_activite s
                ON sec.COD_SDIV_ACTI = trim(s.COD_SDIV_ACTI)
            WHERE nullif(trim(s.COD_DIV_ACTI), '') IS NOT NULL
            ORDER BY COD_DIV_ACTI
            """
        ).fetchall()
    return [str(row[0]) for row in rows]


def list_groups_from_db(db_path: str) -> list[str]:
    with duckdb.connect(db_path, read_only=True) as conn:
        preparer_population(conn)
        rows = conn.execute(
            """
            SELECT DISTINCT trim(s.COD_SDIV_ACTI) AS COD_SDIV_ACTI
            FROM activites a
            INNER JOIN secteur_activite sec
                ON a.COD_SECT_ACTI = sec.COD_SECT_ACTI
            INNER JOIN sous_division_activite s
                ON sec.COD_SDIV_ACTI = trim(s.COD_SDIV_ACTI)
            WHERE nullif(trim(s.COD_SDIV_ACTI), '') IS NOT NULL
            ORDER BY COD_SDIV_ACTI
            """
        ).fetchall()
    return [str(row[0]) for row in rows]


def list_activities_from_db(db_path: str) -> list[str]:
    with duckdb.connect(db_path, read_only=True) as conn:
        preparer_population(conn)
        rows = conn.execute(
            """
            SELECT COD_SECT_ACTI
            FROM secteur_activite
            WHERE COD_SECT_ACTI <> ?
            ORDER BY COD_SECT_ACTI
            """,
            [CODE_ACTIVITE_NON_RENSEIGNEE],
        ).fetchall()
    return [str(row[0]) for row in rows]


LISTES_UNITES = {
    "division": list_divisions_from_db,
    "groupe": list_groups_from_db,
    "activite": list_activities_from_db,
}


@st.cache_data(max_entries=6, show_spinner=False)
def _options_unites(db_path: str, unit_kind: str, version_base: tuple[int, int]) -> list[str]:
    return LISTES_UNITES[unit_kind](db_path)


def options_unites(db_path: str, unit_kind: str) -> list[str]:
    """Codes proposés à la sélection, relus seulement quand la base importée change."""
    info = Path(db_path).stat()
    return _options_unites(db_path, unit_kind, (info.st_mtime_ns, info.st_size))


def image_economique_level(production: str) -> str | None:
    mapping = {
        "Image economique - Activites": "activite",
        "Image economique - Groupes": "groupe",
        "Image economique - Divisions": "division",
    }
    return mapping.get(production)


def production_unit_kind(production: str) -> str | None:
    image_level = image_economique_level(production)
    if image_level:
        return image_level
    if production.startswith("Divisions"):
        return "division"
    if production.startswith("Groupes"):
        return "groupe"
    if production.startswith("Activites"):
        return "activite"
    return None


def famille_attendue(production: str) -> str:
    if image_economique_level(production):
        return "image"
    return production_unit_kind(production) or "synthese"


def lire_feuilles_maquette(chemin) -> list[str] | None:
    """Noms des feuilles, ou None si le fichier n'est pas un classeur Excel lisible."""
    try:
        classeur = load_workbook(chemin, read_only=True)
    except Exception:
        return None
    try:
        return list(classeur.sheetnames)
    finally:
        classeur.close()


def famille_maquette(feuilles: list[str]) -> str | None:
    """Famille reconnue d'après les feuilles : la plus représentée, None si aucune."""
    noms = {str(nom).strip().lower() for nom in feuilles}
    communes = {"effectifsalaire"}  # présente dans les maquettes synthèse et image
    scores = {
        "image": sum(nom.lower() in noms for nom in imageeco.FEUILLES_MODELE if nom.lower() not in communes),
        "synthese": sum(nom.lower() in noms for nom in FEUILLES_SYNTHESE if nom.lower() not in communes),
    }
    for unit_kind, prefixe in PREFIXES_UNITE.items():
        scores[unit_kind] = sum(nom.startswith(prefixe.lower() + " ") for nom in noms)
    famille = max(scores, key=scores.get)
    return famille if scores[famille] else None


def unites_produites(db_path: str, unit_kind: str) -> list[str]:
    """Unités dont le moteur remplit la feuille, lues avec les fonctions du moteur."""
    if unit_kind == "activite":
        return moteur.secteurs_depuis_duckdb(db_path, db_path)
    return list(moteur.mapping_unites_activites_depuis_duckdb(db_path, db_path, unit_kind))


def diagnostiquer_maquette(
    feuilles: list[str] | None,
    production: str,
    unites: list[str] | None = None,
    toutes_les_unites: bool = False,
) -> str | None:
    """Message d'erreur si la maquette ne convient pas à la production, sinon None."""
    if feuilles is None:
        return "Le fichier chargé n'est pas un classeur Excel (.xlsx) lisible."
    attendue = famille_attendue(production)
    trouvee = famille_maquette(feuilles)
    if trouvee != attendue:
        message = f"La production « {production} » attend {MAQUETTES[attendue]}"
        if trouvee is None:
            return message + " : aucune de ses feuilles n'est présente dans le fichier chargé."
        return message + f", mais le fichier chargé est {MAQUETTES[trouvee]}."
    noms = {str(nom).strip().lower() for nom in feuilles}
    if attendue == "image":
        # Le module image exige les noms exacts.
        manquantes = [nom for nom in imageeco.FEUILLES_MODELE if nom not in feuilles]
    else:
        if attendue == "synthese":
            requises = list(FEUILLES_SYNTHESE)
        else:
            requises = [f"{PREFIXES_UNITE[attendue]} {code}" for code in unites or []]
            if attendue == "division" and toutes_les_unites:
                requises += FEUILLES_CONTROLE_DIVISIONS
        manquantes = [nom for nom in requises if nom.strip().lower() not in noms]
    if not manquantes:
        return None
    citees = ", ".join(f"« {nom} »" for nom in manquantes[:MAX_FEUILLES_CITEES])
    if len(manquantes) > MAX_FEUILLES_CITEES:
        citees += f" et {len(manquantes) - MAX_FEUILLES_CITEES} autre(s)"
    return f"Il manque à la maquette {len(manquantes)} feuille(s) remplie(s) par la production « {production} » : {citees}."


def controler_maquette(template_path, production: str, db_path=None, selection: list[str] | None = None) -> str | None:
    """Contrôle la maquette en moins d'une seconde, avant tout calcul.

    ``selection`` : None pour toutes les unités, sinon les unités choisies. Sans base,
    seule la famille de la maquette et ses feuilles fixes sont contrôlées.
    """
    feuilles = lire_feuilles_maquette(template_path)
    unit_kind = production_unit_kind(production)
    unites = None
    if feuilles is not None and db_path is not None and unit_kind and not image_economique_level(production):
        try:
            disponibles = unites_produites(str(db_path), unit_kind)
        except Exception:
            disponibles = None  # base illisible : signalée par le contrôle de connexion au lancement
        if disponibles is not None:
            if selection is None:
                unites = disponibles
            else:
                choisies = {str(code).strip().upper() for code in selection}
                unites = [code for code in disponibles if str(code).strip().upper() in choisies]
    return diagnostiquer_maquette(feuilles, production, unites, toutes_les_unites=selection is None)


def _version_fichier(chemin) -> tuple[int, int] | None:
    if chemin is None:
        return None
    info = Path(chemin).stat()
    return info.st_mtime_ns, info.st_size


@st.cache_data(max_entries=8, show_spinner=False)
def _controle_maquette_en_cache(template_path: str, production: str, db_path: str | None, selection: tuple | None, versions: tuple):
    return controler_maquette(template_path, production, db_path, None if selection is None else list(selection))


def verifier_maquette(template_path, production: str, db_path=None, selection: list[str] | None = None) -> str | None:
    """controler_maquette pour la page : refait seulement si un fichier ou un choix change."""
    return _controle_maquette_en_cache(
        str(template_path),
        production,
        None if db_path is None else str(db_path),
        None if selection is None else tuple(selection),
        (_version_fichier(template_path), _version_fichier(db_path)),
    )


def execute_production(
    production: str,
    db_path: str,
    excel_path: str,
    detail: str | None,
    selected_divisions: list[str] | None = None,
    selected_groups: list[str] | None = None,
    selected_activities: list[str] | None = None,
):
    selection = {"division": selected_divisions, "groupe": selected_groups, "activite": selected_activities}.get(
        production_unit_kind(production)
    )
    # Une liste vide vaut « toutes les unités » pour le moteur.
    probleme = controler_maquette(excel_path, production, db_path, selection or None)
    if probleme:
        raise ValueError(probleme)
    with Acces_duckdb.session_sql():
        image_level = image_economique_level(production)
        if image_level:
            if image_level == "division":
                selected_codes = selected_divisions
            elif image_level == "groupe":
                selected_codes = selected_groups
            else:
                selected_codes = selected_activities
            return imageeco.produire_images_economiques(
                db_path,
                excel_path,
                image_level,
                selected_codes,
                work_dir=Path(excel_path).parent / "images",
            )
        if production == "Synthese et analyse":
            return moteur.centrale_synthese_analyse(db_path, "", "", db_path, excel_path)
        if production == "Activites - complet":
            return moteur.centrale_secteur(db_path, "", "", db_path, excel_path, secteurs_selectionnes=selected_activities)
        if production == "Divisions - complet":
            return moteur.centrale_division(db_path, "", "", db_path, excel_path, divisions_selectionnees=selected_divisions)
        if production == "Groupes - complet":
            return moteur.centrale_division(
                db_path,
                "",
                "",
                db_path,
                excel_path,
                divisions_selectionnees=selected_groups,
                niveau_agregation="groupe",
            )
        if production == "Activites - detail":
            return moteur.production_details_secteur(db_path, "", "", db_path, excel_path, detail, selected_activities)
        if production == "Divisions - detail":
            return moteur.centrale_division(db_path, "", "", db_path, excel_path, detail, selected_divisions)
        if production == "Groupes - detail":
            return moteur.centrale_division(
                db_path,
                "",
                "",
                db_path,
                excel_path,
                detail,
                selected_groups,
                niveau_agregation="groupe",
            )
    raise ValueError(f"Production inconnue: {production}")


def run_production(
    production: str,
    db_path: str,
    excel_path: str,
    detail: str | None,
    selected_divisions: list[str] | None = None,
    selected_groups: list[str] | None = None,
    selected_activities: list[str] | None = None,
):
    log = BoundedLog()
    with capturer_sorties(log):
        execution_result = execute_production(production, db_path, excel_path, detail, selected_divisions, selected_groups, selected_activities)
    if isinstance(execution_result, (str, Path)):
        return True, format_ui_text(log.getvalue()), Path(execution_result)
    return execution_result, format_ui_text(log.getvalue()), None


def run_production_with_tracking(
    production: str,
    db_path: str,
    excel_path: str,
    detail: str | None,
    selected_divisions: list[str] | None = None,
    selected_groups: list[str] | None = None,
    selected_activities: list[str] | None = None,
):
    output_queue: queue.Queue = queue.Queue()
    queue_log = QueueLog(output_queue)
    result = {"ok": None, "error": None, "traceback": None, "log": "", "output_path": None}
    unit_codes = resolve_tracking_units(production, db_path, selected_divisions, selected_groups, selected_activities)
    expected_blocks = resolve_expected_blocks(production, detail)

    def worker():
        try:
            with capturer_sorties(queue_log):
                execution_result = execute_production(
                    production,
                    db_path,
                    excel_path,
                    detail,
                    selected_divisions,
                    selected_groups,
                    selected_activities,
                )
                if isinstance(execution_result, (str, Path)):
                    result["ok"] = True
                    result["output_path"] = str(execution_result)
                else:
                    result["ok"] = execution_result
        except Exception as err:
            result["error"] = err
            result["traceback"] = fix_mojibake(traceback.format_exc())
        finally:
            result["log"] = format_ui_text(queue_log.getvalue())
            output_queue.put(("done", None))

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()

    tracker = ProductionTracker(production, unit_codes, expected_blocks)
    metrics_placeholder = st.empty()
    step_placeholder = st.empty()
    tracker.render(metrics_placeholder, step_placeholder)

    done = False
    last_render = 0.0
    while not done:
        try:
            item_type, payload = output_queue.get(timeout=0.2)
        except queue.Empty:
            item_type, payload = None, None

        if item_type == "line":
            tracker.update(payload)
        elif item_type == "done":
            if result["ok"] is True:
                tracker.mark_complete()
            done = True

        now = time.monotonic()
        if done or now - last_render >= 0.5:
            tracker.render(metrics_placeholder, step_placeholder)
            last_render = now

    thread.join()
    return result["ok"], result["log"], result["error"], result["traceback"], result["output_path"]


def resolve_tracking_units(
    production: str,
    db_path: str,
    selected_divisions: list[str] | None,
    selected_groups: list[str] | None,
    selected_activities: list[str] | None,
) -> list[str]:
    unit_kind = production_unit_kind(production)
    if image_economique_level(production):
        enterprises = imageeco.load_enterprises_from_duckdb(db_path, unit_kind)
        available_codes = {code for code, _ in enterprises.groupby("Division", sort=False) if str(code).strip()}
        selected_codes = {
            "division": selected_divisions,
            "groupe": selected_groups,
            "activite": selected_activities,
        }[unit_kind]
        codes = [str(code).strip() for code in (selected_codes or sorted(available_codes)) if str(code).strip()]
        return [code for code in codes if code in available_codes]
    if unit_kind == "division":
        return selected_divisions or list_divisions_from_db(db_path)
    if unit_kind == "groupe":
        return selected_groups or list_groups_from_db(db_path)
    if unit_kind == "activite":
        return selected_activities or list_activities_from_db(db_path)
    return []


def resolve_expected_blocks(production: str, detail: str | None) -> list[str]:
    if production in {"Activites - complet", "Divisions - complet", "Groupes - complet"}:
        return ["effectif", "bilan", "resultat", "tft", "ratio"]
    if production in {"Activites - detail", "Divisions - detail", "Groupes - detail"} and detail:
        return [detail]
    if image_economique_level(production):
        return ["image"]
    if production == "Synthese et analyse":
        return ["synthese"]
    return []


def output_filename(template_name: str, today: date | None = None) -> str:
    current_date = today or date.today()
    stem = Path(template_name).stem
    return f"{stem}_{current_date:%Y-%m-%d}.xlsx"


@st.cache_data(max_entries=2, show_spinner=False)
def avertissements_declarations(chemin: str, version_base: tuple[int, int], version_calcul: str = "rn_kzc_20261015"):
    return messages_coherence_declarations(inspecter_coherence_declarations(chemin))


def produire(
    production: str,
    db_path: Path,
    template_path: Path,
    template_name: str,
    detail: str | None,
    selected_divisions: list[str] | None = None,
    selected_groups: list[str] | None = None,
    selected_activities: list[str] | None = None,
) -> dict:
    """Produit sur une copie du modèle et renvoie le résultat à conserver en session.

    Le fichier produit est lu avant la suppression du dossier de travail : le
    téléchargement reste disponible après les relances de la page.
    """
    production_log = ""
    try:
        with tempfile.TemporaryDirectory(prefix="centrale_production_") as work_dir:
            excel_path = Path(work_dir) / "modele.xlsx"
            shutil.copyfile(template_path, excel_path)
            ok, production_log, production_error, production_traceback, produced_output_path = run_production_with_tracking(
                production,
                str(db_path),
                str(excel_path),
                detail,
                selected_divisions,
                selected_groups,
                selected_activities,
            )
            if production_error is not None or not ok:
                return {
                    "status": "error",
                    "message": "La production a été interrompue par une erreur." if production_error is not None else "La production a échoué.",
                    "error": production_error,
                    "traceback": production_traceback,
                    "log": production_log,
                }
            output_path = Path(produced_output_path) if produced_output_path else excel_path
            is_zip = output_path.suffix.lower() == ".zip"
            try:
                info = Path(db_path).stat()
                warnings = avertissements_declarations(str(db_path), (info.st_mtime_ns, info.st_size))
            except Exception as err:
                warnings = [f"Contrôle de cohérence des déclarations indisponible : {type(err).__name__}."]
            alertes = [ligne.removeprefix(imageeco.PREFIXE_ALERTE).strip() for ligne in production_log.splitlines()
                       if ligne.startswith(imageeco.PREFIXE_ALERTE)]
            incomplete = isinstance(ok, moteur.ProductionIncomplete)
            return {
                "status": "incomplete" if incomplete else "success",
                "errors": dict(ok.erreurs) if incomplete else {},
                "ecarts": alertes,
                "warnings": warnings,
                "data": output_path.read_bytes(),
                "download_name": output_path.name if produced_output_path else output_filename(template_name),
                "mime_type": "application/zip" if is_zip else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "button_label": "Télécharger les fichiers ZIP" if is_zip else "Télécharger le fichier Excel",
                "log": production_log,
            }
    except Exception as err:
        return {
            "status": "error",
            "message": "La production a été interrompue par une erreur.",
            "error": err,
            "traceback": fix_mojibake(traceback.format_exc()),
            "log": production_log,
        }
