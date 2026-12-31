"""Un écran SAP rendu par le *WebGUI*, ramené aux éléments que SAP GUI donnerait (logique pure).

La page publie pour chaque élément son SID, son type SAP GUI, sa place et le libellé que SAP lui
attache : assez pour que ``_semantic_fields`` désigne un champ par son libellé avec les MÊMES noms
que sur SAP GUI (``From Date``, ``CARRID @ 2``). Relevé en direct le 2026-12-30 sur onze écrans d'un
système S/4HANA 1909.

Ce que la page dit autrement que SAP GUI :

* un texte statique y est toujours un ``GuiLabel`` : un champ texte montre donc une valeur ;
* un champ nomme son libellé par l'identifiant de la page (``labels``), et une icône placée entre
  les deux nomme le libellé qui la précède, puis elle-même ;
* l'infobulle d'un champ y est sa description dans le dictionnaire, que SAP GUI ne rend pas comme
  infobulle : elle ne nomme un champ que quand SAP ne lui attache aucun libellé.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from ._semantic_followers import INPUT_TYPES
from .object_tree import ScreenElement


@dataclass(frozen=True)
class WebguiElement(ScreenElement):
    """Un élément de l'écran, et ce que la page dit de plus que SAP GUI."""
    checked: bool = False
    #: Longueur du champ dans SAP ; 0 quand la page ne la donne pas.
    max_length: int = 0
    #: Identifiant de la liste d'une liste déroulante, et clé de son entrée choisie.
    list_id: str = ""
    key: str = ""


def screen_elements(raw: Iterable[Mapping[str, Any]]) -> list[WebguiElement]:
    """Les éléments relevés par la page, dans l'ordre de l'écran."""
    rows = [dict(one) for one in raw]
    sid_of = {one["id"]: one["sid"] for one in rows if one.get("id")}
    return [_element(one, sid_of) for one in rows]


def _element(one: Mapping[str, Any], sid_of: Mapping[str, str]) -> WebguiElement:
    ahead = [sid_of[label] for label in one.get("labels") or ()
             if label != one.get("id") and label in sid_of]
    kind = str(one["type"])
    return WebguiElement(
        id=str(one["sid"]), type=kind, text=str(one.get("text") or ""),
        tooltip="" if ahead and kind in INPUT_TYPES else str(one.get("tooltip") or ""),
        changeable=bool(one.get("changeable")),
        left=one.get("left"), top=one.get("top"), width=one.get("width"), height=one.get("height"),
        names_a_field=False if kind == "GuiTextField" and not one.get("changeable") else None,
        left_label=ahead[0] if ahead else "", checked=bool(one.get("checked")),
        max_length=int(one.get("max_length") or 0), list_id=str(one.get("list") or ""),
        key=str(one.get("key") or ""))
