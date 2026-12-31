"""Une grille ALV du WebGUI lue en entier, le miroir de `Read Full Grid` et de `Read Full Ui5 Table`.

La page ne porte qu'une fenêtre de lignes : 43 sur 2000 à l'ouverture, une vingtaine de plus par page demandée, et
les plus anciennes jetées par paquets au-delà de 200. Chaque ligne garde son numéro ABSOLU dans la grille
(``row[185]``), donc elle est rangée par ce numéro au fur et à mesure.
"""
import time
from typing import TYPE_CHECKING, Any, Optional

from robot.api import logger
from robot.utils import timestr_to_secs

from sapfx_common.polling import poll_until
from sapfx_common.robot_args import OptionalNameListInput, as_name_list, as_optional_int

from ._base import PermanentFailure
from ._webgui_grid_scroll import STEP_SECS, GridScroll

#: Au-delà, sans ``max_rows``, la lecture durerait sans que personne l'ait demandé (environ 0,5 s par page de vingt lignes).
_ROWS_READ_UNASKED = 1000


class WebguiGridFullReadKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : lire toutes les lignes d'une grille WebGUI."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        ui5_timeout: Any
        def _await_last_answer(self, budget: float) -> float: ...
        def _put_webgui_grid_back(self, sid: str, place: dict, budget: float) -> None: ...
        def _scroll_webgui_grid(self, sid: str, payload: dict, wanted: int, budget: float) -> None: ...
        def _webgui_dialog_hint(self) -> str: ...
        def _webgui_grid_payload(self, sid: Any) -> dict: ...
        def read_webgui_grid(self, sid: Any = "", timeout: Any = None) -> dict: ...
        def wait_for_ui5_idle(self, *args: Any, **kwargs: Any) -> Any: ...

    def read_full_webgui_grid(self, sid="", *, columns: OptionalNameListInput = None, max_rows=None,
                              timeout=None) -> list[dict[str, str]]:
        """Lit toutes les lignes d'une grille ALV affichée dans le WebGUI, en la faisant défiler.

        La grille ALV est le tableau à colonnes des transactions SAP, SE16 par exemple. Dans le navigateur, le
        serveur n'en envoie que les premières lignes, et les suivantes quand on descend. `Read Webgui Grid` lit
        ce qui est déjà là ; ce keyword descend jusqu'au bout et vérifie que le compte est celui que la grille
        annonce. À prendre pour confronter une liste entière à une autre source. Pour le seul nombre de lignes,
        `Get Webgui Grid Info` suffit.

        Arguments :
        - ``sid`` : l'identifiant de la grille, ``wnd[0]/usr/cntlGRID1/shellcont/shell`` par exemple. Inutile
          quand l'écran n'en porte qu'une.
        - ``columns`` : les colonnes voulues, une liste ou ``CARRID,CONNID`` : le nom technique, ou le titre
          affiché. Sans lui, toutes.
        - ``max_rows`` : le nombre de lignes à lire au plus. Une lecture coupée laisse un avertissement dans le
          journal. Obligatoire quand la grille en annonce plus de 1000 : il faut compter environ
          25 secondes par millier de lignes, et filtrer d'abord vaut souvent mieux.
        - ``timeout`` : combien de temps attendre au plus la grille, puis chaque page de lignes ; sans lui, le
          délai par défaut (voir `Attendre la page`).

        Rend une liste, un dictionnaire par ligne, rangé par nom technique de colonne, ou par les noms donnés à
        ``columns``. Les valeurs sont celles de l'écran, au format de l'utilisateur. Une case cochée rend ``X``
        et une case vide un texte vide ; une icône rend son infobulle, ou à défaut le nom de son image. La
        grille revient ensuite en haut, ou près de la ligne où elle était.

        Échoue quand l'écran n'a pas de grille, quand des lignes annoncées n'arrivent pas, quand une ligne déjà
        lue change pendant la lecture, quand une fenêtre couvre la grille, et quand une colonne demandée
        n'existe pas.

        Exemple :
        | `Run Webgui Transaction`    SE16
        | `Fill Webgui Fields`    Table Name=TCURC
        | `Send Webgui Vkey`    Enter
        | `Fill Webgui Fields`    Maximum No. of Hits=500
        | `Send Webgui Vkey`    F8
        | ${currencies}=    `Read Full Webgui Grid`    columns=WAERS,ISOCD
        | ${grid}=    `Get Webgui Grid Info`
        | Length Should Be    ${currencies}    ${grid}[declared_rows]
        """
        names = as_name_list(columns)
        limit = as_optional_int(max_rows, "max_rows")
        budget = float(timestr_to_secs(self.ui5_timeout if timeout is None else timeout))
        self._await_last_answer(budget)
        grid = self.read_webgui_grid(sid, timeout=budget)
        keys = wanted_columns(grid, names)
        rows: dict[int, dict[str, str]] = {}
        start = self._webgui_grid_payload(grid["sid"])
        try:
            total = self._read_webgui_rows(grid["sid"], rows, limit, budget)
        finally:
            self._put_webgui_grid_back(grid["sid"], start["place"], budget)
        if limit is not None and total > limit:
            logger.warn("Grille '%s' : %d ligne(s) lue(s) sur %d (max_rows)." % (grid["sid"], limit, total))
        return [{name: rows[number].get(key, "") for name, key in keys.items()} for number in sorted(rows)][:limit]

    # -- internes -------------------------------------------------------------

    def _read_webgui_rows(self, sid: str, rows: dict, limit: Optional[int], budget: float) -> int:
        """Range dans ``rows`` chaque ligne par son numéro, et rend le total annoncé."""
        number = 1
        while True:
            total = self._collect_webgui_rows(sid, rows, number, budget)
            if limit is None and total > _ROWS_READ_UNASKED:
                raise PermanentFailure("La grille '%s' annonce %d lignes, les lire prendrait plus de 25 secondes : la "
                                       "filtrer d'abord, ou dire combien en lire avec max_rows=." % (sid, total))
            last = total if limit is None else min(total, limit)
            while number in rows:
                number += 1
            if number > last:
                return total

    def _collect_webgui_rows(self, sid: str, rows: dict, wanted: int, budget: float) -> int:
        """Fait venir la ligne ``wanted``, puis range toutes celles que la page porte, lues deux fois
        pareilles d'une page au repos."""
        seen: dict = {"previous": None, "read": {}, "total": 0, "error": ""}
        scroll = GridScroll(self, sid)
        deadline = time.monotonic() + budget

        def arrived() -> bool:
            try:
                payload = self._webgui_grid_payload(sid)
            except AssertionError as error:   # la grille se redessine : la lecture suivante tranche
                seen.update(previous=None, error=" " + str(error))
                return False
            read = dict(zip(payload["row_numbers"], payload["rows"], strict=True))
            seen.update(total=int(payload["declared_rows"] or 0), error="")
            if wanted not in read and wanted <= seen["total"]:
                seen["previous"] = None
                scroll.towards(wanted, payload, max(1.0, deadline - time.monotonic()))
                return False
            if read != seen["previous"]:
                seen["previous"] = read
                self.wait_for_ui5_idle(timeout=max(1.0, deadline - time.monotonic()), settle="0.1s")
                return False
            seen["read"] = read
            return True

        if not poll_until(arrived, budget, step=min(float(self.poll_interval), STEP_SECS)):
            raise AssertionError("La grille WebGUI '%s' n'a pas montré sa ligne %d en %g s, sur %d annoncées.%s%s" % (
                sid, wanted, budget, seen["total"], seen["error"], self._webgui_dialog_hint()))
        changed = [number for number, row in seen["read"].items() if rows.get(number, row) != row]
        if changed:
            raise AssertionError("La ligne %d de la grille WebGUI '%s' a changé pendant la lecture : le relevé mélangerait "
                                 "deux états. La relire quand les données ne bougent plus." % (changed[0], sid))
        rows.update(seen["read"])
        return seen["total"]


def wanted_columns(grid: dict, names: list) -> dict[str, str]:
    """``{nom rendu: nom technique}`` : toutes les colonnes, ou les noms demandés, techniques ou affichés."""
    if not names:
        return {column: column for column in grid["columns"]}
    found: dict[str, str] = {}
    for name in names:
        titled = [name] if name in grid["columns"] else [c for c in grid["columns"] if grid["headers"][c] == name]
        if len(titled) != 1:
            raise AssertionError("Colonne '%s' %s dans la grille WebGUI '%s'. Colonnes : %s." % (
                name, "portée par %s : la désigner par son nom technique" % ", ".join(titled) if titled else "inconnue",
                grid["sid"], ", ".join("%s (%s)" % (c, grid["headers"][c]) for c in grid["columns"])))
        found[name] = titled[0]
    return found
