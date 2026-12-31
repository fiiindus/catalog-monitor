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

    def test_eb05_detail_blocks_open_listing_until_orderable(self):
        from contextlib import chdir

        slug = "one-piece-display-eb05-heroines-vol-2-us"
        closed = FIXTURE.read_text().replace(royal.PEB01, slug).replace(
            "Display PEB01 Avril 2027", "Display EB05 Heroines Vol 2 US"
        )
        for label, status, alert in [
            ("Ajouter au panier", "AVAILABLE", "PRODUIT ANNONCÉ MAINTENANT DISPONIBLE"),
            ("Précommander", "PREORDER", "NOUVELLE PRÉCOMMANDE"),
        ]:
            listing = closed.replace('aria-disabled="true">Bientot en précommande',
                                     f'aria-disabled="false">{label}')
            detail = ('<script type="application/ld+json">{"@type":"Product","name":"EB05",'
                      '"offers":{}}</script><button data-hook="add-to-cart" ')
            pending = detail + 'disabled aria-disabled="true">Bientôt en précommande</button>'
            opened = detail + f'aria-disabled="false">{label}</button>'
            with self.subTest(status=status), tempfile.TemporaryDirectory() as tmp, chdir(tmp), patch(
                "boutiques.BOUTIQUES", [ROYAL]
            ), patch("scanners.politesse.temporiser_demarrage"), patch("notifier.send_discord") as discord:
                for pages, expected, sends in [
                    ([closed], "COMING_SOON", 0), ([listing, pending], "COMING_SOON", 0),
                    ([listing, opened], status, 1), ([listing], status, 1),
                ]:
                    with patch.object(royal, "charger", side_effect=[
                        BeautifulSoup(html, "lxml") for html in pages
                    ]) as fetch:
                        runpy.run_module("surveillance", run_name="__main__")
                    self.assertEqual(fetch.call_count, len(pages))
                    product = json.loads(Path("ancien_stock.json").read_text())["Royal TCG"][
                        royal.BASE + "/product-page/" + slug]
                    self.assertEqual(product["status"], expected)
                    self.assertEqual(product["orderable"], expected != "COMING_SOON")
                    self.assertEqual(discord.call_count, sends)
                self.assertEqual([p["type_alerte"] for p in discord.call_args.args[0]], [alert])

    def test_language_filters_and_accessories(self):
        self.assertEqual(royal.langue("Display OP19 français", "op19"), "VF")
        for name in ("Carte Musée Grévin scellée US", "Boitier acrylique Display FR",
                     "Display japonais", "Display sans langue"):
            self.assertIsNone(royal.langue(name, ""))

    def test_ambiguous_disabled_button_cannot_open_stock(self):
        b = BeautifulSoup('<button disabled aria-disabled="false">Ajouter au panier</button>', "lxml").button
        with self.assertRaises(ValueError):
            royal.statut(b, "")


class RoyalEditionTests(unittest.TestCase):
    def test_migration_through_tracker_and_later_activation(self):
        from contextlib import chdir
        from copy import deepcopy

        html = FIXTURE.with_name("royal_editions.html").read_text()
        rows = royal.extraire(BeautifulSoup(html, "lxml"), {})
        self.assertEqual(len(rows), 5)
        active = [v for v in rows.values() if v["orderable"]]
        self.assertEqual(len(active), 4)
        lt01 = next(v for v in active if "LT01" in v["name"])
        previous = deepcopy(lt01)
        previous.pop("royal_edition_version")
        previous.pop("royal_migration_status")
        opened = html.replace(' disabled=""', "").replace('aria-disabled="true"', 'aria-disabled="false"').replace(
            'Bientot en précommande', 'Précommander'
        )
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp), patch(
            "boutiques.BOUTIQUES", [ROYAL]
        ), patch("scanners.politesse.temporiser_demarrage"), patch(
            "notifier.send_discord"
        ) as discord, patch("notifier.send_technical_alert") as tech, patch.object(
            royal, "confirmer_disponibilite", side_effect=lambda produit: produit["status"]
        ):
            Path("ancien_stock.json").write_text(json.dumps({"Royal TCG": {lt01["link"]: previous}}))
            for passage, markup in enumerate((html, opened, opened)):
                with patch.object(royal, "charger", return_value=BeautifulSoup(markup, "lxml")):
                    runpy.run_module("surveillance", run_name="__main__")
                self.assertEqual(discord.call_count, min(passage, 1))
            self.assertEqual(len(discord.call_args.args[0]), 1)
            self.assertEqual(discord.call_args.args[0][0]["status"], "PREORDER")
            tech.assert_not_called()

    def test_new_language_from_description_is_cached(self):
        fixture = FIXTURE.with_name("royal_editions.html").read_text()
        page = BeautifulSoup(fixture, "lxml")
        card = next(c for c in page.select('[data-hook=product-item-root]') if "ST37" in c.text)
        card.img["src"] = "https://static.wixstatic.com/media/new.jpg"
        detail = BeautifulSoup('<script type="application/ld+json">{"@type":"Product",'
                               '"description":"Nouveau Starter ST37 version anglaise Dispo décembre 2026"}'
                               '</script>', "lxml")
        cache = {}
        with patch.object(royal, "charger", return_value=detail) as fetch:
            for _ in range(2):
                self.assertEqual(royal.edition(card, royal.BASE + "/product-page/st37", "Starter Deck ST37",
                                               "one-piece-starter-deck-st37", cache), ("EN", None))
            fetch.assert_called_once()
