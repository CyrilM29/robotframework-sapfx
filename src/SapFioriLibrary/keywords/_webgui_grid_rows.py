"""UNE ligne d'une grille ALV du WebGUI, désignée par la valeur d'une colonne : trouvée, ouverte ou choisie.

Le miroir, dans le navigateur, de `Find Row By Column Value` et des keywords de ligne des tables UI5. Une position
désigne une autre ligne dès que la liste change ; une clé, non. La page ne porte qu'une partie des lignes : la recherche
descend jusqu'à celle qu'on veut, puis la met sous les yeux.

La sélection se lit et se clique sur la cellule grise en tête de ligne, qui porte le SID ``.../row[N]/`` sans cellule.
Ctrl+clic, et non un clic : un clic seul remplacerait le choix déjà fait.
"""
import difflib
import time
from typing import TYPE_CHECKING, Any

from robot.utils import timestr_to_secs

from sapfx_common.polling import poll_until
from sapfx_common.robot_args import as_checked

from ._base import PermanentFailure
from ._table_rows import wanted_value
from ._webgui_grid_full_read import wanted_columns
from ._webgui_grid_scroll import STEP_SECS

_LISTED_VALUES = 10


class WebguiGridRowKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : la ligne d'une grille WebGUI."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        ui5_timeout: Any
        def _await_last_answer(self, budget: float) -> float: ...
        def _click_within(self, css: str, budget: Any = None, modifiers: tuple = (), **options: Any) -> None: ...
        def _collect_webgui_rows(self, sid: str, rows: dict, wanted: int, budget: float) -> int: ...
        def _double_click_webgui_cell(self, sid: str, number: int, column: int, budget: float) -> None: ...
        def _show_webgui_grid_row(self, sid: str, number: int, budget: float) -> None: ...
        def _webgui_grid_payload(self, sid: Any) -> dict: ...
        def read_webgui_grid(self, sid: Any = "", timeout: Any = None) -> dict: ...

    def find_webgui_grid_row(self, column, value, *, sid="", timeout=None) -> dict:
        """Trouve la ligne d'une grille ALV du WebGUI dont une colonne porte une valeur donnée, et l'amène à
        l'écran.

        La grille ALV est le tableau à colonnes des transactions SAP. Dans le navigateur, elle ne porte que ses
        premières lignes : le keyword descend jusqu'à celle qu'on cherche. Pour l'ouvrir ou la sélectionner,
        `Double Click Webgui Grid Row` et `Select Webgui Grid Row` la cherchent eux-mêmes ; pour lire toutes
        les lignes, prendre `Read Full Webgui Grid`.

        Arguments :
        - ``column`` : le nom technique de la colonne (``WAERS``), ou le titre affiché.
        - ``value`` : la valeur entière de la cellule, telle que l'écran l'affiche : une date ou un nombre au
          format de l'utilisateur. De préférence une clé. Une valeur vide est refusée.
        - ``sid`` : l'identifiant de la grille, quand l'écran en porte plusieurs.
        - ``timeout`` : combien de temps chercher au plus ; sans lui, le délai par défaut (voir `Attendre la
          page`). Compter 25 secondes par millier de lignes à descendre.

        Rend un dictionnaire : ``cells`` (le texte de chaque colonne, par nom technique), ``selected``
        (sélectionnée ou non) et ``index``, sa place à partir de 0.

        Échoue quand aucune ligne ne porte la valeur, en donnant les valeurs lues et la plus proche, et quand
        deux lignes déjà lues la portent. Une autre plus bas, que la page ne montre pas encore, n'est pas vue :
        désigner la ligne par une clé.

        Exemple :
        | `Run Webgui Transaction`    SE16
        | `Fill Webgui Fields`    Table Name=TCURC
        | `Send Webgui Vkey`    Enter
        | `Send Webgui Vkey`    F8
        | ${row}=    `Find Webgui Grid Row`    WAERS    EUR
        | Should Be Equal    ${row}[cells][ISOCD]    EUR
        """
        return self._find_webgui_row(column, value, sid, self._webgui_row_budget(timeout))["row"]

    def double_click_webgui_grid_row(self, column, value, *, clicked_column=None, sid="", timeout=None) -> dict:
        """Double-clique la ligne d'une grille ALV du WebGUI dont une colonne porte une valeur donnée, pour
        ouvrir son détail.

        C'est le geste qui ouvre une ligne dans une transaction SAP : la fenêtre de détail de SE16, le document
        derrière une ligne de rapport. Le keyword cherche la bonne ligne, l'amène à l'écran, puis attend la
        réponse de SAP. Pour la sélectionner avant un bouton, prendre `Select Webgui Grid Row`.

        Arguments :
        - ``column`` : le nom technique de la colonne (``WAERS``), ou le titre affiché.
        - ``value`` : la valeur entière de la cellule, telle que l'écran l'affiche. De préférence une clé.
        - ``clicked_column`` : la colonne à double-cliquer, quand le rapport ouvre autre chose selon la colonne.
          Sans lui, celle de la recherche.
        - ``sid`` : l'identifiant de la grille, quand l'écran en porte plusieurs.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir `Attendre la
          page`).

        Rend la ligne telle que lue avant le geste, dans le dictionnaire de `Find Webgui Grid Row`.

        Échoue dans les mêmes cas que lui, et tout de suite quand une fenêtre couvre la grille : `Dismiss Webgui
        Windows` la referme. Un rapport qui n'ouvre rien ne se plaint pas : vérifier l'écran obtenu, par `Sid
        Should Be Visible` par exemple.

        Exemple :
        | `Run Webgui Transaction`    SE16
        | `Fill Webgui Fields`    Table Name=TCURC
        | `Send Webgui Vkey`    Enter
        | `Send Webgui Vkey`    F8
        | `Double Click Webgui Grid Row`    WAERS    EUR
        | ${detail}=    `Read Webgui Grid`    sid=wnd[1]/usr/cntlGRID/shellcont/shell
        | Should Contain    ${{ str($detail['rows']) }}    EUR
        """
        budget = self._webgui_row_budget(timeout)
        found = self._find_webgui_row(column, value, sid, budget, clicked_column)
        grid = found["grid"]
        self._double_click_webgui_cell(grid["sid"], found["number"], grid["columns"].index(found["clicked"]), budget)
        return found["row"]

    def select_webgui_grid_row(self, column, value, *, selected: Any = True, sid="", timeout=None) -> dict:
        """Sélectionne la ligne d'une grille ALV du WebGUI dont une colonne porte une valeur donnée.

        À prendre avant un bouton qui agit sur les lignes choisies, Afficher ou Supprimer par exemple. Le geste
        est un Ctrl+clic sur la case grise en tête de ligne : les lignes déjà choisies le restent, un appel par
        ligne. Pour ouvrir le détail d'une ligne, prendre `Double Click Webgui Grid Row`.

        Arguments :
        - ``column`` : le nom technique de la colonne (``WAERS``), ou le titre affiché.
        - ``value`` : la valeur entière de la cellule, telle que l'écran l'affiche. De préférence une clé.
        - ``selected`` : ``${True}`` par défaut ; ``${False}`` retire la ligne du choix.
        - ``sid`` : l'identifiant de la grille, quand l'écran en porte plusieurs.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir `Attendre la
          page`).

        Rend la ligne relue après le geste, dans le dictionnaire de `Find Webgui Grid Row`. Une ligne déjà dans
        le bon état n'est pas cliquée. Presser ensuite le bouton voulu, par `Click Sid` ou `Send Webgui Vkey`.

        Échoue dans les mêmes cas que lui, quand la grille n'a pas de case de sélection, et quand la page ne
        montre pas le choix.

        Exemple :
        | `Run Webgui Transaction`    SE16
        | `Fill Webgui Fields`    Table Name=TCURC
        | `Send Webgui Vkey`    Enter
        | `Send Webgui Vkey`    F8
        | `Select Webgui Grid Row`    WAERS    EUR
        | ${row}=    `Select Webgui Grid Row`    WAERS    USD
        | Should Be True    ${row}[selected]
        """
        selected, budget = as_checked(selected), self._webgui_row_budget(timeout)
        found = self._find_webgui_row(column, value, sid, budget)
        row, number, grid = found["row"], found["number"], found["grid"]
        if row["selected"] == selected:
            return row
        selector = found["selectors"].get(str(number))
        if not selector:
            raise PermanentFailure("La grille WebGUI '%s' n'a pas de case de sélection en tête de ligne : elle ne laisse pas "
                                   "choisir une ligne. Pour l'ouvrir, `Double Click Webgui Grid Row`." % grid["sid"])
        from Browser.utils.data_types import KeyboardModifier
        self._click_within('[id="%s"]' % selector, budget, modifiers=(KeyboardModifier.Control,))

        def settled() -> bool:
            row["selected"] = number in self._webgui_grid_payload(grid["sid"])["selected_rows"]
            return row["selected"] == selected

        if not poll_until(settled, budget, step=min(float(self.poll_interval), STEP_SECS)):
            raise AssertionError("La ligne %s='%s' de la grille WebGUI '%s' est restée %s après le clic, pendant %g s." % (
                column, value, grid["sid"], "non sélectionnée" if selected else "sélectionnée", budget))
        return row

    # -- internes -------------------------------------------------------------

    def _webgui_row_budget(self, timeout: Any) -> float:
        return float(timestr_to_secs(self.ui5_timeout if timeout is None else timeout))

    def _find_webgui_row(self, column: Any, value: Any, sid: Any, budget: float, clicked: Any = None) -> dict:
        """La ligne qui porte la valeur, à l'écran, relue après le défilement."""
        wanted, deadline = wanted_value(value), time.monotonic() + budget
        self._await_last_answer(budget)
        grid = self.read_webgui_grid(sid, timeout=budget)
        key = wanted_columns(grid, [str(column)])[str(column)]
        clicked = key if clicked is None else wanted_columns(grid, [str(clicked)])[str(clicked)]
        number = self._descend_to_webgui_row(grid, key, wanted, budget, deadline)
        self._show_webgui_grid_row(grid["sid"], number, max(1.0, deadline - time.monotonic()))
        payload = self._webgui_grid_payload(grid["sid"])
        cells = dict(zip(payload["row_numbers"], payload["rows"], strict=True)).get(number, {})
        if cells.get(key) != wanted:
            raise AssertionError("La ligne %s='%s' de la grille WebGUI '%s' a changé pendant la recherche. Recommencer quand "
                                 "les données ne bougent plus." % (key, wanted, grid["sid"]))
        return {"grid": grid, "number": number, "clicked": clicked, "selectors": payload["selectors"], "row": {
            "index": number - 1, "selected": number in payload["selected_rows"], "cells": cells}}

    def _descend_to_webgui_row(self, grid: dict, key: str, wanted: str, budget: float, deadline: float) -> int:
        """Le numéro de la ligne cherchée : les lignes de la page d'abord, puis depuis le haut de la grille."""
        rows: dict[int, dict[str, str]] = {}
        number, total = min(grid["row_numbers"], default=1), int(grid["declared_rows"] or 0)
        while True:
            left = deadline - time.monotonic()
            try:
                total = self._collect_webgui_rows(grid["sid"], rows, number, max(0.1, left))
            except PermanentFailure:
                raise
            except AssertionError:
                if time.monotonic() < deadline or not rows:
                    raise
            found = [n for n, row in rows.items() if row.get(key) == wanted]
            if len(found) > 1:
                raise AssertionError("%d lignes de la grille WebGUI '%s' portent '%s' dans la colonne %s (lignes %s, comptées à "
                                     "partir de 0) : la désigner par une clé." % (len(found), grid["sid"], wanted, key, ", ".join(
                                         str(n - 1) for n in sorted(found)[:_LISTED_VALUES])))
            if found:
                return found[0]
            number = next(n for n in range(1, len(rows) + 2) if n not in rows)
            if number > total or time.monotonic() >= deadline:
                raise AssertionError(_missing_row(grid["sid"], key, wanted, rows, total, budget))


def _missing_row(sid: str, key: str, wanted: str, rows: dict, total: int, budget: float) -> str:
    values = [rows[number].get(key, "") for number in sorted(rows)]
    close = difflib.get_close_matches(wanted, values, n=1)
    listed = ", ".join(repr(value) for value in values[:_LISTED_VALUES]) or "aucune"
    more = " et %d autres" % (len(values) - _LISTED_VALUES) if len(values) > _LISTED_VALUES else ""
    late = "" if len(rows) >= total else (" La recherche s'est arrêtée au bout de %g s : filtrer la liste, ou donner plus de temps "
                                          "avec timeout=." % budget)
    return "Aucune ligne de la grille WebGUI '%s' ne porte '%s' dans la colonne %s, sur %d ligne(s) lue(s) de %d.%s%s Valeurs lues : %s%s." % (
        sid, wanted, key, len(rows), total, " La plus proche : %r." % close[0] if close else "", late, listed, more)
