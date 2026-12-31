"""Mixin *barre de menus* : lister les entrées et en sélectionner une par
chemin (textes ou positions).

Un ``GuiMenu`` se sélectionne par ``Select()`` (ce que `Click Element` fait
déjà quand on connaît l'id positionnel ``wnd[0]/mbar/menu[4]/menu[11]``) ;
ce qui manquait est la résolution d'un CHEMIN lisible (``System > Status``)
ou de positions (``4 > 11``) vers cet id, avec l'ambiguïté remontée. Relevé
live le 2026-09-07 : « System > Status » ouvre le modal « System: Status ».
Le chemin de textes est une facilité de LISIBILITÉ tolérée dans un page
object (les textes sont localisés, convention 3) ; les positions sont
stables par transaction. Logique pure dans ``sapfx_common.menu_path``.
"""
from typing import TYPE_CHECKING, Any

from sapfx_common.menu_path import (
    describe_menu,
    menu_items_from_elements,
    resolve_menu_path,
)
from sapfx_common.gui_element_id import GuiElementIdInput


class MenuKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Suppose ``self.session`` connectée."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        def _screen_elements(self, *args: Any, **kwargs: Any) -> Any: ...
        def click_element(self, *args: Any, **kwargs: Any) -> Any: ...
        def wait_until_busy_done(self, *args: Any, **kwargs: Any) -> Any: ...

    def list_menu_items(self, window: GuiElementIdInput = "wnd[0]"):
        """Liste toutes les entrées de la barre de menus, sous-menus compris.

        Sert à trouver le chemin à donner à `Select Menu Item`, par les textes ou par les positions.
        Aucun menu n'est ouvert : la lecture ne change rien à l'écran.

        Arguments :
        - ``window`` : la fenêtre qui porte les menus, ``wnd[0]`` par défaut, la principale.

        Rend une liste de dictionnaires, un par entrée, avec les clés :
        - ``id`` : l'identifiant de l'entrée ;
        - ``text`` : son texte, traduit ;
        - ``positions`` : sa place à chaque niveau, comptée à partir de 0 ;
        - ``path`` : ces places sous la forme ``4 > 11``, à donner telle quelle à `Select Menu
          Item`.

        Échoue quand une fenêtre modale recouvre la fenêtre principale, dont SAP cache alors les
        menus : la refermer d'abord avec `Dismiss Modal Window`. Une liste vide veut donc dire que
        l'écran n'a pas de menu.

        Exemple :
        | ${items}=    `List Menu Items`
        | Should Be Equal    ${items}[0][id]    wnd[0]/mbar/menu[0]
        """
        return describe_menu(self._menu_items(window))

    def _menu_items(self, window):
        items = menu_items_from_elements(self._screen_elements(), window)
        if not items:
            self._fail_if_a_modal_covers(window, "La barre de menus")
        return items

    def resolve_menu_item(self, path, window: GuiElementIdInput = "wnd[0]"):
        """Trouve l'identifiant d'une entrée de menu, sans la cliquer.

        Utile pour noter un identifiant, le même dans toutes les langues, à partir du texte qu'on
        lit. `Click Element` clique ensuite l'entrée. Pour la trouver et la cliquer en une fois,
        prendre `Select Menu Item`.

        Arguments :
        - ``path`` : le chemin, un niveau après l'autre, séparés par ``>`` : ``System > Status``. Le
          début de chaque texte suffit, sans distinction de majuscules. Une place comptée à partir
          de 0 convient aussi : ``4 > 11``.
        - ``window`` : la fenêtre qui porte les menus, ``wnd[0]`` par défaut, la principale.

        Rend l'identifiant, ``wnd[0]/mbar/menu[5]/menu[11]`` par exemple. Échoue quand un niveau ne
        se trouve pas ou correspond à plusieurs entrées, en listant celles de ce niveau. Échoue
        aussi tant qu'une fenêtre modale recouvre la fenêtre principale.

        Exemple :
        | ${entry}=    `Resolve Menu Item`    System > Status
        | Should Be Equal    ${entry}    wnd[0]/mbar/menu[5]/menu[11]
        """
        items = self._menu_items(window)
        if not items:
            raise ValueError("Aucune entrée de menu perçue sous '%s/mbar'." % window)
        return resolve_menu_path(items, str(path)).id

    def select_menu_item(self, path, window: GuiElementIdInput = "wnd[0]"):
        """Clique une entrée de la barre de menus, désignée par son chemin.

        Pour une action qui a aussi un bouton ou une touche, `Click Button By Label` et `Send Vkey`
        vont plus vite. Le menu reste utile pour ce qui n'existe que là.

        Arguments :
        - ``path`` : le chemin, un niveau après l'autre, séparés par ``>`` : ``System > Status``. Le
          début de chaque texte suffit, sans distinction de majuscules. Les textes sont traduits :
          pour une suite jouée en plusieurs langues, donner les places, comptées à partir de 0 (``4
          > 11``). `List Menu Items` donne les deux.
        - ``window`` : la fenêtre qui porte les menus, ``wnd[0]`` par défaut, la principale.

        Le keyword attend la réponse de SAP. Rend l'identifiant de l'entrée cliquée.

        Échoue quand un niveau ne se trouve pas, en listant les entrées de ce niveau, quand une
        fenêtre modale recouvre la fenêtre principale, et quand l'entrée est grisée. Une entrée
        grisée l'est souvent faute de droits ou parce que l'écran ne s'y prête pas. Les places
        changent d'une transaction à l'autre et peuvent changer avec la version de SAP.

        Exemple :
        | `Select Menu Item`    System > Status
        | `Element Should Be Present`    wnd[1]/usr/txtSYST-MANDT
        """
        element_id = self.resolve_menu_item(path, window)
        try:
            self.click_element(element_id)
        except Exception as err:
            if not _is_disabled_menu_error(err):
                raise
            raise AssertionError(
                "The menu entry '%s' (%s) could not be selected: SAP GUI refused it, "
                "it is disabled for this user or this screen (COM error %s). A "
                "disabled entry is a fact to assert, not a gesture to retry."
                % (path, element_id, getattr(err, "hresult", err))) from err
        self.wait_until_busy_done()
        return element_id


#: Code d'erreur du scripting SAP GUI pour une entrée de menu désactivée
#: (« The menu item is disabled », mesuré le 2026-10-25 sur la 754).
DISABLED_MENU_ITEM_CODE = 623


def _is_disabled_menu_error(err: BaseException) -> bool:
    """Vrai pour la seule ``com_error`` d'une entrée de menu DÉSACTIVÉE : son
    ``excepinfo`` porte le code 623. Toute autre erreur COM (session fermée,
    mauvais thread, serveur RPC indisponible) garde son message d'origine."""
    if type(err).__name__ != "com_error":
        return False
    args: tuple[Any, ...] = tuple(getattr(err, "args", ()))
    excepinfo = args[2] if len(args) > 2 and isinstance(args[2], tuple) else ()
    return DISABLED_MENU_ITEM_CODE in excepinfo
