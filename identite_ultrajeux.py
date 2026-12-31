import re
from urllib.parse import urlsplit


def identifiant_ultrajeux(lien):
    url = urlsplit(lien)
    if url.hostname not in {"ultrajeux.com", "www.ultrajeux.com"}:
        return None
    produit = re.fullmatch(r"/produit-(\d+)-[^/]+\.html", url.path)
    return produit.group(1) if produit else None
