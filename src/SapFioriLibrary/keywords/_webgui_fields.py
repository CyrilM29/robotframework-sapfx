"""Remplir, lire et vérifier les champs d'une transaction affichée dans le navigateur, par leur libellé.

Le miroir WebGUI de `Fill Screen Fields` (SAP GUI) et de `Fill Ui5 Fields` (UI5). La page publie le
SID, le type et le libellé de chaque champ (`_webgui_screen.js.tpl`) : la résolution est donc celle de
SAP GUI (`sapfx_common._semantic_fields`), avec les mêmes noms. Les gestes, eux, sont ceux d'un
navigateur.

Mesuré le 2026-12-30 (S/4HANA 1909) : la liste d'une liste déroulante est déjà dans la page, masquée,
avec la clé et le texte de chaque entrée ; une case qui porte une fonction fait répondre SAP, d'où
l'attente après chaque clic.
"""
from typing import TYPE_CHECKING, Any, Optional

from robot.api import logger
from robot.api.types import Secret
from robot.utils import timestr_to_secs

from sapfx_common._semantic_fields import ANY, BOX_TYPES, INPUT_TYPES, designated, named_fields, why_not_designated
from sapfx_common.named_fields import (
    HIDDEN_VALUE,
    as_labels,
    as_named_values,
    by_unique_name,
    checked_state,
    is_iso_date,
    same_shown_value,
    without_secrets,
)
from sapfx_common.polling import poll_until
from sapfx_common.user_formats import describe_formats, format_date, parse_date, shown_date_key
from sapfx_common.webgui_screen import WebguiElement, screen_elements

from .._webgui_js import WEBGUI_LIST_ENTRIES_JS, WEBGUI_SCREEN_PROBE_JS

_DATE_LENGTH = 10
_MOST_ENTRIES = 40
_DEFAULTS_TAB = "wnd[0]/usr/tabsTABSTRIP1/tabpDEFA"
_FORMAT_KEYS = ("-DATFM", "-DCPFM", "-TIMEFM")
_NO_SCREEN = ("La page n'affiche pas de transaction SAP. Si SAP GUI for HTML est dans un cadre de la page, y "
              "entrer d'abord avec Push Ui5 App Frame.")


class WebguiFieldKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : les champs d'un écran WebGUI, par leur libellé."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        ui5_timeout: Any
        poll_interval: Any
        def _browser(self) -> Any: ...
        def _browser_limit(self, seconds: float) -> Any: ...
        def _context_state(self) -> dict: ...
        def _evaluate(self, js: str, arg: Any = None) -> Any: ...
        def _scoped_selector(self, selector: str) -> str: ...
        def _settle(self, budget: float) -> None: ...
        def _type_into(self, *args: Any, **kwargs: Any) -> Any: ...
        def _webgui_dialog_hint(self) -> str: ...
        def click_sid(self, sid: Any) -> None: ...
        def get_webgui_session_identity(self, timeout: Any = None) -> dict: ...
        def resolve_sid(self, sid: Any) -> str: ...
        def run_webgui_transaction(self, transaction: Any, timeout: Any = None) -> dict: ...

    def fill_webgui_fields(self, values=None, *, timeout=None, **fields) -> dict[str, Any]:
        """Remplit plusieurs champs d'une transaction SAP GUI for HTML, chacun désigné par son libellé.

        SAP GUI for HTML, ou WebGUI, affiche les transactions classiques dans le navigateur. Le
        libellé est le texte qu'on lit à côté du champ, le même que dans `Read Webgui Fields`. Le
        keyword choisit le geste qui convient : texte, liste déroulante, case ou bouton radio. Pour
        un champ dont on connaît l'identifiant SAP, prendre `Fill Sid Input` ; pour une page SAP
        Fiori, `Fill Ui5 Fields`.

        Arguments :
        - ``fields`` : les champs, en arguments nommés : ``Job Name=ZSALES*``. Une case prend ``on`` ou
          ``off``, une liste déroulante le texte ou la clé de l'entrée. Une date s'écrit
          ``AAAA-MM-JJ`` : son format vient des dates déjà affichées, ou de `Get Webgui User Formats`
          appelé avant. Une valeur vide efface le champ. ``CARRID @ 2`` est le deuxième champ de la
          ligne, la borne haute d'un intervalle.
        - ``values`` : les mêmes champs dans un dictionnaire, quand un libellé contient ``=``.
        - ``timeout`` : combien de temps attendre au plus chaque champ ; sans lui, le délai par défaut
          (voir `Attendre la page`).

        Quand un texte nomme à la fois un bouton radio et le champ qui le suit, comme « Database
        table » dans SE11, ``on`` va au bouton et une autre valeur au champ. Le texte n'est pas envoyé
        à SAP : `Send Webgui Vkey` valide ensuite.

        Rend un dictionnaire : pour chaque libellé, ce que l'écran affiche à la fin, ``True`` ou
        ``False`` pour une case, ``***`` pour un mot de passe.

        Échoue au premier champ introuvable, en donnant les libellés de l'écran, ambigu, protégé ou
        trop court pour la valeur. Les champs d'avant restent remplis. Échoue aussi quand SAP redessine
        l'écran pendant la saisie et qu'un champ a disparu ou s'est vidé : remplir d'abord ce qui
        change l'écran.

        Exemple :
        | `Run Webgui Transaction`    SM37
        | ${shown}=    `Fill Webgui Fields`    Job Name=SAPFX*    Finished=on    Canceled=off
        | ...    From Date=2026-01-31
        | Should Be Equal    ${shown}[Job Name]    SAPFX*
        """
        wanted = as_named_values(values, fields)
        budget = self._webgui_budget(timeout)
        self._settle(budget)
        filled: dict[str, str] = {}
        for label, value in wanted.items():
            try:
                filled[label] = self._fill_webgui_field(label, value, budget)
            except (AssertionError, ValueError) as error:
                raise AssertionError("Champ '%s' : %s" % (label, error)) from error
        screen = {element.id: element for element in self._webgui_screen()}
        gone = [label for label, sid in filled.items() if sid not in screen]
        if gone:
            raise AssertionError("SAP a redessiné l'écran pendant la saisie, et ne montre plus : %s. Remplir d'abord "
                                 "ce qui change l'écran, le reste ensuite.%s" % (", ".join(gone),
                                                                                self._webgui_dialog_hint()))
        shown = {label: _shown(screen[sid]) for label, sid in filled.items()}
        lost = [label for label, text in shown.items() if text == "" and _plain(wanted[label]).strip()]
        if lost:
            raise AssertionError("Ces champs sont vides après la saisie : %s. SAP a répondu pendant qu'elle avait lieu "
                                 "et a rendu l'écran d'avant : remplir d'abord ce qui le fait répondre, une case ou "
                                 "une liste, puis le reste." % ", ".join(lost))
        return without_secrets(shown, wanted)

    def read_webgui_fields(self, *labels, timeout=None) -> dict[str, Any]:
        """Lit les champs d'une transaction SAP GUI for HTML par leur libellé : tous, ou ceux qu'on nomme.

        Sans argument, le keyword rend l'écran entier, ce qui aide à découvrir comment nommer chaque
        champ : les noms rendus se réutilisent dans `Fill Webgui Fields`. Pour vérifier des valeurs,
        `Webgui Fields Should Be` les attend et dit tous les écarts d'un coup.

        Arguments :
        - ``labels`` : les libellés des champs à lire, un par argument ou dans une liste. Sans eux,
          tous les champs que l'écran montre.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).

        Rend un dictionnaire, dans l'ordre de l'écran : le libellé et la valeur affichée. Une case ou
        un bouton radio vaut ``True`` ou ``False``, une liste déroulante le texte de l'entrée choisie,
        un mot de passe demandé par son nom ``***``.

        Quand deux champs ont le même libellé, la clé précise lequel : ``CARRID @ 2`` est le deuxième
        de sa ligne, ``From Date`` ajoute au libellé « From » l'icône « Date » qui le suit, ``Database
        table @ 1`` est le champ placé après le bouton radio « Database table ». Un champ que rien ne
        désigne seul n'est pas rendu ; le journal donne son identifiant, que `Resolve Sid` accepte.

        Seule la fenêtre du dessus est lue quand un dialogue est ouvert. Échoue quand la page
        n'affiche pas de transaction SAP ou aucun champ avec un libellé, et quand un libellé demandé
        est introuvable ou en désigne plusieurs. Une grille se lit avec `Read Webgui Grid`.

        Exemple :
        | `Run Webgui Transaction`    SE11
        | ${fields}=    `Read Webgui Fields`
        | Dictionary Should Contain Key    ${fields}    Database table @ 1
        | ${two}=    `Read Webgui Fields`    View    Database table
        | Length Should Be    ${two}    2
        """
        budget = self._webgui_budget(timeout)
        self._settle(budget)
        names = as_labels(labels)
        if names:
            return {name: _shown(self._webgui_field(name, budget)) for name in names}
        found: list = []

        def any_field() -> bool:
            found[:] = named_fields(self._webgui_screen())
            return any(name for name, _field in found)

        self._until_webgui(any_field, budget)
        unnamed = [field.id for name, field in found if name is None]
        if unnamed:
            logger.info("%d champ(s) sans libellé qui les désigne seuls, non rendus : %s" % (
                len(unnamed), ", ".join(unnamed)))
        shown = by_unique_name((name, _shown(field)) for name, field in found if name is not None)
        if not shown:
            raise AssertionError("L'écran ne montre aucun champ avec un libellé.%s" % self._webgui_dialog_hint())
        return shown

    def webgui_fields_should_be(self, values=None, *, timeout=None, **fields) -> None:
        """Attend que plusieurs champs d'une transaction SAP GUI for HTML affichent la valeur voulue.

        Chaque champ est désigné par son libellé. L'écran est relu jusqu'à ce que tout concorde :
        inutile d'attendre avant. Au bout du délai, l'échec donne tous les écarts à la fois, valeur
        affichée et valeur attendue. Pour lire sans vérifier, prendre `Read Webgui Fields`.

        Arguments :
        - ``fields`` : les champs et leur valeur attendue, en arguments nommés : ``Job Name=ZSALES*``.
          Une case se compare à ``on`` ou ``off``, une liste déroulante au texte de l'entrée, une date
          à ``AAAA-MM-JJ`` ou au texte affiché. Une valeur entre barres obliques est une expression
          régulière : ``/^DE/``.
        - ``values`` : les mêmes champs dans un dictionnaire, quand un libellé contient ``=``.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).

        La comparaison porte sur le texte entier, majuscules comprises, aux espaces près. Les libellés
        s'écrivent comme dans `Fill Webgui Fields`.

        Échoue aussi quand un libellé est introuvable, en donnant ceux de l'écran, ou en désigne
        plusieurs. Un mot de passe se lit ``***``, donc sa valeur ne se vérifie pas ici.

        Exemple :
        | `Run Webgui Transaction`    SM37
        | `Fill Webgui Fields`    Job Name=SAPFX*    Finished=on    Canceled=off
        | `Webgui Fields Should Be`    Job Name=/^SAPFX/    Finished=on    Canceled=off
        """
        wanted = as_named_values(values, fields)
        budget = self._webgui_budget(timeout)
        self._settle(budget)
        wrong: list[str] = []

        def match() -> bool:
            wrong[:] = self._webgui_differences(wanted)
            return not wrong

        if not self._until_webgui(match, budget):
            raise AssertionError("%d champ(s) sur %d ne montrent pas la valeur attendue, relus pendant %g s :\n%s%s"
                                 % (len(wrong), len(wanted), budget, "\n".join(wrong), self._webgui_dialog_hint()))

    def get_webgui_user_formats(self, timeout=None) -> dict:
        """Lit les formats de date, de nombre et d'heure de l'utilisateur d'une session SAP GUI for HTML.

        Dans SAP, ces formats sont un réglage de chaque utilisateur, sans rapport avec la langue.
        `Fill Webgui Fields` et `Webgui Fields Should Be` s'en servent pour les dates écrites
        ``AAAA-MM-JJ``. Un écran qui montre déjà une date leur suffit ; appeler ce keyword une fois, au
        début de la suite, pour les écrans qui n'en montrent aucune. Les formats restent avec la
        session, et ne servent pas à un autre utilisateur.

        Le keyword passe par la transaction SU3, puis revient à l'écran d'accueil : une saisie en cours
        serait perdue.

        Arguments :
        - ``timeout`` : combien de temps attendre au plus chaque écran ; sans lui, le délai par défaut
          (voir `Attendre la page`).

        Rend un dictionnaire :
        - ``date_format`` : la clé SAP du format de date, ``1`` par exemple, et ``date_pattern``, sa
          forme : ``DD.MM.YYYY`` ;
        - ``decimal_notation`` : la clé de la notation des nombres, vide, ``X`` ou ``Y``, et
          ``decimal_example``, un nombre écrit ainsi : ``1.234.567,89`` ;
        - ``time_format`` : la clé du format d'heure, ``0`` pour 24 heures ;
        - ``gregorian`` : vrai quand le format de date suit le calendrier grégorien, le seul que ces
          keywords savent écrire.

        Échoue quand SU3 ne s'ouvre pas, avec le message de SAP : l'utilisateur n'y a pas droit, ou une
        autre de ses sessions la tient ouverte.

        Exemple :
        | ${formats}=    `Get Webgui User Formats`
        | Should Be Equal    ${formats}[date_pattern]    DD.MM.YYYY
        """
        budget = self._webgui_budget(timeout)
        identity = self.run_webgui_transaction("SU3", timeout=budget)
        self.click_sid(_DEFAULTS_TAB)
        self._settle(budget)
        keys: dict[str, str] = {}

        def read() -> bool:
            keys.update({end: element.key for element in self._webgui_screen() for end in _FORMAT_KEYS
                         if element.id.endswith(end)})
            return bool(keys.get("-DATFM"))

        if not self._until_webgui(read, budget):
            raise AssertionError("SU3 n'affiche pas le format de date de l'utilisateur. Écrire les dates comme SAP les "
                                 "affiche.%s" % self._webgui_dialog_hint())
        formats = describe_formats(*(keys.get(end, "") for end in _FORMAT_KEYS))
        self._context_state()["webgui_formats"] = (_logon_of(identity), formats)
        self.run_webgui_transaction("/n", timeout=budget)
        return formats

    # -- internes -------------------------------------------------------------

    def _webgui_budget(self, timeout: Any) -> float:
        return float(timestr_to_secs(timeout if timeout is not None else self.ui5_timeout))

    def _webgui_screen(self) -> list[WebguiElement]:
        """Les éléments de la fenêtre la plus haute. Une page qui ne porte aucun écran SAP échoue."""
        raw = self._evaluate(WEBGUI_SCREEN_PROBE_JS)
        if not isinstance(raw, dict) or not raw.get("session"):
            raise AssertionError(_NO_SCREEN)
        return screen_elements(raw["elements"])

    def _until_webgui(self, check: Any, budget: float) -> bool:
        """Relit l'écran jusqu'à ``check``. Une page qui ne se lit pas (SAP redessine) est relue ;
        si elle ne se lit toujours pas au bout du délai, sa cause est l'échec."""
        unreadable: list[Exception] = []

        def checked() -> bool:
            unreadable.clear()
            try:
                return bool(check())
            except Exception as error:  # noqa: BLE001 (gardée : l'échec final la donne)
                unreadable.append(error)
                return False

        reached = poll_until(checked, budget, step=self.poll_interval)
        if unreadable:
            raise unreadable[0]
        return reached

    def _webgui_field(self, label: str, budget: float, value: Any = ANY,
                      changeable_only: bool = False) -> WebguiElement:
        """Le champ que ``label`` désigne seul, attendu le temps que l'écran arrive."""
        screen: list[WebguiElement] = []
        found: list = []

        def alone() -> bool:
            screen[:] = self._webgui_screen()
            found[:] = designated(screen, label, value, changeable_only)
            return len(found) == 1

        if not self._until_webgui(alone, budget):
            raise AssertionError(why_not_designated(screen, label, value, changeable_only) + self._webgui_dialog_hint())
        return found[0].element

    def _fill_webgui_field(self, label: str, value: Any, budget: float) -> str:
        """Remplit le champ par le geste de son type, et rend son SID."""
        if isinstance(value, (list, tuple)):
            raise ValueError("un champ d'une transaction porte une seule valeur, reçu %d." % len(value))
        field = self._webgui_field(label, budget, value, changeable_only=True)
        if field.type in BOX_TYPES:
            state = checked_state(value)
            if state is None:
                raise ValueError("c'est une case : donner on ou off, reçu %r." % (value,))
            self._set_webgui_box(field, state, budget)
        elif field.type == "GuiComboBox":
            self._choose_webgui_entry(field, _plain(value), budget)
        else:
            if is_iso_date(value) and field.max_length == _DATE_LENGTH:
                value = self._as_webgui_date(str(value).strip())
            if 0 < field.max_length < len(_plain(value)):
                raise ValueError("ce champ prend %d caractères au plus, reçu %d." % (
                    field.max_length, len(_plain(value))))
            self._type_into(self.resolve_sid(field.id), value)
        return field.id

    def _set_webgui_box(self, box: WebguiElement, state: bool, budget: float) -> None:
        if box.checked == state:
            return
        if box.type == "GuiRadioButton" and not state:
            raise ValueError("un bouton radio ne se décoche pas : choisir l'autre bouton de son groupe.")
        self._click_webgui_field(box.id, budget)
        self._require_webgui_state(box.id, lambda now: now.checked == state, budget,
                                   "la case ne change pas d'état après le clic")

    def _choose_webgui_entry(self, field: WebguiElement, wanted: str, budget: float) -> None:
        """Choisit l'entrée par son texte, sinon par sa clé."""
        entries = list(self._evaluate(WEBGUI_LIST_ENTRIES_JS, arg=field.list_id) or [])
        chosen = [one for one in entries if same_shown_value(one["text"], wanted)] or [
            one for one in entries if wanted and one["key"] == wanted]
        if len(chosen) != 1:
            raise AssertionError("%s Entrées : %s." % (
                "aucune entrée de la liste n'a le texte ou la clé %r." % wanted if not chosen else
                "%d entrées ont le texte %r : donner la clé de l'une d'elles." % (len(chosen), wanted),
                _entries_text(entries)))
        text = str(chosen[0]["text"])
        if same_shown_value(field.text, text):
            return
        self._click_webgui_field(field.id, 0)
        self._browser().click(self._scoped_selector('css=[id="%s"]' % chosen[0]["id"]))
        self._settle(budget)
        self._require_webgui_state(field.id, lambda now: same_shown_value(now.text, text), budget,
                                   "la liste ne montre pas l'entrée %r après le choix" % text)

    def _click_webgui_field(self, sid: str, budget: float) -> None:
        self.click_sid(sid)
        if budget:
            self._settle(budget)

    def _require_webgui_state(self, sid: str, ready: Any, budget: float, failure: str) -> None:
        def reached() -> bool:
            now = next((element for element in self._webgui_screen() if element.id == sid), None)
            return now is not None and bool(ready(now))

        if not self._until_webgui(reached, budget):
            raise AssertionError("%s.%s" % (failure, self._webgui_dialog_hint()))

    def _webgui_differences(self, wanted: dict) -> list[str]:
        """Une ligne par champ qui ne montre pas la valeur attendue."""
        screen = self._webgui_screen()
        wrong = []
        for label, expected in wanted.items():
            found: list = designated(screen, label, expected)
            if len(found) != 1:
                wrong.append("  '%s' : %s" % (label, why_not_designated(screen, label, expected)))
                continue
            shown = _shown(found[0].element)
            if not same_shown_value(shown, expected, self._iso_of_webgui_date(shown, expected, screen)):
                wrong.append("  '%s' : %r affiché, %r attendu" % (label, shown, expected))
        return wrong

    def _webgui_date_key(self, screen: list[WebguiElement]) -> Optional[str]:
        """Le format de date de l'utilisateur : celui qu'a lu `Get Webgui User Formats` pour cette
        session, sinon celui des dates déjà affichées."""
        known = self._context_state().get("webgui_formats")
        if known and known[0] == _logon_of(self.get_webgui_session_identity()):
            return str(known[1]["date_format"])
        return shown_date_key(element.text for element in screen
                              if element.type in INPUT_TYPES and element.max_length == _DATE_LENGTH) or None

    def _as_webgui_date(self, iso: str) -> str:
        key = self._webgui_date_key(self._webgui_screen())
        if key is None:
            raise AssertionError("%s se saisit dans le format de l'utilisateur, qui n'est pas connu : appeler Get Webgui "
                                 "User Formats au début de la suite, ou écrire la date comme SAP l'affiche." % iso)
        return format_date(iso, key)

    def _iso_of_webgui_date(self, shown: Any, expected: Any, screen: list[WebguiElement]) -> str:
        """La date affichée, écrite ``AAAA-MM-JJ`` ; vide quand on n'attend pas une date."""
        key = self._webgui_date_key(screen) if is_iso_date(expected) else None
        try:
            return parse_date(str(shown), key) if key else ""
        except ValueError:
            return ""


def _plain(value: Any) -> str:
    """Le texte d'une valeur, celui d'un ``Secret`` compris : il ne sort pas de l'appelant."""
    return str(value.value if isinstance(value, Secret) else "" if value is None else value)


def _shown(element: WebguiElement) -> Any:
    """La valeur affichée : vrai ou faux pour une case, un texte pour le reste."""
    if element.type == "GuiPasswordField":
        return HIDDEN_VALUE
    return element.checked if element.type in BOX_TYPES else element.text.strip()


def _entries_text(entries: list) -> str:
    """Les entrées d'une liste, dans un message : le texte, puis la clé quand elle en diffère."""
    shown = [(one["text"] or "(vide)") + (" (%s)" % one["key"] if one["key"] not in ("", one["text"]) else "")
             for one in entries[:_MOST_ENTRIES]]
    more = len(entries) - len(shown)
    return (", ".join(shown) or "aucune") + (" et %d autres" % more if more > 0 else "")


def _logon_of(identity: dict) -> tuple:
    return tuple(str(identity.get(part, "")) for part in ("system_id", "client", "user"))
