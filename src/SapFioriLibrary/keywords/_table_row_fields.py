"""Remplir les cellules d'une ligne d'une table UI5, ou des lignes ajoutées, par l'en-tête des colonnes.

Le miroir web de `Set Table Control Cell` et de `Fill Table Control Rows`. Une ligne existante se
désigne comme dans `Find Ui5 Table Row`, une ligne ajoutée par le fait d'être née du clic, et chaque
cellule se remplit par le geste de son type, comme un champ de `Fill Ui5 Fields`. Une table redessine
ses lignes et les recycle : l'identifiant d'une cellule lu avant la première saisie peut porter une
autre ligne à la deuxième. La ligne est donc cherchée de nouveau avant chaque cellule.
"""
import json
from typing import TYPE_CHECKING, Any, Callable, Optional

from robot.utils import timestr_to_secs

from sapfx_common.named_fields import as_named_values, without_secrets
from sapfx_common.polling import poll_until
from sapfx_common.table_control import as_entry_rows

from .._shown_names import ambiguous_name
from .._ui5_js import FIELD_STATE_JS, MARK_TABLE_ROWS_JS, NEAREST_NAMED_JS
from ._base import PermanentFailure
from ._table_rows import format_rows, public_row, rows_with, wanted_value

_Pick = Callable[[list], list]
# Une table replace ses colonnes moins d'une seconde après un changement de largeur (`Set Viewport Size`).
_COLUMNS_SETTLE = 3.0


class TableRowFieldKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : la saisie dans les lignes d'une table UI5."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        ui5_timeout: Any
        def _click_id(self, dom_id: str, budget: Optional[float] = None) -> None: ...
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _fill_control(self, control: str, value: Any, budget: float) -> str: ...
        def _find_table_row(self, table: str, column: str, value: str, budget: float) -> dict: ...
        def _holding_popups(self) -> str: ...
        def _page_errors(self) -> str: ...
        def _read_table_rows(self, table: str) -> dict: ...
        def _relaxed_hint(self, selector_parts: dict) -> str: ...
        def _resolve_one(self, *args: Any, **kwargs: Any) -> str: ...
        def _settle(self, budget: float) -> None: ...
        def _show_more_rows(self, table: str, restart: bool) -> str: ...
        def _wait_control_state(self, *args: Any, **kwargs: Any) -> dict: ...

    def fill_ui5_table_row(self, column, value, values, index: int = 0, *, timeout=None,
                           **selector_parts) -> dict:
        """Remplit des cellules d'une ligne d'une table UI5, chacune désignée par l'en-tête de sa colonne.

        C'est la correction d'un poste de commande dans une page Fiori. Le keyword trouve la ligne,
        reconnaît chaque cellule et fait le geste qui convient : texte, date, case, liste déroulante,
        champ à plusieurs valeurs. Pour ajouter une ligne, prendre `Add Ui5 Table Rows` ; pour les
        champs hors d'une table, `Fill Ui5 Fields`.

        Arguments :
        - ``column``, ``value`` : la ligne, désignée comme dans `Find Ui5 Table Row` : une colonne, ou
          mieux le nom technique de la donnée, et la valeur qu'elle porte.
        - ``values`` : un dictionnaire : l'en-tête affiché de chaque colonne à remplir, et sa valeur.
          Une date s'écrit ``AAAA-MM-JJ``, une case ``on`` ou ``off``, un choix par le texte de
          l'entrée. Une valeur vide efface la cellule.
        - ``index`` : quelle table prendre quand plusieurs correspondent, à partir de 0 (la première
          par défaut).
        - ``timeout`` : combien de temps attendre au plus à chaque étape ; sans lui, le délai par
          défaut (voir `Attendre la page`).
        - ``selector_parts`` : ce qui désigne la table, en arguments nommés : ``controlType=``,
          ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend la ligne relue, dans le dictionnaire de `Find Ui5 Table Row`. Rien n'est enregistré : le
        faire ensuite.

        Échoue sans rien saisir quand la ligne est introuvable, que deux la portent ou qu'une colonne
        est inconnue. Une page étroite masque des colonnes : ``Set Viewport Size``, de la bibliothèque
        Browser, l'élargit. Échoue ensuite quand une cellule ne se remplit pas, ou que la page signale
        une valeur en erreur, message compris.

        Exemple :
        | ${values}=    Create Dictionary    Flight Date=2026-02-20    Customer=000001
        | ${row}=    `Fill Ui5 Table Row`    ConnectionID    0322    ${values}    idSuffix=bookingTable-content-innerTable
        | Should Be Equal    ${row}[properties][FlightDate]    2026-02-20
        """
        column, wanted = str(column), wanted_value(value)
        cells = as_named_values(values, {})
        budget = float(timestr_to_secs(timeout if timeout is not None else self.ui5_timeout))
        table = self._resolve_one(selector_parts, index, budget)
        self._settle(budget)
        self._refuse_unknown_columns(table, [cells], budget)
        row = self._find_table_row(table, column, wanted, budget)
        return self._fill_row(table, row, cells, lambda rows: rows_with(rows, column, wanted),
                              "la ligne %s = %r" % (column, wanted), budget)

    def add_ui5_table_rows(self, rows, button, index: int = 0, *, timeout=None, **selector_parts) -> list:
        """Ajoute des lignes à une table UI5 par son bouton, et remplit chacune par l'en-tête des colonnes.

        C'est la saisie des postes d'un document dans une page Fiori. Pour chaque ligne, le keyword
        clique le bouton d'ajout, reconnaît la ligne qui vient de naître, où que l'application la
        pose, et la remplit. Pour corriger une ligne existante, prendre `Fill Ui5 Table Row`.

        Arguments :
        - ``rows`` : une liste de dictionnaires, un par ligne : l'en-tête affiché de chaque colonne et
          sa valeur ; un seul dictionnaire pour une seule ligne. Les valeurs s'écrivent comme dans
          `Fill Ui5 Table Row`, et sont saisies dans l'ordre donné.
        - ``button`` : le nom affiché du bouton d'ajout, ``Create`` par exemple, ou l'infobulle d'un
          bouton à icône. Quand plusieurs le portent, le plus proche de la table est pris.
        - ``index`` : quelle table prendre quand plusieurs correspondent, à partir de 0 (la première
          par défaut).
        - ``timeout`` : combien de temps attendre au plus à chaque étape ; sans lui, le délai par
          défaut (voir `Attendre la page`).
        - ``selector_parts`` : ce qui désigne la table, en arguments nommés : ``controlType=``,
          ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend la liste des lignes ajoutées, relues, chacune dans le dictionnaire de `Find Ui5 Table
        Row`. Rien n'est enregistré : le faire ensuite.

        Échoue sans rien ajouter quand le bouton est introuvable, ou une colonne inconnue ou masquée
        faute de place (voir `Fill Ui5 Table Row`).
        Échoue aussi quand le clic ne fait naître aucune ligne : une application qui ouvre une page ou
        un dialogue se remplit par `Fill Ui5 Fields`. Les lignes déjà ajoutées restent dans la table.

        Exemple :
        | Set Viewport Size    1920    1080
        | ${first}=    Create Dictionary    Customer=000115    Airline=GA    Flight Number=0322    Flight Date=2026-02-03
        | ${second}=    Create Dictionary    Customer=000656    Airline=SW    Flight Number=0011    Flight Date=2026-02-04
        | ${bookings}=    Create List    ${first}    ${second}
        | ${rows}=    `Add Ui5 Table Rows`    ${bookings}    Create    idSuffix=bookingTable-content-innerTable
        | Should Be Equal    ${rows}[1][properties][to_Carrier_AirlineID]    SW
        """
        wanted = as_entry_rows(rows, first_filled=False)
        budget = float(timestr_to_secs(timeout if timeout is not None else self.ui5_timeout))
        table = self._resolve_one(selector_parts, index, budget)
        self._settle(budget)
        self._refuse_unknown_columns(table, wanted, budget)
        return [self._add_row(table, cells, str(button), "la ligne %d ajoutée" % number, budget)
                for number, cells in enumerate(wanted, 1)]

    # -- internes -------------------------------------------------------------

    def _add_row(self, table: str, cells: dict, button: str, described: str, budget: float) -> dict:
        control = self._nearest_button(table, button, budget)
        if not self._evaluate(MARK_TABLE_ROWS_JS, arg=table):
            raise AssertionError("La table '%s' n'est liée à aucune donnée : une ligne ajoutée ne s'y "
                                 "reconnaît pas." % table)
        self._click_id(control, budget)
        self._settle(budget)
        return self._fill_row(table, self._new_row(table, button, budget), cells, _new_rows, described, budget)

    def _nearest_button(self, table: str, name: str, budget: float) -> str:
        found: list = []

        def alone() -> bool:
            nonlocal found
            found = list(self._evaluate(NEAREST_NAMED_JS, arg=json.dumps({"id": table, "name": name})) or [])
            return len(found) == 1

        if poll_until(alone, budget, step=self.poll_interval):
            return str(found[0]["id"])
        if found:
            raise AssertionError(ambiguous_name("'%s'" % name, found, "Aucun n'est plus proche de la table : cliquer "
                                                "le bon par `Click Ui5 Control`, id=, puis `Fill Ui5 Table Row`."))
        raise AssertionError("Le bouton '%s' n'est pas à l'écran.%s" % (name, self._relaxed_hint({"label": name})))

    def _readable_table(self, table: str, budget: float) -> dict:
        state: dict = {}

        def at_rest() -> bool:
            nonlocal state
            state = self._read_table_rows(table) or state
            return bool(state) and not state.get("loading")

        poll_until(at_rest, budget, step=self.poll_interval)
        if not state.get("supported"):
            raise AssertionError(
                "Le contrôle '%s' (%s) n'est pas une table lisible : attendu sap.m.Table ou sap.ui.table.Table. "
                "Dans une application SAP Fiori elements, désigner la table intérieure, idSuffix=...-innerTable."
                % (table, state.get("type") or "disparu"))
        return state

    def _new_row(self, table: str, button: str, budget: float) -> dict:
        """La ligne née du clic, lue deux fois pareille ; la table est descendue jusqu'à elle."""
        state: dict = {}
        born: list = []

        def found() -> bool:
            nonlocal state, born
            before, state = state, self._read_table_rows(table)
            rows = state.get("rows") or []
            born = _new_rows(rows)
            settled = bool(before) and not state.get("loading") and rows == before.get("rows")
            if settled and not born and (state["more"] or state["scrolled"]):
                self._show_more_rows(table, restart=not state["more"])
                state = {}
            return settled and bool(born)

        arrived = poll_until(found, budget, step=self.poll_interval)
        if arrived and len(born) == 1:
            return dict(born[0])
        if born:
            raise AssertionError("Le bouton '%s' a ajouté %d lignes à la table '%s', et rien ne dit laquelle "
                                 "remplir :\n%s" % (button, len(born), table, format_rows(born)))
        raise AssertionError("Le bouton '%s' n'a ajouté aucune ligne à la table '%s' en %g s. L'application ouvre "
                             "peut-être une page ou un dialogue : `Fill Ui5 Fields` les remplit.%s%s" % (
                                 button, table, budget, self._holding_popups(), self._page_errors()))

    def _refuse_unknown_columns(self, table: str, wanted: list, budget: float) -> None:
        """Une colonne inconnue, ou sans place à cette largeur, est dite avant tout geste."""
        state = self._readable_table(table, budget)
        shown: list = []
        unknown: list = []

        def all_shown() -> bool:
            nonlocal state, shown, unknown
            state = self._read_table_rows(table) or state
            hidden = state.get("hidden") or []
            shown = [header for header in state.get("headers") or [] if header not in hidden]
            unknown = [header for header in dict.fromkeys(h for cells in wanted for h in cells) if header not in shown]
            return not unknown

        if poll_until(all_shown, min(budget, _COLUMNS_SETTLE), step=self.poll_interval):
            return
        hidden = state.get("hidden") or []
        raise AssertionError("La table '%s' n'affiche pas la colonne %s. Colonnes : %s.%s Rien n'a été saisi." % (
            table, ", ".join("'%s'" % header for header in unknown), ", ".join(shown),
            " Sans place à cette largeur : %s (élargir la page, `Set Viewport Size` de Browser)."
            % ", ".join(hidden) if hidden else ""))

    def _fill_row(self, table: str, row: dict, cells: dict, pick: _Pick, described: str, budget: float) -> dict:
        """Remplit les cellules de la ligne que ``pick`` désigne, et la rend relue."""
        filled: dict[str, str] = {}
        for header, content in cells.items():
            if filled:
                row = self._row_again(table, pick, row, described, budget)
            if header not in row["controls"]:
                raise PermanentFailure("Colonne '%s' de %s : aucune cellule n'y est affichée." % (header, described))
            try:
                filled[header] = self._fill_control(row["controls"][header], content, budget)
            except AssertionError as error:
                raise PermanentFailure("Colonne '%s' de %s : %s" % (header, described, error)) from error
        self._settle(budget)
        states = {header: self._wait_control_state(FIELD_STATE_JS, control, budget, lambda s: not s["pending"],
                                                   confirmed=True) for header, control in filled.items()}
        shown = without_secrets({header: state["value"] for header, state in states.items()}, cells)
        refused = ["  '%s' montre %r : %s" % (header, shown[header], state["state_text"] or "sans explication")
                   for header, state in states.items() if state["state"] == "Error"]
        if refused:
            raise AssertionError("L'application refuse %d valeur(s) de %s :\n%s" % (
                len(refused), described, "\n".join(refused)))
        return public_row(self._row_again(table, pick, row, described, budget))

    def _row_again(self, table: str, pick: _Pick, row: dict, described: str, budget: float) -> dict:
        """La même ligne après une saisie, lue deux fois pareille : la table a pu la redessiner. Une
        saisie dans la colonne qui la désigne lui retire sa valeur : son chemin dans le modèle reste."""
        last: Optional[dict] = None

        def found() -> bool:
            nonlocal last
            before, last = last, None
            state = self._read_table_rows(table)
            if not state or state.get("missing") or state.get("loading"):
                return False
            matches = pick(state["rows"])
            if len(matches) != 1:
                matches = [each for each in state["rows"] if row["path"] and each["path"] == row["path"]]
            last = matches[0] if len(matches) == 1 else None
            return last is not None and before is not None and all(
                before[part] == last[part] for part in ("cells", "controls"))

        if not poll_until(found, budget, step=self.poll_interval, at_least=2) or last is None:
            raise PermanentFailure("Dans la table '%s', %s n'est plus affichée après la saisie : l'application "
                                   "l'a déplacée ou filtrée." % (table, described))
        return last


def _new_rows(rows: list) -> list:
    return [row for row in rows if row["is_new"]]
