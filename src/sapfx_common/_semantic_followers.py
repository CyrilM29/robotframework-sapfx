"""Deux noms qu'un écran SAP donne sans libellé ordinaire (privé, derniers recours du résolveur).

* ``Variant`` : le champ qui suit une case ou un bouton radio de ce texte, sans rien entre les deux
  (``Variant @ 1`` le désigne aussi, quand le texte seul doit rester à la case) ;
* ``From Date`` : le libellé puis l'icône que SAP déclare devant le champ, l'icône par son infobulle.
  Deux champs se disent « From » dans SM37, la date et l'heure : « From Date » n'en désigne qu'un.

Module pur, typé, testé hors SAP.
"""
from __future__ import annotations

from typing import Optional, Sequence

from ._semantic_match import SemanticMatch, _dedupe_sorted, text_matches
from .object_tree import ScreenElement

BOX_TYPES = ("GuiCheckBox", "GuiRadioButton")
INPUT_TYPES = ("GuiTextField", "GuiCTextField", "GuiPasswordField", "GuiComboBox")
# Ce qui, sur une ligne, sépare une case du champ qui la suit.
_ON_A_LINE = BOX_TYPES + INPUT_TYPES + ("GuiLabel", "GuiButton")
_MOST_ICONS = 3


def by_follower(elements: Sequence[ScreenElement], name: str, types: Optional[Sequence[str]],
                exact: bool, changeable_only: bool) -> list[SemanticMatch]:
    """Le champ qui suit la case de ce nom, ou celui que SAP fait précéder de ces mots."""
    accepted = [field for field in elements if field.type in INPUT_TYPES
                and (types is None or field.type in types)
                and (field.changeable or not changeable_only)]
    after = [(field_after(elements, box), box) for box in elements
             if box.type in BOX_TYPES and text_matches(box.text, name, exact)]
    found = [SemanticMatch(field, "right-of-label", box) for field, box in after
             if field is not None and any(field is one for one in accepted)]
    return _dedupe_sorted(found or [SemanticMatch(field, "sap-label") for field in accepted
                                    if text_matches(declared_name(elements, field), name, exact=True)])


def field_after(elements: Sequence[ScreenElement], box: ScreenElement) -> Optional[ScreenElement]:
    """Le champ de saisie qui suit la case sur sa ligne, sans rien entre les deux."""
    following = [element for element in elements
                 if element.type in _ON_A_LINE and on_the_same_line(box, element)]
    nearest = min(following, key=lambda element: element.left or 0, default=None)
    return nearest if nearest is not None and nearest.type in INPUT_TYPES else None


def declared_name(elements: Sequence[ScreenElement], field: ScreenElement) -> str:
    """« From » puis l'icône « Date » donnent ``From Date``. Vide quand le libellé se suffit."""
    by_id = {element.id: element for element in elements}
    icons: list[str] = []
    label = by_id.get(field.left_label)
    while label is not None and label.type == "GuiLabel" and len(icons) <= _MOST_ICONS:
        if label.text.strip():
            return " ".join([label.text.strip()] + icons) if icons else ""
        icons.insert(0, (label.tooltip or "").strip())
        label = by_id.get(label.left_label)
    return ""


def on_the_same_line(before: ScreenElement, after: ScreenElement) -> bool:
    """``after`` commence-t-il à droite de ``before``, sur la même ligne ?"""
    if before.top is None or before.left is None or after.top is None or after.left is None:
        return False
    return before.left < after.left and abs(before.top - after.top) < (after.height or 0)
