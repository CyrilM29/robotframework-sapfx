"""Remplir plusieurs lignes d'un tableau de saisie SAP GUI (GuiTableControl).

Deux familles d'écrans, mesurées le 2026-12-30 sur les deux releases : le tableau réserve d'avance des
lignes vides (OB08, 63 lignes), ou n'en crée une qu'au clic d'un bouton, une valeur déjà posée dans la
quantité (SEPM_SO). Une ligne libre se reconnaît donc à SA première colonne, jamais à une ligne vide
d'un bout à l'autre. Après un refus, SAP verrouille les autres cellules : la ligne s'arrête là, avec
le message.
"""
from typing import TYPE_CHECKING, Any, NoReturn, Optional

from robot.api import logger

from sapfx_common import table_control
from sapfx_common.gui_element_id import GuiElementIdInput
from sapfx_common.named_fields import is_iso_date

_BOXES = ("GuiCheckBox", "GuiRadioButton")
_DATE_LENGTH = 10
_MORE_WARNINGS = 5


class TableControlRowsKeywords:
    """Mixin composé dans :class:`SapEccLibrary` : la saisie de lignes dans un table control."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement.
        def _as_typed_date(self, iso: str) -> str: ...
        def _cell_text(self, table: Any, local_row: int, column: int) -> Optional[str]: ...
        def _open_dialog_or_none(self) -> Optional[str]: ...
        def _read_status_identity(self) -> dict: ...
        def _row_in_view(self, table_id: Any, row: int) -> Any: ...
        def _table_column_names(self, table: Any) -> list[str]: ...
        def _table_column_titles(self, table: Any) -> list[str]: ...
        def _table_control(self, table_id: Any) -> Any: ...
        def _table_scroll_position(self, table: Any) -> int: ...
        def _table_window(self, table_id: Any, position: int) -> Any: ...
        def _write_table_cell(self, *args: Any, **kwargs: Any) -> None: ...
        def click_element(self, element_id: Any) -> Any: ...
        def send_vkey(self, vkey_id: Any, window: int = 0) -> None: ...
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...
        def wait_until_busy_done(self, *args: Any, **kwargs: Any) -> Any: ...

    def fill_table_control_rows(self, table_id: GuiElementIdInput, rows,
                                new_row_button: Optional[GuiElementIdInput] = None) -> list[int]:
        """Ajoute des lignes dans un table control, le tableau des écrans de saisie classiques.

        C'est la saisie des postes d'une commande, ou de plusieurs lignes de paramétrage. Chaque ligne
        va dans la première ligne libre après la dernière remplie, puis le keyword envoie Entrée pour
        que SAP la contrôle, et passe à la suivante. Le tableau défile quand il le faut. Pour changer
        une seule cellule, prendre `Set Table Control Cell`.

        Arguments :
        - ``table_id`` : l'identifiant du table control (voir `Trouver l'identifiant d'un élément`).
        - ``rows`` : une liste de dictionnaires, un par ligne : titre de colonne et valeur. Le titre
          est celui qu'affiche le tableau, ou ``field:`` suivi du nom technique, qui ne change pas
          avec la langue. La valeur s'écrit comme on la tape : ``on`` ou ``off`` pour une case, le
          texte de l'entrée pour une liste déroulante ; une date s'écrit ``AAAA-MM-JJ`` quand
          l'écran en montre déjà une, ou que `Get User Formats` a été appelé. Commencer chaque ligne par une colonne que toute ligne
          remplie porte, l'article par exemple : une ligne est libre quand cette colonne est vide.
        - ``new_row_button`` : le bouton qui insère une ligne, sur les écrans qui n'en offrent pas
          d'avance. Il est pressé avant chaque ligne.

        Rend la liste des numéros des lignes remplies, comptés à partir de 0, à donner à `Get Table
        Control Cell`. Rien n'est enregistré : le faire ensuite.

        Un avertissement de SAP est accepté, comme une personne le ferait par Entrée, et noté dans le
        journal. Échoue quand SAP refuse une ligne, avec son message, quand une fenêtre s'ouvre, ou
        quand plus aucune ligne n'est libre. Une colonne inconnue échoue avant toute saisie. Les
        lignes d'avant restent à l'écran.

        Exemple :
        | ${first}=    Create Dictionary    PRODUCT ID=AR-FB-1000    QUANTITY=2
        | ${second}=    Create Dictionary    PRODUCT ID=AR-FB-1001    QUANTITY=5
        | ${rows}=    Create List    ${first}    ${second}
        | ${filled}=    `Fill Table Control Rows`
        | ...    wnd[0]/usr/tabsEPM_SO_TAB/tabpEPM_SO_TAB_FC2/ssubEPM_SO_TAB_SCA:RS_EPM_SO_CLASSIC_DYNPRO:0302/tblRS_EPM_SO_CLASSIC_DYNPROSO_ITEMS
        | ...    ${rows}
        | ...    new_row_button=wnd[0]/usr/tabsEPM_SO_TAB/tabpEPM_SO_TAB_FC2/ssubEPM_SO_TAB_SCA:RS_EPM_SO_CLASSIC_DYNPRO:0302/btnINSERT_ROW
        | Should Be Equal    ${filled}    ${{[0, 1]}}
        """
        wanted = table_control.as_entry_rows(rows)
        table = self._table_control(table_id)
        titles, names = self._table_column_titles(table), self._table_column_names(table)
        columns = {title: table_control.column_index(titles, names, title, table_id)
                   for row in wanted for title in row}
        filled: list[int] = []
        for number, values in enumerate(wanted, 1):
            try:
                filled.append(self._fill_new_row(table_id, values, columns, new_row_button,
                                                 filled[-1] + 1 if filled else None))
            except (AssertionError, ValueError) as error:
                raise AssertionError("Ligne %d sur %d, %s : %s" % (
                    number, len(wanted), table_control.described_row(values), error)) from error
        logger.info("Lignes remplies de '%s' : %s." % (table_id, filled))
        return filled

    def _fill_new_row(self, table_id: Any, values: dict[str, Any], columns: dict[str, int],
                      new_row_button: Any, after: Optional[int]) -> int:
        if new_row_button:
            self.click_element(new_row_button)
            self.wait_until_busy_done()
        first = next(iter(values))
        row = self._free_row(table_id, columns[first], after, bool(new_row_button))
        if row is None:
            self._refuse_full_table(first, bool(new_row_button))
        for title, value in values.items():
            table, local = self._row_in_view(table_id, row)
            self._write_table_cell(table_id, table, local, columns[title], self._typed(
                table.GetCell(local, columns[title]), value), row, title)
        self._validate_row(table_id)
        return row

    def _typed(self, cell: Any, value: Any) -> Any:
        """La valeur telle que l'utilisateur la taperait : une date ``AAAA-MM-JJ`` se traduit."""
        if is_iso_date(value) and int(getattr(cell, "MaxLength", 0) or 0) == _DATE_LENGTH:
            return self._as_typed_date(str(value).strip())
        return value

    def _free_row(self, table_id: Any, column: int, after: Optional[int], inserted: bool) -> Optional[int]:
        """La ligne qui attend la saisie, ou ``None``.

        Une ligne qu'un bouton vient d'insérer se cherche d'abord dans la fenêtre affichée : tant
        qu'elle est vide, SAP refuse de défiler."""
        table = self._table_control(table_id)
        total = int(getattr(table, "RowCount", 0) or 0)
        visible = int(getattr(table, "VisibleRowCount", 0) or 0) or total
        if inserted:
            position = self._table_scroll_position(table)
            free, _ = self._blank_after_last_filled(table, column, position, range(visible))
            if free is not None:
                return free
        if after is not None and after < total:
            table, local = self._row_in_view(table_id, after)
            free, _ = self._blank_after_last_filled(table, column, after - local, range(local, local + 1))
            if free is not None:
                return free
        plan = table_control.window_plan(total, visible)
        free = None
        # Le début du tableau, puis sa fin en remontant : un tableau plein se reconnaît à sa dernière
        # fenêtre (425 lignes lues en 11 s sur OB08 en les parcourant depuis le début).
        for number, (position, first, count) in enumerate(plan[:1] + plan[:0:-1]):
            table = self._table_window(table_id, position)
            found, filled = self._blank_after_last_filled(
                table, column, position, range(first, first + count))
            free = free if found is None else found
            if filled if number else found is not None:
                break
        return free

    def _blank_after_last_filled(self, table: Any, column: int, position: int,
                                 locals_: range) -> tuple[Optional[int], bool]:
        """La première ligne vide et modifiable après la dernière remplie de ces lignes, et si l'une
        d'elles est remplie. Une ligne seulement réservée n'a aucune cellule : la lecture s'y arrête."""
        free, filled = None, False
        for local in locals_:
            text = self._cell_text(table, local, column)
            if text is None:
                break
            cell = table.GetCell(local, column)
            if str(getattr(cell, "Type", "")) in _BOXES:
                raise ValueError("la première colonne donnée est une case : commencer par une colonne de "
                                 "texte, qui dit si une ligne est libre.")
            if str(text).strip():
                free, filled = None, True
            elif free is None and getattr(cell, "Changeable", True):
                free = position + local
        return free, filled

    def _refuse_full_table(self, first: str, inserted: bool) -> NoReturn:
        self.take_screenshot()
        message = self._read_status_identity()["text"]
        raise AssertionError("aucune ligne libre : la colonne '%s' n'est vide et modifiable nulle part "
                             "après la dernière ligne remplie%s. %s" % (
                                 first, ", et SAP dit « %s »" % message if message else "",
                                 "Le bouton donné n'a pas inséré de ligne." if inserted else
                                 "Passer l'écran en saisie (« New Entries » par exemple), ou donner dans "
                                 "new_row_button le bouton qui insère une ligne."))

    def _validate_row(self, table_id: Any) -> None:
        """Entrée, puis la réponse de SAP : un refus ou une fenêtre arrête, un avertissement se passe
        par une autre Entrée. SAP répète un avertissement pour CHAQUE ligne affichée qui le porte
        (mesuré sur OB08 : trois lignes, trois Entrées), et verrouille la suite tant qu'il en reste."""
        visible = int(getattr(self._table_control(table_id), "VisibleRowCount", 0) or 0)
        accepted: list[str] = []
        for _ in range(visible + _MORE_WARNINGS):
            self.send_vkey(0)
            self.wait_until_busy_done()
            dialog = self._open_dialog_or_none()
            if dialog:
                self.take_screenshot()
                raise AssertionError("une fenêtre s'est ouverte à la validation (%s). La lire par Get "
                                     "Open Windows, y répondre, puis saisir la suite." % dialog)
            answer = self._read_status_identity()
            said = "« %s » (%s)" % (answer["text"], answer["identity"])
            if answer["type"] in ("E", "A"):
                self.take_screenshot()
                raise AssertionError("SAP refuse la ligne : %s." % said)
            if answer["type"] != "W":
                return
            if said not in accepted:
                logger.warn("Avertissement de SAP accepté : %s." % said)
                accepted.append(said)
        logger.warn("SAP répète encore son avertissement après %d Entrées : %s." % (
            visible + _MORE_WARNINGS, said))
