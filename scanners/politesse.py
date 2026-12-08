from email.utils import parsedate_to_datetime
import math
import os
import random
import time


DEFAULT_MINIMUM_START_JITTER_SECONDS = 0.75
DEFAULT_MAXIMUM_START_JITTER_SECONDS = 8.0

_RANDOM = random.SystemRandom()


class AccesRestreint(RuntimeError):
    """Le serveur demande au tracker d'arrêter ce scan."""


    def __init__(self, message, reprise=None):
        super().__init__(message)
        self.reprise = reprise


def verifier_restriction(reponse):
    if reponse.status_code == 429:
        maintenant = math.ceil(time.time())
        valeur = reponse.headers.get("Retry-After", "").strip()
        try:
            if valeur.isascii() and valeur.isdigit():
                reprise = maintenant + int(valeur)
            else:
                date = parsedate_to_datetime(valeur)
                if date.tzinfo is None:
                    raise ValueError("date sans fuseau")
                reprise = max(maintenant, math.ceil(date.timestamp()))
            source = "Retry-After"
        except (TypeError, ValueError, OverflowError, OSError):
            reprise = maintenant + 3600
            source = "délai local"
        raise AccesRestreint(
            f"HTTP 429 : scan suspendu jusqu’à {reprise} (Unix, {source})", reprise
        )

    if reponse.status_code in (401, 403):
        raise AccesRestreint(f"HTTP {reponse.status_code} : scan interrompu")


def temporiser_demarrage(
    nom_boutique,
    minimum=DEFAULT_MINIMUM_START_JITTER_SECONDS,
    maximum=DEFAULT_MAXIMUM_START_JITTER_SECONDS,
):
    """Décale légèrement un scan sans ajouter la moindre requête réseau."""
    if os.environ.get("TRACKER_DISABLE_START_JITTER") == "1":
        return 0.0

    minimum = max(0.0, float(minimum))
    maximum = max(minimum, float(maximum))
    attente = _RANDOM.uniform(minimum, maximum)

    print(
        f"🕊️ {nom_boutique} : démarrage courtois dans {attente:.1f}s"
    )
    time.sleep(attente)
    return attente

