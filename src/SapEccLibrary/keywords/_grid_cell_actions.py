"""Mixin *gestes de cellule et de ligne d'une grille ALV* : cliquer un lien ou un bouton,
cocher une case, sélectionner plusieurs lignes.

Mesuré le 2026-12-29 (SAP GUI 8.00) : ``Click`` et ``PressButton`` lèvent la même erreur
COM muette sur une cellule qui n'est ni un lien ni un bouton, donc la nature de la cellule
est lue AVANT le geste. Une case écrite par ``ModifyCheckBox`` reste sur le poste
jusqu'au prochain aller-retour ; une grille à sélection simple accepte à l'écran plusieurs
lignes que le programme ne recevra pas. Les deux sont tenus ici, jamais laissés à
l'appelant.
"""
import re
from typing import TYPE_CHECKING, Any

from pythoncom import com_error

from sapfx_common.gui_element_id import GuiElementIdInput
from sapfx_common.robot_args import as_checked

_RANGE = re.compile(r"^(\d+)(?:\s*-\s*(\d+))?$")
_SINGLE = "ListboxSingle"


def parse_rows(rows: Any) -> list[int]:
    """Les index d'une sélection de lignes, triés et sans doublon : un entier, une liste,
    ou l'écriture de SAP GUI (``0-2,5``). Une écriture illisible est refusée."""
    parts = [str(r) for r in rows] if isinstance(rows, (list, tuple, set)) else re.sub(r"[\[\]'\" ]", "", str(rows)).split(",")
    found: set[int] = set()
    for part in (p.strip() for p in parts):
        if not part:
            continue
        match = _RANGE.match(part)
        if match is None:
            raise ValueError("Lignes illisibles : %r. Attendu un index à partir de 0, une liste, "
                             "ou un intervalle comme 0-2,5." % (part,))
        first, last = int(match.group(1)), int(match.group(2) or match.group(1))
        if last < first:
            raise ValueError("Intervalle de lignes à l'envers : %r." % part)
        found.update(range(first, last + 1))
    return sorted(found)


def format_rows(rows: list[int]) -> str:
    """L'écriture de SAP GUI d'une liste d'index triés (``0-2,5``)."""
    groups: list[list[int]] = []
    for row in rows:
        if groups and row == groups[-1][1] + 1:
            groups[-1][1] = row
        else:
            groups.append([row, row])
    return ",".join(str(a) if a == b else "%d-%d" % (a, b) for a, b in groups)


class GridCellActionKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement.
        def _grid(self, table_id: Any) -> Any: ...
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...
        def wait_until_busy_done(self, *args: Any, **kwargs: Any) -> Any: ...

    def click_grid_cell(self, table_id: GuiElementIdInput, row_num: int, column):
        """Clique un lien ou un bouton placé dans une cellule d'une grille ALV.

        Certaines cellules réagissent à un clic simple : un numéro souligné qui ouvre un document,
        un bouton dessiné dans la colonne. Pour ouvrir le détail d'une ligne ordinaire, prendre
        `Double Click Grid Cell` ; pour cocher une case, `Set Grid Checkbox State`.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``row_num`` : la ligne, comptée à partir de 0. Elle est amenée à l'écran si elle n'y est
          pas.
        - ``column`` : l'identifiant technique de la colonne, ``CARRID`` par exemple (`Get Grid
          Column Ids` les liste).

        Le keyword attend la réponse de SAP, sans vérifier ce que le clic a ouvert : poursuivre par
        `Current Screen Should Be` ou `Modal Window Should Be Open`.

        Échoue avant tout clic quand la cellule n'est ni un lien ni un bouton ; le message donne les
        colonnes cliquables de la ligne. Échoue aussi quand la ligne ou la colonne n'existe pas.

        Exemple :
        | `Click Grid Cell`    wnd[0]/usr/cntlGRID1/shellcont/shell    1    CARRID
        | ${window}=    `Modal Window Should Be Open`    program=SAPMSDYP
        | `Dismiss Modal Window`
        """
        grid, row = self._grid_row(table_id, row_num)
        kind = self._cell_action(grid, row, column, table_id)
        if kind is None:
            self.take_screenshot()
            clickable = [c for c in self._grid_columns(grid) if self._cell_action(grid, row, c, table_id)]
            raise ValueError(
                "La cellule (%d, %s) de '%s' n'est ni un lien ni un bouton : un clic simple n'y "
                "fait rien. Colonnes cliquables de cette ligne : %s. Pour le détail d'une ligne : "
                "Double Click Grid Cell ; pour une case : Set Grid Checkbox State."
                % (row, column, table_id, clickable or "aucune"))
        if kind == "button":
            grid.PressButton(row, column)
        else:
            grid.Click(row, column)
        self.wait_until_busy_done()

    def set_grid_checkbox_state(self, table_id: GuiElementIdInput, row_num: int, column, checked):
        """Coche ou décoche une case d'une grille ALV, puis relit son état.

        La case doit être dans la grille. Pour une case posée sur l'écran, prendre `Select Checkbox`
        ou `Unselect Checkbox` ; pour une case d'un arbre à colonnes, `Set Tree Checkbox State`.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``row_num`` : la ligne, comptée à partir de 0. Elle est amenée à l'écran si elle n'y est
          pas.
        - ``column`` : l'identifiant technique de la colonne, ``CHECKBOX`` par exemple (`Get Grid
          Column Ids` les liste).
        - ``checked`` : l'état voulu, ``True`` ou ``False``, ``on`` ou ``off``. Une valeur vide est
          refusée, pour qu'une variable oubliée ne décoche rien.

        Une case déjà dans l'état voulu n'est pas touchée. Sinon, le changement est transmis au
        programme et le keyword attend la réponse de SAP. Rien n'est enregistré : c'est à faire
        ensuite. Pour lire une case sans la changer, `Get Cell Value` : ``X`` veut dire cochée.

        Échoue quand la cellule n'est pas une case, en donnant les cases de la ligne, ou quand la
        case est protégée.

        Exemple :
        | `Set Grid Checkbox State`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    0    CHECKBOX    True
        | ${value}=    `Get Cell Value`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    0    CHECKBOX
        | Should Be Equal    ${value}    X
        """
        wanted = as_checked(checked)
        grid, row = self._grid_row(table_id, row_num)
        kind = self._cell_type(grid, row, column, table_id)
        if kind != "CheckBox":
            self.take_screenshot()
            raise ValueError("La cellule (%d, %s) de '%s' n'est pas une case à cocher (type %s), ou "
                             "elle a été désactivée par le programme. Cases de cette ligne : %s."
                             % (row, column, table_id, kind,
                                [c for c in self._grid_columns(grid)
                                 if grid.GetCellType(row, c) == "CheckBox"] or "aucune"))
        if bool(grid.GetCellCheckBoxChecked(row, column)) is wanted:
            return
        if not grid.GetCellChangeable(row, column):
            self.take_screenshot()
            raise ValueError("La case (%d, %s) de '%s' est protégée : grille en affichage, ou "
                             "case verrouillée par le programme." % (row, column, table_id))
        grid.ModifyCheckBox(row, column, wanted)
        grid.TriggerModified()
        self.wait_until_busy_done()
        if bool(self._grid(table_id).GetCellCheckBoxChecked(row, column)) is not wanted:
            self.take_screenshot()
            raise AssertionError("La case (%d, %s) de '%s' est restée %s."
                                 % (row, column, table_id, "décochée" if wanted else "cochée"))

    def select_grid_rows(self, table_id: GuiElementIdInput, rows):
        """Sélectionne une ou plusieurs lignes d'une grille ALV, puis vérifie la sélection.

        À faire avant un bouton qui agit sur les lignes choisies. La nouvelle sélection remplace la
        précédente. Pour choisir une ligne par son contenu, prendre `Select Row By Column Value` ;
        pour un table control, `Select Table Row`.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``rows`` : les lignes, comptées à partir de 0. Une seule (``3``), plusieurs (``0,2,5``),
          un intervalle (``0-2,5``), ``all`` pour toutes, ``none`` pour tout désélectionner.

        Rend la liste des numéros de ligne sélectionnés, relus sur la grille : ``[0, 1, 2, 5]`` pour
        ``0-2,5``.

        Échoue quand une ligne demandée dépasse la fin de la grille, ou quand la grille n'accepte
        qu'une ligne à la fois et qu'on en demande plusieurs.

        Exemple :
        | ${rows}=    `Select Grid Rows`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    0-2,5
        | Should Be Equal    ${rows}    ${{ [0, 1, 2, 5] }}
        """
        grid = self._grid(table_id)
        total = int(grid.RowCount)
        word = str(rows).strip().lower()
        wanted = list(range(total)) if word == "all" else [] if word == "none" else parse_rows(rows)
        if not wanted and word not in ("all", "none"):
            raise ValueError("Aucune ligne demandée : donner des index, all, ou none pour tout "
                             "désélectionner.")
        if wanted and wanted[-1] >= total:
            raise ValueError("Ligne %d demandée, la grille '%s' en porte %d (index 0 à %d)."
                             % (wanted[-1], table_id, total, total - 1))
        if len(wanted) > 1 and str(grid.SelectionMode) == _SINGLE:
            raise ValueError("La grille '%s' est à sélection simple : elle ne prend qu'une ligne, "
                             "%d demandées." % (table_id, len(wanted)))
        try:
            grid.SelectedRows = format_rows(wanted)
        except com_error as exc:
            self.take_screenshot()
            raise ValueError("Lignes %s refusées par la grille '%s' (%s)."
                             % (format_rows(wanted), table_id, exc)) from None
        selected = parse_rows(grid.SelectedRows)
        if selected != wanted:
            self.take_screenshot()
            raise AssertionError("Lignes %s demandées dans '%s', sélection relue : %s."
                                 % (format_rows(wanted), table_id, format_rows(selected) or "aucune"))
        return selected

    def get_selected_grid_rows(self, table_id: GuiElementIdInput):
        """Donne les numéros des lignes sélectionnées dans une grille ALV.

        Sert à vérifier une sélection faite par un autre geste, un bouton « Tout sélectionner » par
        exemple. Après `Select Grid Rows`, la vérification est déjà faite.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).

        Rend une liste de numéros, comptés à partir de 0, vide quand rien n'est sélectionné. Échoue
        quand l'élément n'est pas une grille ALV.

        Exemple :
        | `Select Grid Rows`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    1,3
        | ${rows}=    `Get Selected Grid Rows`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell
        | Should Be Equal    ${rows}    ${{ [1, 3] }}
        """
        return parse_rows(self._grid(table_id).SelectedRows or "")

    # -- lecture d'une cellule ----------------------------------------------------

    @staticmethod
    def _grid_columns(grid: Any) -> list[str]:
        return [str(c) for c in grid.ColumnOrder]

    def _grid_row(self, table_id: Any, row_num: Any) -> tuple[Any, int]:
        """La grille et la ligne, amenée dans la fenêtre : une ligne que la grille n'a pas
        chargée se lit vide et ne se clique pas."""
        grid, row = self._grid(table_id), int(row_num)
        total = int(grid.RowCount)
        if not 0 <= row < total:
            raise ValueError("Ligne %d demandée, la grille '%s' en porte %d (index à partir de 0)."
                             % (row, table_id, total))
        first, height = int(grid.FirstVisibleRow), int(grid.VisibleRowCount)
        if not first <= row < first + max(height, 1):
            grid.FirstVisibleRow = row
            self.wait_until_busy_done()
            grid = self._grid(table_id)
        return grid, row

    def _cell_type(self, grid: Any, row: int, column: Any, table_id: Any) -> str:
        try:
            return str(grid.GetCellType(row, column))
        except com_error:
            self.take_screenshot()
            raise ValueError("La grille '%s' n'a pas de colonne %r. Colonnes : %s."
                             % (table_id, column, self._grid_columns(grid))) from None

    def _cell_action(self, grid: Any, row: int, column: Any, table_id: Any) -> "str | None":
        if self._cell_type(grid, row, column, table_id) == "Button":
            return "button"
        return "link" if grid.IsCellHotspot(row, column) else None
