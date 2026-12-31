"""Aplatissement de l'arbre d'objets retourné par ``GuiSession.GetObjectTree``.

L'API SAP GUI Scripting expose ``GetObjectTree(rootId, properties)`` (SAP GUI
récents ; absent des versions anciennes) : **un seul appel COM** retourne tout
le sous-arbre en JSON avec les propriétés demandées, là où la marche COM
classique coûte un aller-retour par nœud : sur un écran riche, c'est l'écart
entre 1 et plusieurs centaines d'appels inter-process. Usage observé chez
RoboSAPiens (imbus, Apache-2.0), qui s'en sert pour ses localisateurs par
libellé ; on en fait ici le chemin rapide de la perception ECC (avec repli
automatique sur la marche COM quand l'API manque).

Le JSON a la forme ``{"properties": {...}, "children": [...]}`` récursive,
parfois coiffée d'un nœud enveloppe sans propriétés. Les valeurs numériques
peuvent arriver en chaînes (c'est le cas observé côté RoboSAPiens, qui active
``AllowReadingFromString``) et ``Changeable`` en ``"true"``/``"false"`` : tout
est normalisé ici. Module pur (json/dataclasses), typé, testé hors SAP.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Iterator, Optional, Union

# Propriétés demandées à GetObjectTree pour la perception : identité, texte,
# éditabilité et géométrie (ScreenLeft/ScreenTop = coordonnées absolues écran,
# comparables entre nœuds de parents différents ; Left/Top en secours).
# IsLeftLabel et IsOField disent si un champ texte verrouillé écrit un texte
# statique ou montre une valeur (:func:`label_role`), LeftLabel donne le libellé
# que SAP attache à un champ ; vides hors d'un champ. Une propriété inconnue d'une
# version de SAP GUI est simplement absente de la réponse (mesuré le 2026-12-29).
OBJECT_TREE_PROPERTIES: tuple[str, ...] = (
    "Id", "Type", "SubType", "Text", "Tooltip", "Changeable",
    "ScreenLeft", "ScreenTop", "Left", "Top", "Width", "Height",
    "IsLeftLabel", "IsOField", "LeftLabel",
)

# Sous-types de GuiShell relevés live (SAP GUI 8.00, A4H 1909, 2026-09-07) :
# la perception les affiche en `GuiShell/<SubType>`, faute de quoi un arbre,
# une grille, un éditeur et un calendrier sont indiscernables (tous
# `GuiShell` avec un ProgID en guise de texte).
SHELL_SUBTYPES_SEEN: tuple[str, ...] = (
    "Tree", "GridView", "AbapEditor", "TextEdit", "Calendar", "Picture",
    "HTMLViewer", "Toolbar", "Splitter",
)


# Les sous-types de GuiShell qui sont des FEUILLES : un contrôle à lire par son
# propre keyword, sous lequel il n'y a rien à descendre. Tout autre sous-type
# (``Splitter`` d'un GuiSplitterShell, un sous-type inconnu) est un CONTENEUR
# possible, que les résolveurs de grille et d'arbre traversent (mesuré le
# 2026-09-08 : refuser un ``Splitter`` cassait la lecture de la grille SE16 de
# la release 758, enveloppée dans un splitter).
LEAF_SHELL_SUBTYPES = frozenset({
    "GridView", "Tree", "Calendar", "AbapEditor", "TextEdit", "HTMLViewer", "Picture",
})


@dataclass(frozen=True)
class ScreenElement:
    """Un contrôle de l'écran, normalisé (id, type, texte, géométrie).

    ``left``/``top`` sont les coordonnées écran absolues quand disponibles
    (``ScreenLeft``/``ScreenTop``), sinon les relatives (``Left``/``Top``) ;
    ``None`` pour un nœud non visuel. C'est la monnaie d'échange entre la
    perception, le healing et le moteur de localisateurs par libellé.
    """
    id: str
    type: str = ""
    text: str = ""
    tooltip: str = ""
    changeable: bool = False
    left: Optional[int] = None
    top: Optional[int] = None
    width: Optional[int] = None
    height: Optional[int] = None
    # Sous-type d'un GuiShell (Tree, GridView, AbapEditor, Calendar...) ;
    # vide pour tout autre contrôle.
    subtype: str = ""
    # Ce que SAP dit d'un champ texte verrouillé (:func:`label_role`).
    names_a_field: Optional[bool] = None
    # Identifiant du libellé que SAP attache à ce champ ; vide s'il n'en dit rien.
    left_label: str = ""

    @property
    def display_type(self) -> str:
        """Le type tel que la perception l'affiche : ``GuiShell/Tree`` pour
        un shell dont le sous-type est connu, le type nu sinon. C'est la
        colonne « type » de la signature ; ``type`` reste ``GuiShell`` pour
        tous les consommateurs qui raisonnent par type."""
        if self.subtype:
            return "%s/%s" % (self.type, self.subtype)
        return self.type

    @property
    def right(self) -> Optional[int]:
        if self.left is None or self.width is None:
            return None
        return self.left + self.width

    @property
    def bottom(self) -> Optional[int]:
        if self.top is None or self.height is None:
            return None
        return self.top + self.height


def _get(props: dict, name: str) -> Any:
    """Valeur d'une propriété, insensible à la casse des clés JSON."""
    if name in props:
        return props[name]
    lowered = name.lower()
    for key, value in props.items():
        if isinstance(key, str) and key.lower() == lowered:
            return value
    return None


def _as_int(value: Any) -> Optional[int]:
    """Entier depuis int/float/chaîne numérique ; ``None`` sinon (jamais d'erreur)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        try:
            return int(float(text))
        except ValueError:
            return None
    return None


def _as_bool(value: Any) -> bool:
    # "true" COM strict : sémantique distincte du _as_bool RF de
    # SapApiLibrary (_TRUTHY) ; ne pas fusionner.
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return False


def label_role(element_type: str, changeable: bool, is_left_label: Any,
               is_o_field: Any, left_label: Any = None) -> Optional[bool]:
    """Un ``GuiTextField`` verrouillé écrit-il un texte statique (« From »,
    ``True``) ou montre-t-il la valeur d'un champ (``False``) ? ``None`` quand SAP
    ne le dit pas : un champ de sortie sans libellé et qui n'est celui d'aucun autre
    (« 43 Runtime Errors »), ou des propriétés illisibles.

    Relevé sur 22 écrans d'a4h (SAP GUI 8.00, 2026-12-29) : ``IsLeftLabel`` est vrai
    pour les 52 textes statiques et pour aucune valeur ; ``IsOField`` est faux pour les
    24 champs affichés et pour aucun texte ; un champ de sortie auquel SAP attache un
    libellé (``LeftLabel``) montre une description, donc une valeur."""
    if element_type != "GuiTextField" or changeable:
        return None
    if _as_bool(is_left_label):
        return True
    if left_label:
        return False
    return False if is_o_field not in (None, "") and not _as_bool(is_o_field) else None


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def _element_from(props: dict) -> Optional[ScreenElement]:
    element_id = _as_text(_get(props, "Id")).strip()
    if not element_id:
        return None
    element_type = _as_text(_get(props, "Type")).strip()
    changeable = _as_bool(_get(props, "Changeable"))
    return ScreenElement(
        id=element_id,
        type=element_type,
        text=_as_text(_get(props, "Text")),
        tooltip=_as_text(_get(props, "Tooltip")),
        changeable=changeable,
        left=_as_int(_get(props, "ScreenLeft")) if _get(props, "ScreenLeft") is not None
        else _as_int(_get(props, "Left")),
        top=_as_int(_get(props, "ScreenTop")) if _get(props, "ScreenTop") is not None
        else _as_int(_get(props, "Top")),
        width=_as_int(_get(props, "Width")),
        height=_as_int(_get(props, "Height")),
        subtype=_as_text(_get(props, "SubType")).strip(),
        names_a_field=label_role(element_type, changeable,
                                 _get(props, "IsLeftLabel"), _get(props, "IsOField"),
                                 _get(props, "LeftLabel")),
        left_label=_as_text(_get(props, "LeftLabel")).strip(),
    )


def _iter_nodes(node: Any) -> Iterator[ScreenElement]:
    """Parcourt récursivement un nœud ``{"properties": ..., "children": [...]}``.

    Tolérant aux variantes : propriétés portées directement par le nœud (pas de
    clé ``properties``), nœud enveloppe sans ``Id`` (simplement traversé),
    entrée non-dict dans ``children`` (ignorée)."""
    if not isinstance(node, dict):
        return
    props = node.get("properties")
    if not isinstance(props, dict):
        props = {k: v for k, v in node.items() if k != "children"}
    element = _element_from(props)
    if element is not None:
        yield element
    children = node.get("children")
    if isinstance(children, list):
        for child in children:
            yield from _iter_nodes(child)


def flatten_object_tree(payload: Union[str, dict]) -> list[ScreenElement]:
    """Aplati le JSON de ``GetObjectTree`` en liste de :class:`ScreenElement`
    (parcours en profondeur, ordre du document, le même que la marche COM).

    ``payload`` : la chaîne JSON brute retournée par l'API, ou le dict déjà
    parsé. Lève ``ValueError`` si la chaîne n'est pas du JSON exploitable :
    l'appelant y voit le signal de replier sur la marche COM."""
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ValueError("GetObjectTree did not return parseable JSON: %s" % exc)
    if not isinstance(payload, dict):
        raise ValueError("GetObjectTree returned %s, expected a JSON object"
                         % type(payload).__name__)
    return list(_iter_nodes(payload))
