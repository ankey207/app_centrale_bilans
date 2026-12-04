# -*- coding: utf-8 -*-
"""Tests de lisibilité du GIF d'architecture."""

from __future__ import annotations

import unittest

from PIL import Image, ImageChops, ImageDraw

from tools import create_architecture_gif as diagramme


class TestDiagrammeArchitecture(unittest.TestCase):
    def test_frame_uses_white_background(self):
        frame = diagramme.draw_frame(0, 0, 5)

        self.assertEqual((255, 255, 255), frame.getpixel((0, 0)))

    def test_card_titles_fit_inside_their_available_width(self):
        draw = ImageDraw.Draw(Image.new("RGB", (diagramme.WIDTH, diagramme.HEIGHT)))
        overflows = []

        for key, node in diagramme.NODES.items():
            available = node["box"][2] - node["box"][0] - 98
            lines = diagramme.wrap_lines(draw, node["title"], diagramme.F_NODE_TITLE, available)
            for line in lines:
                needed = draw.textlength(line, font=diagramme.F_NODE_TITLE)
                if needed > available:
                    overflows.append(f"{key}: {needed}px > {available}px")
            ascent, descent = diagramme.F_NODE_TITLE.getmetrics()
            height = len(lines) * (ascent + descent) + (len(lines) - 1) * 2
            if height > 64:
                overflows.append(f"{key}: titre de {height}px > 64px")

        self.assertEqual([], overflows)

    def test_callout_titles_do_not_draw_outside_the_panel(self):
        overflows = []

        for phase in range(len(diagramme.PHASE_CALLOUTS)):
            canvas = Image.new("RGB", (diagramme.WIDTH, diagramme.HEIGHT), "white")
            diagramme.draw_callout(canvas, phase)
            x1, y1, x2, y2 = diagramme.CALLOUT_BOX
            canvas.paste("white", (x1, y1, x2 + 1, y2 + 1))
            white = Image.new("RGB", canvas.size, "white")
            if ImageChops.difference(canvas, white).getbbox() is not None:
                overflows.append(phase + 1)

        self.assertEqual([], overflows)

    def test_background_is_plain_white(self):
        background = diagramme.make_background()
        self.assertIsNone(ImageChops.difference(background, Image.new("RGB", background.size, "white")).getbbox())

    def test_component_cards_have_equal_dimensions(self):
        sizes = {(n["box"][2] - n["box"][0], n["box"][3] - n["box"][1]) for n in diagramme.NODES.values()}
        self.assertEqual(1, len(sizes))

    def test_every_phase_renders_with_text_fitting_its_regions(self):
        for phase in range(6):
            with self.subTest(phase=phase):
                self.assertEqual((1600, 1130), diagramme.draw_frame(phase, 0, 4).size)


if __name__ == "__main__":
    unittest.main()
