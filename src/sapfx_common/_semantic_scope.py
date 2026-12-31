"""L'opérateur de portée ``ancre >> reste`` des localisateurs humains (privé).

L'ancre est un libellé, ou le texte d'une case ou d'un bouton radio, dont on prend
le voisinage ; ou le titre d'un cadre dessiné (``GuiBox``), dont on prend
l'intérieur. Elle doit être unique : une ancre absente ou ambiguë ne donne aucune
réponse, et :func:`scope_hint` dit pourquoi. Porte d'entrée publique : ``sapfx_common.semantic``. Module pur, typé,
testé hors SAP.
"""
from __future__ import annotations

from typing import Optional, Sequence

from ._semantic_frames import FRAME_TYPE, frames_titled, inside_frame
from ._semantic_labels import label_ids
from ._semantic_match import (
    _SCOPE_SEPARATOR,
    SCOPE_RADIUS,
    SemanticMatch,
    _labels_named,
    _neighborhood_of,
    geometry_scale,
    scaled,
    text_matches,
)
from .object_tree import ScreenElement


# Une ligne s'ouvre souvent par une case ou un bouton radio, dont le texte propre
# tient lieu de libellé pour les champs qui suivent (« User Not Valid », « From »).
_CHOICE_TYPES = frozenset({"GuiCheckBox", "GuiRadioButton"})


def scope_anchors(elements: Sequence[ScreenElement], labels: frozenset[str], text: str,
                  exact: bool) -> list[ScreenElement]:
    """Les ancres de ``ancre >> reste`` : les libellés de ce texte, à défaut les
    cases et boutons radio, à défaut les cadres de ce titre. Le texte ENTIER d'une
    case ou d'un cadre passe devant un libellé qui ne fait que commencer pareil : le
    cadre « Business Partner » contient le libellé « Business Partner ID »."""
    named = _labels_named(elements, labels, text, exact)
    choices = [el for el in elements
               if el.type in _CHOICE_TYPES and text_matches(el.text, text, exact)]
    for candidates in (named, choices):
        if any(text_matches(el.text, text, exact=True) for el in candidates):
            return candidates
    return (frames_titled(elements, text, exact=True) or named or choices
            or frames_titled(elements, text, exact))


def scope_of(elements: Sequence[ScreenElement], anchor: ScreenElement,
             radius: int) -> list[ScreenElement]:
    """L'univers de ``ancre >> reste`` : l'intérieur du cadre, ou le voisinage du
    libellé."""
    if anchor.type == FRAME_TYPE:
        return inside_frame(elements, anchor)
    return _neighborhood_of(elements, anchor, radius)


def on_the_line_of(matches: list[SemanticMatch], anchor: ScreenElement,
                   align_tolerance: int) -> list[SemanticMatch]:
    """Entre plusieurs réponses proches d'un libellé, celle de SA ligne quand il
    n'y en a qu'une : deux lignes « From ... To » de même forme ne se distinguent
    que par le libellé qui les ouvre."""
    same_line = [m for m in matches
                 if anchor.type != FRAME_TYPE and m.element.top is not None
                 and anchor.top is not None
                 and abs(m.element.top - anchor.top) <= align_tolerance]
    return same_line if len(same_line) == 1 else matches


def scope_hint(elements: Sequence[ScreenElement], locator: str,
               exact: bool = False,
               scope_radius: Optional[int] = None) -> Optional[str]:
    """Diagnostic d'un échec de l'opérateur de portée ``ancre >> reste`` ;
    ``None`` si ``locator`` n'utilise pas ``>>``.

    Pur, sans effet de bord : l'appelant (keyword, plugin rf-mcp) l'ajoute à son
    message d'échec pour une erreur **auto-corrigible** ; la politique du module
    (ne jamais deviner) n'a de valeur que si l'échec dit quoi corriger : ancre
    absente, ancre ambiguë, ou voisinage trop étroit (rayon à élargir)."""
    locator = (locator or "").strip()
    if _SCOPE_SEPARATOR not in locator:
        return None
    anchor_text, rest = (part.strip() for part in locator.split(_SCOPE_SEPARATOR, 1))
    radius = scaled(scope_radius if scope_radius is not None else SCOPE_RADIUS,
                    geometry_scale(elements))
    anchors = scope_anchors(elements, label_ids(elements), anchor_text, exact)
    if not anchors:
        return ("l'ancre de portée '%s' ne correspond à aucun libellé visible, ni au texte "
                "d'une case ou d'un bouton radio, ni au titre d'un cadre" % anchor_text)
    in_frame = anchors[0].type == FRAME_TYPE
    if len(anchors) > 1:
        return ("l'ancre de portée '%s' est ambiguë (%d %s à l'écran : %s) : une ancre "
                "de '>>' doit être unique"
                % (anchor_text, len(anchors),
                   "cadres" if in_frame else "cases ou boutons radio"
                   if anchors[0].type in _CHOICE_TYPES else "libellés",
                   ", ".join(el.id for el in anchors)))
    if in_frame:
        return ("aucun match pour '%s' dans le cadre '%s' (%d éléments)"
                % (rest, (anchors[0].text or "").strip(),
                   len(inside_frame(elements, anchors[0]))))
    if anchors[0].left is None or anchors[0].top is None:
        return ("l'ancre de portée '%s' est unique mais sans géométrie : "
                "impossible de délimiter son voisinage" % anchor_text)
    neighborhood = _neighborhood_of(elements, anchors[0], radius)
    if not neighborhood:
        return ("l'ancre de portée '%s' est unique mais son voisinage est vide "
                "dans un rayon de %d px : élargir via scope_radius"
                % (anchor_text, radius))
    return ("aucun match pour '%s' dans le voisinage de '%s' (%d éléments, "
            "rayon %d px) : élargir scope_radius si la cible est plus loin"
            % (rest, anchor_text, len(neighborhood), radius))
