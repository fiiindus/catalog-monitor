import json
import runpy
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

from boutiques import BOUTIQUES
from deduplication import empreinte_alerte, filtrer_alertes
from scanners import ultrajeux


SHOP = next(shop for shop in BOUTIQUES if shop["nom"] == "UltraJeux")


def fiche(numero, nom, statut):
    lien = f"https://www.ultrajeux.com/produit-{numero}-{nom}.html"
    return lien, dict(site="UltraJeux", name=nom, link=lien, status=statut)


class IdentiteUltraJeuxTests(unittest.TestCase):
    def test_ancienne_empreinte_apres_renommage(self):
        ancien, _ = fiche(33535, "ancien", "AVAILABLE")
        _, produit = fiche(33535, "nouveau", "AVAILABLE")
        produit["type_alerte"] = "RETOUR EN STOCK"
        etat = {ancien: {"fingerprint": empreinte_alerte(produit, ancien)}}
        self.assertEqual(filtrer_alertes([produit], etat), [])

    def test_renommage_disparition_et_retour(self):
        ancien = dict([fiche(33535, "ancien", "AVAILABLE"), fiche(33538, "boite", "SOLD OUT")])
        renomme = dict([fiche(33535, "nouveau", "AVAILABLE")])
        retour = dict([*renomme.items(), fiche(33538, "boite-retour", "AVAILABLE")])
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp), patch("boutiques.BOUTIQUES", [SHOP]), \
                patch("time.sleep"), patch("notifier.send_discord") as discord, \
                patch.object(ultrajeux, "confirmer_disponibilite", create=True, return_value="AVAILABLE"):
            Path("ancien_stock.json").write_text(json.dumps({"UltraJeux": ancien}))
            for produits, nombre in [(renomme, 0), (retour, 1), (retour, 1)]:
                with patch.object(ultrajeux, "scan", return_value=produits):
                    runpy.run_module("surveillance", run_name="__main__")
                self.assertEqual(discord.call_count, nombre)
            self.assertEqual([a["type_alerte"] for a in discord.call_args.args[0]], ["RETOUR EN STOCK"])
