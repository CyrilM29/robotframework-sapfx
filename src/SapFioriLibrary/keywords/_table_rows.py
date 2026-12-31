"""UNE ligne d'une table UI5 : trouvée par ce qu'elle porte, ouverte, ou choisie.

Une suite désignait sa ligne par sa position ou par un identifiant généré
(``__item11-__clone1``) : un tri, un filtre ou une donnée de plus, et elle cliquait la
voisine. Ici, la ligne se désigne par une valeur d'une de ses colonnes, de préférence sa clé.

Deux tables couvrent les applications Fiori. ``sap.m.Table`` ajoute ses lignes à mesure
qu'on descend ; ``sap.ui.table.Table`` en recycle une dizaine sous une barre de défilement.
Une ligne qui n'est pas encore affichée n'est donc pas une ligne absente : le keyword descend
la table jusqu'à elle, dans son délai.
"""
import json
import time
from typing import TYPE_CHECKING, Any, Optional

from robot.api import logger
from robot.utils import timestr_to_secs

from sapfx_common.polling import poll_until
from sapfx_common.robot_args import as_checked

from .._ui5_js import GUARD_ROW_CLICK_JS, ROW_CLICK_OUTCOME_JS, TABLE_ADVANCE_JS, TABLE_ROWS_JS

_LISTED_ROWS = 10
_STEP_SECS = 0.1
_MORE_BUTTON_SECS = 2.0
#: Un clic n'attend pas plus : une ligne redessinée sous un autre identifiant se cherche de nouveau.
_ROW_CLICK_SECS = 3.0


def rows_with(rows: list, column: str, value: str) -> list:
    """Les lignes qui portent ``value`` : le texte affiché sous l'en-tête ``column``, entier ou
    l'une de ses lignes, ou la valeur de la propriété ``column`` du modèle."""
    return [row for row in rows
            if value in _cell_values(str(row["cells"].get(column, "\0")))
            or (column in row["properties"] and as_text(row["properties"][column]) == value)]


def _cell_values(text: str) -> list:
    """Ce qui désigne une cellule : son texte entier, ou une ligne d'une cellule qui en affiche
    plusieurs (un titre au-dessus d'une clé)."""
    return [text.strip()] + [line.strip() for line in text.splitlines()]


def as_text(value: Any) -> str:
    """Une valeur du modèle comme on l'écrit dans une suite : ``true``, ``4133``, rien pour
    une valeur nulle."""
    return "" if value is None else str(value).lower() if isinstance(value, bool) else str(value).strip()


def wanted_value(value: Any) -> str:
    """La valeur cherchée. Vide, elle désignerait la ligne dont la cellule est vide : c'est une
    variable non renseignée, pas une ligne."""
    text = as_text(value)
    if not text:
        raise ValueError("value est vide : donner la valeur qui désigne la ligne, de préférence sa clé.")
    return text


def format_rows(rows: list) -> str:
    """Des lignes, bornées pour un message d'échec."""
    lines = ["  ligne %s : %s" % (row["index"], " | ".join(
        "%s=%s" % (k, " ".join(str(v).split())) for k, v in list(row["cells"].items())[:6]))
        for row in rows[:_LISTED_ROWS]]
    if len(rows) > _LISTED_ROWS:
        lines.append("  ... et %d autres" % (len(rows) - _LISTED_ROWS))
    return "\n".join(lines) or "  aucune ligne"


def public_row(row: dict) -> dict:
    return {key: row[key] for key in ("index", "id", "selected", "cells", "properties")}


class TableRowKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : les lignes d'une table UI5."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        ui5_timeout: Any
        def _click_id(self, dom_id: str, budget: Optional[float] = None) -> None: ...
        def _click_within(self, css: str, budget: Optional[float] = None, modifiers: tuple = (), **options: Any) -> None: ...
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _observe_requests(self) -> None: ...
        def _page_errors(self) -> str: ...
        def _resolve_one(self, *args: Any, **kwargs: Any) -> str: ...

    def find_ui5_table_row(self, column, value, index: int = 0, *, timeout=None, **selector_parts) -> dict:
        """Trouve la ligne d'une table UI5 dont une colonne porte une valeur donnée.

        Le keyword attend la ligne et fait défiler la table jusqu'à elle. Pour l'ouvrir ou la
        cocher, `Click Ui5 Table Row` et `Select Ui5 Table Row` la cherchent eux-mêmes ; pour lire
        toutes les lignes affichées, prendre `Read Ui5 Table`.

        Arguments :
        - ``column`` : l'en-tête affiché, ou mieux le nom technique de la donnée (``TravelID``), qui
          n'est pas traduit.
        - ``value`` : la valeur entière de la cellule, ou d'une de ses lignes quand elle en affiche
          plusieurs ; de préférence une clé. Avec le nom technique, la donnée se compare sans mise
          en forme : ``4133``, et non ``4,133``. Une valeur vide est refusée.
        - ``index`` : quelle table prendre quand plusieurs correspondent, à partir de 0 (la première
          par défaut).
        - ``timeout`` : combien de temps attendre au plus, défilement compris ; sans lui, le délai
          par défaut (voir `Attendre la page`).
        - ``selector_parts`` : ce qui désigne la table, en arguments nommés : ``controlType=``,
          ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend un dictionnaire : ``cells`` (le texte de chaque colonne, par en-tête), ``properties``
        (les données de la ligne, par nom technique), ``selected`` (cochée ou non), ``index`` (sa
        place, à partir de 0) et ``id``.

        Échoue quand la valeur est introuvable, en donnant les colonnes connues et les lignes lues,
        et quand deux lignes affichées la portent. Sur une longue table, filtrer d'abord : le
        défilement peut épuiser le délai. Dans une application SAP Fiori elements, désigner la table
        intérieure, dont l'identifiant finit par ``-innerTable``.

        Exemple :
        | ${row}=    `Find Ui5 Table Row`    TravelID    4133    idSuffix=LineItem-innerTable
        | Should Not Be Empty    ${row}[properties][TravelUUID]
        """
        wanted = wanted_value(value)
        budget = float(timestr_to_secs(timeout if timeout is not None else self.ui5_timeout))
        table = self._resolve_one(selector_parts, index, budget)
        return public_row(self._find_table_row(table, str(column), wanted, budget))

    def click_ui5_table_row(self, column, value, index: int = 0, *, timeout=None, **selector_parts) -> dict:
        """Clique la ligne d'une table UI5 dont une colonne porte une valeur donnée, pour ouvrir son
        détail.

        Un clic à une position fixe ouvre une autre ligne dès que la table est triée ou complétée.
        Ce keyword cherche la bonne ligne, et vérifie au moment du clic que c'est toujours elle.
        Pour la cocher, prendre `Select Ui5 Table Row`.

        Arguments :
        - ``column`` : l'en-tête affiché, ou mieux le nom technique de la donnée (``TravelID``), qui
          n'est pas traduit.
        - ``value`` : la valeur entière de la cellule, ou d'une de ses lignes quand elle en affiche
          plusieurs ; de préférence une clé.
        - ``index`` : quelle table prendre quand plusieurs correspondent, à partir de 0 (la première
          par défaut).
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).
        - ``selector_parts`` : ce qui désigne la table, en arguments nommés : ``controlType=``,
          ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend la ligne telle que lue avant le clic, dans le dictionnaire de `Find Ui5 Table Row`. Le
        clic évite les liens et les champs de la ligne. L'écran suivant n'est pas attendu :
        enchaîner avec `Wait For Ui5 Idle`, puis `Ui5 Control Should Be Visible`.

        Échoue quand la ligne est introuvable, ou quand deux lignes affichées portent la valeur. Si
        la table déclare que ses lignes ne s'ouvrent pas, le clic a lieu et le journal porte un
        avertissement.

        Exemple :
        | ${row}=    `Click Ui5 Table Row`    TravelID    4133    idSuffix=LineItem-innerTable
        | Should Be Equal As Integers    ${row}[properties][TravelID]    4133
        """
        column, wanted = str(column), wanted_value(value)
        budget = float(timestr_to_secs(timeout if timeout is not None else self.ui5_timeout))
        table = self._resolve_one(selector_parts, index, budget)
        row = self._find_table_row(table, column, wanted, budget)
        if row["inert"]:
            logger.warn("La table '%s' déclare ses lignes inertes (type Inactive) : ce clic n'ouvrira "
                        "sans doute rien." % table)
        return public_row(self._click_row(table, column, wanted, row, ("target",), budget))

    def select_ui5_table_row(self, column, value, index: int = 0, *, selected: Any = True, timeout=None,
                             **selector_parts) -> dict:
        """Coche ou décoche la ligne d'une table UI5 dont une colonne porte une valeur donnée.

        À prendre avant un bouton qui agit sur les lignes choisies, Supprimer par exemple. Le choix
        est relu après le clic. Pour ouvrir le détail de la ligne, prendre `Click Ui5 Table Row`.

        Arguments :
        - ``column`` : l'en-tête affiché, ou mieux le nom technique de la donnée (``TravelID``), qui
          n'est pas traduit.
        - ``value`` : la valeur entière de la cellule, ou d'une de ses lignes quand elle en affiche
          plusieurs ; de préférence une clé.
        - ``index`` : quelle table prendre quand plusieurs correspondent, à partir de 0 (la première
          par défaut).
        - ``selected`` : ``${True}`` par défaut ; ``${False}`` retire la ligne du choix.
        - ``timeout`` : combien de temps attendre au plus à chaque étape ; sans lui, le délai par
          défaut (voir `Attendre la page`).
        - ``selector_parts`` : ce qui désigne la table, en arguments nommés : ``controlType=``,
          ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend la ligne relue, dans le dictionnaire de `Find Ui5 Table Row`. Une ligne déjà dans le
        bon état n'est pas cliquée. Dans une table à choix multiple, les autres lignes cochées le
        restent : un appel par ligne, et les retirer avant si le bouton ne doit agir que sur une.

        Échoue quand la table n'a pas de sélection, quand la ligne est introuvable, et quand deux
        lignes affichées portent la valeur.

        Exemple :
        | ${row}=    `Select Ui5 Table Row`    TravelID    4133    idSuffix=LineItem-innerTable
        | Should Be True    ${row}[selected]
        | `Select Ui5 Table Row`    TravelID    4133    selected=${False}    idSuffix=LineItem-innerTable
        """
        selected = as_checked(selected)
        column, value = str(column), wanted_value(value)
        budget = float(timestr_to_secs(timeout if timeout is not None else self.ui5_timeout))
        table = self._resolve_one(selector_parts, index, budget)
        row = self._find_table_row(table, column, value, budget)
        if row["selected"] == selected:
            return public_row(row)
        if row["selection_mode"] in ("None", "Delete", ""):
            raise AssertionError("La table '%s' n'a pas de sélection (mode %s) : pour ouvrir la ligne, "
                                 "Click Ui5 Table Row." % (table, row["selection_mode"] or "inconnu"))
        after = row = self._click_row(table, column, value, row, ("selector", "target"), budget)

        def settled() -> bool:
            nonlocal after
            found = rows_with(self._read_table_rows(table).get("rows") or [], column, value)
            after = found[0] if len(found) == 1 else after
            return len(found) == 1 and after["selected"] == selected

        if not poll_until(settled, budget, step=self.poll_interval):
            raise AssertionError("La ligne %s de la table '%s' est restée %s après le clic (mode de "
                                 "sélection %s)." % (row["index"], table, "non choisie" if selected
                                                     else "choisie", row["selection_mode"]))
        return public_row(after)

    def _click_row(self, table: str, column: str, value: str, row: dict, parts: tuple, budget: float) -> dict:
        """Clique la première partie connue de la ligne, sous garde : la page relit la valeur à
        l'instant du clic et l'avale si cet endroit porte désormais une autre ligne. La ligne est
        alors cherchée de nouveau, comme quand la table l'a redessinée sous un autre identifiant
        ou qu'un voile la couvre. Un clic arrivé dans la page n'est jamais refait. Rend la ligne
        cliquée."""
        deadline = time.monotonic() + budget
        self._observe_requests()
        while True:
            part = next((row[name] for name in parts if row[name]), None)
            if part is None:
                raise AssertionError("La ligne %s de la table '%s' n'a rien à cliquer." % (row["index"], table))
            limit = max(0.1, min(_ROW_CLICK_SECS, deadline - time.monotonic()))
            self._evaluate(GUARD_ROW_CLICK_JS, arg=json.dumps({
                "table": table, "row": row["id"], "column": column, "ttl": int(1000 * limit) + 1000,
                "cell": row["cells"].get(column), "property": row["properties"].get(column)}))
            failure: Optional[AssertionError] = None
            corner: dict[str, Any] = {"position_x": 2, "position_y": 2} if part["corner"] else {}
            try:
                self._click_within(part["selector"], limit, **corner)
            except AssertionError as error:
                failure = error
            outcome = self._row_click_outcome()
            if failure is None and outcome != "refused":
                return row
            if failure is not None and (outcome == "landed" or time.monotonic() >= deadline):
                raise failure
            if time.monotonic() >= deadline:
                raise AssertionError("La table '%s' a changé à chaque clic : la ligne %s = %r n'a pas été "
                                     "touchée en %g s." % (table, column, value, budget))
            row = self._find_table_row(table, column, value, max(0.1, deadline - time.monotonic()))

    def _row_click_outcome(self) -> str:
        try:
            return str(self._evaluate(ROW_CLICK_OUTCOME_JS))
        except Exception:  # noqa: BLE001 (la page a changé : la ligne s'est ouverte)
            return "landed"

    def _read_table_rows(self, table: str) -> dict:
        try:
            return dict(self._evaluate(TABLE_ROWS_JS, arg=table) or {})
        except Exception:  # noqa: BLE001 (rendu en cours : la lecture suivante tranche)
            return {}

    def _find_table_row(self, table: str, column: str, value: str, budget: float) -> dict:
        """La ligne cherchée, en descendant la table. Une page de lignes n'est quittée que lue
        deux fois pareille : lue une seule fois, elle pourrait être encore en train d'arriver."""
        seen: dict = {}
        state: dict = {}
        previous: Any = None
        found: Optional[dict] = None
        matches: list = []
        rested = False
        blocked = ""

        def check() -> bool:
            nonlocal state, previous, found, matches, rested, blocked
            read = self._read_table_rows(table)
            if not read or read.get("missing"):
                previous = None
                return False
            state = read
            if not state["supported"]:
                return True
            for row in state["rows"]:
                seen[row["index"]] = row
            matches = rows_with(state["rows"], column, value)
            mark: Any = (state["first"], [row["cells"] for row in state["rows"]])
            # Le modèle a ses valeurs avant que les cellules soient dessinées, et une table
            # occupée montre encore celles d'avant : rien ne se conclut sans deux lectures de
            # suite identiques d'une table au repos, un doublon non plus.
            settled, previous = mark == previous and not state["loading"], mark
            rested = rested or settled
            found = dict(matches[0], selection_mode=state["selection_mode"]) if matches else None
            if settled and not matches and (state["more"] or state["scrolled"]):
                blocked = self._show_more_rows(table, restart=not state["more"])
                previous = None
            return settled and found is not None

        poll_until(check, budget, step=min(self.poll_interval, _STEP_SECS))
        if len(matches) > 1 and not state["loading"]:
            raise AssertionError(
                "%d lignes affichées de la table '%s' portent %s = %r : donner une valeur qui n'en "
                "désigne qu'une.\n%s" % (len(matches), table, column, value, format_rows(matches)))
        if found is not None and not state["loading"]:
            return found
        self._refuse_unread_table(table, state, budget, loading_counts=found is not None or not rested)
        raise AssertionError(self._missing_row_message(table, column, value, budget, state, seen)
                             + ("\nLa table n'a pas montré plus de lignes : " + blocked if blocked else ""))

    def _refuse_unread_table(self, table: str, state: dict, budget: float, loading_counts: bool = True) -> None:
        """Échoue quand la table n'a pas pu être lue, en disant pourquoi."""
        if not state:
            raise AssertionError("La table '%s' n'est plus dans la page : elle l'a redessinée sous un autre "
                                 "identifiant, ou quittée.%s" % (table, self._page_errors()))
        if not state["supported"]:
            raise AssertionError(
                "Le contrôle '%s' (%s) n'est pas une table lisible : attendu sap.m.Table ou "
                "sap.ui.table.Table. Une table enveloppée (Fiori Elements) se désigne par sa table "
                "intérieure, idSuffix=...-innerTable." % (table, state["type"]))
        if state["loading"] and loading_counts:
            raise AssertionError("La table '%s' attend encore le serveur après %g s : ses lignes affichées sont "
                                 "celles d'avant.%s" % (table, budget, self._page_errors()))

    def _show_more_rows(self, table: str, restart: bool, to: Optional[int] = None) -> str:
        """Descend la table d'une page, ou jusqu'à la place ``to``. Rend ce qui en a empêché, vide sinon."""
        button = self._evaluate(TABLE_ADVANCE_JS, arg=json.dumps({"id": table, "restart": restart, "to": to}))
        if button:
            # Le bouton « Plus » disparaît avec la dernière page : la lecture suivante tranche.
            try:
                self._click_id(button, _MORE_BUTTON_SECS)
            except AssertionError as error:
                return str(error)
        return ""

    def _missing_row_message(self, table: str, column: str, value: str, budget: float, state: dict,
                             seen: dict) -> str:
        rows = [seen[key] for key in sorted(seen)]
        properties = sorted({name for row in rows for name in row["properties"]})
        total = "" if state["total"] is None else " sur %s%s" % (
            state["total"], "" if state["total_final"] else " au moins")
        shown = ", ".join(name for name in state["headers"] if name not in state["hidden"])
        if state["hidden"]:
            shown += " (non affichées à cette largeur : %s)" % ", ".join(state["hidden"])
        if rows and column not in rows[0]["cells"] and column not in properties:
            return ("La table '%s' n'a ni colonne affichée ni propriété %r. Colonnes : %s. Propriétés : %s."
                    % (table, column, shown, ", ".join(properties) or "aucune lisible"))
        return ("Aucune ligne de la table '%s' ne porte %s = %r après %g s (%d ligne(s) lue(s)%s).%s%s\n%s" % (
            table, column, value, budget, len(rows), total,
            " Toute la table n'a pas été lue : la filtrer d'abord, ou allonger timeout=."
            if state["total"] is not None and len(rows) < state["total"] else "",
            self._page_errors(), format_rows(rows)))
