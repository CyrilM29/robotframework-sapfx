"""Un onglet UI5 choisi par sa CLÉ (``sap.m.IconTabBar``, ``sap.m.IconTabHeader``).

Le miroir web de `Select Tab By Label` (SAP GUI), par la clé et non par le libellé : le
texte d'un onglet est traduit, et il porte souvent un compteur. Un onglet qui n'a pas de
place dans la barre passe dans un menu de débordement, un sous-onglet dans celui de son
parent : la suite n'a pas à le savoir, un écran plus étroit ne la fait pas échouer.
"""
from typing import TYPE_CHECKING, Any, Optional

from robot.utils import timestr_to_secs

from .._ui5_js import TAB_BAR_STATE_JS


def tab_of_key(tabs: list, wanted: str) -> Optional[dict]:
    """L'onglet de clé ``wanted`` ; sans clé, il se désigne par la fin de son identifiant.
    Deux onglets de la même clé ne se départagent pas : échec."""
    found = [t for t in tabs if t["key"] == wanted] if wanted else []
    found = found or [t for t in tabs if not t["key"] and wanted
                      and (t["id"] == wanted or t["id"].endswith("--" + wanted))]
    if len(found) > 1:
        raise AssertionError("%d onglets portent la clé %r (%s) : elle n'en désigne pas un."
                             % (len(found), wanted, ", ".join(t["id"] for t in found)))
    return found[0] if found else None


def format_tabs(tabs: list) -> str:
    """Les onglets visibles, ``clé = texte``, pour un message d'échec."""
    lines = ["  %r = %s%s" % (t["key"] or t["id"], t["text"], "" if t["enabled"] else " (inactif)")
             for t in tabs if t["visible"]]
    return "\n".join(lines) or "  aucun onglet"


def _is_open(state: dict, tab: dict) -> bool:
    """L'onglet est choisi ET son contenu affiché : une barre repliée garde sa clé choisie."""
    return state["selected"] in (tab["key"], tab["id"]) and state["expanded"]


class TabBarKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : les onglets UI5."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        ui5_timeout: Any
        def _within_reach(self, target: str) -> str: ...
        def _click_id(self, dom_id: str, budget: Optional[float] = None) -> None: ...
        def _observe_requests(self) -> None: ...
        def _resolve_one(self, *args: Any, **kwargs: Any) -> str: ...
        def _wait_control_state(self, *args: Any, **kwargs: Any) -> dict: ...

    def select_ui5_tab_by_key(self, key, index: int = 0, *, timeout=None, **selector_parts) -> str:
        """Ouvre un onglet UI5 par sa clé, et vérifie que son contenu est affiché.

        La clé est le nom technique de l'onglet : elle reste la même dans toutes les langues, alors
        que son texte est traduit. Le keyword convient à ``sap.m.IconTabBar`` et
        ``sap.m.IconTabHeader``. Il trouve aussi un onglet rangé dans le menu « Plus » faute de
        place, et un sous-onglet. Une barre repliée est dépliée.

        Arguments :
        - ``key`` : la clé de l'onglet, en entier ; pour un onglet sans clé, la fin de son
          identifiant.
        - ``index`` : quelle barre prendre quand plusieurs correspondent, à partir de 0 (la première
          par défaut).
        - ``timeout`` : combien de temps attendre au plus à chaque étape ; sans lui, le délai par
          défaut (voir `Attendre la page`).
        - ``selector_parts`` : ce qui désigne la barre d'onglets, en arguments nommés :
          ``controlType=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend le texte affiché de l'onglet. Un onglet déjà ouvert n'est pas cliqué : sur certaines
        barres, ce clic le refermerait.

        Échoue quand la clé n'existe pas : le message liste les onglets avec leur clé, ce qui sert
        aussi à découvrir celles d'une barre inconnue. Échoue aussi quand l'onglet est désactivé ou
        masqué, et quand il ne fait que regrouper des sous-onglets : choisir l'un d'eux. Le contenu
        peut encore se charger : enchaîner avec `Wait For Ui5 Idle`.

        Exemple :
        | ${text}=    `Select Ui5 Tab By Key`    Shipped    idSuffix=backgroundDesignIconTabBar
        | ${key}=    `Get Ui5 Property`    selectedKey    idSuffix=backgroundDesignIconTabBar
        | Should Be Equal    ${key}    Shipped
        """
        wanted = str(key)
        budget = float(timestr_to_secs(timeout if timeout is not None else self.ui5_timeout))
        control = self._within_reach(self._resolve_one(selector_parts, index, budget))

        def usable(state: dict) -> bool:
            found = tab_of_key(state["tabs"], wanted) if state["supported"] else None
            return not state["supported"] or bool(found and found["visible"] and found["enabled"])

        state = self._wait_control_state(TAB_BAR_STATE_JS, control, budget, usable, confirmed=True)
        if not state["supported"]:
            raise AssertionError("Le contrôle '%s' (%s) n'est pas une barre d'onglets : attendu "
                                 "sap.m.IconTabBar ou sap.m.IconTabHeader." % (control, state["type"]))
        tab = tab_of_key(state["tabs"], wanted)
        if tab is None or not tab["visible"] or not tab["enabled"]:
            raise AssertionError("Barre d'onglets '%s' : l'onglet %r %s. Onglets :\n%s" % (
                control, wanted, "n'existe pas" if tab is None else
                "est inactif" if tab["visible"] else "est masqué", format_tabs(state["tabs"])))
        if not _is_open(state, tab):
            self._open_tab(control, tab, budget)
        return str(tab["text"])

    def _open_tab(self, control: str, tab: dict, budget: float) -> None:
        def current(state: dict) -> dict:
            return tab_of_key(state["tabs"], tab["key"] or tab["id"]) or tab
        self._observe_requests()
        if not tab["shown"]:
            if not tab["row"]:
                if not tab["opener"]:
                    raise AssertionError("Barre d'onglets '%s' : l'onglet %r n'est ni dans la barre ni "
                                         "dans un menu." % (control, tab["key"] or tab["id"]))
                self._click_id(tab["opener"], budget)
            state = self._wait_control_state(TAB_BAR_STATE_JS, control, budget,
                                             lambda s: current(s)["row"])
            tab = current(state)
        if not (tab["shown"] or tab["row"]):
            raise AssertionError("Barre d'onglets '%s' : le menu ouvert ne porte pas l'onglet %r."
                                 % (control, tab["key"] or tab["id"]))
        self._click_id(tab["shown"] or tab["row"], budget)
        state = self._wait_control_state(TAB_BAR_STATE_JS, control, budget, lambda s: _is_open(s, tab),
                                         confirmed=True)
        if _is_open(state, tab):
            return
        if state["selected"] in (tab["key"], tab["id"]):
            raise AssertionError("Barre d'onglets '%s' : l'onglet %r est choisi, mais la barre reste repliée, "
                                 "son contenu caché." % (control, tab["key"] or tab["id"]))
        raise AssertionError("Barre d'onglets '%s' : l'onglet %r est resté ouvert après le clic sur %r.%s" % (
            control, state["selected"], tab["key"] or tab["id"],
            " Il porte des sous-onglets et n'a peut-être pas de contenu : choisir l'un d'eux."
            if tab["parent"] else ""))
