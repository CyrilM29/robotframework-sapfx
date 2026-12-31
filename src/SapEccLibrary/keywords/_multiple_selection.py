"""Mixin : la sélection multiple d'un critère d'écran de sélection.

Le dialogue « Multiple Selection » (``SAPLALDB/3000``) est le même derrière le
bouton à droite de TOUT critère : SE16, un rapport de SE38, le filtre d'une
grille ALV. Ses pièges, mesurés le 2026-12-25 sur a4h (754, SAP GUI 8.00), et
que l'appelant n'a pas à connaître :

- il rouvre avec les valeurs déjà posées : n'écrire que les siennes laisse les
  anciennes à leur suite, et la sélection vise alors plus que demandé ;
- sa table se défile, et sa barre plafonne : la position atteinte est relue, la
  valeur s'écrit à l'index local qui lui correspond (demander la ligne 8 d'une
  table de 8 lignes visibles rend la position 7, où l'index 0 porte déjà une
  valeur) ;
- la cellule est un champ simple ou un champ avec aide selon la donnée (un
  montant n'a pas d'aide) : elle se prend par sa position, pas par son type ;
- une valeur refusée par SAP ouvre un message PAR-DESSUS le dialogue, et
  l'annuler après un changement ouvre une question (« Copy changes? ») ;
- une étoile n'est un motif que dans une valeur : dans un INTERVALLE, SAP la
  compare comme un caractère, sans le dire (``A*`` à ``L*`` perd ``LH``).

Extrait de ``_se16.py`` le 2026-12-25 (convention #13) : ce n'est pas un écran
de SE16.
"""
import re
from typing import TYPE_CHECKING, Any, Mapping, Optional, Sequence

from pythoncom import com_error

from sapfx_common.gui_element_id import GuiElementIdInput

# Dialogue standard, stable par version : ses ids appartiennent à la bibliothèque.
_FIRST_CRITERION_BUTTON = "wnd[0]/usr/btn%_I1_%_APP_%-VALU_PUSH"
_WINDOW_OF = re.compile(r"^wnd\[(\d+)\]/")
# Un critère ``NOM`` porte ses bornes ``NOM-LOW`` et ``NOM-HIGH``, et le bouton
# ``%_NOM_%_APP_%-VALU_PUSH`` (mesuré sur SE16, SE38, BUPA_DEL et un filtre ALV).
_BOUND_FIELD = re.compile(r"/c?txt([^/]+)-(?:LOW|HIGH)$")
# Les quatre onglets : valeurs et intervalles retenus, puis exclus. La colonne 0
# de chaque table porte le bouton de l'opérateur, les bornes suivent.
_TAB = "wnd[%s]/usr/tabsTAB_STRIP/tabp"
_VALUES = "SIVA/ssubSCREEN_HEADER:SAPLALDB:3010/tblSAPLALDBSINGLE"
_RANGES = "INTL/ssubSCREEN_HEADER:SAPLALDB:3020/tblSAPLALDBINTERVAL"
_EXCLUDED_VALUES = "NOSV/ssubSCREEN_HEADER:SAPLALDB:3030/tblSAPLALDBSINGLE_E"
_EXCLUDED_RANGES = "NOINT/ssubSCREEN_HEADER:SAPLALDB:3040/tblSAPLALDBINTERVAL_E"
_ACCEPT = "wnd[%s]/tbar[0]/btn[8]"
_EMPTY = "wnd[%s]/tbar[0]/btn[16]"          # les quatre onglets, exclusions comprises
_MESSAGE_LINE = "wnd[%s]/usr/txtMESSTXT%s"


class MultipleSelectionKeywords:
    """Mixin ajouté à :class:`SapEccLibrary` : une liste de valeurs dans un
    critère d'écran de sélection."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement.
        session: Any
        def _abandon_dialog(self, *args: Any, **kwargs: Any) -> None: ...
        def _scroll_table_to(self, *args: Any, **kwargs: Any) -> Any: ...
        def _table_scroll_position(self, *args: Any, **kwargs: Any) -> int: ...
        def click_element(self, *args: Any, **kwargs: Any) -> Any: ...
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...
        def wait_until_busy_done(self, *args: Any, **kwargs: Any) -> Any: ...
        def wait_until_element_present(self, *args: Any, **kwargs: Any) -> Any: ...

    def fill_multiple_selection(self, values: Any = None,
                                button_id: GuiElementIdInput = _FIRST_CRITERION_BUTTON,
                                ranges: Optional[dict] = None, excluded: Any = None,
                                excluded_ranges: Optional[dict] = None):
        """Donne à un critère d'un écran de sélection une liste de valeurs, des intervalles et des
        exclusions.

        Un écran de sélection est celui où SAP demande les critères avant de lancer un rapport ou
        d'afficher une table. Chaque critère a un bouton _Multiple Selection_, qui ouvre une fenêtre
        à quatre onglets. Le keyword l'ouvre, la vide, la remplit et la valide. Pour une seule
        valeur, `Input Text` suffit.

        Arguments :
        - ``values`` : les valeurs à retenir, en liste (``Create List``). Un motif comme ``A*``
          convient. Un texte seul est refusé.
        - ``button_id`` : le critère, par l'identifiant de son bouton ou d'un de ses deux champs (ce
          que donne `Get Se16 Selection Criteria`). Sans lui, le premier critère de SE16.
        - ``ranges`` : les intervalles à retenir, bornes comprises, dans un dictionnaire (``Create
          Dictionary``) où chacun s'écrit ``basse=haute``, ``AA=AZ`` par exemple. Une borne basse
          vide veut dire « jusqu'à ».
        - ``excluded`` : les valeurs à écarter, en liste.
        - ``excluded_ranges`` : les intervalles à écarter, écrits comme ``ranges``.

        Au moins un des quatre est nécessaire. Des exclusions seules retiennent tout le reste. Ce
        que le critère contenait avant est remplacé, et les valeurs vides sont ignorées. Écrire une
        valeur comme SAP l'affiche : `Get User Formats` donne le format des dates et des nombres.

        Échoue quand SAP refuse une valeur, avec son message, et quand elle est trop longue pour le
        champ. La fenêtre est alors refermée et l'ancienne sélection reste en place. Un motif dans
        un intervalle est refusé aussi, car SAP y lirait l'étoile comme un caractère ordinaire.

        Exemple :
        | `Reach Se16 Selection Screen`    SCARR
        | @{carriers}=    Create List    AA    LH    UA
        | `Fill Multiple Selection`    ${carriers}
        | ${n}=    `Count Entries On Current Selection Screen`
        | Should Be Equal As Integers    ${n}    3
        | &{ranges}=    Create Dictionary    AA=AZ    LH=QF
        | @{excluded}=    Create List    AZ
        | `Fill Multiple Selection`    ranges=${ranges}    excluded=${excluded}
        | ${n}=    `Count Entries On Current Selection Screen`
        | Should Be Equal As Integers    ${n}    8
        """
        rows = {_VALUES: _wanted_values(values, "values"),
                _RANGES: _wanted_ranges(ranges, "ranges"),
                _EXCLUDED_VALUES: _wanted_values(excluded, "excluded"),
                _EXCLUDED_RANGES: _wanted_ranges(excluded_ranges, "excluded_ranges")}
        if not any(rows.values()):
            raise AssertionError("fill_multiple_selection: no value provided.")
        button_id = _BOUND_FIELD.sub(r"/btn%_\1_%_APP_%-VALU_PUSH", str(button_id))
        opener = _WINDOW_OF.match(button_id)
        window = int(opener.group(1)) + 1 if opener else 1
        self.click_element(button_id)
        self.wait_until_busy_done()
        self.wait_until_element_present((_TAB % window) + _VALUES)
        try:
            self._press_in_dialog(_EMPTY % window)
            for table, wanted in rows.items():
                if wanted:
                    self._open_selection_tab(window, table)
                    self._write_selected_values((_TAB % window) + table, wanted)
            self._press_in_dialog(_ACCEPT % window)
            self._refuse_unaccepted_selection(window)
        except Exception:
            self.take_screenshot()
            self._abandon_dialog(window)
            raise

    def _open_selection_tab(self, window: int, table: str) -> None:
        """Un onglet n'a ses champs qu'une fois ouvert."""
        self.session.findById((_TAB % window) + table.split("/", 1)[0]).Select()
        self.wait_until_busy_done()

    def _press_in_dialog(self, button_id: str) -> None:
        self.session.findById(button_id).Press()
        self.wait_until_busy_done()

    def _write_selected_values(self, table_id: str, values: Sequence[tuple[str, ...]]) -> None:
        """Une valeur, ou un intervalle, par ligne, fenêtre par fenêtre : l'index local se déduit
        de la position RELUE, jamais de celle demandée."""
        capacity = int(getattr(self.session.findById(table_id), "VisibleRowCount", 0) or 0) or 1
        row = 0
        while row < len(values):
            try:
                table = self._scroll_table_to(table_id, row)
            except com_error as failure:
                raise AssertionError(_scroll_refused(len(values), capacity, row, failure)) from failure
            offset = row - self._table_scroll_position(table)
            if not 0 <= offset < capacity:
                raise AssertionError(_scroll_refused(
                    len(values), capacity, row, "stayed at %s" % (row - offset)))
            window = values[row:row + capacity - offset]
            for local, bounds in enumerate(window, offset):
                for column, value in enumerate(bounds, 1):
                    self._write_selected_value(table, local, column, value)
            row += len(window)

    @staticmethod
    def _write_selected_value(table: Any, local_row: int, column: int, value: str) -> None:
        cell = table.GetCell(local_row, column)
        try:
            cell.Text = value
            kept = str(cell.Text).strip()
        except com_error:
            kept = None
        if kept != value:
            raise ValueError(
                "fill_multiple_selection: the field does not take the value %r (at most %s "
                "characters). The previous selection is kept."
                % (value, getattr(cell, "MaxLength", "?")))

    def _refuse_unaccepted_selection(self, window: int) -> None:
        if self.session.findById("wnd[%s]" % window, False) is None:
            return
        message = self._message_over(window)
        if message:
            raise ValueError(
                "fill_multiple_selection: SAP refuses the selection: %s. Write a value as SAP "
                "displays it (`Get User Formats`). The previous selection is kept." % message)
        raise AssertionError(
            "fill_multiple_selection: the dialog is still open after taking over the "
            "selection; perceive it with Get Screen Signature before retrying.")

    def _message_over(self, window: int) -> str:
        """Le texte du message ouvert par-dessus le dialogue, vide sans message."""
        lines = []
        for index in range(1, 10):
            line = self.session.findById(_MESSAGE_LINE % (window + 1, index), False)
            if line is None:
                break
            lines.append(str(getattr(line, "Text", "") or "").strip())
        return " ".join(filter(None, lines))


def _scroll_refused(total: int, capacity: int, row: int, cause: Any) -> str:
    return ("fill_multiple_selection: %s values need scrolling beyond the visible window (%s "
            "rows) but the dialog refused to scroll to row %s (%s). Split the list into batches "
            "of at most %s." % (total, capacity, row, cause, capacity))


def _wanted_values(values: Any, name: str) -> list[tuple[str, ...]]:
    """Les valeurs demandées, une par ligne du dialogue, sans les vides."""
    if isinstance(values, str):
        raise AssertionError(
            "fill_multiple_selection: '%s' must be a LIST of values, "
            "got the string %r. In Robot, build it with Create List (a "
            "lone string would be iterated character by character)." % (name, values))
    return [(text,) for text in (str(value).strip() for value in values or ()) if text]


def _wanted_ranges(ranges: Optional[Mapping[Any, Any]], name: str) -> list[tuple[str, ...]]:
    """Les intervalles demandés, ``(basse, haute)`` par ligne du dialogue."""
    if ranges is not None and not isinstance(ranges, Mapping):
        raise AssertionError(
            "fill_multiple_selection: '%s' must be a dictionary of lower and upper bounds, got "
            "%r. In Robot, build it with Create Dictionary    AA=AZ    LH=QF." % (name, ranges))
    rows: list[tuple[str, ...]] = []
    for lower, upper in (ranges or {}).items():
        low, high = str(lower).strip(), str(upper).strip()
        if not high:
            raise AssertionError(
                "fill_multiple_selection: the range of '%s' that starts at %r has no upper bound; "
                "give both (the lower one alone may be empty)." % (name, low))
        if "*" in low + high:
            raise AssertionError(
                "fill_multiple_selection: %r to %r in '%s': SAP compares a star in a range as a "
                "plain character, without saying so. Write a pattern in a list of values, or full "
                "bounds here." % (low, high, name))
        rows.append((low, high))
    return rows
