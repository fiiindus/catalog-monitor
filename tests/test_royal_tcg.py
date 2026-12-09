import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup

from boutiques import BOUTIQUES
from scanners import royal_tcg as royal


FIXTURE = Path(__file__).parent / "fixtures" / "royal_tcg.html"
ROYAL = next(b for b in BOUTIQUES if b["scanner"] == "royal_tcg")


class RoyalTests(unittest.TestCase):
    def test_closed_open_confirmation_and_deduplication(self):
        html = FIXTURE.read_text()
        opened = html.replace('aria-disabled="true">Bientot en précommande',
                              'aria-disabled="false">Précommander')
        detail = ('<button data-hook="add-to-cart" aria-disabled="false">Précommander</button>'
                  '<script type="application/ld+json">{"@type":"Product","name":"PEB01",'
                  '"offers":{"availability":"https://schema.org/PreOrder"}}</script>')

        def page(markup):
            return BeautifulSoup(markup, "lxml")

        with tempfile.TemporaryDirectory() as tmp, patch("boutiques.BOUTIQUES", [ROYAL]), patch(
            "scanners.politesse.temporiser_demarrage"
        ), patch("notifier.send_discord") as discord, patch("notifier.send_technical_alert") as tech:
            previous_dir = os.getcwd()
            self.addCleanup(os.chdir, previous_dir)
            os.chdir(tmp)
            for pages in ([html], [opened, detail], [opened]):
                with patch.object(royal, "charger", side_effect=list(map(page, pages))) as fetch:
                    runpy.run_module("surveillance", run_name="__main__")
                    self.assertEqual(fetch.call_count, len(pages))
                data = json.loads(Path("ancien_stock.json").read_text())["Royal TCG"]
                self.assertEqual(len(data), 2)
                peb = data[royal.BASE + "/product-page/" + royal.PEB01]
                if pages == [html]:
                    discord.assert_not_called()
                    self.assertEqual(peb["status"], "COMING_SOON")
                else:
                    self.assertEqual(peb["status"], "PREORDER")
                    discord.assert_called_once()
                    alerts = discord.call_args.args[0]
                    self.assertEqual([a["type_alerte"] for a in alerts], ["NOUVELLE PRÉCOMMANDE"])
                self.assertEqual(data[royal.BASE + "/product-page/one-piece-starter-deck-st38"]["status"], "AVAILABLE")
            tech.assert_not_called()

    def test_language_filters_and_accessories(self):
        self.assertEqual(royal.langue("Display OP19 français", "op19"), "VF")
        for name in ("Carte Musée Grévin scellée US", "Boitier acrylique Display FR",
                     "Display japonais", "Display sans langue"):
            self.assertIsNone(royal.langue(name, ""))

    def test_ambiguous_disabled_button_cannot_open_stock(self):
        b = BeautifulSoup('<button disabled aria-disabled="false">Ajouter au panier</button>', "lxml").button
        with self.assertRaises(ValueError):
            royal.statut(b, "")
