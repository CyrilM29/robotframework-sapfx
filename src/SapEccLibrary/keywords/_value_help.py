"""Mixin de l'aide à la saisie d'un champ, celle que la touche F4 ouvre : y choisir
une valeur ou un jour.

L'aide est la fenêtre qui suit celle du champ : ``wnd[1]`` pour un champ de
l'écran, ``wnd[2]`` pour un champ d'un dialogue ``wnd[1]``. Elle prend trois
formes, chacune avec son geste : une grille (double-clic), une liste de textes
(F2), un calendrier (``SelectionInterval``).
"""
import re
from typing import TYPE_CHECKING, Any, Iterable, Optional

from pythoncom import com_error
from robot.api import logger

from sapfx_common.abap_list import LIST_CELL
from sapfx_common.abap_list_pages import shifted_id
from sapfx_common.object_tree import ScreenElement

# Une date ISO (AAAA-MM-JJ) : la seule forme que `Pick Calendar Date` accepte,
# convertie en AAAAMMJJ pour l'API du calendrier (SelectionInterval).
_ISO_DATE = re.compile(r"^\s*(\d{4})-(\d{2})-(\d{2})\s*$")
# Ce qui se remplit dans une aide à critères.
_CRITERIA_FIELDS = ("GuiTextField", "GuiCTextField", "GuiComboBox")
_WINDOW = re.compile(r"(?:^|/)wnd\[(\d+)\]")

# Candidats et valeurs montrés par un échec.
_SAMPLE = 10


def _window_of(element_id: str) -> int:
    """Le numéro de la fenêtre qui porte l'élément."""
    match = _WINDOW.search(str(element_id))
    return int(match.group(1)) if match else 0


def _is_grid(element: ScreenElement) -> bool:
    return element.type == "GuiGridView" or (element.type == "GuiShell"
                                             and element.subtype == "GridView")


def _listed(items: list[str]) -> str:
    extra = len(items) - _SAMPLE
    return " ; ".join(items[:_SAMPLE]) + (" ; et %d autres" % extra if extra > 0 else "")


def _extract(texts: Iterable[str]) -> str:
    """Un extrait trié, sans doublon, des valeurs qu'une aide propose."""
    unique = sorted({text for text in texts if text})
    return ", ".join(unique[:_SAMPLE]) or "aucune lisible"


class ValueHelpKeywords:
    """Mixin ajouté à :class:`SapEccLibrary` : l'aide F4 d'un champ."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement.
        session: Any

        def _read_list_pages(self, *args: Any, **kwargs: Any) -> Any: ...
        def _screen_elements(self, *args: Any, **kwargs: Any) -> Any: ...
        def _show_list_row(self, *args: Any, **kwargs: Any) -> int: ...
        def get_column_id_by_title(self, *args: Any, **kwargs: Any) -> Any: ...
        def get_value(self, *args: Any, **kwargs: Any) -> Any: ...
        def read_full_grid(self, *args: Any, **kwargs: Any) -> Any: ...
        def send_vkey(self, *args: Any, **kwargs: Any) -> Any: ...
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...
        def wait_until_busy_done(self, *args: Any, **kwargs: Any) -> Any: ...
        def wait_until_element_present(self, *args: Any, **kwargs: Any) -> Any: ...

    def pick_f4_value(self, field_id, value, column=None, timeout=None):
        """Choisit une valeur dans l'aide à la saisie d'un champ, celle que la touche F4 ouvre.

        L'aide F4 est la fenêtre où SAP liste les valeurs possibles d'un champ. Le keyword l'ouvre,
        choisit la valeur et la referme, comme un utilisateur. Pour une date, l'aide est un
        calendrier : prendre `Pick Calendar Date`. Pour remplir le champ sans vérifier que l'aide
        propose la valeur, `Input Text` va plus vite.

        Arguments :
        - ``field_id`` : l'identifiant du champ (voir `Trouver l'identifiant d'un élément`), sur
          l'écran principal ou dans une fenêtre modale.
        - ``value`` : la valeur à choisir, entière et avec les mêmes majuscules.
        - ``column`` : le titre affiché de la colonne où la chercher. Sans lui, toutes les colonnes
          sont lues, et une valeur présente à plusieurs endroits est refusée : l'échec donne la
          ligne et la colonne de chacun. Pour une aide en grille seulement : une aide en simple
          liste de textes refuse ``column``, et `Double Click Abap List Cell` y choisit une ligne
          par sa colonne.
        - ``timeout`` : combien de temps attendre au plus l'ouverture de l'aide ; sans lui, le délai
          par défaut (voir `Attendre SAP`).

        Rend la valeur du champ après le choix. Quand plusieurs lignes portent la valeur dans la
        colonne demandée, la première est choisie, et le keyword échoue si le champ a reçu autre
        chose. Quand la valeur est introuvable, l'aide est refermée et l'échec donne quelques
        valeurs proposées.

        L'aide est lue en entier, lignes hors de la fenêtre comprises : une aide de plusieurs
        centaines de lignes prend quelques secondes.

        Une aide qui demande d'abord des critères, ou une étape de plus après le choix, fait échouer
        aussi. Elle reste alors ouverte, et `Get Screen Signature` donne les identifiants pour la
        conduire. Un champ sans aide F4 échoue au bout du délai.

        Exemple :
        | ${value}=    `Pick F4 Value`    wnd[0]/usr/ctxtI1-LOW    LH
        | Should Be Equal    ${value}    LH
        """
        help_window, elements = self._open_value_help(field_id, timeout)
        wanted = str(value).strip()
        column = None if column in (None, "", "None") else column
        calendar = self._calendar_shell(elements, help_window)
        if calendar is not None:
            self._close_value_help(help_window)
            raise AssertionError(
                "L'aide F4 de '%s' est un CALENDRIER (GuiShell/Calendar '%s'), "
                "pas une liste de valeurs : choisir la date avec Pick Calendar "
                "Date (date ISO AAAA-MM-JJ), ou la saisir avec Input Date."
                % (field_id, calendar))
        grid = next((el for el in elements if _is_grid(el)), None)
        criteria = [el.id for el in elements if el.id.startswith("wnd[%d]/usr" % help_window)
                    and (el.type == "GuiTabStrip" or el.type in _CRITERIA_FIELDS and el.changeable)]
        if grid is None and criteria:
            self.take_screenshot()
            raise AssertionError(
                "L'aide F4 de '%s' demande d'abord des critères (%s) : elle reste ouverte. Les remplir "
                "(Get Screen Signature donne les identifiants), valider par Send Vkey    0    window=%d, "
                "puis choisir dans la liste qui s'affiche." % (field_id, _listed(criteria), help_window))
        try:
            if grid is not None:
                candidates = self._pick_in_grid(field_id, grid.id, wanted, column)
            else:
                candidates = self._pick_in_texts(field_id, help_window, wanted, column)
        except Exception:
            self._close_failed_help(help_window)
            raise
        self.wait_until_busy_done()
        if self.session.findById("wnd[%d]" % help_window, False) is not None:
            self.take_screenshot()
            raise AssertionError(
                "L'aide F4 de '%s' est restée ouverte après la sélection de "
                "'%s' (aide à étapes ou onglet de restriction) : piloter ce "
                "dialogue par ids (Get Screen Signature sur la fenêtre "
                "active)." % (field_id, value))
        chosen = self.get_value(field_id)
        if len(candidates) > 1 and str(chosen or "").strip() != wanted:
            self.take_screenshot()
            raise AssertionError(
                "L'aide F4 de '%s' porte %d lignes '%s' dans la colonne '%s', et le champ a "
                "reçu '%s' de la première : %s. Choisir par la colonne dont la valeur va dans "
                "le champ, elle n'en désigne qu'une."
                % (field_id, len(candidates), value, column, chosen, _listed(candidates)))
        return chosen

    def pick_calendar_date(self, field_id, iso_date, timeout=None):
        """Choisit un jour dans le calendrier que la touche F4 ouvre sur un champ de date.

        Utile pour vérifier que le calendrier du champ fonctionne. Pour seulement remplir une date,
        `Input Date` la tape sans rien ouvrir. Pour une aide F4 qui liste des valeurs, prendre `Pick
        F4 Value`.

        Arguments :
        - ``field_id`` : l'identifiant du champ (voir `Trouver l'identifiant d'un élément`), sur
          l'écran principal ou dans une fenêtre modale.
        - ``iso_date`` : le jour, écrit ``AAAA-MM-JJ`` : l'année, le mois, le jour.
        - ``timeout`` : combien de temps attendre au plus l'ouverture du calendrier ; sans lui, le
          délai par défaut (voir `Attendre SAP`).

        Rend la valeur du champ après le choix, au format de date de l'utilisateur SAP
        (``01.09.2026``). Échoue quand la date n'est pas écrite ainsi, quand l'aide du champ n'est
        pas un calendrier, et quand le calendrier refuse le jour ou reste ouvert. L'aide est
        refermée dans tous ces cas.

        Exemple :
        | `Run Transaction`    SM37
        | ${value}=    `Pick Calendar Date`    wnd[0]/usr/ctxtBTCH2170-FROM_DATE    2026-09-01
        | Should Be Equal    ${value}    01.09.2026
        """
        # affecter `SelectionInterval` sélectionne le jour ET referme le calendrier : aucune touche
        # à envoyer ensuite.
        match = _ISO_DATE.match(str(iso_date))
        if match is None:
            raise ValueError(
                "Date %r attendue en ISO 8601 (AAAA-MM-JJ) pour Pick Calendar Date."
                % (iso_date,))
        compact = "".join(match.groups())
        help_window, elements = self._open_value_help(field_id, timeout)
        calendar = self._calendar_shell(elements, help_window)
        if calendar is None:
            self._close_value_help(help_window)
            raise AssertionError(
                "L'aide F4 de '%s' n'est pas un calendrier (aucun "
                "GuiShell/Calendar dans wnd[%d]) : utiliser Pick F4 Value."
                % (field_id, help_window))
        try:
            self.session.findById(calendar).SelectionInterval = "%s,%s" % (compact, compact)
        except com_error as exc:
            self._close_value_help(help_window)
            raise AssertionError(
                "Le calendrier '%s' a refusé la date %s (%s)."
                % (calendar, iso_date, exc)) from exc
        self.wait_until_busy_done()
        if self.session.findById("wnd[%d]" % help_window, False) is not None:
            self._close_value_help(help_window)
            raise AssertionError(
                "Le calendrier de '%s' est resté ouvert après la sélection de %s."
                % (field_id, iso_date))
        return self.get_value(field_id)

    # -- helpers (méthodes internes) ------------------------------------------

    def _open_value_help(self, field_id: str, timeout: Any
                         ) -> tuple[int, list[ScreenElement]]:
        """Ouvre l'aide depuis la fenêtre du champ ; rend le numéro de la fenêtre
        de l'aide, la suivante, et ses éléments."""
        window = _window_of(field_id)
        self.session.findById(field_id).SetFocus()
        self.send_vkey(4, window=window)
        self.wait_until_busy_done()
        self.wait_until_element_present("wnd[%d]" % (window + 1), timeout=timeout)
        return window + 1, self._screen_elements()

    def _close_value_help(self, help_window: int) -> None:
        self.take_screenshot()
        self.send_vkey(12, window=help_window)
        self.wait_until_busy_done()

    def _close_failed_help(self, help_window: int) -> None:
        """Referme l'aide derrière un échec, sans jamais masquer cet échec : laissée ouverte,
        elle bloquait les étapes suivantes."""
        try:
            self._close_value_help(help_window)
        except Exception as error:  # noqa: BLE001 (l'échec d'origine prime)
            logger.warn("L'aide F4 wnd[%d] n'a pas pu être refermée : %s" % (help_window, error))

    @staticmethod
    def _calendar_shell(elements: list[ScreenElement], help_window: int) -> Optional[str]:
        """L'id du ``GuiShell/Calendar`` de l'aide, ou ``None``."""
        for element in elements:
            if (element.type == "GuiShell" and element.subtype == "Calendar"
                    and element.id.startswith("wnd[%d]" % help_window)):
                return element.id
        return None

    def _pick_in_grid(self, field_id: str, grid_id: str, wanted: str,
                      column: Optional[str]) -> list[str]:
        """Choisit ``wanted`` dans la grille par double-clic, et rend tous les
        endroits qui la portent. La grille est lue en entier : une ligne hors de la
        fenêtre se lit vide tant qu'elle n'a pas défilé."""
        grid = self.session.findById(grid_id)
        column_ids = ([self.get_column_id_by_title(grid_id, column)] if column
                      else [str(c) for c in grid.ColumnOrder])
        rows = self.read_full_grid(grid_id, columns=column_ids)
        cells = [(row, col, str(line[col] or "").strip())
                 for row, line in enumerate(rows) for col in column_ids]
        found = [(row, col) for row, col, text in cells if text == wanted]
        candidates = ["ligne %d, colonne '%s'"
                      % (row, str(grid.GetDisplayedColumnTitle(col) or col).strip())
                      for row, col in found]
        if not found:
            raise AssertionError(
                "Aucune entrée '%s' dans l'aide F4 de '%s'%s, %d lignes lues. Valeurs "
                "proposées (extrait) : %s"
                % (wanted, field_id, " (colonne '%s')" % column if column else "", len(rows),
                   _extract(text for _, col, text in cells if col == column_ids[0])))
        if len(found) > 1 and not column:
            raise AssertionError(
                "L'aide F4 de '%s' porte '%s' %d fois : %s. Dire laquelle avec column=, le "
                "titre de la colonne où chercher."
                % (field_id, wanted, len(found), _listed(candidates)))
        row, col = found[0]
        grid.FirstVisibleRow = row
        grid.SetCurrentCell(row, col)
        grid.DoubleClickCurrentCell()
        return candidates

    def _pick_in_texts(self, field_id: str, help_window: int, wanted: str,
                       column: Optional[str]) -> list[str]:
        """La même recherche dans une aide rendue en liste de textes, une liste ABAP
        classique : elle est lue en défilant, et l'entrée se choisit par F2, curseur
        dessus."""
        by_column = ("ouvrir l'aide (Set Focus sur le champ, puis Send Vkey    F4    window=%d) et "
                     "choisir la ligne par sa colonne avec Double Click Abap List Cell"
                     % (help_window - 1))
        if column:
            raise AssertionError(
                "L'aide F4 de '%s' est une liste de textes, pas une grille : column='%s' ne s'y "
                "applique pas. Rappeler le keyword sans column, ou %s."
                % (field_id, column, by_column))
        pages = self._read_list_pages()
        texts = [(el.id, (el.text or "").strip()) for el in pages.elements
                 if el.type == "GuiLabel"]
        found = [element_id for element_id, text in texts if text == wanted]
        if not found:
            raise AssertionError(
                "Aucune entrée '%s' dans l'aide F4 de '%s', %d textes lus. Valeurs proposées "
                "(extrait) : %s"
                % (wanted, field_id, len(texts), _extract(text for _, text in texts)))
        cells = [LIST_CELL.search(element_id) for element_id in found]
        if len(found) > 1:
            places = ["ligne %s, position %s" % (cell[3], cell[2]) if cell else element_id
                      for element_id, cell in zip(found, cells, strict=True)]
            raise AssertionError(
                "L'aide F4 de '%s' porte '%s' %d fois : %s. Saisir la valeur avec Input Text, ou "
                "%s." % (field_id, wanted, len(found), _listed(places), by_column))
        shown = self._show_list_row(pages, int(cells[0][3])) if cells[0] else 0
        self.session.findById(shifted_id(found[0], -shown)).SetFocus()
        self.send_vkey(2, window=help_window)
        return found
