"""Keywords des *GuiTableControl* : les tables de dynpro classiques.

Un table control (saisie de postes, listes de champs SE11, transactions de
premiere generation) n'est pas une grille ALV : il ne materialise que ses
lignes VISIBLES et son ``RowCount`` annonce les lignes RESERVEES par l'ecran,
pas les lignes remplies (constate live sur SE11/SNWD_PD : 47 annoncees, 26
remplies). Ce mixin adresse les colonnes par leur titre visible comme le fait
`Read Grid` cote ALV, fait defiler par fenetres via la scrollbar verticale et
re-acquiert l'objet COM apres chaque defilement. La logique pure (titres
dedoublonnes, plan de defilement, position d'une ligne absolue) vit dans
``sapfx_common.table_control``.

Extrait de ``_grid.py`` (convention #13 : un fichier, un metier) : l'ALV et
les listes ABAP restent la-bas, les deux mixins se composent dans
:class:`SapEccLibrary`.
"""
from typing import TYPE_CHECKING, Any

from pythoncom import com_error
from robot.api import logger
from robot.api.types import Secret

from sapfx_common import table_control
from sapfx_common.com_safety import raise_if_session_is_lost
from sapfx_common.gui_element_id import GuiElementIdInput
from sapfx_common.robot_args import as_checked
from sapfx_common.tab_strip import relative_id


class TableControlKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Opère sur les GuiTableControl
    (tables de dynpro classiques), par titre de colonne visible."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        session: Any
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...
        def wait_until_busy_done(self, *args: Any, **kwargs: Any) -> Any: ...
        def _read_status_identity(self) -> Any: ...
        def select_from_list_by_label(self, element_id: Any, value: Any) -> Any: ...

    def read_table_control(self, table_id: GuiElementIdInput, max_rows=None):
        """Lit toutes les lignes remplies d'un table control en une liste de dictionnaires.

        Le table control est le tableau des écrans de saisie classiques, les postes d'une commande
        par exemple, là où une grille ALV affiche plutôt un résultat (`Read Grid`). Le keyword fait
        défiler le tableau pour tout lire, puis le remet où il était.

        Arguments :
        - ``table_id`` : l'identifiant du table control (voir `Trouver l'identifiant d'un élément`).
        - ``max_rows`` : le nombre de lignes à lire au plus. Sans lui, toutes. Une lecture coupée
          laisse un avertissement dans le journal.

        Rend un dictionnaire par ligne. Les clés sont les titres affichés, dans la langue de
        connexion. Une colonne sans titre prend son info-bulle, puis son nom technique, puis
        ``COL3`` d'après sa place comptée à partir de 1. Un titre répété devient ``Titre (2)``. Une
        case à cocher ou un bouton radio vaut ``X`` quand il est choisi, un texte vide sinon.

        L'écran réserve souvent plus de lignes qu'il n'en remplit. Celles de la fin, vides, sont
        retirées : la longueur de la liste compte les lignes remplies, au contraire de `Get Row
        Count`. Une ligne réservée où l'écran affiche un signe fixe, un ``=`` entre deux colonnes par
        exemple, reste dans la liste.

        Échoue quand l'élément n'est pas un table control (pour une grille ALV, le message renvoie au
        bon keyword), ou quand SAP refuse de défiler parce qu'une ligne commencée est incomplète.

        Exemple :
        | ${fields}=    `Read Table Control`    wnd[0]/usr/tabsTAB_STRIP/tabpDEF/ssubTS_SCREEN:SAPLSD41:2201/tblSAPLSD41TC0
        | Should Be Equal    ${fields}[1][Field]    CARRID
        | Should Be Equal    ${fields}[1][Key]    X
        """
        table = self._table_control(table_id)
        titles = table_control.unique_titles(self._table_column_titles(table))
        total = int(getattr(table, "RowCount", 0) or 0)
        if max_rows is not None and total > int(max_rows):
            logger.warn(
                "Table control '%s' reserves %s rows; reading at most %s "
                "(max_rows)." % (table_id, total, max_rows))
            total = int(max_rows)
        visible = int(getattr(table, "VisibleRowCount", 0) or 0)
        original = self._table_scroll_position(table)
        rows = []
        for position, first_local, count in table_control.window_plan(total, visible):
            table = self._table_window(table_id, position)
            exhausted = False
            for local in range(first_local, first_local + count):
                values = [self._cell_text(table, local, index)
                          for index, _ in enumerate(titles)]
                if all(value is None for value in values):
                    exhausted = True   # ligne réservée, jamais remplie : fin
                    break
                rows.append({title: (value or "")
                             for title, value in zip(titles, values, strict=True)})
            if exhausted:
                break
        self._scroll_table_to(table_id, original, best_effort=True)
        return table_control.drop_trailing_blank_rows(rows)

    def get_table_control_cell(self, table_id: GuiElementIdInput, row, column_title):
        """Lit une cellule d'un table control, le tableau des écrans de saisie classiques.

        Pour une grille ALV, prendre `Get Cell Value` ; pour une liste ABAP classique, `Read Abap
        List Rows`.

        Arguments :
        - ``table_id`` : l'identifiant du table control (voir `Trouver l'identifiant d'un élément`).
        - ``row`` : la ligne, comptée à partir de 0 depuis le début du tableau, même quand il a
          défilé. `Find Table Control Row` la trouve par son contenu.
        - ``column_title`` : le titre affiché en tête de colonne. Il change avec la langue de
          connexion : ``field:`` suivi du nom technique, ``field:DD03D-FIELDNAME`` par exemple, vaut
          dans toutes les langues.

        Rend le texte de la cellule. Une case à cocher ou un bouton radio rend ``X`` quand il est
        choisi, un texte vide sinon. Le tableau défile jusqu'à la ligne et y reste.

        Échoue quand la ligne n'est pas remplie, parce que l'écran en réserve plus qu'il n'en
        remplit, ou quand SAP refuse de défiler jusqu'à elle, parce qu'une ligne commencée est
        incomplète. Échoue aussi quand la colonne est inconnue ou désignée par un titre que
        plusieurs portent, en listant celles du tableau.

        Exemple :
        | ${element}=    `Get Table Control Cell`    wnd[0]/usr/tabsTAB_STRIP/tabpDEF/ssubTS_SCREEN:SAPLSD41:2201/tblSAPLSD41TC0    2    Data element
        | Should Be Equal    ${element}    S_CARRNAME
        """
        table = self._table_control(table_id)
        column = self._table_column_index(table, column_title, table_id)
        table, local = self._row_in_view(table_id, row)
        text = self._cell_text(table, local, column)
        if text is None:
            raise self._unfilled_row(table, table_id, row)
        return text

    def set_table_control_cell(self, table_id: GuiElementIdInput, row, column_title, value):
        """Écrit dans une cellule d'un table control, le tableau des écrans de saisie, puis la relit.

        C'est la correction d'un poste de commande ou d'une ligne de paramétrage. Pour ajouter une ou
        plusieurs lignes, prendre `Fill Table Control Rows` ; pour une grille ALV modifiable, `Set Cell
        Value`.

        Arguments :
        - ``table_id`` : l'identifiant du table control (voir `Trouver l'identifiant d'un élément`).
        - ``row`` : la ligne, comptée à partir de 0 depuis le début du tableau, même quand il a
          défilé.
        - ``column_title`` : le titre affiché en tête de colonne, ou ``field:`` suivi du nom
          technique, ``field:RSCSEL_255-SLOW_I`` par exemple, qui ne change pas avec la langue.
        - ``value`` : la valeur, écrite comme l'utilisateur la taperait, avec son format de date et
          de nombre (`Get User Formats` le donne). Un texte vide efface le champ. Pour une case à
          cocher, l'état voulu : ``True`` ou ``False``, ``X`` accepté. Pour une liste déroulante, le
          texte de l'entrée.

        Rend ``table_id``, tel qu'il a été donné. Rien n'est validé ni enregistré : envoyer Entrée
        par `Send Vkey` pour que SAP contrôle la valeur, puis enregistrer.

        Échoue quand la cellule relue porte autre chose, parce que la valeur dépasse la longueur du
        champ par exemple. Échoue aussi quand la cellule n'est pas modifiable, quand la ligne est
        réservée par l'écran sans être remplie, quand la colonne est inconnue, ou quand SAP refuse de
        défiler parce qu'une ligne commencée est incomplète. Un bouton radio est refusé : `Select
        Radio Button` le choisit par son identifiant.

        Exemple :
        | `Set Table Control Cell`    wnd[1]/usr/tabsTAB_STRIP/tabpSIVA/ssubSCREEN_HEADER:SAPLALDB:3010/tblSAPLALDBSINGLE    0    field:RSCSEL_255-SLOW_I    LH
        | ${value}=    `Get Table Control Cell`    wnd[1]/usr/tabsTAB_STRIP/tabpSIVA/ssubSCREEN_HEADER:SAPLALDB:3010/tblSAPLALDBSINGLE    0    field:RSCSEL_255-SLOW_I
        | Should Be Equal    ${value}    LH
        """
        table = self._table_control(table_id)
        column = self._table_column_index(table, column_title, table_id)
        table, local = self._row_in_view(table_id, row)
        try:
            cell = table.GetCell(local, column)
        except com_error:
            raise self._unfilled_row(table, table_id, row) from None
        self._write_table_cell(table_id, table, local, column, value, row, column_title, cell)
        return table_id

    def _write_table_cell(self, table_id, table, local, column, value, row, column_title, cell=None):
        """Écrit ``value`` dans la cellule affichée au rang ``local``, puis la relit."""
        if isinstance(value, Secret):
            raise ValueError("Un secret ne s'écrit pas dans une cellule de tableau, que l'écran montre en "
                             "clair : donner une valeur ordinaire à la colonne '%s'." % column_title)
        cell = cell or table.GetCell(local, column)
        kind = str(getattr(cell, "Type", "") or "")
        if kind == "GuiRadioButton":
            raise ValueError(
                "La cellule (ligne %s, colonne '%s') de '%s' est un bouton radio : le choisir par "
                "`Select Radio Button` avec son identifiant, que donne `Get Screen Signature`."
                % (row, column_title, table_id))
        if not getattr(cell, "Changeable", True):
            self.take_screenshot()
            raise AssertionError(
                "La cellule (ligne %s, colonne '%s') de '%s' n'est pas "
                "modifiable (Changeable=False) : colonne d'affichage, ou "
                "écran en mode consultation." % (row, column_title, table_id))
        if kind == "GuiComboBox":
            self.select_from_list_by_label(relative_id(cell.Id), value)     # relit la liste
            return
        checkbox = kind == "GuiCheckBox"
        wanted = ("X" if as_checked(value) else "") if checkbox else str(value)
        try:
            if checkbox:
                cell.Selected = bool(wanted)
            else:
                cell.Text = wanted
        except com_error as exc:
            self.take_screenshot()
            raise ValueError(
                "SAP GUI refuse la saisie de '%s' dans la cellule (ligne %s, colonne '%s') de '%s', "
                "de type %s (%s)." % (value, row, column_title, table_id, kind or "inconnu", exc)) from None
        if checkbox:
            self.wait_until_busy_done()     # une case peut porter une fonction, qui part à SAP
        read = str(self._cell_text(self.session.findById(table_id), local, column) or "")
        if read.strip() != wanted.strip():
            self.take_screenshot()
            if checkbox:
                raise AssertionError("La case (ligne %s, colonne '%s') de '%s' est restée %s." % (
                    row, column_title, table_id, "décochée" if wanted else "cochée"))
            raise AssertionError(
                "La cellule (ligne %s, colonne '%s') de '%s' porte '%s' après la saisie de '%s' : "
                "la valeur n'a pas été écrite telle quelle, trop longue pour le champ par exemple."
                % (row, column_title, table_id, read, value))

    def find_table_control_row(self, table_id: GuiElementIdInput, column_title, value,
                               ignore_case: bool = False):
        """Cherche dans un table control la première ligne dont une colonne porte une valeur.

        Le numéro trouvé sert ensuite à `Get Table Control Cell`, `Set Table Control Cell` ou
        `Select Table Row`. Pour une grille ALV, prendre `Find Row By Column Value`.

        Arguments :
        - ``table_id`` : l'identifiant du table control (voir `Trouver l'identifiant d'un élément`).
        - ``column_title`` : le titre affiché en tête de colonne, ou ``field:`` suivi du nom
          technique, ``field:DD03D-FIELDNAME`` par exemple, qui ne change pas avec la langue.
        - ``value`` : la valeur entière, écrite comme le tableau l'affiche. Un nombre se compare
          comme son texte. Pour une case à cocher ou un bouton radio, ``X`` ou un texte vide.
        - ``ignore_case`` : ``True`` ne tient pas compte des majuscules. Par défaut, elles comptent.

        Rend le numéro de la ligne, compté à partir de 0 depuis le début du tableau, ou -1 quand
        aucune ne correspond. Le keyword fait défiler le tableau pour chercher et le laisse à
        l'endroit où il s'est arrêté : un identifiant de cellule noté avant peut désigner une autre
        ligne ensuite. Échoue quand la colonne est inconnue ou quand plusieurs portent ce titre.

        Exemple :
        | ${row}=    `Find Table Control Row`    wnd[0]/usr/tabsTAB_STRIP/tabpDEF/ssubTS_SCREEN:SAPLSD41:2201/tblSAPLSD41TC0    field:DD03D-FIELDNAME    CARRNAME
        | Should Be Equal As Integers    ${row}    2
        """
        table = self._table_control(table_id)
        column = self._table_column_index(table, column_title, table_id)
        total = int(getattr(table, "RowCount", 0) or 0)
        visible = int(getattr(table, "VisibleRowCount", 0) or 0)
        wanted = str(value).lower() if ignore_case else str(value)
        for position, first_local, count in table_control.window_plan(total, visible):
            table = self._table_window(table_id, position)
            for local in range(first_local, first_local + count):
                cell = self._cell_text(table, local, column)
                if cell is None:
                    return -1   # fin des lignes remplies
                if (str(cell).lower() if ignore_case else str(cell)) == wanted:
                    return position + local
        return -1

    def _table_control(self, table_id):
        self.element_should_be_present(table_id)
        table = self.session.findById(table_id)
        if hasattr(table, "ColumnOrder"):
            raise ValueError(
                "Element '%s' est une grille ALV (GuiGridView) : utiliser "
                "Read Grid / Get Cell Value By Column Title, pas les keywords "
                "Table Control." % table_id)
        if not hasattr(table, "GetCell") or not hasattr(table, "Columns"):
            self.take_screenshot()
            raise ValueError(
                "Element '%s' n'est pas un GuiTableControl (ni GetCell ni "
                "Columns)." % table_id)
        return table

    def _table_column_index(self, table, column, table_id):
        """Index d'une colonne par son TITRE, ou par son NOM technique avec la
        forme ``field:<NOM>`` (locale-safe : le titre est traduit)."""
        return table_control.column_index(
            self._table_column_titles(table), self._table_column_names(table),
            column, table_id)

    @staticmethod
    def _table_column_names(table):
        """Noms techniques des colonnes (propriété ``Name``, le champ de
        dynpro), vides quand l'API n'en rend pas."""
        columns = table.Columns
        return [str(getattr(columns.ElementAt(index), "Name", "") or "").strip()
                for index in range(int(getattr(columns, "Count", 0) or 0))]

    def _table_column_titles(self, table):
        """Titres BRUTS des colonnes (Title, repli Tooltip puis Name) : la
        normalisation (COL<n>, doublons) vit dans ``sapfx_common.table_control``."""
        columns = table.Columns
        titles = []
        for index in range(int(getattr(columns, "Count", 0) or 0)):
            column = columns.ElementAt(index)
            titles.append((getattr(column, "Title", "")
                           or getattr(column, "Tooltip", "")
                           or getattr(column, "Name", "") or "").strip())
        return titles

    def _unfilled_row(self, table, table_id, row):
        """L'échec d'une cellule que l'écran n'a pas : une ligne réservée, jamais remplie."""
        self.take_screenshot()
        return AssertionError(
            "La ligne %s de '%s' n'est pas remplie : RowCount annonce %s "
            "lignes RÉSERVÉES par l'écran, pas remplies (piège des table "
            "controls). Read Table Control retourne les lignes réellement "
            "remplies : compter dessus pour borner les indices."
            % (row, table_id, getattr(table, "RowCount", "?")))

    @staticmethod
    def _cell_text(table, local_row, column):
        """Texte d'une cellule de table control, ou ``None`` si la cellule
        n'est pas MATÉRIALISÉE (``GetCell`` lève « invalid argument »).

        Constaté live (SE11/SNWD_PD) : ``RowCount`` annonce 47 lignes quand
        26 seulement sont remplies ; les lignes réservées n'ont aucune
        cellule. ``None`` distingue « cellule absente » (fin des données) de
        « cellule vide » (valeur légitime), ce dont dépendent l'arrêt de la
        lecture et l'échec actionnable de `Get Table Control Cell`.

        Une case ou un bouton radio n'a pas de texte à lui : son état se lit sur
        ``Selected`` et se rend en drapeau ABAP (``X``/vide), directement
        comparable à un champ drapeau du dictionnaire (KEYFLAG de DD03L)."""
        try:
            cell = table.GetCell(local_row, column)
            if getattr(cell, "Type", "") in ("GuiCheckBox", "GuiRadioButton"):
                return "X" if getattr(cell, "Selected", False) else ""
            return cell.Text
        except com_error as exc:
            raise_if_session_is_lost(exc, "la table n'a été lue qu'en partie")
            return None

    @staticmethod
    def _table_scroll_position(table):
        scrollbar = getattr(table, "VerticalScrollbar", None)
        if scrollbar is None:
            return 0
        return int(getattr(scrollbar, "Position", 0) or 0)

    def _row_in_view(self, table_id, row):
        """``(tableau, index local)`` de la ligne absolue ``row``, une fois affichée.

        SAP contrôle la saisie en cours avant de défiler, et la refuse parfois : la fenêtre reste
        alors en place (mesuré sur SEPM_SO, un poste sans article). L'index local se déduit donc de
        la position RELUE, sans quoi il désigne une autre ligne."""
        table = self.session.findById(table_id)
        row = int(row)
        visible = int(getattr(table, "VisibleRowCount", 0) or 0)
        position, local = table_control.window_for_row(
            row, int(getattr(table, "RowCount", 0) or 0), visible)
        if visible <= 0:
            return table, local
        first = self._table_scroll_position(table)
        if not first <= row < first + visible:
            table = self._scroll_table_to(table_id, position)
            first = self._table_scroll_position(table)
            if not first <= row < first + visible:
                self._refuse_scroll(table_id, row, first)
        return table, row - first

    def _table_window(self, table_id, position):
        """Le tableau, affiché exactement à partir de ``position`` (une fenêtre du plan de lecture)."""
        table = self._scroll_table_to(table_id, position)
        first = self._table_scroll_position(table)
        if first != position:
            self._refuse_scroll(table_id, position, first)
        return table

    def _refuse_scroll(self, table_id, row, first):
        self.take_screenshot()
        try:
            message = self._read_status_identity()["text"]
        except (AttributeError, KeyError, com_error):
            message = ""
        raise AssertionError(
            "Le tableau '%s' n'a pas défilé jusqu'à la ligne %s : il commence toujours à la ligne "
            "%s%s. SAP contrôle la saisie en cours avant de défiler : terminer ou corriger la ligne "
            "commencée, puis recommencer." % (
                table_id, row, first, ", et SAP dit « %s »" % message if message else ""))

    def _scroll_table_to(self, table_id, position, best_effort=False):
        """Positionne la scrollbar verticale puis *ré-acquiert* l'objet
        table : le défilement d'un table control est un aller-retour serveur
        qui invalide l'objet COM. Position déjà atteinte = aucun aller-retour.
        ``best_effort`` (restauration de fin de lecture) avale une erreur COM."""
        table = self.session.findById(table_id)
        scrollbar = getattr(table, "VerticalScrollbar", None)
        if scrollbar is None:
            return table
        # La scrollbar plafonne à `total - visible` : une position au-delà
        # lève un com_error (constaté live sur SE11). `window_plan` borne déjà
        # ses positions ; cette borne est le garde-fou défensif pour les
        # tables de saisie dont RowCount inclut des lignes virtuelles.
        maximum = getattr(scrollbar, "Maximum", None)
        if maximum is not None:
            position = min(int(position), int(maximum))
        if int(getattr(scrollbar, "Position", 0) or 0) == int(position):
            return table
        try:
            scrollbar.Position = int(position)
            self.wait_until_busy_done()
        except com_error as exc:
            raise_if_session_is_lost(exc, "la table n'a été lue qu'en partie")
            if not best_effort:
                raise
            return table
        return self.session.findById(table_id)
