"""Les lignes d'une grille ALV, règles communes aux keywords de grille.

SAP GUI tait trois choses : une ligne pas encore chargée se lit vide sans erreur, la ligne -1
rend le TITRE de la colonne, et une ligne au-delà de la fin lève la même erreur COM qu'une
colonne inconnue. Chacune se règle ici une fois, pour toutes les lectures de cellule.
"""
from typing import Any, Optional

from pythoncom import com_error


class GridNotLoadedError(RuntimeError):
    """Un relevé de grille porte des lignes que l'ALV n'avait pas chargées."""


def checked_row(row_num: Any, table_id: Any) -> int:
    """Le numéro de ligne, refusé avant tout geste quand il est négatif."""
    row = int(row_num)
    if row < 0:
        raise ValueError(
            "Ligne %d refusée pour '%s' : les lignes se comptent à partir de 0. -1 est ce que rend "
            "`Find Row By Column Value` quand aucune ligne ne porte la valeur : contrôler son "
            "résultat avant de s'en servir." % (row, table_id))
    return row


def on_screen(grid: Any, row: int) -> bool:
    """Vrai quand la fenêtre de la grille montre la ligne, donc quand elle est chargée."""
    first = int(getattr(grid, "FirstVisibleRow", 0) or 0)
    return first <= row < first + int(getattr(grid, "VisibleRowCount", 0) or 0)


def load_rows(grid: Any, table_id: Any, first: int, last: int, step: Optional[int] = None) -> None:
    """Fait défiler la grille de ``first`` à ``last``, seul geste qui charge ses lignes, puis la
    remet où elle était."""
    height = step or int(getattr(grid, "VisibleRowCount", 0) or 0) or max(last - first + 1, 1)
    original = getattr(grid, "FirstVisibleRow", 0)
    try:
        for row in range(first, last + 1, height):
            grid.FirstVisibleRow = row
    except (AttributeError, com_error) as exc:
        raise GridNotLoadedError(
            "La grille '%s' refuse de défiler jusqu'à la ligne %d pour la charger (%s) : une ligne "
            "qui s'y lit vide n'est pas forcément vide." % (table_id, row, exc)) from None
    finally:
        try:
            grid.FirstVisibleRow = original
        except (AttributeError, com_error):
            pass


def missing_cell_message(grid: Any, table_id: Any, row: int, column: Any) -> str:
    """Pourquoi SAP GUI ne trouve pas une cellule : la ligne, ou la colonne."""
    total = int(grid.RowCount)
    if row >= total:
        return ("Aucune ligne %d dans la grille '%s' : elle en porte %d, comptées à partir de 0."
                % (row, table_id, total))
    return unknown_column_message(grid, table_id, column) or (
        "SAP GUI refuse la cellule (%d, %s) de la grille '%s'." % (row, column, table_id))


def unknown_column_message(grid: Any, table_id: Any, column: Any) -> str:
    """L'échec d'une colonne que la grille n'a pas, avec les siennes ; vide quand elle l'a."""
    columns = [str(name) for name in grid.ColumnOrder]
    if str(column) in columns:
        return ""
    return ("Cannot find Column_id '%s'. Colonnes de la grille '%s' : %s."
            % (column, table_id, ", ".join(columns)))
