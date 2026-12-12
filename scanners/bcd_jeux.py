"""One Piece scellé chez BCD Jeux, à partir des fiches publiques."""
import json
import re
import time
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from observabilite import noter_requete
from scanners.politesse import verifier_restriction
from scanners.politique import ACCESSOIRES, normaliser, produit_autorise


BASE = "https://www.bcd-jeux.fr"
CATALOGUE = BASE + "/511808-one-piece-tcg"
SCELLE = re.compile(r"\b(BOOSTERS?|DISPLAY|TIN PACK|DOUBLE PACK|ILLUSTRATION BOX|DECK|COFFRET|PREMIUM CARD COLLECTION|BLISTER)\b")


def scelle(nom):
    titre = normaliser(nom)
    return (
        "ONE PIECE" in titre and bool(SCELLE.search(titre))
        and produit_autorise(nom) and not any(mot in titre for mot in ACCESSOIRES)
        and not re.search(r"\b(ACRYLIQUE|BOITIER|VIDE|PROTECTION|JAP)\b", titre)
    )


def langue(nom, donnees):
    langues = [normaliser(nom)]
    champs = donnees.get("features") or {}
    for champ in champs.values() if isinstance(champs, dict) else champs:
        if champ.get("name") == "Langue":
            langues.append(normaliser(BeautifulSoup(champ["value"], "lxml").get_text(" ", strip=True)))
    texte = " ".join(langues)
    if re.search(r"\b(JP|JAP|JPN|JAPONAIS\w*|JAPANESE|CN|CHINOIS\w*|KO|KOREAN)\b", texte):
        return None
    fr = re.search(r"\b(FR|VF|FRANCAIS\w*|FRENCH)\b", texte)
    en = re.search(r"\b(ANGLAIS\w*|ENGLISH|ENG|VERSION EN|EDITION EN)\b", texte)
    en = en or any(v.endswith(" EN") or v == "EN" for v in langues)
    description = normaliser(BeautifulSoup(donnees.get("description") or "", "lxml").get_text(" ", strip=True))
    indication = re.findall(r"\b(?:CARTES? EN|VERSION|EDITION) (ANGLAIS(?:E)?|FRANCAIS(?:E)?|JAPONAIS(?:E)?)\b", description)
    editions = {mot[:2] for mot in indication}
    if "JA" in editions or len(editions) > 1:
        return None
    if editions:
        explicite = "EN" if "AN" in editions else "VF"
        if fr and en:
            # Une description explicite et le titre concordent malgré la facette générique.
            return explicite if normaliser(nom).endswith(" " + ("FR" if explicite == "VF" else "EN")) else None
        if (fr and explicite != "VF") or (en and explicite != "EN"):
            return None
        return explicite
    if bool(fr) == bool(en):
        return None
    return "VF" if fr else "EN"


def statut(page, identifiant):
    disponibilite = page.select_one("#product-availability")
    texte = normaliser(disponibilite.get_text(" ", strip=True)) if disponibilite else ""
    formulaire = page.select_one("form#add-to-cart-or-refresh")
    bouton = formulaire.select_one('button[data-button-action="add-to-cart"]') if formulaire else None
    id_form = formulaire.select_one('input[name="id_product"]') if formulaire else None
    actif = bool(bouton and id_form and id_form.get("value") == identifiant
                 and bouton.get("type", "submit") == "submit"
                 and not bouton.has_attr("disabled") and bouton.get("aria-disabled") != "true"
                 and not bouton.find_parent("fieldset", disabled=True)
                 and not bouton.find_parent(attrs={"hidden": True}) and not bouton.has_attr("hidden"))
    libelle = normaliser(bouton.get_text(" ", strip=True)) if bouton else ""
    commande = actif and ("AJOUTER AU PANIER" in libelle or "PRECOMMANDER" in libelle)
    if re.search(r"\b(RUPTURE|EPUISE\w*|HORS STOCK|INDISPONIBLE|NON DISPONIBLE)\b", texte):
        return "SOLD OUT"
    if re.search(r"\b(BIENTOT|PROCHAINEMENT|A PARAITRE|PRECOMMANDES? (?:FERMEES?|CLOTUREES?))\b", texte):
        return "COMING_SOON"
    if "PRECOMMANDE" in texte or "PRE COMMANDE" in texte or "PRECOMMANDER" in libelle:
        return "PREORDER" if commande else "COMING_SOON"
    if commande and re.search(r"\bEN STOCK\b", texte) and not re.search(r"\b(PAS|PLUS|NON)\b", texte):
        return "AVAILABLE"
    return "UNKNOWN"


def lire(session, url, fiche=False):
    noter_requete()
    reponse = session.get(url, timeout=30, allow_redirects=False)
    verifier_restriction(reponse)
    if fiche and reponse.is_redirect and urljoin(url, reponse.headers["Location"]).split("?")[0] == CATALOGUE:
        return None
    reponse.raise_for_status()
    if reponse.status_code != 200:
        raise ValueError(f"BCD Jeux : réponse HTTP inattendue {reponse.status_code}")
    return BeautifulSoup(reponse.content, "lxml")


def scan():
    produits = {}
    vus = set()
    with requests.Session() as session:
        session.headers["User-Agent"] = "onepiece-stock-tracker/1.0"
        url = CATALOGUE
        for numero in range(1, 31):
            if numero > 1:
                time.sleep(1)
            page = lire(session, url)
            cartes = page.select("#js-product-list .product-miniature[data-id-product]")
            if not cartes:
                raise ValueError("BCD Jeux : catalogue absent")
            for carte in cartes:
                identifiant = carte["data-id-product"]
                if identifiant in vus:
                    continue
                vus.add(identifiant)
                ancre = carte.select_one(".product-title a[href]")
                nom = ancre.get_text(" ", strip=True)
                if not scelle(nom):
                    continue
                lien = urljoin(BASE, ancre["href"])
                adresse = urlsplit(lien)
                if (adresse.scheme != "https" or adresse.netloc != "www.bcd-jeux.fr"
                        or not adresse.path.rsplit("/", 1)[-1].startswith(identifiant + "-")):
                    raise ValueError("BCD Jeux : lien de fiche incohérent")
                time.sleep(1)
                fiche = lire(session, lien, fiche=True)
                donnees = {}
                disponibilite = "UNKNOWN"
                if fiche is not None:
                    detail = fiche.select_one("#product-details[data-product]")
                    if detail is None:
                        raise ValueError("BCD Jeux : fiche produit absente")
                    donnees = json.loads(detail["data-product"])
                    if str(donnees.get("id_product")) != identifiant:
                        raise ValueError("BCD Jeux : identifiant de fiche incohérent")
                    disponibilite = statut(fiche, identifiant)
                edition = langue(nom, donnees)
                if not edition:
                    continue
                prix = carte.select_one(".product-price-and-shipping .price")
                image = carte.select_one(".product-thumbnail img")
                produits[lien] = {
                    "name": nom, "site": "BCD Jeux", "link": lien, "language": edition,
                    "status": disponibilite, "orderable": disponibilite in ("AVAILABLE", "PREORDER"),
                    "price": prix.get_text(strip=True) if prix else "",
                    "image": image.get("data-src", "") if image else "",
                }
            suivant = page.select_one('.pagination a[rel~="next"]')
            if not suivant:
                total = page.select_one("#js-product-list-top")
                annonce = re.search(r"(\d+)\s*product", total.get_text(" ", strip=True), re.I) if total else None
                if annonce and len(vus) != int(annonce[1]):
                    raise ValueError("BCD Jeux : catalogue incomplet")
                return produits
            url = f"{CATALOGUE}?page={numero + 1}"
            if urljoin(CATALOGUE, suivant["href"]) != url:
                raise ValueError("BCD Jeux : pagination inattendue")
    raise ValueError("BCD Jeux : limite de pagination atteinte")
