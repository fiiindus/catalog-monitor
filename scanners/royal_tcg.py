"""Galeries publiques One Piece et vérification ciblée des éditions ambiguës."""
import json
import re
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup
import requests

from observabilite import noter_requete
from scanners.politesse import verifier_restriction
from scanners.politique import normaliser, produit_autorise


BASE = "https://www.royaltcg.shop"
CATALOGUE = BASE + "/onepiece"
PEB01 = "one-piece-display-peb01-avril-2027"
MOIS = "JANVIER FEVRIER MARS AVRIL MAI JUIN JUILLET AOUT SEPTEMBRE OCTOBRE NOVEMBRE DECEMBRE".split()
SCELLE = re.compile(r"\b(DISPLAY|CASE|BOOSTERS?|DECK|DOUBLE (?:SET )?PACK|ILLUSTRATION BOX|GIFT COLLECTION|PREMIUM CARD COLLECTION|SPECIAL SET|COFFRET|BLISTER)\b")


EDITIONS = json.loads(Path(__file__).with_name("royal_editions.json").read_text(encoding="utf-8"))
CACHE_LANGUES = Path("royal_langues.json")


def charger(url):
    noter_requete()
    reponse = requests.get(url, timeout=30, allow_redirects=False, headers={
        "User-Agent": "onepiece-stock-tracker/1.0",
    })
    verifier_restriction(reponse)
    reponse.raise_for_status()
    if reponse.status_code != 200:
        raise ValueError(f"Royal TCG : réponse inattendue {reponse.status_code}")
    return BeautifulSoup(reponse.content, "lxml")


def langue(nom, slug):
    texte = normaliser(nom + " " + unquote(slug))
    if not SCELLE.search(normaliser(nom)) or not produit_autorise(texte):
        return None
    if re.search(r"\b(JAP|ACRYLIQUE|BOITIER|PROTECTION|VIDE)\b", texte):
        return None
    if re.search(r"\b(FR|VF|FRANCAISE?)\b", texte):
        return "VF"
    # La fiche officielle PEB01 précise « version anglaise » dans sa description.
    if (slug == PEB01 or re.search(r"\b(ENGLISH|ENG|US|USA|ANGLAISE?)\b", texte)
            or re.search(r"(?:[-(]\s*EN\s*\)?$|\[EN\])", nom, re.I)):
        return "EN"
    return None


def langue_fiche(url):
    page = charger(url)
    for script in page.select('script[type="application/ld+json"]'):
        fiche = json.loads(script.get_text())
        if not isinstance(fiche, dict) or fiche.get("@type") != "Product":
            continue
        description = normaliser(fiche.get("description", ""))
        if re.search(r"\b(JAPONAIS\w*|JAPANESE|JAP|JP|CHINOIS\w*|COREEN\w*)\b", description):
            return None
        francais = re.search(r"\b(FRANCAIS\w*|FRENCH|VF|VERSION FR)\b", description)
        anglais = re.search(r"\b(ANGLAIS\w*|ENGLISH|US|USA|VERSION EN)\b", description)
        if bool(francais) != bool(anglais):
            return "VF" if francais else "EN"
    return None


def edition(carte, url, nom, slug, cache):
    image = carte.select_one("img[src]")
    media = urlsplit(image["src"]).path.split("/media/")[-1].split("/")[0] if image else ""
    historique = EDITIONS.get(slug, {})
    directe = langue(nom, slug)
    if historique and media == historique["media"]:
        return directe or historique["language"], historique["status_at_migration"]
    if directe:
        return directe, None
    texte = normaliser(nom + " " + slug)
    if (not SCELLE.search(normaliser(nom)) or not produit_autorise(texte)
            or re.search(r"\b(JAP|ACRYLIQUE|BOITIER|PROTECTION|VIDE)\b", texte)):
        return None, None
    entree = cache.get(url, {})
    if (entree.get("media") == media and entree.get("name") == nom
            and entree.get("expires", "") > date.today().isoformat()):
        return entree["language"], None
    language = langue_fiche(url)
    cache[url] = {"language": language, "media": media, "name": nom,
                  "expires": (date.today() + timedelta(days=7)).isoformat()}
    return language, None


def statut(bouton, contexte):
    if bouton is None:
        raise ValueError("Royal TCG : contrôle de disponibilité absent")
    libelle = normaliser(bouton.get_text(" ", strip=True))
    actif = (bouton.name == "button" and not bouton.has_attr("disabled")
             and bouton.get("aria-disabled") == "false")
    if "BIENTOT" in libelle:
        return "COMING_SOON"
    if any(mot in libelle for mot in ("RUPTURE", "EPUISE", "INDISPONIBLE")):
        return "SOLD OUT"
    if not actif or libelle not in ("AJOUTER AU PANIER", "PRECOMMANDER", "PRE COMMANDE"):
        raise ValueError(f"Royal TCG : contrôle ambigu ({libelle})")
    texte = normaliser(contexte)
    if libelle in ("PRECOMMANDER", "PRE COMMANDE") or re.search(r"\bPRE ?COMMANDE\b", texte):
        return "PREORDER"
    for numero, mois in enumerate(MOIS, 1):
        sortie = re.search(rf"\b{mois} (20\d\d)\b", texte)
        if sortie and date(int(sortie[1]), numero, 1) > date.today():
            return "PREORDER"
    return "AVAILABLE"


def extraire(page, cache):
    cartes = page.select('[data-hook="product-item-root"]')
    if not cartes:
        raise ValueError("Royal TCG : galerie absente")
    produits = {}
    for carte in cartes:
        ancre = carte.select_one('a[data-hook="product-item-product-details-link"]')
        nom = carte.select_one('[data-hook="product-item-name"]').get_text(" ", strip=True)
        lien = urlsplit(urljoin(BASE, ancre["href"]))
        if lien.scheme != "https" or lien.netloc != "www.royaltcg.shop" or not lien.path.startswith("/product-page/"):
            raise ValueError("Royal TCG : lien produit inattendu")
        url = BASE + lien.path.rstrip("/")
        language, ancien_statut = edition(carte, url, nom, unquote(url.rsplit("/", 1)[1]), cache)
        if language not in ("EN", "VF"):
            continue
        bouton = carte.select_one('[data-hook="product-item-add-to-cart-button"]')
        ribbon = carte.select_one('[data-hook*="ribbon" i]:not([data-hook*="Container"])')
        status = statut(bouton, nom + " " + (ribbon.get_text(" ", strip=True) if ribbon else ""))
        prix = carte.select_one('[data-hook="product-item-price-to-pay"]')
        image = carte.select_one("img[src]")
        produits[url] = {
            "royal_edition_version": 2, "royal_migration_status": ancien_statut,
            "name": nom, "site": "Royal TCG", "link": url, "language": language,
            "status": status, "orderable": status in ("PREORDER", "AVAILABLE"),
            "price": prix.get_text(strip=True) if prix else "",
            "image": image["src"] if image else "",
        }
    return produits


def scan():
    cache = json.loads(CACHE_LANGUES.read_text(encoding="utf-8")) if CACHE_LANGUES.exists() else {}
    produits = {}
    url = CATALOGUE
    for numero in range(1, 31):
        page = charger(url)
        produits.update(extraire(page, cache))
        url = f"{CATALOGUE}?page={numero + 1}"
        liens = page.select('[data-hook="product-list-pagination-link-seo-link"][href]')
        if url not in {urljoin(CATALOGUE, lien["href"]) for lien in liens}:
            temporaire = CACHE_LANGUES.with_suffix(".tmp")
            temporaire.write_text(json.dumps(cache, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
            temporaire.replace(CACHE_LANGUES)
            return produits
    raise ValueError("Royal TCG : pagination incomplète")


def confirmer_disponibilite(produit):
    page = charger(produit["link"])
    bouton = page.select_one('[data-hook="out-of-stock-indicator"], [data-hook="add-to-cart"]')
    for script in page.select('script[type="application/ld+json"]'):
        fiche = json.loads(script.get_text())
        if isinstance(fiche, dict) and fiche.get("@type") == "Product":
            contexte = fiche["name"]
            offre = fiche.get("offers", {}).get("availability", "").rsplit("/", 1)[-1]
            if offre == "PreOrder":
                contexte += " précommande"
            resultat = statut(bouton, contexte)
            if resultat in ("PREORDER", "AVAILABLE") and offre == "OutOfStock":
                return "SOLD OUT"
            return resultat
    raise ValueError("Royal TCG : fiche produit absente")
