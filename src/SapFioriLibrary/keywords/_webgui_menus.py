"""La barre de menus d'une session *WebGUI* (SAP GUI for HTML), quelle que soit la release.

Le bandeau ne la montre pas de la même façon partout : un bouton « More » la bascule en
754, un bouton « Menu » l'ouvre dans un popup en 758, et certains écrans la rendent
d'emblée. Les deux keywords rendent les mêmes menus dans les trois cas, dans l'ordre de
la barre, et le premier sait l'ouvrir.

Un menu se désigne par sa POSITION, jamais par son libellé, traduit : la convention SAP
place System en avant-dernier et Help en dernier.
"""
from typing import TYPE_CHECKING, Any

from robot.utils import timestr_to_secs

from sapfx_common.polling import poll_until

from .._webgui_js import (
    WEBGUI_HEADER_LAYOUT_PROBE_JS,
    WEBGUI_MENU_ITEMS_PROBE_JS,
    WEBGUI_MENUS_PROBE_JS,
)

_MENU_BUTTON_SUFFIX = "-BtnChoiceMenu"      # le bouton rendu d'un menu, dont l'id est le SID (754)


class WebguiMenuKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : lire et ouvrir la barre de menus
    d'une session WebGUI."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        ui5_timeout: Any
        def _browser(self, *args: Any, **kwargs: Any) -> Any: ...
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _scoped_selector(self, *args: Any, **kwargs: Any) -> Any: ...

    def list_webgui_menus(self, window: int = 0, open_bar: bool = False) -> list:
        """Liste les menus d'une transaction ouverte dans le navigateur, dans l'ordre de la barre.

        SAP GUI for HTML cache souvent sa barre de menus derrière un bouton, différent d'une version
        à l'autre. Le keyword la trouve dans les deux cas, et `List Webgui Menu Items` donne ensuite
        le contenu d'un menu. Pour se déconnecter, aucun des deux n'est utile : `Log Off Webgui
        Session` fait tout le chemin.

        Arguments :
        - ``window`` : le numéro de la fenêtre SAP, ``0`` (l'écran principal) par défaut.
        - ``open_bar`` : ``True`` ouvre la barre de l'écran principal si elle est cachée, et
          l'attend jusqu'au délai par défaut (voir `Attendre la page`). À donner sans ``window`` :
          une autre fenêtre est refusée. Par défaut, le keyword ne clique sur rien.

        Rend une liste d'identifiants, à donner à `List Webgui Menu Items`. Une liste vide signifie
        que la barre n'est pas ouverte, pas que la transaction n'a aucun menu.

        Les libellés étant traduits, choisir un menu par sa place : dans SAP, l'avant-dernier est «
        Système », le dernier « Aide ». Avec ``open_bar=True``, échoue quand la barre ne s'ouvre pas
        ; une fenêtre ouverte par-dessus l'écran en est souvent la cause (`Dismiss Webgui Windows`).

        Exemple :
        | ${menus}=    `List Webgui Menus`    open_bar=True
        | Should Be True    len($menus) >= 2
        """
        if open_bar and int(window):
            raise ValueError(
                "open_bar ouvre la barre de l'écran principal, pas celle de la fenêtre window=%s : "
                "donner l'un ou l'autre. `Dismiss Webgui Windows` referme les fenêtres ouvertes."
                % window)
        menus = self._webgui_menus(window)
        if menus or not open_bar:
            return menus
        return self._open_webgui_menu_bar(timestr_to_secs(self.ui5_timeout))["menus"]

    def list_webgui_menu_items(self, menu_id, open_menu: bool = False) -> list:
        """Liste les entrées d'un menu d'une transaction ouverte dans le navigateur, dans l'ordre du
        menu.

        S'emploie après `List Webgui Menus`, qui donne les menus. L'entrée voulue se clique ensuite
        avec `Click Dom Element`, en passant son identifiant dans ``id=``.

        Arguments :
        - ``menu_id`` : l'identifiant du menu, tel que `List Webgui Menus` le rend :
          ``${menus}[-2]`` pour l'avant-dernier.
        - ``open_menu`` : ``True`` ouvre le menu s'il est fermé et attend ses entrées, jusqu'au
          délai par défaut (voir `Attendre la page`). Par défaut, le keyword ne clique sur rien.

        Rend une liste d'identifiants. Seules les entrées visibles de ce menu y figurent : un
        sous-menu compte pour une entrée, sans son contenu. Une liste vide signifie que le menu est
        fermé.

        Avec ``open_menu=True``, ne pas cliquer soi-même sur le menu juste avant : le second clic le
        refermerait. Échoue alors quand aucune entrée n'apparaît.

        Exemple :
        | ${menus}=    `List Webgui Menus`    open_bar=True
        | ${items}=    `List Webgui Menu Items`    ${menus}[-2]    open_menu=True
        | Should Not Be Empty    ${items}
        """
        items = self._webgui_menu_items(menu_id)
        if items or not open_menu:
            return items
        return self._open_webgui_menu(menu_id, timestr_to_secs(self.ui5_timeout))

    def _webgui_menus(self, window: int = 0) -> list:
        return list(self._evaluate(WEBGUI_MENUS_PROBE_JS, arg=str(int(window))) or [])

    def _webgui_menu_items(self, menu_id: Any) -> list:
        return list(self._evaluate(WEBGUI_MENU_ITEMS_PROBE_JS, arg=str(menu_id)) or [])

    def _open_webgui_menu_bar(self, budget: float) -> dict:
        """La barre ouverte par la forme de bandeau que la page porte :
        ``{layout, menus}``. Une barre déjà rendue n'est pas recliquée : « More » la
        masquerait."""
        header = self._wait_webgui(self._webgui_header, budget)[0] or {}
        layout = str(header.get("layout") or "")
        if not layout:
            raise AssertionError(
                "Aucun chemin vers la barre de menus WebGUI : ni barre rendue, ni bouton « More », "
                "ni bouton « Menu » visibles dans le bandeau. Une fenêtre ouverte le couvre peut-être.")
        menus = self._webgui_menus()
        failure = ""
        if not menus:
            self._click_webgui(header["button"])
            menus, failure = self._wait_webgui(self._webgui_menus, budget)
        if not menus:
            raise AssertionError(
                "La barre de menus WebGUI ne s'est pas ouverte en %g s (bandeau « %s », bouton %s).%s"
                % (budget, layout, header["button"], failure))
        return {"layout": layout, "menus": menus}

    def _open_webgui_menu(self, menu_id: Any, budget: float) -> list:
        button = str(menu_id)
        if button.startswith("wnd[") and not button.endswith(_MENU_BUTTON_SUFFIX):
            button += _MENU_BUTTON_SUFFIX
        self._click_webgui(button)
        items, failure = self._wait_webgui(lambda: self._webgui_menu_items(menu_id), budget)
        if not items:
            raise AssertionError(
                "Le menu WebGUI %s, cliqué, n'a montré aucun item en %g s. Est-ce bien un id "
                "rendu par List Webgui Menus sur l'écran courant ? Un menu cliqué juste avant "
                "l'appel a pu être refermé par ce clic.%s" % (menu_id, budget, failure))
        return items

    def _click_webgui(self, dom_id: Any) -> None:
        self._browser().click(self._scoped_selector('css=[id="%s"]' % dom_id))

    def _webgui_header(self) -> dict:
        header = self._evaluate(WEBGUI_HEADER_LAYOUT_PROBE_JS)
        return header if isinstance(header, dict) and header.get("layout") else {}

    def _wait_webgui(self, read: Any, budget: float) -> tuple:
        """``(lecture, dernière erreur)`` : une page en cours de rendu se relit, et la
        cause est dite à l'échec."""
        failure = ""

        def check() -> Any:
            nonlocal failure
            try:
                return read()
            except Exception as error:  # noqa: BLE001 (page en cours de rendu, dite à l'échec)
                failure = " Dernière erreur : %s" % error
                return None

        return poll_until(check, budget, step=self.poll_interval), failure
