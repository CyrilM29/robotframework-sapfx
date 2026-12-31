"""Le titre d'un cadre SAP GUI comme libellé de son champ unique (privé).

Un dynpro pose parfois un champ seul dans un cadre titré (``GuiBox``), sans
libellé : la note d'une commande ``SEPM_SO`` se lit « Note » à l'écran et
n'avait aucun localisateur humain (backlog § 2.67). Mesuré le 2026-12-27 sur
quinze écrans d'A4H 1909, vingt cadres : le titre ne désigne un champ que si le
cadre ne contient RIEN d'autre. « Restrict Data Range » (SM30) a un seul champ
mais aussi trois boutons radio, « Job Step » (SM37) a un champ et son libellé :
leur titre nomme un groupe, pas un champ.

Mesuré aussi : une fenêtre réduite ou défilée rend toujours TOUS les contrôles
d'un cadre, géométrie complète. Un cadre à plusieurs champs ne passe donc pas
pour un cadre à champ unique parce qu'il est à moitié caché ; en revanche un
volet de la barre de statut peut y tomber par ses coordonnées, d'où la
restriction à la zone utilisateur de la même fenêtre.

Porte d'entrée publique : ``sapfx_common.semantic``. Module pur, typé, testé
hors SAP.
"""
from __future__ import annotations

from typing import Iterable, Optional, Sequence

from ._semantic_match import (
    _STRUCTURAL_TYPES,
    SemanticMatch,
    _dedupe_sorted,
    _target_filter,
    text_matches,
)
from .object_tree import ScreenElement

FRAME_TYPE = "GuiBox"
_FIELD_TYPES = frozenset({
    "GuiTextField", "GuiCTextField", "GuiPasswordField", "GuiComboBox"})


def _user_area(element_id: str) -> str:
    """Préfixe de la zone utilisateur qui porte ``element_id`` (``wnd[0]/usr/``),
    ou l'identifiant sans son dernier segment quand il n'en porte pas."""
    head, separator, _ = element_id.partition("/usr/")
    return head + separator if separator else element_id.rpartition("/")[0]


def _inside(frame: ScreenElement, element: ScreenElement) -> bool:
    if (frame.left is None or frame.top is None or frame.right is None
            or frame.bottom is None or element.left is None or element.top is None
            or element.right is None or element.bottom is None):
        return False
    return (element.left >= frame.left and element.top >= frame.top
            and element.right <= frame.right and element.bottom <= frame.bottom)


def single_field_frames(elements: Sequence[ScreenElement]
                        ) -> list[tuple[ScreenElement, ScreenElement]]:
    """Les couples ``(cadre, champ)`` des cadres titrés dont le SEUL contrôle est
    un champ. ``elements`` est l'écran entier : sur un extrait, un cadre à
    plusieurs contrôles pourrait n'en montrer qu'un."""
    pairs = []
    for frame in elements:
        if frame.type != FRAME_TYPE or not (frame.text or "").strip():
            continue
        area = _user_area(frame.id)
        controls = [el for el in elements
                    if el.type != FRAME_TYPE and el.type not in _STRUCTURAL_TYPES
                    and el.id.startswith(area) and _inside(frame, el)]
        if len(controls) == 1 and controls[0].type in _FIELD_TYPES:
            pairs.append((frame, controls[0]))
    return pairs


def frames_titled(elements: Iterable[ScreenElement], title: str,
                  exact: bool) -> list[ScreenElement]:
    """Les cadres dessinés dont le titre répond à ``title``."""
    return [el for el in elements
            if el.type == FRAME_TYPE and text_matches(el.text, title, exact)]


def inside_frame(elements: Iterable[ScreenElement],
                 frame: ScreenElement) -> list[ScreenElement]:
    """Ce que le cadre contient, cadres imbriqués compris : la portée de
    ``Cadre >> reste``."""
    area = _user_area(frame.id)
    return [el for el in elements
            if el.id != frame.id and el.id.startswith(area) and _inside(frame, el)]


def frame_titles_of(elements: Sequence[ScreenElement], element_id: str) -> list[str]:
    """Les titres de cadre qui désignent ce champ, pour nommer l'élément."""
    return [(frame.text or "").strip() for frame, field in single_field_frames(elements)
            if field.id == element_id]


def by_frame_title(elements: Sequence[ScreenElement],
                   frames: Iterable[tuple[ScreenElement, ScreenElement]],
                   title: str, types: Optional[Sequence[str]], exact: bool,
                   changeable_only: bool) -> list[SemanticMatch]:
    """Les champs désignés par le titre de leur cadre, parmi ``elements``
    (l'univers de résolution, réduit par un ``>>``) et selon les mêmes filtres
    de cible que les autres étapes."""
    targets = {el.id for el in _target_filter(elements, types, changeable_only)}
    return _dedupe_sorted(
        SemanticMatch(field, "frame-title", frame) for frame, field in frames
        if field.id in targets and text_matches(frame.text, title, exact))
