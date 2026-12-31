"""Mixin *actions de grille ALV* : double-clic de cellule, menu contextuel par
code fonction, inventaire de la barre d'outils, tri.

Relevé live le 2026-09-07 (SE16 sur T000, SAP GUI 8.00) : le `Doubleclick
Element` de robotframework-sapguilibrary appelait ``doubleClickItem`` (l'API
des ARBRES) sur une grille et échouait par ``AttributeError`` ; son `Select
Context Menu Item` refusait une grille par son type (il cherche
``nodeContextMenu`` / ``pressContextButton``) ; son `Click Toolbar Button`
échouait sur un code absent sans dire ce qui existe. Les branches arbre et
barre de ces keywords, absorbées le 2026-10-06, vivent ici avec la branche
grille (Apache License 2.0, voir NOTICE).
Les chemins API vérifiés : ``SetCurrentCell`` + ``DoubleClickCurrentCell``
(ouvre le modal « Details » de SE16), ``ContextMenu()`` puis
``CurrentContextMenu`` (entrées ``&LOCAL&COPY``, ``&OPTIMIZE``, ``&FIND``,
``&FILTER``, ``&XXL`` : codes fonction STABLES, textes localisés) puis
``SelectContextMenuItem(code)``, ``ToolbarButtonCount`` +
``GetToolbarButtonId/Tooltip/Type``. Le tri n'est PAS dans le menu contextuel
de SE16 (mesuré : ``&SORT_DSC`` y est un argument invalide) : `Sort Grid By
Column` passe par la barre de la grille quand elle en a une, sinon échoue en
listant ce qui existe, jamais en silence.
"""
from typing import TYPE_CHECKING, Any

from pythoncom import com_error
from sapfx_common.com_safety import shell_subtype
from sapfx_common.gui_element_id import GuiElementIdInput
from sapfx_common.object_tree import LEAF_SHELL_SUBTYPES

from ._grid_rows import checked_row, unknown_column_message
from ._native_menu import native_menu_released
from ._shell_inventory import (context_menu_entries, describe_toolbar_buttons,
                               format_toolbar_buttons)

_TRUTHY = ("1", "true", "yes", "on")
_SORT_CODES = {False: ("&SORT_UP", "&SORT_ASC"), True: ("&SORT_DOWN", "&SORT_DSC")}


def _as_bool(value):
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in _TRUTHY


class GridActionKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`, au-dessus de ``GridKeywords``
    (dont il réutilise ``_grid`` : localisateur de conteneur toléré)."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        def _explicit_pause(self, *args: Any, **kwargs: Any) -> Any: ...
        def _fail_if_a_modal_covers(self, *args: Any, **kwargs: Any) -> None: ...
        def _grid(self, *args: Any, **kwargs: Any) -> Any: ...
        def _grid_below(self, *args: Any, **kwargs: Any) -> Any: ...
        def _is_grid_view(self, *args: Any, **kwargs: Any) -> Any: ...
        def _tree_columns(self, *args: Any, **kwargs: Any) -> Any: ...
        def element_should_be_present(self, *args: Any, **kwargs: Any) -> Any: ...
        def get_element_type(self, *args: Any, **kwargs: Any) -> Any: ...
        def list_toolbar_buttons(self, *args: Any, **kwargs: Any) -> Any: ...
        session: Any
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...
        def wait_until_busy_done(self, *args: Any, **kwargs: Any) -> Any: ...

    def _leads_to_a_grid(self, element_id) -> bool:
        """Vrai quand ``element_id`` désigne une grille ALV, ou un conteneur
        qui en enveloppe une : ``_grid`` saura la rendre. Sur ABAP Platform 2023
        le chemin habituel de la grille SE16 mène à un ``GuiSplitterShell``
        (mesuré le 2026-12-28). ``ColumnOrder`` ne décide pas : un arbre à
        colonnes le porte aussi."""
        try:
            element = self.session.findById(element_id)
        except com_error:
            return False
        if element is None:
            return False
        if self._is_grid_view(element):
            return True
        if shell_subtype(element) in LEAF_SHELL_SUBTYPES:
            return False
        return self._grid_below(element, element_id)[0] is not None

    def double_click_grid_cell(self, table_id: GuiElementIdInput, row_num: int, column):
        """Double-clique une cellule d'une grille ALV, le geste qui ouvre le détail d'une ligne.

        Dans SE16, il affiche l'entrée ; dans un rapport, souvent le document. Pour un lien ou un
        bouton dessiné dans la cellule, un seul clic suffit : `Click Grid Cell`. Dans une liste ABAP
        classique, prendre `Double Click Abap List Cell`.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``row_num`` : la ligne, comptée à partir de 0. `Find Row By Column Value` la trouve par
          son contenu.
        - ``column`` : l'identifiant technique de la colonne, ``CARRID`` par exemple (`Get Grid
          Column Ids` les liste). Certains écrans ne réagissent que dans une colonne précise.

        Le keyword attend la réponse de SAP, sans vérifier ce qui s'est ouvert : poursuivre par
        `Current Screen Should Be` ou `Modal Window Should Be Open`. Échoue quand SAP GUI refuse le
        geste, en listant les colonnes de la grille, ou quand la ligne est négative : -1 veut dire
        que `Find Row By Column Value` n'a rien trouvé.

        Exemple :
        | `Double Click Grid Cell`    wnd[0]/usr/cntlGRID1/shellcont/shell    0    CARRID
        | ${screen}=    `Get Current Screen`
        | Should Be Equal    ${screen}[program]    SAPLSLVC_SERVICES
        | `Dismiss Modal Window`
        """
        row = checked_row(row_num, table_id)
        grid = self._grid(table_id)
        try:
            grid.SetCurrentCell(row, column)
            grid.DoubleClickCurrentCell()
        except com_error as exc:
            self.take_screenshot()
            raise ValueError(
                "Double-clic impossible sur la cellule (%s, %r) de '%s' (%s) : "
                "colonnes disponibles %s" % (row_num, column, table_id, exc,
                                             list(grid.ColumnOrder)))
        self.wait_until_busy_done()

    def doubleclick_element(self, element_id: GuiElementIdInput, item_id, column_id):
        """Double-clique une cellule de grille ALV ou un élément d'arbre à colonnes.

        Ce nom vient de robotframework-sapguilibrary et reste là pour les suites déjà écrites. Dans
        une suite neuve, prendre `Double Click Grid Cell` pour une grille et `Double Click Tree
        Node` pour un arbre : ils disent ce qu'ils visent et attendent la réponse de SAP.

        Arguments :
        - ``element_id`` : l'identifiant de la grille ou de l'arbre (voir `Trouver l'identifiant
          d'un élément`).
        - ``item_id`` : la ligne, comptée à partir de 0, dans une grille ; la clé du nœud, telle que
          la rend `Read Tree Nodes`, dans un arbre.
        - ``column_id`` : l'identifiant technique de la colonne, dans les deux cas.

        Ne rend rien. Sur un arbre, le keyword n'attend pas SAP : le faire suivre de `Wait Until
        Element Present`, par exemple. Tout autre élément qu'une grille ou un arbre est refusé, et
        un table control aussi.

        Exemple :
        | `Doubleclick Element`    wnd[0]/usr/cntlGRID1/shellcont/shell    0    CARRID
        | ${windows}=    `Get Open Windows`
        | Should Be True    ${windows}[-1][modal]
        | `Dismiss Modal Window`
        """
        if self._leads_to_a_grid(element_id):
            return self.double_click_grid_cell(element_id, item_id, column_id)
        element_type = self.get_element_type(element_id)
        if element_type != "GuiShell":
            self.take_screenshot()
            raise ValueError(
                "You cannot use 'doubleclick element' on element type '%s', maybe use "
                "'click element' instead?" % element_type)
        tree = self.session.findById(element_id)
        try:
            tree.doubleClickItem(item_id, column_id)
        except com_error as exc:
            self.take_screenshot()
            raise ValueError(
                "Double-clic impossible sur l'item %r, colonne %r, de '%s' (%s) : colonnes "
                "disponibles %s ; la clé d'un nœud se lit par Read Tree Nodes, espaces de "
                "tête compris." % (item_id, column_id, element_id, exc,
                                   self._tree_columns(tree) or "aucune")) from exc
        self._explicit_pause()

    def list_grid_context_menu(self, table_id: GuiElementIdInput):
        """Liste les entrées du menu contextuel d'une grille ALV, celui du clic droit.

        À appeler pour connaître le code d'une entrée, puis la choisir avec `Select Grid Context
        Menu Item`. Le menu porte souvent des fonctions sans bouton à l'écran. Les fonctions de la
        barre d'outils de la grille se lisent avec `List Grid Toolbar Buttons`.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).

        Rend une liste de dictionnaires, un par entrée, sans les séparateurs :
        - ``code`` : le code de fonction, ``&FILTER`` par exemple. Il est le même dans toutes les
          langues ;
        - ``text`` : le texte affiché, dans la langue de connexion ;
        - ``level`` : 0 pour le menu lui-même, 1 et plus pour les sous-menus.

        Le keyword n'active aucune entrée, et le menu ne s'affiche pas à l'écran. Échoue quand la
        grille n'ouvre pas de menu, ou qu'une fenêtre modale la recouvre.

        Exemple :
        | ${entries}=    `List Grid Context Menu`    wnd[0]/usr/cntlGRID1/shellcont/shell
        | ${codes}=    Evaluate    [entry['code'] for entry in $entries]
        | List Should Contain Value    ${codes}    &FILTER
        """
        self._fail_if_a_modal_covers(table_id, "Le menu contextuel")
        grid = self._grid(table_id)
        try:
            with native_menu_released(self.session):
                grid.ContextMenu()
            self.wait_until_busy_done()
            menu = grid.CurrentContextMenu
        except (AttributeError, com_error) as exc:
            raise ValueError("Menu contextuel indisponible sur '%s' (%s)." % (table_id, exc)) from None
        if menu is None:
            raise ValueError("Menu contextuel indisponible sur '%s' : cette grille n'en ouvre pas."
                             % table_id)
        return context_menu_entries(menu)

    def select_grid_context_menu_item(self, table_id: GuiElementIdInput, code):
        """Active une entrée du menu contextuel d'une grille ALV, par son code de fonction.

        Le menu contextuel est celui du clic droit. Le code reste le même quelle que soit la langue
        de connexion, alors que le texte est traduit. Pour filtrer ou trier, `Set Grid Filter` et
        `Sort Grid By Column` évitent de connaître les codes.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``code`` : le code de fonction, ``&FILTER`` ou ``&FIND`` par exemple. `List Grid Context
          Menu` donne ceux de la grille.

        Le keyword attend la réponse de SAP. Beaucoup d'entrées ouvrent une fenêtre modale : `Modal
        Window Should Be Open` le vérifie. Échoue avant tout clic quand le menu ne porte pas ce
        code, en listant ceux qu'il porte.

        Exemple :
        | `Select Grid Context Menu Item`    wnd[0]/usr/cntlGRID1/shellcont/shell    &FIND
        | ${windows}=    `Get Open Windows`
        | Should Be True    ${windows}[-1][modal]
        | `Dismiss Modal Window`
        """
        items = self.list_grid_context_menu(table_id)
        codes = [item["code"] for item in items if item["code"]]
        wanted = str(code).strip()
        if wanted not in codes:
            self.take_screenshot()
            raise ValueError(
                "Aucune entrée de code %r dans le menu contextuel de '%s'. "
                "Codes disponibles : %s" % (wanted, table_id, ", ".join(codes)))
        grid = self._grid(table_id)
        grid.SelectContextMenuItem(wanted)
        self.wait_until_busy_done()

    def select_context_menu_item(self, element_id: GuiElementIdInput, menu_or_button_id, item_id):
        """Choisit une entrée du menu contextuel d'une grille, d'un arbre ou d'une barre d'outils.

        Ce nom vient de robotframework-sapguilibrary et reste là pour les suites déjà écrites. Sur
        une grille ALV, une suite neuve prend `Select Grid Context Menu Item`, qui fait la même
        chose avec un argument de moins.

        Arguments :
        - ``element_id`` : l'identifiant de la grille, de l'arbre ou de la barre d'outils (voir
          `Trouver l'identifiant d'un élément`).
        - ``menu_or_button_id`` : la clé du nœud pour un arbre, le bouton qui porte le menu pour une
          barre d'outils. Une grille n'en tient pas compte : passer ``${EMPTY}``.
        - ``item_id`` : le code de fonction de l'entrée, ``&FILTER`` par exemple. Il ne change pas
          avec la langue.

        Ne rend rien, mais attend la réponse de SAP. Si l'entrée ouvre une fenêtre, `Modal Window
        Should Be Open` le vérifie. Échoue quand l'élément, le nœud ou le bouton n'a pas de menu, et
        quand l'entrée n'y est pas : le message donne alors les codes du menu.

        Exemple :
        | `Select Context Menu Item`    wnd[0]/usr/cntlGRID1/shellcont/shell    ${EMPTY}    &FIND
        | ${windows}=    `Get Open Windows`
        | Should Be True    ${windows}[-1][modal]
        | `Dismiss Modal Window`
        """
        if self._leads_to_a_grid(element_id):
            return self.select_grid_context_menu_item(element_id, item_id)
        # ouvert sous un dialogue, le menu l'efface de l'écran et pas du serveur, qui attend encore sa
        # réponse : le geste suivant se perdait sans que rien ne le dise.
        self._fail_if_a_modal_covers(element_id, "Le menu contextuel")
        self.element_should_be_present(element_id)
        target = self.session.findById(element_id)
        # arbre : menu d'un nœud ; barre d'outils : bouton à menu
        opener = getattr(target, "nodeContextMenu", None) or getattr(target, "pressContextButton", None)
        if opener is None:
            self.take_screenshot()
            raise ValueError("Cannot use keyword 'select context menu item' for element "
                             "type '%s'" % self.get_element_type(element_id))
        try:
            with native_menu_released(self.session):
                opener(menu_or_button_id)
        except com_error as exc:
            self.take_screenshot()
            raise ValueError("SAP GUI n'ouvre pas le menu contextuel de %r dans '%s' (%s)."
                             % (menu_or_button_id, element_id, exc)) from None
        self.wait_until_busy_done()
        try:
            entries = context_menu_entries(target.CurrentContextMenu)
        except (AttributeError, com_error):
            entries = []                    # menu illisible : SAP GUI juge l'entrée
        codes = [entry["code"] for entry in entries if entry["code"]]
        try:
            if codes and str(item_id).strip() not in codes:
                self.take_screenshot()
                raise ValueError("Aucune entrée de code '%s' dans le menu contextuel de %r. Codes "
                                 "disponibles : %s" % (item_id, menu_or_button_id, ", ".join(codes)))
            target.selectContextMenuItem(item_id)
        except com_error as exc:
            self.take_screenshot()
            raise ValueError("Le menu contextuel de %r refuse l'entrée '%s' (%s)."
                             % (menu_or_button_id, item_id, exc)) from None
        self.wait_until_busy_done()
        self._explicit_pause()

    def list_grid_toolbar_buttons(self, table_id: GuiElementIdInput):
        """Liste les boutons de la barre d'outils propre d'une grille ALV.

        Certaines grilles portent leur barre au-dessus du tableau, dans le même cadre. D'autres n'en
        ont pas et partagent celle de l'écran, comme dans SE16 : la liste est alors vide, et c'est
        `List Toolbar Buttons` qu'il faut appeler.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).

        Rend une liste de dictionnaires, un par bouton :
        - ``id`` : l'identifiant à donner à `Click Toolbar Button`, ``&FIND`` par exemple ;
        - ``tooltip`` : l'info-bulle, dans la langue de connexion ;
        - ``type`` : la sorte de bouton. Un séparateur porte le type ``Separator`` et un identifiant
          vide.

        Échoue quand l'élément n'est pas une grille ALV.

        Exemple :
        | ${buttons}=    `List Grid Toolbar Buttons`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell
        | Should Be Equal    ${buttons}[0][id]    &DETAIL
        """
        grid = self._grid(table_id)
        buttons: list[dict[str, Any]] = []
        try:
            count = int(grid.ToolbarButtonCount)
        except (AttributeError, com_error, TypeError, ValueError):
            return buttons
        for index in range(count):
            try:
                buttons.append({
                    "id": str(grid.GetToolbarButtonId(index) or "").strip(),
                    "tooltip": str(grid.GetToolbarButtonTooltip(index) or "").strip(),
                    "type": str(grid.GetToolbarButtonType(index) or "").strip(),
                })
            except (AttributeError, com_error):
                continue
        return buttons

    def click_toolbar_button(self, table_id: GuiElementIdInput, button_id):
        """Clique un bouton de la barre d'outils propre d'une grille ALV.

        Cette barre fait partie de la grille : `List Grid Toolbar Buttons` donne ses boutons. Quand
        la grille n'en a pas, comme dans SE16, les fonctions sont dans la barre de l'écran : `Click
        Button By Label` ou `Click Application Toolbar Button`.

        Arguments :
        - ``table_id`` : l'identifiant de la grille, ou celui d'une barre d'outils indépendante
          (voir `Trouver l'identifiant d'un élément`).
        - ``button_id`` : l'identifiant du bouton, ``&FIND`` ou ``&SORT_ASC`` par exemple. Il ne
          change pas avec la langue.

        Ne rend rien et n'attend pas la réponse de SAP : faire suivre d'un `Wait Until Busy Done`.
        Si le bouton agit sur une ligne ou une colonne, la sélectionner avant, avec `Select Table
        Row` ou `Select Table Column`.

        Échoue quand la barre ne porte pas ce bouton, en listant les siens. Si la grille n'a pas de
        barre, le message liste les boutons de l'écran.

        Exemple :
        | `Click Toolbar Button`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    &FIND
        | ${windows}=    `Get Open Windows`
        | Should Be True    ${windows}[-1][modal]
        | `Dismiss Modal Window`
        """
        element = self.session.findById(table_id, False)
        if shell_subtype(element) == "Toolbar":
            self._refuse_unknown_toolbar_button(element, table_id, button_id)
        try:
            # Le keyword de cellule (GridCellKeywords) suit ce mixin dans l'ordre
            # de résolution de SapEccLibrary : mypy ne voit que la base object.
            return super().click_toolbar_button(table_id, button_id)  # type: ignore[misc]
        except ValueError as exc:
            buttons = self.list_grid_toolbar_buttons(table_id)
            if buttons:
                available = ", ".join("%s (%s)" % (b["id"], b["tooltip"])
                                      for b in buttons if b["id"])
                hint = "Boutons de la barre de la grille : %s." % available
            else:
                # La barre d'application est LISTÉE, pas seulement nommée
                # (depuis le 2026-09-08 : List Toolbar Buttons).
                try:
                    app_buttons = self.list_toolbar_buttons()
                except Exception:                              # noqa: BLE001
                    app_buttons = []
                inventory = ", ".join(
                    "%s (%s)" % (b["id"].rsplit("/", 1)[-1], b["icon"] or b["tooltip"] or "?")
                    for b in app_buttons) or "aucun bouton perçu"
                hint = ("La grille n'a pas de barre d'outils propre : ses "
                        "fonctions vivent dans la barre d'application, qui porte "
                        "%s (Click Application Toolbar Button par id ou icône, "
                        "Click Button By Label par tooltip, ou le menu contextuel : "
                        "List Grid Context Menu)." % inventory)
            raise ValueError("%s %s" % (exc, hint)) from exc

    def _refuse_unknown_toolbar_button(self, toolbar: Any, toolbar_id: Any, button_id: Any) -> None:
        """Refuse un bouton que la barre indépendante ne porte pas ; une barre illisible passe."""
        try:
            buttons = describe_toolbar_buttons(toolbar)
        except (AttributeError, com_error):
            return
        if str(button_id) not in [button["id"] for button in buttons if button["id"]]:
            self.take_screenshot()
            raise ValueError("Cannot find Button_id '%s'. Boutons de la barre '%s' : %s."
                             % (button_id, toolbar_id, format_toolbar_buttons(buttons)))

    def sort_grid_by_column(self, table_id: GuiElementIdInput, column, descending: bool = False):
        """Trie une grille ALV sur une colonne, par la fonction de tri de la grille elle-même.

        Le tri range les lignes à l'écran et ne change aucune donnée. Les numéros de ligne lus
        auparavant ne valent plus : chercher ensuite une ligne par son contenu, avec `Find Row By
        Column Value`.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``column`` : l'identifiant technique de la colonne, ``CARRID`` par exemple (`Get Grid
          Column Ids` les liste).
        - ``descending`` : ``True`` trie du plus grand au plus petit. Par défaut, du plus petit au
          plus grand.

        Rend le code de la fonction utilisée, ``&SORT_ASC`` par exemple. La sélection en cours dans
        la grille est effacée d'abord, sinon le tri prendrait aussi les autres colonnes choisies.
        L'ordre obtenu n'est pas vérifié : lire la colonne avec `Read Full Grid` pour s'en assurer.

        Échoue quand la colonne est inconnue, en listant celles de la grille, ou quand la grille n'a
        de tri ni dans sa barre d'outils ni dans son menu contextuel. C'est le cas dans SE16 :
        `Select Table Column`, puis `Click Button By Label` sur le bouton de tri de l'écran.

        Exemple :
        | `Sort Grid By Column`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    PRICE    descending=True
        | ${first}=    `Get Cell Value`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    0    CARRID
        | Should Be Equal    ${first}    SQ
        """
        grid = self._grid(table_id)
        unknown = unknown_column_message(grid, table_id, column)
        if unknown:
            self.take_screenshot()
            raise ValueError(unknown)
        grid.ClearSelection()       # la fonction de tri prend TOUTES les colonnes sélectionnées
        grid.SelectColumn(column)
        desc = _as_bool(descending)
        buttons = {b["id"] for b in self.list_grid_toolbar_buttons(table_id)}
        for code in _SORT_CODES[desc]:
            if code in buttons:
                grid.PressToolbarButton(code)
                self.wait_until_busy_done()
                return code
        try:
            codes = {item["code"] for item in self.list_grid_context_menu(table_id)}
        except ValueError:
            codes = set()           # pas de menu contextuel : l'échec final donne le remède
        for code in _SORT_CODES[desc]:
            if code in codes:
                grid.SelectContextMenuItem(code)
                self.wait_until_busy_done()
                return code
        self.take_screenshot()
        raise ValueError(
            "Aucune fonction de tri sur la grille '%s' (barre : %s ; menu "
            "contextuel : %s) : sur cet écran le tri vit dans la barre "
            "d'application (Click Button By Label sur le tooltip de tri, colonne "
            "sélectionnée)." % (table_id, sorted(buttons) or "vide", sorted(codes) or "vide"))
