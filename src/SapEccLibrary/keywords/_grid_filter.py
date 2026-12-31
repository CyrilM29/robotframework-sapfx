"""Le FILTRE d'une grille ALV : poser un critère sur une colonne, retirer le
filtre, lire les colonnes filtrées.

Mesuré le 2026-12-25 sur a4h (754, SAP GUI 8.00), sur la grille de SE16 et sur
``BCALV_GRID_DEMO``. Le geste passe par l'entrée ``&FILTER`` du menu contextuel
et par le dialogue « Determine Values for Filter Criteria » (``SAPLSSEL``), et
chacune de ses étapes a un piège que l'appelant n'a pas à connaître :

- le dialogue s'ouvre sur la colonne de la cellule COURANTE, pas sur la colonne
  sélectionnée : sans l'en-tête comme cellule courante, le critère se pose sur
  une autre colonne, et une cellule de données le pré-remplit de sa valeur ;
- un critère posé s'AJOUTE à ceux des autres colonnes, et la borne haute d'un
  ancien critère reste en place si on ne réécrit que la borne basse ;
- le bouton « Delete All Selections » (``btn[16]``) ne vide que le critère où
  se trouve le curseur, sélections multiples comprises ;
- le libellé d'un critère est le texte LONG de la colonne (son infobulle), pas
  le titre affiché (« Airline » pour une colonne titrée « ID ») ;
- annuler un dialogue dont les critères ont changé ouvre une question
  (« Apply? ») qui bloque l'écran ;
- un montant ne se compare que dans UNE devise : SAP prend celle de la première
  ligne et masque les autres sans le dire (12 lignes au lieu de 56 sur
  ``SFLIGHT``), alors que le dialogue la montre déjà remplie à l'ouverture.

Chaque geste est relu par ``IsColumnFiltered`` : un filtre annoncé et non posé
fait échouer le keyword.
"""
import re
from typing import TYPE_CHECKING, Any, Optional, Union

from pythoncom import com_error
from robot.api import logger

from sapfx_common.gui_element_id import GuiElementIdInput
from sapfx_common.robot_args import as_name_list
from sapfx_common.tab_strip import relative_id

_FILTER_CODE = "&FILTER"
_EXECUTE = "wnd[%s]/tbar[0]/btn[0]"
_EMPTY_CRITERION = "wnd[%s]/tbar[0]/btn[16]"
_LABEL_ID = re.compile(r"/txt%_%%DYN(\d+)_%_APP_%-TEXT$")
_BOUND_ID = re.compile(r"/c?txt%%DYN(\d+)-(LOW|HIGH)$")


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _wanted_values(value: Any) -> list[str]:
    """Les valeurs demandées, sans les vides : une valeur seule, une liste, ou
    la liste écrite en texte qu'envoie un agent (``['LH', 'AA']``)."""
    text = _text(value) if isinstance(value, str) else ""
    if isinstance(value, str) and not (text.startswith("[") and text.endswith("]")):
        return [text] if text else []
    return as_name_list(value, "value")


class GridFilterKeywords:
    """Mixin ajouté à :class:`SapEccLibrary` : poser, retirer et lire le filtre
    d'une grille ALV."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement.
        session: Any
        def _children_of(self, *args: Any, **kwargs: Any) -> Any: ...
        def _grid(self, *args: Any, **kwargs: Any) -> Any: ...
        def _abandon_dialog(self, *args: Any, **kwargs: Any) -> None: ...
        def _topmost_modal_window(self, *args: Any, **kwargs: Any) -> Any: ...
        def fill_multiple_selection(self, *args: Any, **kwargs: Any) -> Any: ...
        def select_grid_context_menu_item(self, *args: Any, **kwargs: Any) -> Any: ...
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...
        def wait_until_busy_done(self, *args: Any, **kwargs: Any) -> Any: ...

    # ------------------------------------------------------------- le dialogue

    def _filter_criteria(self, window: int) -> dict[str, dict[str, str]]:
        """Les critères du dialogue : ``{numéro: {LABEL: texte, LOW: id, HIGH: id}}``."""
        criteria: dict[str, dict[str, str]] = {}
        pending = [self.session.findById("wnd[%s]/usr" % window)]
        while pending:
            for child in self._children_of(pending.pop()):
                child_id = relative_id(str(getattr(child, "Id", "") or ""))
                label, bound = _LABEL_ID.search(child_id), _BOUND_ID.search(child_id)
                if label:
                    criteria.setdefault(label.group(1), {})["LABEL"] = _text(child.Text)
                elif bound:
                    criteria.setdefault(bound.group(1), {})[bound.group(2)] = child_id
                else:
                    pending.append(child)
        return {number: criterion for number, criterion in sorted(criteria.items())
                if "LOW" in criterion}

    def _open_grid_filter(self, table_id: Any, column: str = "") -> int:
        """Ouvre le dialogue de filtre, sur ``column`` ou sur les critères déjà
        posés, et rend le numéro de sa fenêtre."""
        grid = self._grid(table_id)
        below = self._topmost_modal_window() or 0
        grid.ClearSelection()
        if column:
            # La ligne -1 est l'en-tête : le dialogue s'ouvre sur cette colonne,
            # sans la valeur d'une cellule comme critère proposé.
            grid.SetCurrentCell(-1, column)
            grid.SelectColumn(column)
        self.select_grid_context_menu_item(table_id, _FILTER_CODE)
        window = self._topmost_modal_window() or 0
        if window <= below or not self._filter_criteria(window):
            self.take_screenshot()
            if window > below:
                self._abandon_dialog(window)
            raise AssertionError(
                "Le filtre de la grille '%s' n'a pas ouvert son dialogue de critères." % table_id)
        return window

    def _empty_filter_criterion(self, window: int, criterion: dict[str, str]) -> None:
        """Vide UN critère, sélections multiples comprises : ``btn[16]`` vise
        celui où se trouve le curseur."""
        self.session.findById(criterion["LOW"]).SetFocus()
        self.session.findById(_EMPTY_CRITERION % window).Press()
        self.wait_until_busy_done()

    def _dialog_text(self, window: int) -> str:
        """Le texte d'un message en fenêtre modale, ses lignes jointes."""
        fields = self._children_of(self.session.findById("wnd[%s]/usr" % window))
        return " ".join(filter(None, (_text(getattr(field, "Text", "")) for field in fields)))

    def _apply_filter(self, table_id: Any, window: int, attempt: str) -> None:
        """Exécute le dialogue ; un refus de SAP échoue avec SON message, le
        filtre précédent gardé."""
        self.session.findById(_EXECUTE % window).Press()
        self.wait_until_busy_done()
        top = self._topmost_modal_window() or 0
        if top < window:
            return
        self.take_screenshot()
        message = self._dialog_text(top) if top > window else "le dialogue est resté ouvert"
        self._abandon_dialog(window)
        raise ValueError(
            "SAP refuse %s sur la grille '%s' : %s. Une valeur s'écrit comme la grille "
            "l'affiche (422,94 ou 15.11.2016 selon l'utilisateur : `Get User Formats`). "
            "Le filtre précédent est gardé." % (attempt, table_id, message))

    # -------------------------------------------------------------- la colonne

    def _filterable_column(self, table_id: Any, grid: Any, column: Any) -> str:
        wanted, available = _text(column), [str(c) for c in grid.ColumnOrder]
        if wanted not in available:
            self.take_screenshot()
            raise ValueError("Aucune colonne %r dans la grille '%s'. Colonnes : %s."
                             % (wanted, table_id, ", ".join(available)))
        return wanted

    @staticmethod
    def _column_labels(grid: Any, column: str) -> set[str]:
        """Les textes sous lesquels le dialogue peut nommer une colonne : son id
        technique, son infobulle (le texte long) et ses titres."""
        labels = {column}
        try:
            labels.add(_text(grid.GetColumnTooltip(column)))
            titles = grid.GetColumnTitles(column)
            labels.update(_text(titles(index)) for index in range(int(titles.Count)))
        except (AttributeError, com_error):
            pass
        return labels - {""}

    def _criterion_of_column(self, grid: Any, column: str,
                             criteria: dict[str, dict[str, str]]) -> Optional[dict[str, str]]:
        """Le critère de ``column``, ou ``None`` s'il ne se désigne pas sans
        ambiguïté. Un critère seul est le sien : le dialogue vient de s'ouvrir
        sur elle."""
        if len(criteria) == 1:
            return next(iter(criteria.values()))
        labels = self._column_labels(grid, column)
        named = [c for c in criteria.values() if c.get("LABEL") in labels]
        return named[0] if len(named) == 1 else None

    def _refuse_imposed_criterion(self, table_id: Any, grid: Any, window: int, column: str,
                                  criteria: dict[str, dict[str, str]]) -> None:
        """Refuse un critère que SAP remplit de lui-même sur une AUTRE colonne :
        la devise d'un montant, l'unité d'une quantité, prises de la première
        ligne. L'appliquer masquerait des lignes que l'appelant demande."""
        columns = [str(c) for c in grid.ColumnOrder]
        asked = self._column_labels(grid, column)
        for filtered in self.get_grid_filtered_columns(table_id):
            asked |= self._column_labels(grid, filtered)
        for criterion in criteria.values():
            label = criterion.get("LABEL", "")
            imposed = _text(self.session.findById(criterion["LOW"]).Text)
            if not imposed or label in asked:
                continue
            name = next((c for c in columns if label in self._column_labels(grid, c)), label)
            self.take_screenshot()
            self._abandon_dialog(window)
            raise ValueError(
                "La colonne %r porte un montant ou une quantité, que SAP ne compare que dans une "
                "devise ou une unité : il prendrait %r (colonne %s) et masquerait les autres "
                "lignes. La choisir d'abord : `Set Grid Filter` sur %s, puis sur %s."
                % (column, imposed, name, name, column))

    # ------------------------------------------------------------- les keywords

    def get_grid_filtered_columns(self, table_id: GuiElementIdInput) -> list[str]:
        """Donne les colonnes d'une grille ALV sur lesquelles un filtre est posé.

        Une grille filtrée ne montre qu'une partie de ses lignes, et rien ne le dit quand on les
        lit. À appeler avant de compter ou de relever une grille que le test n'a pas filtrée
        lui-même : une variante d'affichage peut l'avoir fait.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).

        Rend la liste des identifiants techniques des colonnes filtrées, dans l'ordre d'affichage,
        vide quand il n'y a pas de filtre. `Clear Grid Filter` retire le filtre. Échoue quand
        l'élément n'est pas une grille ALV.

        Exemple :
        | ${filtered}=    `Get Grid Filtered Columns`    wnd[0]/usr/cntlGRID1/shellcont/shell
        | Should Be Empty    ${filtered}
        """
        grid = self._grid(table_id)
        return [str(c) for c in grid.ColumnOrder if grid.IsColumnFiltered(c)]

    def set_grid_filter(self, table_id: GuiElementIdInput, column: str,
                        value: Union[str, list] = "", high: Optional[str] = None,
                        excluded: Union[str, list] = "") -> int:
        """Filtre une grille ALV sur une colonne et rend le nombre de lignes restées affichées.

        Le filtre masque des lignes à l'écran et ne change aucune donnée. Il remplace celui de la
        même colonne et s'ajoute à ceux des autres : `Clear Grid Filter` d'abord, pour repartir de
        toutes les lignes.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``column`` : l'identifiant technique de la colonne, ``CARRID`` par exemple (`Get Grid
          Column Ids` les liste).
        - ``value`` : une valeur, un motif à étoiles (``A*``), ou une liste créée par ``Create
          List``. Le texte ``LH,AA`` est une seule valeur. S'écrit comme la grille l'affiche (`Get
          User Formats`).
        - ``high`` : la borne haute d'un intervalle dont ``value`` est la borne basse, bornes
          comprises. Ne se combine pas avec une liste.
        - ``excluded`` : la valeur, le motif ou la liste à masquer. Donné seul, il garde toutes les
          autres lignes.

        Rend un nombre. Zéro n'est pas une erreur. Une valeur exacte respecte les majuscules, un
        motif non : ``lufthansa`` ne trouve rien, ``*air*`` trouve ``Air Berlin``.

        Échoue quand SAP refuse la valeur, avec son message et en gardant le filtre précédent.
        Échoue aussi sur un montant ou une quantité tant que la colonne de la devise ou de l'unité
        n'est pas filtrée : SAP prendrait celle de la première ligne et masquerait les autres. Le
        message nomme cette colonne.

        Exemple :
        | ${rows}=    `Set Grid Filter`    wnd[0]/usr/cntlGRID1/shellcont/shell    CARRID    A    D
        | Should Be Equal As Integers    ${rows}    7
        | @{carriers}=    Create List    LH    AZ
        | ${rows}=    `Set Grid Filter`    wnd[0]/usr/cntlGRID1/shellcont/shell    CARRID    ${carriers}
        | Should Be Equal As Integers    ${rows}    2
        | ${rows}=    `Set Grid Filter`    wnd[0]/usr/cntlGRID1/shellcont/shell    CARRID    excluded=LH
        | Should Be Equal As Integers    ${rows}    17
        | `Clear Grid Filter`    wnd[0]/usr/cntlGRID1/shellcont/shell
        """
        values, upper, hidden = _wanted_values(value), _text(high), _wanted_values(excluded)
        if upper and not values:
            raise ValueError("Une borne haute (`high`) demande sa borne basse (`value`).")
        if not values and not hidden:
            raise ValueError("Un critère vide ne filtre rien : donner une valeur, ou retirer le "
                             "filtre par `Clear Grid Filter`.")
        if upper and len(values) > 1:
            raise ValueError("Une liste de valeurs n'a pas de borne haute : donner la liste, ou "
                             "un intervalle (`value` et `high`).")
        grid = self._grid(table_id)
        wanted = self._filterable_column(table_id, grid, column)
        before = self.get_grid_filtered_columns(table_id)
        window = self._open_grid_filter(table_id, wanted)
        criteria = self._filter_criteria(window)
        criterion = self._criterion_of_column(grid, wanted, criteria)
        if criterion is None:
            self.take_screenshot()
            self._abandon_dialog(window)
            raise ValueError(
                "Le critère de la colonne %r ne se reconnaît pas parmi ceux du dialogue (%s) : "
                "retirer d'abord les autres filtres par `Clear Grid Filter`."
                % (wanted, ", ".join(c.get("LABEL", "?") for c in criteria.values())))
        self._refuse_imposed_criterion(table_id, grid, window, wanted, criteria)
        self._empty_filter_criterion(window, criterion)
        if len(values) > 1 or hidden:
            self._write_filter_values(window, wanted, criterion, values, upper, hidden)
        else:
            for bound, text in (("LOW", values[0]), ("HIGH", upper)):
                if text:
                    self._write_filter_bound(window, wanted, criterion, bound, text)
        attempt = "le critère %s = %s%s%s" % (
            wanted, ", ".join(map(repr, values)) or "tout", " à %r" % upper if upper else "",
            " sauf %s" % ", ".join(map(repr, hidden)) if hidden else "")
        self._apply_filter(table_id, window, attempt)
        after = self.get_grid_filtered_columns(table_id)
        if wanted not in after or set(before) - set(after):
            self.take_screenshot()
            raise AssertionError(
                "Après %s, la grille '%s' est filtrée sur %s (avant : %s) : le critère n'est "
                "pas celui demandé." % (attempt, table_id, after or "rien", before or "rien"))
        rows = int(self._grid(table_id).RowCount)
        logger.info("Grille '%s' filtrée sur %s, %s ligne(s) affichée(s)."
                    % (table_id, ", ".join(after), rows))
        return rows

    def _write_filter_values(self, window: int, column: str, criterion: dict[str, str],
                             values: list[str], upper: str, hidden: list[str]) -> None:
        """Pose une liste de valeurs, ou des exclusions, par la sélection multiple
        du critère."""
        try:
            self.fill_multiple_selection([] if upper else values, criterion["LOW"],
                                         ranges={values[0]: upper} if upper else None,
                                         excluded=hidden)
        except (AssertionError, ValueError) as failure:
            self._abandon_dialog(window)
            raise ValueError("Le critère de %r ne prend pas la liste %s : %s"
                             % (column, values + hidden, failure)) from failure

    def _write_filter_bound(self, window: int, column: str, criterion: dict[str, str],
                            bound: str, text: str) -> None:
        """Écrit une borne et la relit : un champ fermé, ou plus court que la
        valeur, filtrerait sur autre chose."""
        field = self.session.findById(criterion[bound]) if bound in criterion else None
        if field is not None and field.Changeable:
            field.Text = text
            if _text(field.Text) == text:
                return
        kept = _text(field.Text) if field is not None else "aucun champ"
        self.take_screenshot()
        self._abandon_dialog(window)
        raise ValueError("La borne %s du critère de %r ne prend pas la valeur %r (relu : %r)."
                         % ("basse" if bound == "LOW" else "haute", column, text, kept))

    def clear_grid_filter(self, table_id: GuiElementIdInput) -> int:
        """Retire tous les filtres d'une grille ALV et rend le nombre de lignes affichées.

        À appeler avant de compter toutes les lignes, ou entre deux filtres qui ne doivent pas
        s'ajouter. Une grille sans filtre reste telle quelle. Pour savoir ce qui était filtré, lire
        d'abord `Get Grid Filtered Columns`.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).

        Rend un nombre. Échoue quand une colonne reste filtrée malgré tout, en la nommant, ou quand
        l'élément n'est pas une grille ALV.

        Exemple :
        | `Set Grid Filter`    wnd[0]/usr/cntlGRID1/shellcont/shell    CARRID    A*
        | ${rows}=    `Clear Grid Filter`    wnd[0]/usr/cntlGRID1/shellcont/shell
        | Should Be Equal As Integers    ${rows}    18
        """
        if self.get_grid_filtered_columns(table_id):
            window = self._open_grid_filter(table_id)
            for criterion in self._filter_criteria(window).values():
                self._empty_filter_criterion(window, criterion)
            self._apply_filter(table_id, window, "le retrait du filtre")
            left = self.get_grid_filtered_columns(table_id)
            if left:
                self.take_screenshot()
                raise AssertionError("La grille '%s' est restée filtrée sur %s."
                                     % (table_id, ", ".join(left)))
        return int(self._grid(table_id).RowCount)
