"""Une table UI5 lue en entier, le miroir web de `Read Full Grid`.

Une page SAP Fiori ne garde que les lignes qu'elle montre : une liste de 4133 voyages en charge 30.
``sap.m.Table`` en ajoute à mesure qu'on descend, ``sap.ui.table.Table`` en recycle une dizaine. Une page
de lignes n'est quittée que lue deux fois pareille, et le compte final est confronté au total annoncé.
"""
import json
from typing import TYPE_CHECKING, Any, Optional

from robot.api import logger
from robot.utils import timestr_to_secs

from sapfx_common.polling import poll_until
from sapfx_common.robot_args import OptionalNameListInput, as_name_list, as_optional_int

from .._ui5_js import TABLE_PLACE_JS, TABLE_ROWS_FROM_JS
from ._base import PermanentFailure

#: Au-delà, sans ``max_rows``, la lecture durerait des minutes sans que personne l'ait demandé. Mesuré sur une liste
#: SAP Fiori elements : 1200 lignes en 65 s, 4133 en 379 s ; UI5 redessine de plus en plus lentement, la lecture
#: d'une page n'y prend que 10 ms.
_ROWS_READ_UNASKED = 1000
_STEP_SECS = 0.1


class _Reading:
    """Les lignes lues jusqu'ici, par place, et celles qui n'en sont pas (groupes, totaux)."""

    def __init__(self) -> None:
        self.rows: dict[int, dict] = {}
        self.others: set[int] = set()
        self.state: dict = {}

    def add(self, state: dict) -> None:
        self.state = state
        self.rows.update({row["index"]: row for row in state["rows"]})
        self.others.update(state["others"])

    def next_missing(self) -> Optional[int]:
        """La première place pas encore lue ; ``None`` quand tout ce qui est annoncé l'est."""
        place = 0
        while place in self.rows or place in self.others:
            place += 1
        if self.state["grid"]:
            return place if place < (self.state["total"] or 0) or not self.state["total_final"] else None
        return place if self.state["more"] else None

    def count(self) -> int:
        """Ce que le total annoncé compte : ``sap.m.Table`` n'y met pas ses en-têtes de groupe, une table
        analytique ajoute sa ligne de total après la dernière place."""
        counted = [place for place in self.others if place < (self.state["total"] or 0)]
        return len(self.rows) + (len(counted) if self.state["grid"] else 0)


class TableFullReadKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : lire toutes les lignes d'une table UI5."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        ui5_timeout: Any
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _refuse_unread_table(self, table: str, state: dict, budget: float,
                                 loading_counts: bool = True) -> None: ...
        def _resolve_one(self, *args: Any, **kwargs: Any) -> str: ...
        def _show_more_rows(self, table: str, restart: bool, to: Optional[int] = None) -> str: ...

    def read_full_ui5_table(self, index: int = 0, *, columns: OptionalNameListInput = None, max_rows=None,
                            timeout=None, **selector_parts) -> list[dict[str, Any]]:
        """Lit toutes les lignes d'une table UI5, en la faisant défiler jusqu'au bout.

        Une page SAP Fiori ne charge que les premières lignes d'une longue liste, et les suivantes
        quand on descend. `Read Ui5 Table` lit ce qui est déjà là ; ce keyword descend, attend chaque
        page de lignes et vérifie enfin que le compte est bon. À prendre pour confronter une liste entière
        à une autre source. Pour une seule ligne, `Find Ui5 Table Row` suffit.

        Arguments :
        - ``index`` : quelle table prendre quand plusieurs correspondent, à partir de 0 (la première
          par défaut).
        - ``columns`` : les colonnes voulues, une liste ou ``TravelID,Agency`` : l'en-tête affiché, ou
          le nom technique de la donnée, qui n'est pas traduit et rend la valeur sans mise en forme.
          Sans lui, toutes les colonnes affichées.
        - ``max_rows`` : le nombre de lignes à lire au plus. Une lecture coupée laisse un avertissement
          dans le journal. Obligatoire quand la table en annonce plus de 1000 : la page ralentit en
          s'allongeant (une minute pour 1200 lignes, six pour 4000). Mieux vaut souvent filtrer d'abord.
        - ``timeout`` : combien de temps attendre au plus chaque page de lignes ; sans lui, le délai
          par défaut (voir `Attendre la page`).
        - ``selector_parts`` : ce qui désigne la table, en arguments nommés : ``controlType=``,
          ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend une liste, un dictionnaire par ligne, comme `Read Ui5 Table`, ou avec les seules colonnes
        demandées. Une colonne que la page n'affiche pas, faute de place, rend un texte vide et un
        avertissement ; sa donnée se lit par ``columns``. Les lignes de groupe et de total sont
        écartées. La table revient ensuite où elle était.

        Échoue quand des lignes annoncées n'arrivent pas, quand une colonne demandée n'existe pas, et
        quand le contrôle n'est pas une table. Dans une application
        SAP Fiori elements, désigner la table intérieure, dont l'identifiant finit par ``-innerTable``.

        Exemple :
        | `Fill Ui5 Fields`    Agency=070010
        | `Click Ui5 Control`    label=Go
        | `Wait For Ui5 Idle`
        | ${travels}=    `Read Full Ui5 Table`    columns=TravelID,Agency
        | ...    idSuffix=fe::table::Travel::LineItem-innerTable
        | Should Be True    len($travels) > 30
        """
        names = as_name_list(columns)
        limit = as_optional_int(max_rows, "max_rows")
        budget = float(timestr_to_secs(timeout if timeout is not None else self.ui5_timeout))
        table = self._resolve_one(selector_parts, index, budget, noun="table")
        place = self._evaluate(TABLE_PLACE_JS, arg=json.dumps({"id": table}))
        try:
            reading = self._read_to_the_end(table, limit, budget)
        finally:
            self._put_back(table, place)
        rows = [reading.rows[key] for key in sorted(reading.rows)][:limit]
        if names:
            return _with_columns(rows, names, reading.state)
        if rows and reading.state["hidden"]:
            logger.warn("Table '%s' : colonne(s) %s non affichée(s) à cette largeur de page, leurs cellules sont rendues "
                        "vides. Demander la donnée par son nom technique, avec columns=." % (
                            table, ", ".join(reading.state["hidden"])))
        return [{**dict.fromkeys(reading.state["headers"], ""), **row["cells"]} for row in rows]

    def _read_to_the_end(self, table: str, limit: Optional[int], budget: float) -> _Reading:
        reading = _Reading()
        reading.add(self._read_rows_from(table, 0, budget))
        while limit is None or len(reading.rows) < limit:
            total = reading.state["total"]
            if limit is None and total is not None and total > _ROWS_READ_UNASKED:
                raise PermanentFailure("La table '%s' annonce %s lignes, les lire prendrait plusieurs minutes : la "
                                       "filtrer d'abord, ou dire combien en lire avec max_rows=." % (table, total))
            missing = reading.next_missing()
            if missing is None:
                break
            reading.add(self._read_rows_from(table, missing, budget))
        total, final = reading.state["total"], reading.state["total_final"]
        if limit is not None and len(reading.rows) >= limit:
            if total is None or total > limit or not final:
                logger.warn("Table '%s' : %d ligne(s) lue(s) sur %s%s (max_rows)."
                            % (table, limit, total, "" if final else " au moins"))
        elif total is not None and reading.count() != total:
            raise AssertionError("La table '%s' annonce %s ligne(s), %d ont été lue(s) : elle n'en montre pas plus, ou ses "
                                 "données ont changé pendant la lecture." % (table, total, reading.count()))
        return reading

    def _read_rows_from(self, table: str, start: int, budget: float) -> dict:
        """Les lignes d'une page, à partir de la place ``start``, lues deux fois pareilles d'une table au
        repos. Tant que la page demandée n'est pas là, la table est descendue de nouveau."""
        state: dict = {}
        previous: Any = None
        blocked = ""
        if start:
            blocked = self._show_more_rows(table, restart=False, to=start)

        def arrived() -> bool:
            nonlocal state, previous, blocked
            try:
                read = dict(self._evaluate(TABLE_ROWS_FROM_JS, arg=json.dumps({"id": table, "from": start})) or {})
            except Exception:  # noqa: BLE001 (rendu en cours : la lecture suivante tranche)
                read = {}
            if not read or read.get("missing"):
                previous = None
                return False
            state = read
            if not state["supported"]:
                return True
            mark: Any = (state["first"], state["total"], [row["cells"] for row in state["rows"]], state["others"])
            settled, previous = mark == previous and not state["loading"], mark
            if not settled:
                return False
            places = {row["index"] for row in state["rows"]} | set(state["others"])
            at_the_end = state["total_final"] and start >= (state["total"] or 0) if state["grid"] else not state["more"]
            if start in places or at_the_end:
                return True
            blocked = self._show_more_rows(table, restart=False, to=start)
            previous = None
            return False

        if poll_until(arrived, budget, step=min(self.poll_interval, _STEP_SECS)) and state["supported"]:
            return state
        self._refuse_unread_table(table, state, budget)
        raise AssertionError("La table '%s' n'a pas montré sa ligne %d en %g s, sur %s annoncées.%s" % (
            table, start, budget, state["total"], " " + blocked if blocked else ""))

    def _put_back(self, table: str, place: Any) -> None:
        """Remet la table où elle était. La lecture est faite : un échec ici ne la perd pas."""
        try:
            self._evaluate(TABLE_PLACE_JS, arg=json.dumps({"id": table, "place": place}))
        except Exception as error:  # noqa: BLE001 (une table redessinée n'a plus de place à rendre)
            logger.debug("Table '%s' non remise à sa place : %s" % (table, error))


def _with_columns(rows: list, names: list, state: dict) -> list[dict[str, Any]]:
    """Les seules colonnes demandées : le texte affiché sous cet en-tête, sinon la donnée du modèle."""
    known = set(state["headers"]) - set(state["hidden"])
    known.update(name for row in rows for name in row["properties"])
    unknown = [name for name in names if name not in known] if rows else []
    if unknown:
        raise AssertionError("Colonne(s) %s inconnue(s). En-têtes affichés : %s. Données : %s.%s" % (
            ", ".join(unknown), ", ".join(h for h in state["headers"] if h not in state["hidden"]),
            ", ".join(sorted({name for row in rows for name in row["properties"]})) or "aucune",
            " Masquées à cette largeur de page : %s." % ", ".join(state["hidden"]) if state["hidden"] else ""))
    return [{name: row["cells"][name] if name in row["cells"] else row["properties"].get(name) for name in names}
            for row in rows]
