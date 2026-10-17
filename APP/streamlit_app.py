# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import date
import hashlib
import io
import json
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
import streamlit as st

import Acces_duckdb
from journal_par_thread import capturer_sorties
import module_image_economique as imageeco
import module_centrale_bilan_web as moteur
from population_entreprises import CODE_ACTIVITE_NON_RENSEIGNEE, preparer_population
from declarations_comptables import inspecter_coherence_declarations, messages_coherence_declarations


APP_DIR = Path(__file__).resolve().parent
ASSETS_DIR = APP_DIR / "assets"
CONTENT_DIR = APP_DIR / "content"
LOGO_PATH = ASSETS_DIR / "logo_anstat.png"
MAX_LOG_CHARS = 12000


st.set_page_config(
    page_title="Centrale de bilans et Images économiques - ANStat",
    page_icon=str(LOGO_PATH),
    layout="wide",
)


def load_css():
    css_path = ASSETS_DIR / "style.css"
    if css_path.exists():
        st.markdown(
            f"<style>{css_path.read_text(encoding='utf-8-sig')}</style>",
            unsafe_allow_html=True,
        )


def render_header():
    logo_html = ""
    if LOGO_PATH.exists():
        import base64

        encoded = base64.b64encode(LOGO_PATH.read_bytes()).decode("ascii")
        logo_html = f'<img class="brand-logo" src="data:image/png;base64,{encoded}" alt="ANStat">'

    st.markdown(
        f"""
        <div class="anstat-header">
            <div class="brand-row">
                {logo_html}
                <div class="brand-title">
                    <h1>Centrale de bilans et Images économiques</h1>
                    <p>
                        Application web de production de la centrale des bilans
                    </p>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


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
        "Ã ": "à",
        "Ã¢": "â",
        "Ã´": "ô",
        "Ã®": "î",
        "Ã¯": "ï",
        "Ã§": "ç",
        "Ã‰": "É",
        "Ãˆ": "È",
        "ÃŠ": "Ê",
        "Ã´": "ô",
        "â€™": "'",
        "â€œ": '"',
        "â€": '"',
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
        "resultat": "Resultat",
        "tft": "TFT",
        "ratio": "Ratios",
        "image": "Image economique",
        "synthese": "Synthese et analyse",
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
        self.current_step = "Production terminee avec succes"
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
        )
        col2.metric("Bloc en cours", self.BLOCK_LABELS.get(self.current_block, self.current_block))
        col3.metric("Temps ecoule", self.format_elapsed(self.elapsed_seconds))
        step_placeholder.info(f"Derniere action : {self.current_step}")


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


def execute_production(
    production: str,
    db_path: str,
    excel_path: str,
    detail: str | None,
    selected_divisions: list[str] | None = None,
    selected_groups: list[str] | None = None,
    selected_activities: list[str] | None = None,
):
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


def render_production_result(result: dict | None):
    if result is None:
        return
    if result["status"] == "error":
        st.error(result["message"])
        if result.get("error") is not None:
            st.exception(result["error"])
    else:
        if result["status"] == "incomplete":
            errors = result["errors"]
            st.warning(
                f"Production incomplete : {len(errors)} bloc(s) en echec ("
                + ", ".join(errors)
                + "). Les autres feuilles ont ete produites."
            )
            with st.expander("Detail des erreurs"):
                for bloc, message in errors.items():
                    st.markdown(f"- **{bloc}** : `{message}`")
        elif result["mime_type"] == "application/zip":
            st.success("Images economiques produites avec succes.")
        else:
            st.success("Fichier Excel produit avec succes.")
        for message in result.get("warnings", []):
            st.warning("Contrôle du jeu de données complet : " + message)
        st.caption(f"Fichier disponible : {result['download_name']}")
        st.download_button(
            result["button_label"],
            data=result["data"],
            file_name=result["download_name"],
            mime=result["mime_type"],
            use_container_width=True,
            key="download_excel_button",
            on_click="ignore",
        )
    if result.get("log"):
        with st.expander("Journal de production"):
            st.code(result["log"], language=None)


def render_production_tab():

    st.markdown(
        """
        <div class="production-compact">
        <div class="step-grid">
            <div class="step-card">
                <div class="step-kicker">Etape 01</div>
                <h3>Base DuckDB</h3>
                <p>Charger la base créee par le script de migration.</p>
            </div>
            <div class="step-card">
                <div class="step-kicker">Etape 02</div>
                <h3>Modele Excel</h3>
                <p>Choisir le classeur correspondant au tableau souhaité.</p>
            </div>
            <div class="step-card">
                <div class="step-kicker">Etape 03</div>
                <h3>Telechargement</h3>
                <p>Récupérer le fichier nommé avec la date du jour.</p>
            </div>
        </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.markdown('<div class="section-title">Paramètres de production</div>', unsafe_allow_html=True)

    left, right = st.columns([1.05, 1])
    with left:
        db_upload = st.file_uploader("Base DuckDB", type=["duckdb", "db"])
        excel_upload = st.file_uploader("Maquette Excel", type=["xlsx"])
        db_path = save_upload(db_upload, ".duckdb")
        template_path = save_upload(excel_upload, ".xlsx")

    with right:
        production = st.selectbox(
            "Type de production",
            [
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
            ],
        )

        detail = None
        if "detail" in production:
            detail = st.selectbox("Bloc a produire", ["effectif", "bilan", "resultat", "tft", "ratio"])

        selected_divisions = None
        selected_groups = None
        selected_activities = None
        unit_kind = production_unit_kind(production)
        if unit_kind:
            is_division_mode = unit_kind == "division"
            is_group_mode = unit_kind == "groupe"
            if is_division_mode:
                unit_label = "divisions"
            elif is_group_mode:
                unit_label = "groupes"
            else:
                unit_label = "activites"
            all_label = f"Toutes les {unit_label}"
            specific_label = f"{unit_label.capitalize()} specifiques"
            scope = st.radio(
                f"{unit_label.capitalize()} a produire",
                [all_label, specific_label],
                horizontal=True,
            )
            if scope == specific_label:
                if db_upload is None:
                    st.info(f"Chargez d'abord la base DuckDB pour afficher la liste des {unit_label}.")
                    if is_division_mode:
                        selected_divisions = []
                    elif is_group_mode:
                        selected_groups = []
                    else:
                        selected_activities = []
                else:
                    try:
                        if is_division_mode:
                            options = list_divisions_from_db(str(db_path))
                        elif is_group_mode:
                            options = list_groups_from_db(str(db_path))
                        else:
                            options = list_activities_from_db(str(db_path))
                        selected_values = st.multiselect(
                            f"Selection des {unit_label}",
                            options,
                            placeholder=f"Choisir un ou plusieurs {unit_label}",
                        )
                        if is_division_mode:
                            selected_divisions = selected_values
                        elif is_group_mode:
                            selected_groups = selected_values
                        else:
                            selected_activities = selected_values
                    except Exception as err:
                        if is_division_mode:
                            selected_divisions = []
                        elif is_group_mode:
                            selected_groups = []
                        else:
                            selected_activities = []
                        st.warning(f"Impossible de charger la liste des {unit_label} : {err}")

        lancer = st.button(
            "Lancer la production",
            type="primary",
            use_container_width=True,
            key="launch_production_button",
        )

    load_css()

    if lancer:
        st.session_state.pop("production_result", None)
        if db_upload is None or excel_upload is None:
            st.error("La base DuckDB et le fichier Excel sont obligatoires.")
            st.stop()
        unit_kind = production_unit_kind(production)
        if unit_kind == "division" and selected_divisions == []:
            st.error("Selectionnez au moins une division ou gardez l'option Toutes les divisions.")
            st.stop()
        if unit_kind == "groupe" and selected_groups == []:
            st.error("Selectionnez au moins un groupe ou gardez l'option Tous les groupes.")
            st.stop()
        if unit_kind == "activite" and selected_activities == []:
            st.error("Selectionnez au moins une activite ou gardez l'option Toutes les activites.")
            st.stop()

        message_erreur = Acces_duckdb.test_connexion1(str(db_path))
        if message_erreur is not None:
            st.error(message_erreur)
            st.stop()

        st.markdown('<div class="section-title">Suivi de la production</div>', unsafe_allow_html=True)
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
                    st.session_state["production_result"] = {
                        "status": "error",
                        "message": "La production a ete interrompue par une erreur." if production_error is not None else "La production a echoue.",
                        "error": production_error,
                        "traceback": production_traceback,
                        "log": production_log,
                    }
                else:
                    output_path = Path(produced_output_path) if produced_output_path else excel_path
                    is_zip = output_path.suffix.lower() == ".zip"
                    try:
                        info = db_path.stat()
                        warnings = avertissements_declarations(str(db_path), (info.st_mtime_ns, info.st_size))
                    except Exception as err:
                        warnings = [f"Contrôle de cohérence des déclarations indisponible : {type(err).__name__}."]
                    st.session_state["production_result"] = {
                        "status": "incomplete" if isinstance(ok, moteur.ProductionIncomplete) else "success",
                        "errors": dict(ok.erreurs) if isinstance(ok, moteur.ProductionIncomplete) else {},
                        "warnings": warnings,
                        "data": output_path.read_bytes(),
                        "download_name": output_path.name if produced_output_path else output_filename(excel_upload.name),
                        "mime_type": "application/zip" if is_zip else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        "button_label": "Telecharger les fichiers ZIP" if is_zip else "Telecharger le fichier Excel",
                        "log": production_log,
                    }
        except Exception as err:
            st.session_state["production_result"] = {
                "status": "error",
                "message": "La production a ete interrompue par une erreur.",
                "error": err,
                "traceback": fix_mojibake(traceback.format_exc()),
                "log": production_log,
            }

    render_production_result(st.session_state.get("production_result"))



def read_content_file(relative_path: str) -> str:
    path = CONTENT_DIR / relative_path
    if not path.exists():
        return f'<div class="doc-block"><h3>Contenu indisponible</h3><p>Le fichier <code>{relative_path}</code> est introuvable.</p></div>'
    return path.read_text(encoding="utf-8")


def read_content_json(relative_path: str) -> dict:
    path = CONTENT_DIR / relative_path
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))

def render_documentation_tab():
    st.markdown('<div class="section-title">Documentation technique et fonctionnelle</div>', unsafe_allow_html=True)
    st.markdown(read_content_file("documentation.md"), unsafe_allow_html=True)


def render_definition_table(title: str, rows: list[dict[str, str]]):
    st.markdown(f'<div class="section-title">{title}</div>', unsafe_allow_html=True)
    st.table(rows)


def render_indicator_definitions_tab():
    st.markdown('<div class="section-title">Definition des indicateurs</div>', unsafe_allow_html=True)
    content = read_content_json("definitions_indicateurs.json")
    intro_html = content.get("intro_html")
    if intro_html:
        st.markdown(intro_html, unsafe_allow_html=True)

    tab_definitions = content.get("tabs", [])
    if not tab_definitions:
        st.warning("Le contenu des definitions d'indicateurs est indisponible.")
        return

    tabs = st.tabs([tab.get("label", tab.get("key", "Bloc")) for tab in tab_definitions])
    for tab, tab_content in zip(tabs, tab_definitions):
        with tab:
            pre_html = tab_content.get("pre_html")
            if pre_html:
                st.markdown(pre_html, unsafe_allow_html=True)
            render_definition_table(
                tab_content.get("title", "Bloc"),
                tab_content.get("rows", []),
            )
            post_html = tab_content.get("post_html")
            if post_html:
                st.markdown(post_html, unsafe_allow_html=True)


def render_about_tab():
    st.markdown('<div class="section-title">A propos</div>', unsafe_allow_html=True)
    st.markdown(read_content_file("a_propos.md"), unsafe_allow_html=True)


def render_page_shell(content_renderer):
    load_css()

    with st.sidebar:
        if LOGO_PATH.exists():
            st.image(str(LOGO_PATH), use_container_width=True)
        st.markdown("### Centrale de bilans et Images économiques")
        st.write("Production automatisée de la centrale des bilans.")
        st.markdown("---")
        st.write("Base: DuckDB")
        st.write("Sortie: Excel OpenPyXL")

    render_header()
    content_renderer()


def production_page():
    render_page_shell(render_production_tab)


def documentation_page():
    render_page_shell(render_documentation_tab)


def indicator_definitions_page():
    render_page_shell(render_indicator_definitions_tab)


def about_page():
    render_page_shell(render_about_tab)


load_css()

navigation = st.navigation(
    [
        st.Page(production_page, title="Production", icon=":material/play_circle:", default=True),
        st.Page(documentation_page, title="Documentation", icon=":material/menu_book:"),
        st.Page(indicator_definitions_page, title="Definition indicateur", icon=":material/functions:"),
        st.Page(about_page, title="A propos", icon=":material/info:"),
    ],
    position="top",
)
navigation.run()
