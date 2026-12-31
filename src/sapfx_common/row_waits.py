"""Attendre des lignes ou des entités, logique pure : le compte attendu, le verdict d'une
lecture, l'entity set d'une clé et l'échec d'une attente.

Partagé par `Wait For Rfc Table Rows` et `Wait For Odata Entities` (SapApiLibrary). La règle
que les deux tiennent : une lecture qui a échoué n'est ni une absence, ni un compte de zéro.

Hors SAP, testé unitairement (`tests/unit/test_row_waits.py`).
"""
from __future__ import annotations

from typing import Any, Optional

_SHOWN_ROWS = 3
_SHOWN_CHARS = 200

#: Les statuts HTTP d'un serveur ou d'un relais momentanément indisponible : la requête
#: n'est pas en cause, la suivante peut répondre.
TRANSIENT_HTTP = frozenset({408, 429, 502, 503, 504})

#: Les refus qui prouvent que l'entity set existe : lecture en entier non permise (405), non
#: offerte par le service (501), ou soumise à un filtre obligatoire (400).
ADDRESS_EXISTS_HTTP = frozenset({400, 405, 501})


def expected_rows(minimum: Any, count: Any) -> tuple[int, Optional[int]]:
    """``(minimum, compte exact ou None)``, validés. ``count`` l'emporte sur ``minimum``."""
    exact = None if count is None or str(count).strip() == "" else int(count)
    least = int(minimum)
    if exact is not None and exact < 0:
        raise ValueError("count attend un nombre de lignes positif ou nul, reçu %d." % exact)
    if exact is None and least < 1:
        raise ValueError("minimum attend au moins 1, reçu %d ; pour attendre qu'il ne reste rien : "
                         "count=0." % least)
    return least, exact


def rows_arrived(found: int, minimum: int, exact: Optional[int]) -> bool:
    """Le compte lu est-il celui que l'on attend ?"""
    return found == exact if exact is not None else found >= minimum


def entity_set_of(path: str) -> str:
    """L'entity set d'une entité désignée par sa clé (``/S/Products('A(1)')`` rend
    ``/S/Products``), chaîne vide quand le chemin ne finit pas par une clé."""
    text = str(path).rstrip("/")
    quoted, start = False, -1
    for position, char in enumerate(text):
        if char == "'":
            quoted = not quoted
        elif char == "(" and not quoted:
            start = position
    return text[:start] if start > 0 and text.endswith(")") else ""


def describe_expected(minimum: int, exact: Optional[int], noun: str) -> str:
    if exact == 0:
        return "aucune %s" % noun
    wanted = minimum if exact is None else exact
    return "%s %d %s%s" % ("au moins" if exact is None else "exactement", wanted, noun,
                           "s" if wanted > 1 else "")


def format_rows_timeout(source: str, noun: str, minimum: int, exact: Optional[int],
                        rows: Optional[list], timeout: Any, readings: int,
                        last_error: str = "") -> str:
    """L'échec d'une attente : ce qui était attendu, ce que la dernière lecture a rendu."""
    wanted = describe_expected(minimum, exact, noun)
    if rows is None:
        return ("%s : attendu %s ; après %s, aucune des %d lectures n'a abouti. Dernière erreur : %s"
                % (source, wanted, timeout, readings, last_error or "inconnue"))
    message = "%s : attendu %s, lu %d après %s (%d lectures)." % (
        source, wanted, len(rows), timeout, readings)
    if rows:
        shown = [str(row)[:_SHOWN_CHARS] for row in rows[:_SHOWN_ROWS]]
        message += " Premières lues :\n  " + "\n  ".join(shown)
    elif exact != 0:
        message += (" Une condition fausse ne rend rien non plus : la vérifier sur une donnée connue.")
    if last_error:
        message += " Dernière lecture en erreur : %s" % last_error
    return message
