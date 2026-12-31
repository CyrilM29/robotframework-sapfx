"""Une entrée de liste déroulante UI5 choisie par sa CLÉ.

Le miroir web de `Select Combo Box Entry By Key` (SAP GUI). Le texte d'une entrée est
traduit et peut changer d'une release à l'autre ; sa clé est la valeur que
l'application enregistre. Avant ce mixin, une suite lisait le texte de la clé, ouvrait
la liste par sa flèche, cherchait la ligne portant ce texte, puis relisait la
sélection : quatre gestes, dont un par le libellé.

Trois contrôles partagent le même contrat : ``sap.m.Select``, ``sap.m.ComboBox`` et
``sap.m.MultiComboBox``. Leur rendu diffère, et la page le résout (chapitre
``_ui5_bundle_dropdown.js.tpl``) : le keyword clique la ligne que le contrôle associe
à l'entrée, comme un utilisateur, donc les événements de l'application partent.
"""
from typing import TYPE_CHECKING, Any

from robot.utils import timestr_to_secs

from .._ui5_js import DROPDOWN_STATE_JS
from ._base import PermanentFailure

_LISTED_ENTRIES = 30
_SELF_CLOSING_SECS = 1.0


def format_dropdown_entries(entries: list) -> str:
    """Les entrées d'une liste, ``clé = texte``, bornées pour un message d'échec."""
    if not entries:
        return "aucune entrée"
    lines = ["  %r = %s%s" % (e["key"], e["text"], "" if e.get("enabled", True) else " (inactive)")
             for e in entries[:_LISTED_ENTRIES]]
    if len(entries) > _LISTED_ENTRIES:
        lines.append("  ... et %d autres" % (len(entries) - _LISTED_ENTRIES))
    return "\n".join(lines)


def entry_of_key(state: dict, key: str) -> Any:
    """L'entrée de clé ``key``, ``None`` si la liste ne la porte pas ; deux entrées de
    la même clé ne se départagent pas : échec."""
    found = [e for e in state.get("entries") or [] if e["key"] == key]
    if len(found) > 1:
        raise AssertionError(
            "La liste '%s' porte %d entrées de clé %r (%s) : la clé ne désigne pas une entrée."
            % (state.get("id"), len(found), key, ", ".join(e["text"] for e in found)))
    return found[0] if found else None


def entry_of_text(state: dict, text: str) -> Any:
    """L'entrée qui affiche ``text``, sans tenir compte des majuscules ni des espaces en double ;
    ``None`` si aucune. Deux entrées du même texte ne se départagent pas : échec."""
    def seen(value: Any) -> str:
        return " ".join(str(value).split()).lower()
    found = [e for e in state.get("entries") or [] if seen(e["text"]) == seen(text)]
    if len(found) > 1:
        raise PermanentFailure(
            "La liste '%s' porte %d entrées affichées %r, de clés %s : choisir par la clé, avec Select "
            "Ui5 Dropdown Entry By Key." % (state.get("id"), len(found), text,
                                            ", ".join(repr(e["key"]) for e in found)))
    return found[0] if found else None


class DropdownKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : les listes déroulantes UI5."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        ui5_timeout: Any
        def _within_reach(self, target: str) -> str: ...
        def _click_id(self, dom_id: str, budget: "float | None" = None) -> None: ...
        def _resolve_one(self, *args: Any, **kwargs: Any) -> str: ...
        def _wait_control_state(self, *args: Any, **kwargs: Any) -> dict: ...

    def select_ui5_dropdown_entry_by_key(self, key, index: int = 0, *, timeout=None,
                                         **selector_parts) -> str:
        """Choisit une entrée d'une liste déroulante UI5 par sa clé, et vérifie qu'elle est retenue.

        La clé est la valeur technique de l'entrée, ``DE`` pour Allemagne par exemple : elle reste
        la même dans toutes les langues, alors que le texte affiché est traduit. Le keyword ouvre la
        liste, clique l'entrée et relit le choix. Il convient à ``sap.m.Select``, ``sap.m.ComboBox``
        et ``sap.m.MultiComboBox``. Pour un champ qui ouvre une fenêtre de recherche, prendre `Pick
        Ui5 Value Help` ; pour une liste UI5 Web Components, `Click Wc Control`.

        Arguments :
        - ``key`` : la clé, en entier. ``${EMPTY}`` désigne l'entrée dont la clé est vide.
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``timeout`` : combien de temps attendre au plus à chaque étape ; sans lui, le délai par
          défaut (voir `Attendre la page`).
        - ``selector_parts`` : ce qui désigne la liste, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend le texte affiché de l'entrée. Une entrée déjà choisie n'est pas cliquée. Dans un
        ``MultiComboBox``, elle s'ajoute aux autres : un appel par clé.

        Échoue quand la clé n'existe pas : le message liste les entrées avec leur clé, ce qui sert
        aussi à découvrir celles d'une liste inconnue. Échoue aussi quand la liste ou l'entrée est
        désactivée, et quand l'application défait le choix.

        Exemple :
        | ${text}=    `Select Ui5 Dropdown Entry By Key`    AT    controlType=sap.m.ComboBox
        | Should Be Equal    ${text}    Austria
        | ${key}=    `Get Ui5 Property`    selectedKey    controlType=sap.m.ComboBox
        | Should Be Equal    ${key}    AT
        """
        wanted = "" if key is None else str(key)
        budget = timestr_to_secs(timeout if timeout is not None else self.ui5_timeout)
        control = self._within_reach(self._resolve_one(selector_parts, index, budget))
        state = self._wait_dropdown(control, budget, lambda s: (
            not s.get("supported") or (s["changeable"] and (
                not s["entries"] or entry_of_key(s, wanted) is not None))))
        if not state.get("supported"):
            raise AssertionError(
                "Le contrôle '%s' (%s) n'est pas une liste déroulante : attendu sap.m.Select, "
                "sap.m.ComboBox ou sap.m.MultiComboBox." % (control, state.get("type") or "disparu"))
        if not state["changeable"]:
            raise AssertionError("La liste '%s' est en affichage ou désactivée : %r ne peut pas y "
                                 "être choisi." % (control, wanted))
        if wanted not in state["selected"]:
            self._open_and_click_entry(control, "de clé %r" % wanted, state, budget,
                                       lambda s: entry_of_key(s, wanted))
        state = self._wait_dropdown(control, budget, lambda s: wanted in (s.get("selected") or []))
        if wanted not in (state.get("selected") or []):
            raise AssertionError("La liste '%s' porte %s après le choix de %r."
                                 % (control, state.get("selected") or "aucune sélection", wanted))
        return str((entry_of_key(state, wanted) or {}).get("text", ""))

    def _select_entries_by_text(self, control: str, texts: list, budget: float) -> None:
        """La sélection de la liste devient exactement ``texts``, chacun le texte affiché d'une
        entrée. Une entrée déjà choisie n'est pas cliquée ; dans une liste à choix multiples,
        celles qui ne sont pas demandées sont retirées. Les clés ne comptent pas : une liste
        peut n'en donner aucune."""
        def chosen(state: dict) -> list:
            return [e["text"] for e in state["entries"] if e["selected"]]

        def is_chosen(state: dict, text: str) -> bool:
            return bool((entry_of_text(state, text) or {}).get("selected"))

        def click(text: str, state: dict, after: bool) -> dict:
            self._open_and_click_entry(control, "%r" % text, state, budget, lambda s: entry_of_text(s, text))
            return self._wait_dropdown(control, budget, lambda s: is_chosen(s, text) == after)

        state = self._wait_dropdown(control, budget, lambda s: s["changeable"] and (
            not s["entries"] or all(entry_of_text(s, text) for text in texts)))
        if len(texts) > 1 and not state["multiple"]:
            raise PermanentFailure("La liste '%s' n'accepte qu'un choix, %d demandés : %s."
                                   % (control, len(texts), texts))
        for text in texts:
            if not is_chosen(state, text):
                state = click(text, state, True)
        wanted = [(entry_of_text(state, text) or {}).get("text") for text in texts]
        for extra in chosen(state) if state["multiple"] else ():
            if extra not in wanted:
                state = click(extra, state, False)
        if sorted(chosen(state)) != sorted(str(text) for text in wanted):
            raise AssertionError("La liste '%s' porte %s après le choix de %s."
                                 % (control, chosen(state) or "aucune sélection", texts))

    def _open_and_click_entry(self, control: str, wanted: str, state: dict, budget: float,
                              find: Any) -> None:
        """Ouvre la liste et clique l'entrée que ``find`` trouve ; ``wanted`` la nomme dans un échec."""
        if state["entries"] and find(state) is None:
            raise PermanentFailure("Aucune entrée %s dans la liste '%s'. Entrées :\n%s"
                                   % (wanted, control, format_dropdown_entries(state["entries"])))
        if not state["open"]:
            self._click_id(state["opener"], budget)
        state = self._wait_dropdown(control, budget, lambda s: (
            s.get("open") and (find(s) or {}).get("row")))
        entry = find(state)
        if entry is None or not entry["row"] or not entry["enabled"]:
            self._close_dropdown(control, budget)
            cause = ("n'y figure pas" if entry is None else
                     "est inactive" if not entry["enabled"] else "n'est pas affichée")
            raise AssertionError("Liste '%s' ouverte : l'entrée %s %s. Entrées :\n%s"
                                 % (control, wanted, cause, format_dropdown_entries(state["entries"])))
        self._click_id(entry["row"], budget)
        self._close_dropdown(control, budget)

    def _close_dropdown(self, control: str, budget: float) -> None:
        """Referme la liste restée ouverte (celle d'un ``MultiComboBox``) par le bouton
        qui l'a ouverte : Échap fermerait aussi le dialogue qui la porte."""
        def closed(state: dict) -> bool:
            return not state.get("open")
        state = self._wait_dropdown(control, min(budget, _SELF_CLOSING_SECS), closed)
        if closed(state):
            return
        self._click_id(state["opener"], budget)
        if not closed(self._wait_dropdown(control, budget, closed)):
            raise AssertionError("La liste '%s' est restée ouverte." % control)

    def _wait_dropdown(self, control: str, budget: float, ready: Any) -> dict:
        return self._wait_control_state(DROPDOWN_STATE_JS, control, budget, ready)
