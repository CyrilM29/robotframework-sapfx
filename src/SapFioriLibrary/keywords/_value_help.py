"""Une valeur choisie dans l'AIDE À LA SAISIE d'un champ UI5.

Le miroir web de `Pick F4 Value` (SAP GUI) : le geste quotidien « ouvrir l'aide, chercher,
choisir la ligne, valider » en un keyword. Quatre boîtes couvrent les applications Fiori :
``sap.m.SelectDialog``, ``sap.m.TableSelectDialog``, celle de Fiori Elements V2
(``sap.ui.comp``) et celle de V4 (``sap.ui.mdc``). Elles n'ont ni les mêmes lignes, ni le
même bouton, et certaines n'affichent rien tant qu'on n'a pas cherché ; la page les ramène
à une seule description (chapitre ``_ui5_bundle_valuehelp.js.tpl``).

L'aide s'ouvre par F4, comme au clavier : la touche vaut pour les quatre, là où l'icône
change d'identifiant.
"""
import re
from typing import TYPE_CHECKING, Any, Optional

from robot.utils import timestr_to_secs

from sapfx_common.polling import poll_until

from .._ui5_js import VALUE_HELP_FIELD_JS, VALUE_HELP_STATE_JS

_LISTED_ROWS = 15
_OPENING_SECS = 5.0         # sans boîte au bout de ce délai, la touche s'est perdue : renvoyée une fois
_FIRST_ROWS_SECS = 2.0      # une aide préremplie a ses lignes après le premier repos
_SELECTION_SECS = 1.5       # une ligne cliquée se marque choisie, ou la boîte se referme
_ESCAPES = 3
_CLOSING_SECS = 1.0


def matching_row(rows: list, wanted: str) -> Optional[dict]:
    """La ligne dont un texte vaut exactement ``wanted``. Plusieurs lignes ne se départagent
    pas : échec, jamais la première venue."""
    found = [row for row in rows if wanted in row.get("texts", [])]
    if len(found) > 1:
        raise AssertionError(
            "%d lignes de l'aide à la saisie portent %r : donner une valeur qui n'en désigne qu'une.\n%s"
            % (len(found), wanted, format_rows(found)))
    return found[0] if found else None


def format_rows(rows: list) -> str:
    """Les lignes d'une aide, bornées pour un message d'échec."""
    if not rows:
        return "  aucune ligne"
    lines = ["  %s" % " | ".join(row.get("texts", [])) for row in rows[:_LISTED_ROWS]]
    if len(rows) > _LISTED_ROWS:
        lines.append("  ... et %d autres" % (len(rows) - _LISTED_ROWS))
    return "\n".join(lines)


def field_shows(field_texts: Any, row_texts: list) -> bool:
    """Le champ porte-t-il la ligne choisie ? Selon l'application il montre la clé, le
    libellé, les deux, ou sa propre phrase autour (``Item selected is : Monitor``). Une
    cellule n'y compte qu'entière : ``1`` n'est pas dans ``2100``."""
    cells = [re.escape(str(text).strip()) for text in row_texts if str(text).strip()]
    return any(re.search(r"(?<!\w)%s(?!\w)" % cell, str(shown), re.IGNORECASE)
               for shown in field_texts or [] for cell in cells)


class ValueHelpKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : l'aide à la saisie d'un champ UI5."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        ui5_timeout: Any
        def _within_reach(self, target: str) -> str: ...
        def _browser(self, *args: Any, **kwargs: Any) -> Any: ...
        def _type_into(self, *args: Any, **kwargs: Any) -> Any: ...
        def _click_id(self, dom_id: str, budget: "float | None" = None) -> None: ...
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _resolve_one(self, *args: Any, **kwargs: Any) -> str: ...
        def _scoped_selector(self, *args: Any, **kwargs: Any) -> Any: ...
        def get_ui5_open_popups(self) -> Any: ...
        def wait_for_ui5_idle(self, *args: Any, **kwargs: Any) -> Any: ...
        def wait_for_ui5_popup(self, *args: Any, **kwargs: Any) -> Any: ...

    def pick_ui5_value_help(self, value, index: int = 0, *, timeout=None, **selector_parts) -> list:
        """Choisit une valeur dans l'aide à la saisie d'un champ UI5, et vérifie que le champ la porte.

        L'aide à la saisie est la fenêtre de recherche qui s'ouvre depuis un champ, par F4 ou par sa
        petite icône. Le keyword l'ouvre, y cherche la valeur si elle n'est pas affichée, choisit la
        ligne, valide et relit le champ. Il connaît les aides courantes d'UI5 et des applications
        SAP Fiori elements. Pour une date, prendre `Fill Ui5 Date` ; pour une liste déroulante,
        `Select Ui5 Dropdown Entry By Key`.

        Arguments :
        - ``value`` : le texte exact d'une cellule de la ligne à choisir, majuscules comprises. Une
          clé, ``070049``, vaut mieux qu'un libellé, qui est traduit et peut se répéter.
        - ``index`` : lequel prendre quand plusieurs champs correspondent, à partir de 0 (le premier
          par défaut).
        - ``timeout`` : combien de temps attendre au plus à chaque étape ; sans lui, le délai par
          défaut (voir `Attendre la page`).
        - ``selector_parts`` : ce qui désigne le champ, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend la liste des textes de la ligne choisie, sa clé et son libellé par exemple. Un champ à
        plusieurs valeurs garde les siennes : la nouvelle s'y ajoute.

        Échoue quand le champ n'a pas d'aide ou n'est pas modifiable, quand aucune ligne ne porte la
        valeur (le message montre celles qui sont affichées), et quand plusieurs la portent : aucune
        n'est alors choisie. L'aide est refermée après un échec. Dans un très long résultat, un
        doublon non affiché ne se voit pas : raison de plus pour donner une clé.

        Exemple :
        | ${row}=    `Pick Ui5 Value Help`    070049    idSuffix=FilterField::to_Agency_AgencyID
        | Should Contain    ${row}    Miles and More
        """
        wanted = str(value).strip()
        if not wanted:
            raise ValueError("Pick Ui5 Value Help attend le texte d'une cellule de la ligne à choisir.")
        budget = float(timestr_to_secs(timeout if timeout is not None else self.ui5_timeout))
        field = self._within_reach(self._resolve_one(selector_parts, index, budget))
        before = self._read_field_texts(field)
        popup = self._open_value_help(field, budget)
        try:
            row = self._find_value_help_row(popup, wanted, budget)
            self._choose_value_help_row(popup, row, budget)
        except Exception:
            self._cancel_value_help(popup)
            raise
        self._require_field_shows(field, row["texts"], wanted, before, budget)
        return list(row["texts"])

    def _open_value_help(self, field: str, budget: float) -> str:
        """L'identifiant de la boîte ouverte par F4 dans le champ.

        Une page dont les données sont là peut encore initialiser ses filtres : la touche y
        tombe dans le vide (quatre fois sur quatre sur un List Report V4). Elle part donc
        page au repos, et n'est renvoyée que si rien ne s'est ouvert, page de nouveau au
        repos : F4 bascule, un second appui trop tôt refermerait la boîte."""
        before = self.get_ui5_open_popups()
        box = self._scoped_selector('css=[id="%s"] input' % field)
        first = min(budget, _OPENING_SECS)
        failure = None
        for wait in (first, max(budget - first, first)):
            self.wait_for_ui5_idle(timeout=budget)
            if len(self.get_ui5_open_popups()) <= len(before):
                self._browser().press_keys(box, "F4")
            try:
                return str(self.wait_for_ui5_popup(already_open=before, timeout=wait)["id"])
            except AssertionError as error:
                failure = error
        raise AssertionError("F4 n'a ouvert aucune aide à la saisie sur '%s' : le champ en a-t-il une, "
                             "et est-il modifiable ? %s" % (field, failure)) from failure

    def _find_value_help_row(self, popup: str, wanted: str, budget: float) -> dict:
        """La ligne voulue parmi celles que l'aide montre, ou par sa recherche."""
        def carries(state: dict) -> bool:
            return matching_row(state["rows"], wanted) is not None

        self.wait_for_ui5_idle(timeout=budget)
        state = self._wait_value_help(popup, min(budget, _FIRST_ROWS_SECS), carries)
        shown = carries(state)
        if state["search"] and not (shown and state["complete"]):
            box = self._scoped_selector('css=[id="%s"] input' % state["search"])
            # Une valeur déjà affichée est cherchée pour en trouver une seconde : si la
            # recherche ne porte pas sur cette cellule, la liste d'avant est remise.
            for text in (wanted, "") if shown else (wanted,):
                self._type_into(box, text)
                self._browser().press_keys(box, "Enter")
                self.wait_for_ui5_idle(timeout=budget)
                state = self._wait_value_help(popup, min(budget, _FIRST_ROWS_SECS) if shown and text else budget,
                                              carries)
                if carries(state):
                    break
        row = matching_row(state["rows"], wanted)
        if row is None:
            raise AssertionError("Aucune ligne de l'aide à la saisie ne porte %r%s. Lignes affichées :\n%s"
                                 % (wanted, ", même après recherche" if state["search"] else "",
                                    format_rows(state["rows"])))
        return row

    def _choose_value_help_row(self, popup: str, row: dict, budget: float) -> None:
        """La ligne cliquée, puis validée quand la boîte ne se referme pas d'elle-même."""
        key = row["texts"]

        def settled(state: dict) -> bool:
            return not state["open"] or any(one["texts"] == key and one["selected"] for one in state["rows"])

        state = self._read_value_help(popup)
        # Une ligne déjà choisie se valide telle quelle ; sans bouton pour valider, seul le
        # clic referme la boîte.
        if not row["selected"] or not state.get("confirm"):
            self._click_id(row["id"], budget)
            state = self._wait_value_help(popup, min(budget, _SELECTION_SECS), settled)
            if not settled(state) and row["selector"]:
                # Une table peut réserver la sélection à la case en tête de ligne.
                self._click_id(row["selector"], budget)
                state = self._wait_value_help(popup, budget, settled)
        if not settled(state):
            raise AssertionError("La ligne « %s » a été cliquée, mais l'aide à la saisie ne la montre pas "
                                 "choisie." % " | ".join(key))
        # Sans bouton de validation, la boîte est à choix unique : elle marque la ligne,
        # puis se referme d'elle-même.
        confirm = str(state["confirm"] or self._read_value_help(popup)["confirm"]) if state["open"] else ""
        if confirm:
            self._click_id(confirm, budget)
        if self._wait_value_help(popup, budget, lambda s: not s["open"])["open"]:
            raise AssertionError("L'aide à la saisie est restée ouverte après le choix de « %s »%s."
                                 % (" | ".join(key), "" if confirm else ", sans bouton pour valider"))

    def _require_field_shows(self, field: str, texts: list, wanted: str, before: Any,
                             budget: float) -> None:
        """Le champ doit porter la ligne. S'il n'a pas changé, seule la valeur demandée le
        prouve : une autre cellule (un pays, une devise) pouvait déjà y être par hasard."""
        last: dict = {"shown": None}

        def shows() -> bool:
            last["shown"] = self._read_field_texts(field)
            return field_shows(last["shown"], texts if last["shown"] != before else [wanted])

        if not poll_until(shows, budget, step=self.poll_interval):
            raise AssertionError("La ligne « %s » a été choisie, mais le champ '%s' montre %s."
                                 % (" | ".join(texts), field, last["shown"] or "une valeur vide"))

    def _read_field_texts(self, field: str) -> Any:
        """Ce que le champ montre, saisie et jetons ; ``None`` pendant un rendu."""
        try:
            return self._evaluate(VALUE_HELP_FIELD_JS, arg=field)
        except Exception:  # noqa: BLE001 (rendu en cours : la lecture suivante tranche)
            return None

    def _cancel_value_help(self, popup: str) -> None:
        """Referme l'aide par Échap, sans masquer l'échec qui suit. Le premier Échap peut ne
        vider que le champ de recherche : la touche n'est renvoyée que si la boîte reste ouverte.
        Boîte déjà fermée, aucune touche : elle refermerait le dialogue d'en dessous."""
        try:
            state = self._wait_value_help(popup, _CLOSING_SECS, lambda s: True)
            for _ in range(_ESCAPES):
                if not state["open"]:
                    return
                self._browser().keyboard_key(_key_press(), "Escape")
                state = self._wait_value_help(popup, _CLOSING_SECS, lambda s: not s["open"])
        except Exception:  # noqa: BLE001 (l'échec d'origine est celui qui compte)
            return

    def _wait_value_help(self, popup: str, budget: float, ready: Any) -> dict:
        """L'état de la boîte dès qu'il remplit ``ready``, ou au bout du délai."""
        last: dict = {}

        def check() -> bool:
            nonlocal last
            try:
                last = self._read_value_help(popup)
            except AssertionError:
                raise
            except Exception:  # noqa: BLE001 (rendu en cours : la lecture suivante tranche)
                return False
            return bool(last) and bool(ready(last))

        poll_until(check, budget, step=self.poll_interval)
        if not last:
            raise AssertionError("L'aide à la saisie '%s' ne se lit pas." % popup)
        return last

    def _read_value_help(self, popup: str) -> dict:
        return dict(self._evaluate(VALUE_HELP_STATE_JS, arg=popup) or {})


def _key_press() -> Any:
    """L'action ``press`` de `Keyboard Key`, sous sa forme enum : un appel Python direct ne
    passe pas par la conversion d'arguments de Robot."""
    try:
        from Browser.utils.data_types import KeyAction
        return KeyAction.press
    except ImportError:      # Browser absent (doublures de test)
        return "press"
