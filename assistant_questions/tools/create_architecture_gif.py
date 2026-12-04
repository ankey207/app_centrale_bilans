# -*- coding: utf-8 -*-
"""Diagramme animé : géométrie régulière, flèches dégagées et lecture lente."""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "outputs" / "architecture_fonctionnement_v9.gif"
PREVIEW = ROOT / "outputs" / "architecture_fonctionnement_v9_apercu.png"
WIDTH, HEIGHT = 1600, 1130
CALLOUT_BOX = (40, 935, 1560, 1055)
PHASE_DURATION_MS = 1500
COLORS = {
    "text": "#142033", "muted": "#42546B", "border": "#BBC7D6",
    "inactive_edge": "#73849A", "cyan": "#007A99", "blue": "#2257CF",
    "violet": "#6930C3", "green": "#007C58", "amber": "#A94D00",
    "panel": "#F7F9FC", "white": "#FFFFFF",
}


def font(size: int, weight: str = "regular") -> ImageFont.FreeTypeFont:
    names = {"regular": "segoeui.ttf", "semibold": "seguisb.ttf", "bold": "segoeuib.ttf"}
    return ImageFont.truetype(str(Path(r"C:\Windows\Fonts") / names[weight]), size)


F_TITLE = font(38, "bold")
F_SUBTITLE = font(21)
F_NODE_TITLE = font(22, "bold")
F_NODE_BODY = font(20)
F_NODE_SMALL = font(17, "semibold")
F_BADGE = font(17, "bold")
F_EDGE = font(19, "semibold")
F_CALLOUT_TITLE = font(25, "bold")
F_CALLOUT_DETAIL = font(21)
F_FOOT = font(16)


def make_background() -> Image.Image:
    return Image.new("RGB", (WIDTH, HEIGHT), "white")


def wrap_lines(draw, text, face, width):
    lines = []
    for paragraph in text.split("\n"):
        current = ""
        for word in paragraph.split():
            candidate = f"{current} {word}".strip()
            if current and draw.textlength(candidate, font=face) > width:
                lines.append(current)
                current = word
            else:
                current = candidate
        lines.append(current)
    return lines


def text_block(draw, text, box, face, color, *, center=False, gap=7):
    lines = wrap_lines(draw, text, face, box[2] - box[0])
    ascent, descent = face.getmetrics()
    line_height = ascent + descent + gap
    height = len(lines) * line_height - gap
    if height > box[3] - box[1]:
        raise ValueError(f"Texte trop haut pour sa zone : {text}")
    y = box[1] + ((box[3] - box[1] - height) / 2 if center else 0)
    for line in lines:
        width = draw.textlength(line, font=face)
        if width > box[2] - box[0]:
            raise ValueError(f"Texte trop large : {line}")
        x = (box[0] + box[2] - width) / 2 if center else box[0]
        draw.text((x, y), line, font=face, fill=color)
        y += line_height


NODES = {
    "user": dict(box=(40, 220, 380, 450), accent="cyan", tag="U", title="Utilisateur",
                 body="Pose une question\nen français", phases={0, 4}),
    "ui": dict(box=(433, 220, 773, 450), accent="blue", tag="UI", title="Application",
               body="Reçoit la question\nAffiche les tableaux", note="Interface : Streamlit", phases={0, 4, 5}),
    "agent": dict(box=(826, 220, 1166, 450), accent="violet", tag="A", title="Orchestrateur",
                  body="Organise les échanges\nPrépare le travail du LLM", note="Programme Python", phases={0, 1, 2, 3}),
    "llm": dict(box=(1219, 220, 1559, 450), accent="violet", tag="LLM", title="LLM",
                body="Comprend la question\nPropose le calcul à effectuer", note="Le LLM ne voit jamais\nles données ni les résultats", phases={1, 2}),
    "controls": dict(box=(40, 630, 380, 860), accent="amber", tag="QC", title="Contrôles locaux",
                     body="Charges extrêmes\nCohérence des déclarations", note="Alertes affichées localement", phases={5}),
    "slayer": dict(box=(650, 630, 990, 860), accent="green", tag="S", title="Moteur de calcul",
                   body="Connaît les règles métier\nVérifie le calcul proposé\nInterroge les données", note="Couche sémantique : SLayer", phases={1, 2, 3, 4}),
    "duckdb": dict(box=(1219, 630, 1559, 860), accent="blue", tag="BDF", title="Banque des données financières",
                   body="Contient les états financiers\nFournit les données du calcul", note="Postgres SQL", phases={3, 4, 5}),
}

PHASE_CALLOUTS = [
    ("1", "Vous posez votre question en français", "Exemple : « Quel est le chiffre d’affaires par activité ? » L’application transmet votre demande à l’orchestrateur."),
    ("2", "Le LLM prépare le calcul", "Il reçoit les définitions et les règles de calcul. Aucun montant ni nom d’entreprise ne lui est fourni par les outils."),
    ("3", "Le calcul proposé est vérifié", "Le moteur SLayer vérifie les instructions avant de lire les données. Si elles sont incorrectes, le LLM doit les corriger."),
    ("4", "Le moteur lit les données et effectue le calcul", "Le calcul s’effectue sur votre poste. La base financière est consultée en lecture seule : elle n’est pas modifiée."),
    ("5", "Vous recevez votre tableau de résultats", "L’application affiche le tableau et permet de le télécharger. Les résultats ne sont jamais envoyés au LLM."),
    ("6", "Des contrôles signalent aussi les anomalies", "Les avertissements vous aident à interpréter les résultats. Ils restent sur votre poste et ne modifient aucun montant."),
]

EDGES = [
    dict(id="question", points=[(380, 305), (433, 305)], color="cyan", phases={0}),
    dict(id="question_agent", points=[(773, 305), (826, 305)], color="cyan", phases={0}),
    dict(id="metadata", points=[(1110, 450), (1110, 510), (1389, 510), (1389, 450)], color="violet",
         label="Question et définitions", label_at=(1250, 550), phases={1}),
    dict(id="proposal", points=[(1389, 450), (1389, 510), (1110, 510), (1110, 450)], color="violet",
         label="Calcul proposé", label_at=(1250, 550), phases={2}),
    dict(id="tools", points=[(996, 450), (996, 560), (820, 560), (820, 630)], color="green",
         label="Règles de calcul", label_at=(820, 520), phases={1}),
    dict(id="validate", points=[(996, 450), (996, 560), (820, 560), (820, 630)], color="amber",
         label="Vérification du calcul", label_at=(820, 520), phases={2}),
    dict(id="execute", points=[(990, 715), (1219, 715)], color="blue",
         label="Lecture des données", label_at=(1105, 677), phases={3}),
    dict(id="result", points=[(1219, 795), (1105, 795), (1105, 900), (515, 900), (515, 450)], color="cyan",
         label="Tableau de résultats", label_at=(815, 900), phases={4}),
    dict(id="response", points=[(433, 385), (380, 385)], color="cyan", phases={4}),
    dict(id="quality_read", points=[(1430, 860), (1430, 900), (210, 900), (210, 860)], color="amber",
         label="Lecture locale des données", label_at=(815, 900), phases={5}),
    dict(id="warning", points=[(210, 630), (210, 560), (603, 560), (603, 450)], color="amber",
         label="Avertissements", label_at=(375, 520), phases={5}),
]


def draw_header(image, phase):
    draw = ImageDraw.Draw(image)
    text_block(draw, "Assistant au traitement des requêtes de la Banque des données financières",
               (40, 20, 1560, 76), F_TITLE, COLORS["text"], center=True, gap=0)
    text_block(draw, "Architecture et fonctionnement", (40, 82, 1560, 116),
               F_SUBTITLE, COLORS["muted"], center=True, gap=0)
    draw.ellipse((44, 134, 54, 144), fill=COLORS["cyan"])


def draw_node(image, key, phase):
    node = NODES[key]
    x1, y1, x2, y2 = node["box"]
    active = phase in node["phases"]
    accent = COLORS[node["accent"]]
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((x1 + 1, y1 + 4, x2 + 1, y2 + 4), radius=18, fill="#E9EDF3")
    draw.rounded_rectangle(node["box"], radius=18, fill=COLORS["panel"] if active else "white",
                           outline=accent if active else COLORS["border"], width=3 if active else 2)
    draw.rounded_rectangle((x1 + 18, y1 + 20, x1 + 63, y1 + 60), radius=10, fill=accent)
    text_block(draw, node["tag"], (x1 + 20, y1 + 21, x1 + 61, y1 + 59), F_BADGE, "white", center=True, gap=0)
    title_lines = wrap_lines(draw, node["title"], F_NODE_TITLE, x2 - x1 - 98)
    title_top = y1 + (10 if len(title_lines) > 1 else 22)
    text_block(draw, node["title"], (x1 + 80, title_top, x2 - 18, y1 + 74),
               F_NODE_TITLE, COLORS["text"], gap=2)
    draw.line((x1 + 18, y1 + 78, x2 - 18, y1 + 78), fill=COLORS["border"], width=1)
    note_lines = wrap_lines(draw, node.get("note", ""), F_NODE_SMALL, x2 - x1 - 36)
    multiline_note = len(note_lines) > 1
    body_bottom = y2 - (70 if multiline_note else 43)
    text_block(draw, node["body"], (x1 + 18, y1 + 84, x2 - 18, body_bottom), F_NODE_BODY, COLORS["text"], center=True, gap=4)
    if node.get("note"):
        text_block(draw, node["note"], (x1 + 18, y2 - (64 if multiline_note else 38), x2 - 18, y2 - 12), F_NODE_SMALL, COLORS["muted"], center=True, gap=0)


def point_on_polyline(points, t):
    lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
    distance = (t % 1) * sum(lengths)
    for a, b, length in zip(points, points[1:], lengths):
        if distance <= length:
            r = distance / length if length else 0
            return (a[0] + (b[0] - a[0]) * r, a[1] + (b[1] - a[1]) * r)
        distance -= length
    return points[-1]


def draw_edge(image, edge, phase, progress):
    draw = ImageDraw.Draw(image)
    active = phase in edge["phases"]
    color = COLORS[edge["color"]] if active else COLORS["inactive_edge"]
    points = edge["points"]
    draw.line(points, fill="white", width=13 if active else 8, joint="curve")
    draw.line(points, fill=color, width=7 if active else 4, joint="curve")
    a, b = points[-2:]
    angle = math.atan2(b[1] - a[1], b[0] - a[0])
    size = 19 if active else 15
    draw.polygon([b, (b[0] - size * math.cos(angle - .5), b[1] - size * math.sin(angle - .5)),
                  (b[0] - size * math.cos(angle + .5), b[1] - size * math.sin(angle + .5))], fill=color)
    if active:
        for offset in (0, .34, .67):
            x, y = point_on_polyline(points, progress + offset)
            draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill="white", outline=color, width=2)


def draw_edge_label(image, edge):
    if "label" not in edge:
        return
    draw = ImageDraw.Draw(image)
    cx, cy = edge["label_at"]
    width = draw.textlength(edge["label"], font=F_EDGE) + 28
    box = (cx - width / 2, cy - 19, cx + width / 2, cy + 19)
    draw.rounded_rectangle(box, radius=9, fill="white", outline=COLORS[edge["color"]], width=2)
    text_block(draw, edge["label"], (box[0] + 10, cy - 16, box[2] - 10, cy + 16), F_EDGE, COLORS["text"], center=True, gap=0)


def draw_callout(image, phase):
    draw = ImageDraw.Draw(image)
    number, title, detail = PHASE_CALLOUTS[phase]
    x1, y1, x2, y2 = CALLOUT_BOX
    draw.rounded_rectangle(CALLOUT_BOX, radius=16, fill="#F0F7FA", outline=COLORS["cyan"], width=2)
    draw.ellipse((x1 + 22, y1 + 28, x1 + 78, y1 + 84), fill=COLORS["cyan"])
    text_block(draw, number, (x1 + 24, y1 + 35, x1 + 76, y1 + 76), F_CALLOUT_TITLE, "white", center=True, gap=0)
    text_block(draw, title, (x1 + 100, y1 + 13, x2 - 25, y1 + 50), F_CALLOUT_TITLE, COLORS["text"])
    text_block(draw, detail, (x1 + 100, y1 + 56, x2 - 25, y2 - 9), F_CALLOUT_DETAIL, COLORS["text"], gap=3)


def draw_frame(phase, subframe, subframes):
    image = make_background()
    draw_header(image, phase)
    # Un seul lien par trajet, même lorsque le sens de l'échange change.
    seen = set()
    inactive = [edge for edge in EDGES if phase not in edge["phases"]]
    active = [edge for edge in EDGES if phase in edge["phases"]]
    active_routes = {min(tuple(edge["points"]), tuple(reversed(edge["points"]))) for edge in active}
    for edge in inactive + active:
        route = min(tuple(edge["points"]), tuple(reversed(edge["points"])))
        if phase not in edge["phases"] and (route in seen or route in active_routes):
            continue
        seen.add(route)
        draw_edge(image, edge, phase, (subframe % 16) / 16)
    for key in NODES:
        draw_node(image, key, phase)
    # Les légendes sont dessinées en dernier dans des espaces libres réservés.
    for edge in active:
        draw_edge_label(image, edge)
    draw_callout(image, phase)
    return image


def main():
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    ticks = 32
    # Les marqueurs répètent leur mouvement tous les 16 ticks : réutiliser les
    # images identiques et convertir chaque rendu immédiatement limite la mémoire.
    indexed = []
    cache = {}
    for phase in range(6):
        for tick in range(ticks):
            key = (phase, tick % 16)
            if key not in cache:
                frame = draw_frame(phase, tick, ticks)
                if phase == 0 and tick == 0:
                    frame.save(PREVIEW, optimize=True)
                cache[key] = frame.quantize(colors=128, method=Image.Quantize.MEDIANCUT)
            indexed.append(cache[key])
    # Le GIF encode les durées par pas de 10 ms ; préserver le total par étape.
    boundaries = [round(tick * PHASE_DURATION_MS / ticks / 10) * 10 for tick in range(ticks + 1)]
    durations = [boundaries[tick + 1] - boundaries[tick] for tick in range(ticks)] * 6
    indexed[0].save(OUTPUT, save_all=True, append_images=indexed[1:], duration=durations,
                    loop=0, optimize=True, disposal=1)
    print(f"GIF : {OUTPUT} | {WIDTH}×{HEIGHT} | {len(indexed)} images | {6 * PHASE_DURATION_MS / 1000:g} secondes")


if __name__ == "__main__":
    main()
