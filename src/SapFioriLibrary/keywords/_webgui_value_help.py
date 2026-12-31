"""Choisir une valeur dans l'aide à la saisie (F4) d'un champ affiché par le WebGUI.

Le miroir, dans le navigateur, de `Pick F4 Value`. Mesuré le 2026-12-30 sur les releases 754 et 758 : l'aide est un
contrôle qui occupe sa fenêtre (``wnd[1]/shell``), montre dix ou vingt lignes et en reçoit cent. La touche Page suivante
avance d'une page ; la suite arrive d'elle-même en 754, par la barre de défilement seulement en 758. Un double-clic choisit la ligne puis referme l'aide. Un calendrier, une aide qui demande d'abord des critères ou une liste de valeurs
personnelles sont d'autres fenêtres : refusées, refermées, nommées.
"""
import difflib
import re
from typing import TYPE_CHECKING, Any

from robot.utils import timestr_to_secs

from sapfx_common._semantic_fields import BOX_TYPES
from sapfx_common.polling import poll_until

from .._ui5_js import relative_sid
from .._webgui_js import WEBGUI_VALUE_HELP_PROBE_JS
from ._base import PermanentFailure
from ._table_rows import wanted_value
from ._webgui_logoff import close_button_of

_LISTED_VALUES = 10
_MOST_WINDOWS = 3
_TURNS_WITHIN = 1.5     # une page d'aide tournée se voit en moins d'une demi-seconde
_TRACK_PIXELS = 3       # en deçà, la piste n'offre plus de place à un clic : la poignée est au bout
_END_PIXELS = 12        # la poignée plus haut que cela : la barre annonce des lignes que la page n'a pas montrées
_PLACE = ("first", "last", "loaded")
_HIT_LIMIT = 500        # « Maximum No. of Hits », la limite que SAP pose d'office à une aide
_WINDOW = re.compile(r"wnd\[(\d+)\]")


class WebguiValueHelpKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : l'aide F4 d'un champ WebGUI."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        ui5_timeout: Any
        def _browser_limit(self, seconds: float) -> Any: ...
        def _evaluate(self, js: str, arg: Any = None) -> Any: ...
        def _observe_requests(self) -> None: ...
        def _scoped_selector(self, selector: str) -> str: ...
        def _settle(self, budget: float) -> None: ...
        def _top_window(self) -> dict: ...
        def _webgui_dialog_hint(self) -> str: ...
        def _webgui_field(self, *args: Any, **kwargs: Any) -> Any: ...
        def get_sid_value(self, sid: Any, timeout: Any = None) -> str: ...
        def click_sid(self, sid: Any) -> None: ...
        def resolve_sid(self, sid: Any) -> str: ...
        def send_webgui_vkey(self, vkey: Any, timeout: Any = None) -> None: ...

    def pick_webgui_f4_value(self, field, value, *, column=None, timeout=None) -> str:
        """Choisit une valeur dans l'aide à la saisie d'un champ du WebGUI, celle que la touche F4 ouvre.

        L'aide F4 est la fenêtre où SAP liste les valeurs possibles d'un champ. Le keyword l'ouvre, choisit la
        ligne et la referme, comme un utilisateur. Une longue aide est lue jusqu'à sa dernière ligne, une page à
        la fois : 10 à 20 secondes pour les 209 devises de SAP. Pour remplir le champ sans vérifier que l'aide propose la
        valeur, `Fill Webgui Fields` va plus vite.

        Arguments :
        - ``field`` : le libellé affiché à côté du champ, comme dans `Fill Webgui Fields`, ou son identifiant SAP
          GUI (``wnd[0]/usr/ctxtI1-LOW``).
        - ``value`` : le texte entier d'une cellule de l'aide, avec les mêmes majuscules : le code, ou sa
          description. Une valeur vide est refusée.
        - ``column`` : le titre de la colonne où la chercher, ou son nom technique. Sans lui, toutes les colonnes
          sont lues.
        - ``timeout`` : combien de temps attendre au plus à chaque étape ; sans lui, le délai par défaut (voir
          `Attendre la page`).

        Rend la valeur que le champ affiche après le choix.

        Échoue quand le champ n'a pas d'aide, quand aucune ligne ne porte la valeur, en donnant celles qui sont
        proposées, et quand plusieurs lignes la portent : ajouter ``column``, ou choisir une valeur que porte une
        seule ligne. L'aide est alors refermée et le champ n'a pas changé. Le calendrier d'une date et une aide qui demande d'abord des
        critères sont refusés aussi : pour une date, `Fill Webgui Fields` la saisit.

        Exemple :
        | `Run Webgui Transaction`    SE16
        | `Fill Webgui Fields`    Table Name=SPFLI
        | `Send Webgui Vkey`    Enter
        | ${airline}=    `Pick Webgui F4 Value`    CARRID    Lufthansa
        | Should Be Equal    ${airline}    LH
        """
        wanted, budget = wanted_value(value), float(timestr_to_secs(self.ui5_timeout if timeout is None else timeout))
        self._settle(budget)
        sid = self._f4_field(str(field), budget)
        below = int((_WINDOW.search(sid) or ["0", "0"])[1])
        self.click_sid(sid)
        self.send_webgui_vkey("F4", timeout=budget)
        offered: dict = {}

        def opened() -> bool:
            offered.update(self._evaluate(WEBGUI_VALUE_HELP_PROBE_JS) or {})
            return int(offered.get("window") or 0) > below

        if not poll_until(opened, budget, step=self.poll_interval):
            raise AssertionError("Le champ '%s' n'a pas ouvert d'aide F4 en %g s : il n'en a sans doute pas.%s" % (
                field, budget, self._webgui_dialog_hint()))
        try:
            whole = self._whole_webgui_help(offered, budget)
            row = _row_offering(str(field), whole, wanted, None if column in (None, "") else str(column).strip())
            chosen = self._show_webgui_help_row(self._evaluate(WEBGUI_VALUE_HELP_PROBE_JS), row, budget)
        except AssertionError:
            self._close_webgui_help(below, budget)
            raise
        self._observe_requests()
        with self._browser_limit(budget) as browser:
            browser.click_with_options(self._scoped_selector('css=[id="%s"]' % chosen), clickCount=2)
        if not poll_until(lambda: self._top_window()["window"] <= below, budget, step=self.poll_interval):
            self._close_webgui_help(below, budget)
            raise AssertionError("L'aide F4 du champ '%s' est restée ouverte après le choix de '%s'." % (field, wanted))
        self._settle(budget)
        shown = str(self.get_sid_value(sid)).strip()
        if not shown:
            raise AssertionError("Le champ '%s' est vide après le choix de '%s' dans son aide F4 : SAP n'a rien repris." % (
                field, wanted))
        return shown

    # -- internes -------------------------------------------------------------

    def _f4_field(self, field: str, budget: float) -> str:
        """Le SID du champ, donné tel quel ou trouvé par son libellé."""
        sid = relative_sid(field)
        if _WINDOW.match(sid):
            return sid
        found = self._webgui_field(field, budget, changeable_only=True)
        if found.type in BOX_TYPES or found.type == "GuiComboBox":
            raise ValueError("Le champ '%s' est une case ou une liste déroulante, sans aide F4 : `Fill Webgui Fields` le "
                             "remplit." % field)
        return str(found.id)

    def _whole_webgui_help(self, offered: dict, budget: float) -> dict:
        """L'aide lue jusqu'à sa dernière ligne : deux lignes qui portent la valeur ne se départagent que là. Les
        lignes sont rangées par leur numéro, la page jetant les plus anciennes en 758."""
        if not offered["list"]:
            return offered
        rows, turned = {row["number"]: row for row in offered["rows"]}, False
        while turned or offered["last"] < offered["loaded"]:
            after = self._turn_webgui_help(offered, True, budget)
            if after is None:
                break
            offered, turned = after, True
            rows.update((row["number"], row) for row in offered["rows"])
        bar = offered["bar"]
        below = bar["height"] - bar["handle_top"] - bar["handle_height"]
        if len(rows) != offered["loaded"] or offered["last"] < offered["loaded"] or (bar["id"] and below >= _END_PIXELS):
            raise AssertionError("L'aide F4 ne défile plus après sa ligne %d : %d ligne(s) lue(s) sur %d au moins." % (
                offered["last"], len(rows), offered["loaded"]))
        return dict(offered, rows=[rows[number] for number in sorted(rows)])

    def _show_webgui_help_row(self, offered: dict, wanted: dict, budget: float) -> str:
        """Amène la ligne sous les yeux (hors de vue, elle ne se clique pas) et rend l'id de sa cellule."""
        while not offered["first"] <= wanted["number"] <= offered["last"]:
            after = self._turn_webgui_help(offered, wanted["number"] > offered["last"], budget)
            if after is None:
                raise AssertionError("La ligne %d de l'aide F4 n'est pas venue à l'écran." % wanted["number"])
            offered = after
        return next(row["id"] for row in offered["rows"] if row["number"] == wanted["number"])

    def _turn_webgui_help(self, offered: dict, down: bool, budget: float) -> Any:
        """Tourne une page de l'aide et rend sa lecture ; rien quand elle n'a pas bougé. La barre de défilement
        d'abord, seule à faire venir en 758 les lignes que la page n'a pas encore reçues ; la touche sinon."""
        bar = offered["bar"]
        room = bar["height"] - bar["handle_top"] - bar["handle_height"] if down else bar["handle_top"]
        at = {"position_x": bar["width"] / 2, "position_y": bar["height"] - room / 2 if down else room / 2}
        start = next(row["id"] for row in offered["rows"] if row["number"] == offered["first"])
        place = [offered[name] for name in _PLACE]
        after: dict = {}

        def moved() -> bool:
            after.clear()
            after.update(self._evaluate(WEBGUI_VALUE_HELP_PROBE_JS) or {})
            return bool(after.get("last")) and [after[name] for name in _PLACE] != place

        for gesture in ("bar", "key") if bar["id"] and room >= _TRACK_PIXELS else ("key",):
            self._observe_requests()
            with self._browser_limit(budget) as browser:
                if gesture == "key":
                    selector = self._scoped_selector('css=[id="%s"]' % start)
                    browser.click(selector)
                    browser.press_keys(selector, "PageDown" if down else "PageUp")
                else:
                    browser.click_with_options(self._scoped_selector('css=[id="%s"]' % bar["id"]), **at)
            self._settle(budget)
            if poll_until(moved, min(budget, _TURNS_WITHIN), step=0.1):
                return self._evaluate(WEBGUI_VALUE_HELP_PROBE_JS)
        return None

    def _close_webgui_help(self, below: int, budget: float) -> None:
        """Referme les fenêtres ouvertes par F4, sans toucher à celle qui porte le champ."""
        for _ in range(_MOST_WINDOWS):
            top = self._top_window()
            if top["window"] <= below:
                return
            with self._browser_limit(budget) as browser:
                browser.click(self.resolve_sid(close_button_of(top["window"], top["buttons"])))
            self._settle(budget)


def _row_offering(field: str, offered: dict, wanted: str, column: Any) -> dict:
    """LA ligne de l'aide qui porte la valeur."""
    if not offered["list"]:
        raise PermanentFailure("L'aide F4 du champ '%s' %s. Elle est refermée. `Fill Webgui Fields` remplit le champ sans "
                               "l'ouvrir." % (field, "est un calendrier, pas une liste de valeurs" if offered["calendar"] else
                                              "demande d'abord des critères, ou n'est pas une liste de valeurs"))
    columns, rows = offered["columns"], offered["rows"]
    named = "%s" if column is None else "%%s dans la colonne '%s'" % column
    places = [place for place, head in enumerate(columns) if column in (None, head["title"], head["name"])]
    if not places:
        raise PermanentFailure("L'aide F4 du champ '%s' n'a pas de colonne '%s'. Colonnes : %s." % (
            field, column, ", ".join("%s (%s)" % (head["title"], head["name"]) for head in columns)))
    found = [row for row in rows if any(row["cells"][place] == wanted for place in places)]
    if len(found) == 1:
        return found[0]
    if found:
        raise PermanentFailure("%d lignes de l'aide F4 du champ '%s' portent %s : %s. Choisir une valeur que "
                               "porte une seule ligne, ou nommer sa colonne avec column=." % (len(found), field, named % repr(wanted), " ; ".join(
                                   " | ".join(row["cells"]) for row in found[:_LISTED_VALUES])))
    values = [row["cells"][place] for row in rows for place in places if row["cells"][place]]
    close = difflib.get_close_matches(wanted, values, n=1)
    raise PermanentFailure("L'aide F4 du champ '%s' ne propose pas %s, sur %d ligne(s).%s Lignes : %s%s." % (
        field, named % repr(wanted), len(rows), " La plus proche : %r." % close[0] if close else "",
        " ; ".join(" | ".join(row["cells"]) for row in rows[:_LISTED_VALUES]) or "aucune",
        (" et %d autres" % (len(rows) - _LISTED_VALUES) if len(rows) > _LISTED_VALUES else "") + (
            " (SAP limite cette aide : la valeur peut exister sans y être)" if len(rows) >= _HIT_LIMIT else "")))
