"""Libellé ou valeur : ce que SAP dit d'un champ verrouillé, sinon sa place (privé).

Un dynpro écrit ses textes statiques dans des ``GuiTextField`` non modifiables, et
montre de la même façon la valeur d'un champ verrouillé (écran en affichage,
champ en attente d'un choix). SAP les distingue la plupart du temps
(``ScreenElement.names_a_field``), et sa parole l'emporte. Quand il ne dit rien (un
champ de sortie qui n'est le libellé d'aucun autre, une propriété illisible), la
place sur la ligne tranche. :func:`label_ids` rend les libellés d'un écran ; tout
autre champ montre une valeur, qui ne désigne rien et n'ouvre aucune portée.

À la place, un texte verrouillé est tenu pour une VALEUR quand un libellé le précède, quand il
suit un champ sans rien nommer lui-même (la description d'un code), quand il est
aligné sous un champ, ou seul dans un cadre titré. Il reste un LIBELLÉ s'il ouvre
sa ligne, s'il suit une case ou un bouton (« From »), ou si un champ à remplir le
suit (« to »). Dans le doute, il reste un libellé.

Porte d'entrée publique : ``sapfx_common.semantic``. Module pur, typé, testé hors
SAP.
"""
from __future__ import annotations

import re
from typing import Optional, Sequence

from ._semantic_frames import single_field_frames
from ._semantic_match import (
    _VALUE_TYPES,
    ALIGN_TOLERANCE,
    MAX_ROW_GAP,
    MAX_VERTICAL_GAP,
    SemanticMatch,
    _dedupe_sorted,
    _target_filter,
    geometry_scale,
    is_label,
    scaled,
    text_matches,
)
from .object_tree import ScreenElement

# Ce qui occupe une place sur une ligne. Un cadre, un conteneur, un tableau
# recouvrent leurs contrôles et ne sont le voisin de personne.
_ROW_TYPES = _VALUE_TYPES | {"GuiLabel", "GuiCheckBox", "GuiRadioButton", "GuiButton"}
_CELL_ID = re.compile(r"\[\d+,\d+\]$")

_Row = list[ScreenElement]


def _rows(elements: Sequence[ScreenElement], tolerance: int) -> list[_Row]:
    """Les lignes de l'écran, de haut en bas, chacune de gauche à droite. Un
    ``GuiLabel`` vide (icône, espacement) n'y figure pas."""
    placed = sorted(
        (el for el in elements
         if el.type in _ROW_TYPES and el.left is not None and el.top is not None
         and el.right is not None and el.bottom is not None
         and (el.type != "GuiLabel" or el.text.strip())),
        key=lambda el: el.top or 0)
    rows: list[_Row] = []
    for element in placed:
        if rows and (element.top or 0) - (rows[-1][0].top or 0) <= tolerance:
            rows[-1].append(element)
        else:
            rows.append([element])
    for row in rows:
        row.sort(key=lambda el: (el.left or 0, el.id))
    return rows


class _Placement:
    """Les voisins utiles d'un élément, aux tolérances de l'écran."""

    def __init__(self, elements: Sequence[ScreenElement]) -> None:
        scale = geometry_scale(elements)
        self.align = scaled(ALIGN_TOLERANCE, scale)
        self.reach = scaled(MAX_ROW_GAP, scale)
        self.drop = scaled(MAX_VERTICAL_GAP, scale)
        self.rows = _rows(elements, self.align)

    def beside(self, row: _Row, index: int, step: int) -> Optional[ScreenElement]:
        """Le voisin de gauche (``step=-1``) ou de droite, à portée de la ligne."""
        if not 0 <= index + step < len(row):
            return None
        left, right = sorted((index, index + step))
        gap = (row[right].left or 0) - (row[left].right or 0)
        return row[index + step] if gap <= self.reach else None

    def aligned(self, row_index: int, element: ScreenElement,
                step: int) -> Optional[tuple[_Row, int]]:
        """Le contrôle aligné à gauche juste au-dessus (``step=-1``) ou juste
        dessous, avec sa ligne et son rang."""
        at = row_index + step
        while 0 <= at < len(self.rows):
            for index, other in enumerate(self.rows[at]):
                upper, lower = (other, element) if step < 0 else (element, other)
                gap = (lower.top or 0) - (upper.bottom or 0)
                if (abs((other.left or 0) - (element.left or 0)) <= self.align
                        and -self.align <= gap <= self.drop):
                    return self.rows[at], index
            if abs((self.rows[at][0].top or 0) - (element.top or 0)) > (
                    self.drop + 2 * (element.height or 0)):
                return None
            at += step
        return None


def _is_field(element: Optional[ScreenElement]) -> bool:
    """Un champ, à coup sûr : modifiable, ou d'un type qui n'écrit jamais de texte
    statique, ou vide."""
    return (element is not None and element.type in _VALUE_TYPES
            and (not is_label(element) or not element.text.strip()))


def _is_open(element: Optional[ScreenElement]) -> bool:
    return element is not None and element.type in _VALUE_TYPES and element.changeable


def label_ids(elements: Sequence[ScreenElement]) -> frozenset[str]:
    """Les identifiants des éléments dont le texte est un LIBELLÉ. ``elements`` est
    l'écran entier : sur un extrait, une valeur coupée de son libellé passerait
    pour un libellé. Un texte sans géométrie, que rien ne situe, en reste un."""
    place = _Placement(elements)
    placed = {el.id for row in place.rows for el in row}
    labels = {el.id for el in elements
              if is_label(el) and (el.type == "GuiLabel" or el.id not in placed)}
    framed = {field.id for _, field in single_field_frames(elements)}
    spoken = any(el.names_a_field is not None for el in elements)
    for row_index, row in enumerate(place.rows):
        behind_label = False   # derrière un GuiLabel, le dynpro n'écrit plus de libellé en champ
        for index, element in enumerate(row):
            before = place.beside(row, index, -1)
            if before is None or before.type not in _VALUE_TYPES | {"GuiLabel"}:
                behind_label = False
            if element.type == "GuiLabel":
                behind_label = True
            elif is_label(element) and element.text.strip() and (
                    element.names_a_field or element.id not in framed and _names_something(
                        place, row_index, index, before, behind_label, labels, spoken)):
                labels.add(element.id)
    return frozenset(labels)


def _names_something(place: _Placement, row_index: int, index: int,
                     before: Optional[ScreenElement], behind_label: bool,
                     labels: set[str], spoken: bool) -> bool:
    """Le texte verrouillé de rang ``index`` est-il un libellé ? ``labels`` porte
    déjà le verdict de ce qui est au-dessus et à sa gauche. ``spoken`` : SAP dit les
    libellés de cet écran, et n'a rien dit de ce texte ; derrière une valeur, il en est
    donc la description (« Werk Hamburg » après le code 1000)."""
    row = place.rows[row_index]
    element = row[index]
    after = place.beside(row, index, 1)
    in_table = _CELL_ID.search(element.id) is not None
    if before is None:
        above = None if in_table else place.aligned(row_index, element, -1)
        if above is None or not _shows_a_value(above[0][above[1]], labels):
            return True
    elif before.type not in _VALUE_TYPES | {"GuiLabel"}:
        return True
    elif spoken and before.id not in labels:
        return False
    if _is_open(after) or _heads_a_column(place, row_index, element):
        return True
    if before is None or behind_label or in_table:
        return False
    if before.id in labels:
        return _is_field(after)
    return after is not None and after.type in _VALUE_TYPES


def attached_fields(elements: Sequence[ScreenElement], labels: frozenset[str], text: str,
                    types: Optional[Sequence[str]], exact: bool) -> dict[str, SemanticMatch]:
    """``{libellé: champ}`` : le champ que SAP lui-même attache à chaque libellé de ce
    texte (``LeftLabel``), modifiable ou non, le premier à sa droite quand plusieurs le
    partagent (« Changed By » nomme l'auteur, la date et l'heure). Un bouton que SAP lui
    attache aussi (« Title » de SU01D) ne compte que s'il est seul. Un champ verrouillé et
    vide s'efface devant un champ à remplir du même libellé : c'est la place de l'icône
    d'option d'un critère de sélection (``OPTI_PUSH``), que SAP rend dès qu'il exclut ou
    compare. Le libellé peut être une case ou un bouton radio (« Database table » de SE11),
    que la place seule ne tient pas pour un libellé."""
    anchors = {el.id: el for el in elements if el.id and text_matches(el.text, text, exact)}
    attached: dict[str, list[ScreenElement]] = {}
    for field in _target_filter(elements, types):
        if field.left_label in anchors and field.id not in labels:
            attached.setdefault(field.left_label, []).append(field)
    first = {}
    for label, targets in attached.items():
        fields = [field for field in targets if field.type != "GuiButton"] or targets
        to_fill = any(field.changeable for field in fields)
        first[label] = min((field for field in fields
                            if field.changeable or field.text.strip() or not to_fill),
                           key=lambda field: field.left or 0)
    return {label: SemanticMatch(field, "sap-label", anchors[label],
                                 abs((field.left or 0) - (anchors[label].right or 0)))
            for label, field in first.items()}


def as_sap_says(found: Sequence[SemanticMatch], said: dict[str, SemanticMatch],
                changeable_only: bool) -> list[SemanticMatch]:
    """Ce que la place a trouvé, corrigé par la parole de SAP : le champ qu'il attache à un
    libellé l'emporte sur le voisin. Verrouillé alors qu'on veut saisir, il ne laisse pas la
    main au champ du dessous, où l'on écrirait. Entre plusieurs réponses, la seule qu'il
    confirme l'emporte."""
    kept = []
    placed = {match.element.id for match in found}
    for match in found:
        own = said.get(match.anchor.id) if match.anchor else None
        if own is None or own.element.id == match.element.id:
            kept.append(match)
        elif own.element.id not in placed and (own.element.changeable or not changeable_only):
            kept.append(own)
    kept = _dedupe_sorted(kept)
    confirmed = {match.element.id for match in said.values()}
    sure = [match for match in kept if match.element.id in confirmed]
    return sure if len(kept) > 1 and len(sure) == 1 else kept


def _shows_a_value(element: ScreenElement, labels: set[str]) -> bool:
    return element.type in _VALUE_TYPES and element.id not in labels


def _heads_a_column(place: _Placement, row_index: int, element: ScreenElement) -> bool:
    """Un champ à remplir est aligné juste dessous, et rien sur sa ligne ne le
    nomme : le texte est un titre de colonne."""
    below = place.aligned(row_index, element, 1)
    if below is None or not _is_open(below[0][below[1]]):
        return False
    row, index = below
    before = place.beside(row, index, -1)
    return before is None or not is_label(before) or not before.text.strip()
