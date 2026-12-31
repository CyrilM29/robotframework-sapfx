"""Un champ désigné par son nom selon la valeur qu'on lui donne, et l'inverse pour tout l'écran (privé).

Le même texte nomme parfois deux choses : dans SE11, « Database table » est un bouton radio et le
nom du champ qui le suit. La valeur les départage : un état (``on``, ``True``) va à la case, un texte
au champ. Un champ se nomme par son libellé, et à défaut :

* ``Libellé @ 2`` : le deuxième de sa ligne (la borne haute d'un intervalle) ;
* ``Libellé @ 1`` : le champ qui suit une case ou un bouton radio, quand le texte seul est à la case ;
* ``From Date`` : le libellé et l'icône que SAP déclare devant lui, quand deux champs se disent
  « From » (la date et l'heure de SM37).

Module pur, typé, testé hors SAP.
"""
from __future__ import annotations

from typing import Any, Optional, Sequence

from ._semantic_followers import (
    BOX_TYPES,
    INPUT_TYPES,
    declared_name,
    field_after,
    on_the_same_line,
)
from ._semantic_labels import label_ids
from ._semantic_match import SemanticMatch, geometry_scale
from .named_fields import checked_state
from .object_tree import ScreenElement
from .semantic import names_of, resolve_semantic

#: Aucune valeur attendue : une lecture.
ANY = object()
_LAST_POSITION = 4
_MOST_NAMES = 40
#: Le texte que SAP génère entre les deux bornes d'un critère, sur tout écran de sélection.
_BETWEEN_BOUNDS = "_%_APP_%-TO_TEXT"


def designated(elements: Sequence[ScreenElement], name: str, value: Any = ANY,
               changeable_only: bool = False) -> list[SemanticMatch]:
    """Ce que ``name`` désigne quand on y met, ou qu'on y attend, ``value``. Un seul élément le
    désigne ; plusieurs sont une ambiguïté, que l'appelant refuse. Le texte entier l'emporte sur
    son début, un champ modifiable sur un champ en affichage."""
    state = value is ANY or checked_state(value) is not None
    families = [_boxes, _inputs] if state else [_inputs, _boxes]
    for exact in (True, False):
        for open_only in ((True,) if changeable_only else (True, False)):
            for family in families:
                found = family(elements, name, exact, open_only)
                if found:
                    return found
    return []


def named_fields(elements: Sequence[ScreenElement]) -> list[tuple[Optional[str], ScreenElement]]:
    """Les champs de l'écran, dans son ordre, avec leur nom ; ``None`` pour celui que rien ne
    désigne seul. Les cellules d'une table de dynpro et les mots de passe n'en font pas partie."""
    scale, labels = geometry_scale(elements), label_ids(elements)
    ahead = [element for element in elements if element.id in labels and element.text.strip()]
    between = {element.text.strip() for element in elements if element.id.endswith(_BETWEEN_BOUNDS)}
    found: list[tuple[Optional[str], ScreenElement]] = []
    for field in elements:
        if (field.type not in BOX_TYPES + INPUT_TYPES or field.type == "GuiPasswordField"
                or field.id in labels or "/tbl" in field.id):
            continue
        names = names_of(elements, field, labels, scale)
        if field.type in INPUT_TYPES:
            names.append(declared_name(elements, field))
            names += ["%s @ 1" % box.text.strip() for box in elements
                      if box.type in BOX_TYPES and field_after(elements, box) is field]
        names += ["%s @ %d" % (label.text.strip(), position) for label in ahead
                  if on_the_same_line(label, field) for position in range(2, _LAST_POSITION + 1)]
        # « to » n'est unique que sur un écran à un seul critère : un nom ne dépend pas des autres lignes.
        names.sort(key=lambda name: name in between)
        found.append((next((name for name in names if name and _designates(elements, name, field)), None),
                      field))
    return found


def why_not_designated(elements: Sequence[ScreenElement], name: str, value: Any = ANY,
                       changeable_only: bool = False) -> str:
    """Pourquoi ``name`` ne désigne pas un champ et un seul, et que faire : ses candidats, un champ
    protégé, ou les noms que l'écran donne."""
    found = designated(elements, name, value, changeable_only)
    if len(found) > 1:
        return ("ce libellé désigne %d champs (%s). « %s @ 2 » prend le deuxième de la ligne ; Read ... Fields donne "
                "le nom de chacun." % (len(found), ", ".join(match.element.id for match in found[:5]), name))
    if changeable_only and designated(elements, name, value):
        return "ce champ est protégé sur cet écran : rien n'a été saisi."
    names = [known for known, _field in named_fields(elements) if known]
    return "ce libellé n'est pas à l'écran. %s" % (
        "Champs de l'écran : %s%s." % (", ".join(names[:_MOST_NAMES]), ", ..." if len(names) > _MOST_NAMES else "")
        if names else "L'écran ne montre aucun champ avec un libellé.")


def _boxes(elements: Sequence[ScreenElement], name: str, exact: bool,
           open_only: bool) -> list[SemanticMatch]:
    """Les cases et boutons radio de ce nom. Celui qui porte son propre texte n'est désigné que par
    lui : un libellé placé au-dessus parle d'un autre champ."""
    return [match for match in resolve_semantic(elements, name, types=BOX_TYPES, exact=exact,
                                                changeable_only=open_only)
            if match.via in ("text", "tooltip", "intersection") or not match.element.text.strip()]


def _inputs(elements: Sequence[ScreenElement], name: str, exact: bool,
            open_only: bool) -> list[SemanticMatch]:
    """Les champs de saisie de ce nom. La valeur d'un champ ne le désigne jamais."""
    return [match for match in resolve_semantic(elements, name, types=INPUT_TYPES, exact=exact,
                                                changeable_only=open_only) if match.via != "text"]


def _designates(elements: Sequence[ScreenElement], name: str, field: ScreenElement) -> bool:
    return [match.element.id for match in designated(elements, name)] == [field.id]

