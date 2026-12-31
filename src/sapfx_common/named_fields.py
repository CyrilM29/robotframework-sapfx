"""Plusieurs champs d'un écran donnés par leur nom : ce que partagent `Fill Screen Fields`
(SAP GUI) et `Fill Ui5 Fields` (SAP Fiori), leurs lectures et leurs vérifications.

Un seul contrat pour les deux canaux : les champs se donnent en ``Libellé=valeur`` ou dans un
dictionnaire, une case vaut vrai ou faux, une date s'écrit ``AAAA-MM-JJ`` quel que soit le format
affiché, et une vérification compare ce que l'écran montre. Données pures, sans écran."""
from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Optional

from robot.api.types import Secret

from .robot_args import as_checked, as_name_list

#: Ce qu'une lecture rend à la place d'un mot de passe.
HIDDEN_VALUE = "***"

_PATTERN = re.compile(r"^/(.+)/([a-z]*)$", re.DOTALL)
_NUMBERED = re.compile(r"^(.*\S)\s+@\s+([1-9]\d*)\s*$", re.DOTALL)
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def as_named_values(values: Any, named: Mapping[str, Any]) -> dict[str, Any]:
    """Les champs demandés, d'un dictionnaire et d'arguments nommés réunis."""
    if values not in (None, "") and not hasattr(values, "items"):
        raise ValueError("Les champs se donnent en arguments nommés (Libellé=valeur) ou dans un "
                         "dictionnaire ; reçu : %r." % (values,))
    wanted = {str(name): value for name, value in (dict(values) if values else {}).items()}
    wanted.update(named)
    if not wanted:
        raise ValueError("Aucun champ demandé : donner au moins un Libellé=valeur.")
    return wanted


def as_labels(labels: Any) -> list[str]:
    """Les noms donnés un par un, ou réunis dans une seule liste."""
    if len(labels) == 1 and (not isinstance(labels[0], str) or labels[0].lstrip().startswith("[")):
        return as_name_list(labels[0], "labels")
    return [str(label) for label in labels]


def is_iso_date(value: Any) -> bool:
    """La valeur est-elle écrite comme une date, ``AAAA-MM-JJ`` ?"""
    return _ISO_DATE.match(str(value).strip()) is not None


def as_shown_list(value: Any) -> list[str]:
    """Plusieurs valeurs affichées, données par une liste ou séparées par des virgules."""
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value]
    return [part.strip() for part in str("" if value is None else value).split(",") if part.strip()]


def checked_state(value: Any) -> Optional[bool]:
    """L'état qu'une valeur donne à une case ; ``None`` quand elle n'en dit pas."""
    try:
        return as_checked(value)
    except ValueError:
        return None


def _collapsed(value: Any) -> str:
    return re.sub(r"\s+", " ", str("" if value is None else value)).strip()


def same_shown_value(shown: Any, expected: Any, iso: str = "") -> bool:
    """La valeur affichée est-elle celle attendue ? Une case se compare à un état, plusieurs
    valeurs à une liste (ou au texte qui les sépare par une virgule), une date aussi à son
    écriture ``AAAA-MM-JJ`` (``iso``), le reste au texte, aux espaces près ; ``/motif/`` cherche
    une expression régulière."""
    if isinstance(shown, bool):
        return shown == checked_state(expected)
    if iso and _collapsed(expected) == iso:
        return True
    if isinstance(shown, (list, tuple)):
        if isinstance(expected, (list, tuple)):
            return [_collapsed(v) for v in shown] == [_collapsed(v) for v in expected]
        shown = ", ".join(_collapsed(v) for v in shown)
    pattern = _PATTERN.match(str(expected))
    if pattern:
        return re.search(pattern.group(1), _collapsed(shown),
                         re.IGNORECASE if "i" in pattern.group(2) else 0) is not None
    return _collapsed(shown) == _collapsed(expected)


def numbered_name(name: str) -> tuple[str, Optional[int]]:
    """``Nom @ 2`` : le nom et son rang parmi ceux qui le portent ; ``None`` sans rang."""
    match = _NUMBERED.match(name)
    return (match.group(1), int(match.group(2))) if match else (name, None)


def by_unique_name(fields: Iterable[tuple[str, Any]]) -> dict[str, Any]:
    """``{nom: valeur}`` dans l'ordre de l'écran. Un nom porté deux fois garde les deux
    valeurs : la deuxième se lit sous ``Nom @ 2`` (:func:`numbered_name`)."""
    found: dict[str, Any] = {}
    for label, value in fields:
        name, rank = label, 1
        while name in found:
            rank += 1
            name = "%s @ %d" % (label, rank)
        found[name] = value
    return found


def without_secrets(shown: Mapping[str, Any], wanted: Mapping[str, Any]) -> dict[str, Any]:
    """Les valeurs lues, celles données en ``Secret`` masquées : un keyword rend ce qu'il lit
    au journal de Robot."""
    return {name: HIDDEN_VALUE if isinstance(wanted.get(name), Secret) else value for name, value in shown.items()}
