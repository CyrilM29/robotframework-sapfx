"""Ce qu'un contrôle SAP GUI offre : les entrées d'un menu contextuel, les boutons d'une barre
d'outils. Lu avant le geste, et cité par l'échec quand ce qu'on demande n'y est pas."""
from typing import Any

from pythoncom import com_error


def context_menu_entries(menu: Any, max_level: int = 3) -> list[dict[str, Any]]:
    """Les entrées ``{code, text, level}`` d'un menu contextuel SAP GUI
    (``GuiContextMenu``), sous-menus compris jusqu'au niveau ``max_level`` : le
    code fonction est la donnée stable, le texte est localisé. Partagé par le
    menu contextuel d'une grille et le menu d'un bouton de sa barre."""
    items: list[dict[str, Any]] = []

    def walk(node: Any, level: int) -> None:
        children = node.Children
        for index in range(children.Count):
            child = children.Item(index)
            code = str(getattr(child, "Name", "") or "").strip()
            text = str(getattr(child, "Text", "") or "").strip()
            if code or text:
                items.append({"code": code, "text": text, "level": level})
            try:
                if child.Children.Count and level < max_level:
                    walk(child, level + 1)
            except (AttributeError, com_error):
                pass
    walk(menu, 0)
    return items


def _read(control: Any, method: str, position: int, default: Any = "") -> Any:
    """Une propriété d'un bouton lue par position, best-effort : une méthode
    absente d'une version de SAP GUI rend ``default``, jamais une exception."""
    try:
        return getattr(control, method)(position)
    except (AttributeError, com_error):
        return default


def describe_toolbar_buttons(toolbar: Any) -> list[dict[str, Any]]:
    """Les boutons d'un ``GuiToolbarControl`` dans l'ordre de la barre :
    ``{position, id, text, tooltip, type, enabled}``. Un séparateur est rendu
    (type ``Separator``, sans id) pour que les positions restent celles de
    SAP GUI ; ``enabled`` vaut ``None`` quand la version ne l'expose pas."""
    count = int(toolbar.ButtonCount)
    buttons = []
    for position in range(count):
        enabled = _read(toolbar, "GetButtonEnabled", position, None)
        buttons.append({
            "position": position,
            "id": str(_read(toolbar, "GetButtonId", position) or "").strip(),
            "text": str(_read(toolbar, "GetButtonText", position) or "").strip(),
            "tooltip": str(_read(toolbar, "GetButtonTooltip", position) or "").strip(),
            "type": str(_read(toolbar, "GetButtonType", position) or "").strip(),
            "enabled": None if enabled is None else bool(enabled),
        })
    return buttons


def format_toolbar_buttons(buttons: list[dict[str, Any]]) -> str:
    """L'inventaire lisible d'une barre, pour un message d'échec."""
    shown = ["%s (%s, %s%s)" % (b["id"], b["tooltip"] or b["text"] or "?", b["type"],
                                "" if b["enabled"] is not False else ", inactif")
             for b in buttons if b["id"]]
    return ", ".join(shown) or "aucun bouton"
