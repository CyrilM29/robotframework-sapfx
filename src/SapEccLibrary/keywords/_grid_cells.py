"""Mixin primitives de grille et de table : cellules, lignes, colonnes, barre
d'outils, défilement.

Une partie de ce module dérive de robotframework-sapguilibrary 1.2.1
(Copyright Frank van der Kuur, Apache License 2.0, voir NOTICE), absorbée et
réécrite pour SAPFX le 2026-10-06, noms et signatures inchangés
(``tests/unit/test_upstream_compatibility.py``). Ce qui a changé :

* le localisateur d'une grille ALV peut viser le CONTENEUR qui l'enveloppe
  (les releases récentes l'emballent dans des ``GuiSplitterShell``) : la
  grille réelle est résolue par `_resolved_grid_id` (mixin des grilles) ;
* `Set Cell Value` RELIT la cellule, comme `Input Text` relit un champ ;
* `Click Toolbar Button` ne capture plus l'écran sur le simple repli vers
  ``pressButton`` (une barre d'outils autonome), seulement sur un échec.

Les lectures ALV de haut niveau (`Read Grid`, par titre, par contenu) vivent
dans ``_grid.py`` ; les actions (double-clic, menu contextuel, tri) dans
``_grid_actions.py``.
"""
from typing import TYPE_CHECKING, Any

from pythoncom import com_error
from robot.api import logger

from sapfx_common import alv_cells
from sapfx_common.gui_element_id import GuiElementIdInput

from ._grid_cell_actions import parse_rows
from ._grid_rows import checked_row, load_rows, missing_cell_message, on_screen


class GridCellKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        def _explicit_pause(self, *args: Any, **kwargs: Any) -> Any: ...
        def _resolved_grid_id(self, *args: Any, **kwargs: Any) -> Any: ...
        def element_should_be_present(self, *args: Any, **kwargs: Any) -> Any: ...
        def _row_in_view(self, table_id: Any, row: Any) -> Any: ...
        def get_element_type(self, *args: Any, **kwargs: Any) -> Any: ...
        session: Any
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...

    def get_row_count(self, table_id: GuiElementIdInput):
        """Donne le nombre de lignes d'une grille ALV, chargées ou non.

        Sert à savoir jusqu'où lire, ou à vérifier un nombre de résultats sans lire le contenu. Si
        un filtre est posé sur la grille, seules les lignes affichées comptent : `Get Grid Filtered
        Columns` dit s'il y en a un.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).

        Rend un nombre. Les lignes sont numérotées à partir de 0, donc la dernière porte ce nombre
        moins un.

        Sur un table control, le tableau des écrans de saisie classiques, le nombre comprend aussi
        des lignes que l'écran réserve sans les remplir : compter plutôt ce que rend `Read Table
        Control`. Échoue quand l'élément est absent de l'écran.

        Exemple :
        | ${count}=    `Get Row Count`    wnd[0]/usr/cntlGRID1/shellcont/shell
        | Should Be True    ${count} > 0
        """
        table_id = self._resolved_grid_id(table_id)
        self.element_should_be_present(table_id)
        return self.session.findById(table_id).rowCount

    def get_cell_value(self, table_id: GuiElementIdInput, row_num: int, col_id):
        """Lit le texte affiché dans une cellule d'une grille ALV.

        Pour désigner la colonne par son titre, prendre `Get Cell Value By Column Title` ; pour
        retrouver la ligne par son contenu, `Get Cell Value By Row Content`. Dans un table control,
        c'est `Get Table Control Cell`, et dans une liste ABAP classique, `Read Abap List Rows`.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``row_num`` : la ligne, comptée à partir de 0.
        - ``col_id`` : l'identifiant technique de la colonne, ``CARRID`` par exemple (`Get Grid
          Column Ids` les liste).

        Rend le texte tel que la grille l'affiche, dates et nombres au format de l'utilisateur. Une
        ligne que SAP GUI n'a pas encore chargée est amenée à l'écran le temps de la lire. Pour
        lire toute une longue grille, `Read Full Grid` est plus rapide.

        Échoue quand la cellule n'existe pas. Le message dit si c'est la ligne qui dépasse la fin de
        la grille ou la colonne qui est inconnue, et donne alors celles de la grille. Une ligne
        négative est refusée : -1 veut dire que `Find Row By Column Value` n'a rien trouvé.

        Exemple :
        | ${carrier}=    `Get Cell Value`    wnd[0]/usr/cntlGRID1/shellcont/shell    0    CARRID
        | Should Be Equal    ${carrier}    AA
        """
        row = checked_row(row_num, table_id)
        table_id = self._resolved_grid_id(table_id)
        self.element_should_be_present(table_id)
        grid = self.session.findById(table_id)
        try:
            value = grid.getCellValue(row, col_id)
        except com_error:
            self.take_screenshot()
            raise ValueError(missing_cell_message(grid, table_id, row, col_id)) from None
        if str(value or "").strip() or on_screen(grid, row):
            return value
        # Vide hors de l'écran : peut-être pas chargée, donc relue une fois affichée.
        load_rows(grid, table_id, row, row)
        return grid.getCellValue(row, col_id)

    def get_grid_cell_icon(self, table_id: GuiElementIdInput, row_num: int, col_id):
        """Donne le code de l'icône affichée dans une cellule de grille ALV.

        Un voyant vert, une coche ou une croix sont des icônes : la cellule n'a pas de texte à
        comparer. Le code est le même dans toutes les langues, contrairement à l'info-bulle.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``row_num`` : la ligne, comptée à partir de 0.
        - ``col_id`` : l'identifiant technique de la colonne, ``ICON`` par exemple (`Get Grid Column
          Ids` les liste).

        Rend le code, ``S_TL_G`` ou ``07`` par exemple, ou ``None`` quand la cellule porte un texte
        ou rien. Le code ne dit pas ce qu'il signifie : le relever sur une ligne dont on connaît
        l'état, puis comparer les autres à celui-là. Échoue quand SAP GUI ne trouve pas la cellule.
        Dans une liste ABAP classique, `Read Abap List Rows` lit les icônes avec ``icons=True``.

        Exemple :
        | ${icon}=    `Get Grid Cell Icon`    wnd[0]/usr/cntlGUI_AREA/shellcont/shell/shellcont[1]/shell/shellcont[0]/shell    0    ICON
        | Should Be Equal    ${icon}    S_TL_G
        """
        return alv_cells.icon_code(self.get_cell_value(table_id, int(row_num), col_id))

    def set_cell_value(self, table_id: GuiElementIdInput, row_num: int, col_id, text):
        """Écrit dans une cellule d'une grille ALV modifiable, puis relit la cellule.

        La grille doit être en mode modification. Pour désigner la colonne par son titre, prendre
        `Set Cell Value By Column Title`. Pour un table control, le tableau des écrans de saisie
        classiques, prendre `Set Table Control Cell` ; pour une case à cocher, `Set Grid Checkbox
        State`.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``row_num`` : la ligne, comptée à partir de 0.
        - ``col_id`` : l'identifiant technique de la colonne, ``PRICE`` par exemple (`Get Grid
          Column Ids` les liste).
        - ``text`` : la valeur, écrite comme l'utilisateur la taperait, avec son format de date et
          de nombre (`Get User Formats` le donne).

        Échoue quand SAP GUI refuse la saisie, ou quand la cellule relue porte autre chose, parce
        qu'elle est protégée par exemple. Rien n'est validé ni enregistré : envoyer Entrée par `Send
        Vkey` pour que SAP contrôle la valeur, puis enregistrer.

        Exemple :
        | `Set Cell Value`    wnd[1]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    0    PRICE    999.00
        | ${price}=    `Get Cell Value`    wnd[1]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    0    PRICE
        | Should Be Equal    ${price}    999.00
        """
        checked_row(row_num, table_id)
        table_id = self._resolved_grid_id(table_id)
        self.element_should_be_present(table_id)
        grid = self.session.findById(table_id)
        try:
            grid.modifyCell(row_num, col_id, text)
        except com_error:
            self.take_screenshot()
            raise ValueError("Cannot type text '%s' into cell '%s', '%s'"
                             % (text, row_num, col_id)) from None
        logger.info("Typing text '%s' into cell '%s', '%s'" % (text, row_num, col_id))
        actual = str(self.session.findById(table_id).getCellValue(row_num, col_id) or "")
        if actual.rstrip() != str(text).rstrip():
            self.take_screenshot()
            raise AssertionError(
                "La cellule (%s, %s) de '%s' porte '%s' après la saisie de '%s' : "
                "cellule protégée ou grille en affichage." % (row_num, col_id, table_id,
                                                              actual, text))
        self._explicit_pause()

    def click_toolbar_button(self, table_id: GuiElementIdInput, button_id):
        """Clique le bouton ``button_id`` de la barre d'outils PROPRE d'une
        grille (``&FIND``, ``&SORT_ASC``...), ou d'une barre d'outils
        autonome. Localisateur de conteneur toléré.

        Exemple :
        | `Click Toolbar Button`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    &FIND
        | `Dismiss Modal Window`
        """
        table_id = self._resolved_grid_id(table_id)
        self.element_should_be_present(table_id)
        shell = self.session.findById(table_id)
        try:
            try:
                shell.pressToolbarButton(button_id)
            except AttributeError:
                shell.pressButton(button_id)     # barre d'outils autonome
        except com_error:
            self.take_screenshot()
            raise ValueError("Cannot find Button_id '%s'." % button_id) from None
        self._explicit_pause()

    def select_table_row(self, table_id: GuiElementIdInput, row_num: int):
        """Sélectionne une ligne d'une grille ALV ou d'un table control.

        C'est le geste à faire avant un bouton qui agit sur la ligne. Dans une grille ALV, `Select
        Grid Rows` prend plusieurs lignes et vérifie la sélection, et `Select Row By Column Value`
        trouve la ligne par son contenu. Dans une liste ABAP classique, prendre `Select Abap List
        Row`.

        Arguments :
        - ``table_id`` : l'identifiant de la grille ou du table control (voir `Trouver l'identifiant
          d'un élément`).
        - ``row_num`` : la ligne, comptée à partir de 0. Dans un table control, elle se compte
          depuis le début du tableau, même quand il a défilé ; `Find Table Control Row` donne ce
          numéro.

        La sélection est relue. Dans une grille ALV, la ligne remplace la sélection précédente ; dans
        un table control, elle s'y ajoute. Une ligne de table control hors de l'écran est d'abord
        amenée dedans : le tableau défile, et les identifiants de cellules notés avant désignent
        d'autres lignes.

        Échoue quand la ligne n'existe pas, ou quand le tableau n'accepte pas de sélection de ligne.

        Exemple :
        | `Select Table Row`    wnd[0]/usr/cntlGRID1/shellcont/shell    0
        | `Click Application Toolbar Button`    B_DETL
        | ${screen}=    `Get Current Screen`
        | Should Be Equal    ${screen}[program]    SAPLSLVC_SERVICES
        | `Dismiss Modal Window`
        """
        row = checked_row(row_num, table_id)
        table_id = self._resolved_grid_id(table_id)
        element_type = self.get_element_type(table_id)
        if element_type == "GuiTableControl":
            selected = self._select_table_control_row(table_id, row)
        else:
            grid = self.session.findById(table_id)
            try:
                if row >= int(grid.RowCount):
                    raise ValueError(missing_cell_message(grid, table_id, row, None))
                grid.selectedRows = row
                selected = parse_rows(grid.selectedRows) == [row]
            except (AttributeError, com_error):
                self.take_screenshot()
                raise ValueError("Cannot use keyword 'select table row' for element "
                                 "type '%s'" % element_type) from None
        if not selected:
            self.take_screenshot()
            raise AssertionError(
                "La ligne %d de '%s' n'est pas sélectionnée après le geste : le tableau n'accepte "
                "pas de sélection de ligne sur cet écran." % (row, table_id))
        self._explicit_pause()

    def _select_table_control_row(self, table_id: Any, row: int) -> bool:
        """Ajoute la ligne à la sélection d'un table control et relit son état. Une ligne hors de
        l'écran n'y a pas d'objet : le tableau défile d'abord jusqu'à elle."""
        table, _ = self._row_in_view(table_id, row)
        try:
            table.getAbsoluteRow(row).selected = -1
            return bool(table.getAbsoluteRow(row).selected)
        except com_error as exc:
            self.take_screenshot()
            raise ValueError("SAP GUI refuse la ligne %d du table control '%s' (%s)."
                             % (row, table_id, exc)) from None

    def select_table_column(self, table_id: GuiElementIdInput, column_id):
        """Sélectionne une colonne d'une grille ALV.

        Utile avant un bouton qui agit sur la colonne choisie. Dans SE16, par exemple, le tri est un
        bouton de l'écran : on sélectionne la colonne, puis on clique ce bouton avec `Click Button
        By Label`. Quand la grille sait trier ou filtrer elle-même, `Sort Grid By Column` et `Set
        Grid Filter` font tout.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``column_id`` : l'identifiant technique de la colonne, ``CARRID`` par exemple (`Get Grid
          Column Ids` les liste).

        Échoue quand la colonne n'existe pas, ou quand l'élément n'est pas une grille ALV. Un table
        control ne se sélectionne pas par colonne avec ce keyword.

        Exemple :
        | `Select Table Column`    wnd[0]/usr/cntlGRID1/shellcont/shell    CARRNAME
        | ${columns}=    `Get Grid Column Ids`    wnd[0]/usr/cntlGRID1/shellcont/shell
        | List Should Contain Value    ${columns}    CARRNAME
        """
        table_id = self._resolved_grid_id(table_id)
        self.element_should_be_present(table_id)
        try:
            self.session.findById(table_id).selectColumn(column_id)
        except com_error:
            self.take_screenshot()
            raise ValueError("Cannot find Column_id '%s'." % column_id) from None
        self._explicit_pause()

    def scroll(self, element_id: GuiElementIdInput, position):
        """Fait défiler un table control ou la zone centrale de l'écran jusqu'à une position.

        Le table control est le tableau des écrans de saisie classiques. Les keywords qui le lisent
        et l'écrivent, `Read Table Control` ou `Set Table Control Cell`, défilent d'eux-mêmes : ce
        geste sert surtout à atteindre un champ plus bas sur un écran long. Une grille ALV n'est pas
        concernée, `Read Full Grid` la fait défiler.

        Arguments :
        - ``element_id`` : l'identifiant du table control, ou ``wnd[0]/usr`` pour la zone centrale
          de l'écran.
        - ``position`` : la position voulue, 0 pour le début. Dans un table control, c'est le numéro
          de la première ligne affichée.

        N'attend pas la réponse de SAP : faire suivre d'un `Wait Until Busy Done`. Après un
        défilement, relire l'écran avant d'utiliser un identifiant noté plus tôt. Échoue quand
        l'élément ne défile pas ou quand la position dépasse la fin.

        Exemple :
        | `Scroll`    wnd[0]/usr/tabsTAB_STRIP/tabpDEF/ssubTS_SCREEN:SAPLSD41:2201/tblSAPLSD41TC0    2
        | ${position}=    `Get Scroll Position`    wnd[0]/usr/tabsTAB_STRIP/tabpDEF/ssubTS_SCREEN:SAPLSD41:2201/tblSAPLSD41TC0
        | Should Be Equal As Integers    ${position}    2
        """
        self.element_should_be_present(element_id)
        self.session.findById(element_id).verticalScrollbar.position = position
        self._explicit_pause()

    def get_scroll_position(self, element_id: GuiElementIdInput):
        """Donne la position de défilement d'un table control ou de la zone centrale de l'écran.

        Sert à noter où en est l'écran avant de le faire défiler avec `Scroll`, pour y revenir
        ensuite. Un table control est le tableau des écrans de saisie classiques. Une grille ALV
        n'est pas concernée.

        Arguments :
        - ``element_id`` : l'identifiant du table control, ou ``wnd[0]/usr`` pour la zone centrale
          de l'écran (voir `Trouver l'identifiant d'un élément`).

        Rend un nombre, 0 en haut. Dans un table control, c'est le numéro de la première ligne
        affichée. Échoue quand l'élément n'a pas de barre de défilement.

        Exemple :
        | ${position}=    `Get Scroll Position`    wnd[0]/usr/tabsTAB_STRIP/tabpDEF/ssubTS_SCREEN:SAPLSD41:2201/tblSAPLSD41TC0
        | Should Be Equal As Integers    ${position}    0
        """
        self.element_should_be_present(element_id)
        return self.session.findById(element_id).verticalScrollbar.position
