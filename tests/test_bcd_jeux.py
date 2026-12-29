import json
import runpy
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup

from boutiques import BOUTIQUES
from scanners import bcd_jeux as bcd


FIXTURE = Path(__file__).parent / "fixtures" / "bcd_jeux.html"
SHOP = next(x for x in BOUTIQUES if x["scanner"] == "bcd_jeux")


class BCDTests(unittest.TestCase):
    def setUp(self):
        self.html = BeautifulSoup(FIXTURE.read_text(), "lxml")

    def test_exclusions(self):
        for nom in ("One Piece Deck Box avec carte promo", "One Piece Display vide FR",
                    "One Piece Display JP", "One Piece carte individuelle FR",
                    "Lot de trois dés", "One Piece Sleeves FR"):
            self.assertFalse(bcd.scelle(nom))
        self.assertTrue(bcd.scelle("TCG One Piece : OP18 Booster à l’unité EN"))

    def test_public_product_examples(self):
        for pid in ("41027", "41026", "40601", "40602"):
            with self.subTest(pid=pid):
                self.assertEqual(bcd.statut(self.html.select_one("#fiche-" + pid), pid),
                                 "SOLD OUT" if pid == "40602" else "AVAILABLE")

    def test_availability_requires_stock_message_and_usable_control(self):
        fiche = self.html.select_one("#fiche-41027")
        stock = fiche.select_one("#product-availability")
        bouton = fiche.button
        stock.string = "Précommande ouverte"
        self.assertEqual(bcd.statut(fiche, "41027"), "PREORDER")
        bouton["disabled"] = ""
        self.assertEqual(bcd.statut(fiche, "41027"), "COMING_SOON")
        stock.string = "En Stock"
        bouton.replace_with(BeautifulSoup('<a href="#bcd-a11y-add-to-cart">Ajouter au panier</a>', "lxml").a)
        self.assertEqual(bcd.statut(fiche, "41027"), "UNKNOWN")

    def test_redirect_to_category_and_language(self):
        session = Mock()
        session.get.return_value = Mock(is_redirect=True, status_code=302, headers={"Location": bcd.CATALOGUE})
        self.assertIsNone(bcd.lire(session, bcd.BASE + "/one-piece-tcg/37089-op16.html", fiche=True))
        self.assertFalse(session.get.call_args.kwargs["allow_redirects"])
        self.assertIsNone(bcd.langue("Booster inconnu", {}))
        self.assertIsNone(bcd.langue("Display JP", {"description": "Cartes en anglais"}))
        self.assertEqual(bcd.langue("Booster OP10 EN", {
            "features": {"1": {"name": "Langue", "value": "Edition FR"}},
            "description": "Cartes en Anglais.",
        }), "EN")

    def test_surveillance_baseline_transition_and_repeat(self):
        url = bcd.BASE + "/one-piece-tcg/41027-display.html"
        catalogue = BeautifulSoup(f'<div id="js-product-list"><article class="product-miniature" '
                                  f'data-id-product="41027"><h2 class="product-title"><a href="{url}">'
                                  'TCG One Piece Display FR</a></h2></article></div>', "lxml")
        fiche = self.html.select_one("#fiche-41027")
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp), patch(
            "boutiques.BOUTIQUES", [SHOP]
        ), patch("time.sleep"), patch("notifier.send_discord") as discord, patch(
            "notifier.send_technical_alert"
        ) as technique:
            observations = [
                ("Bientôt en précommande", "COMING_SOON", None),
                ("Précommande ouverte", "PREORDER", "NOUVELLE PRÉCOMMANDE"),
                ("Bientôt en précommande", "COMING_SOON", None),
                ("Rupture", "SOLD OUT", None),
                ("En stock", "AVAILABLE", "RETOUR EN STOCK"),
                ("En stock", "AVAILABLE", None),
            ]
            for msg, status, alerte in observations:
                if alerte == "RETOUR EN STOCK":
                    # Catalogue réduit déjà accepté. La fiche revient avec un autre slug.
                    Path("ancien_stock.json").write_text(json.dumps({"BCD Jeux": {}}))
                    url = url.replace("-display", "-nouveau-display")
                    catalogue.select_one("a")["href"] = url
                discord.reset_mock()
                fiche.select_one("#product-availability").string = msg
                with patch.object(bcd, "lire", side_effect=[catalogue, fiche]) as lire:
                    runpy.run_module("surveillance", run_name="__main__")
                self.assertEqual(lire.call_count, 2)
                if alerte:
                    discord.assert_called_once()
                    self.assertEqual([p["type_alerte"] for p in discord.call_args.args[0]], [alerte])
                else:
                    discord.assert_not_called()
                produit = json.loads(Path("ancien_stock.json").read_text())["BCD Jeux"][url]
                self.assertEqual(produit["status"], status)
            technique.assert_not_called()
