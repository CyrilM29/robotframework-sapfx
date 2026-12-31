"""Une case, un interrupteur, un bouton radio ou à bascule UI5 mis dans l'état VOULU.

Un clic ne dit pas un état : il l'inverse. Une suite qui clique une case déjà cochée la
décoche, et la suite reste verte jusqu'à l'assertion d'après. Ce keyword lit l'état, clique
s'il le faut, et relit ; l'appelant dit ce qu'il veut, pas ce qu'il faut faire.
"""
from typing import TYPE_CHECKING, Any

from robot.utils import timestr_to_secs

from sapfx_common.robot_args import as_checked

from .._ui5_js import CHECKED_STATE_JS


class CheckedStateKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : l'état des contrôles à deux positions."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        ui5_timeout: Any
        def _within_reach(self, target: str) -> str: ...
        def _click_id(self, dom_id: str, budget: "float | None" = None) -> None: ...
        def _observe_requests(self) -> None: ...
        def _resolve_one(self, *args: Any, **kwargs: Any) -> str: ...
        def _wait_control_state(self, *args: Any, **kwargs: Any) -> dict: ...

    def set_ui5_checked_state(self, checked, index: int = 0, *, timeout=None,
                              **selector_parts) -> None:
        """Met une case à cocher, un interrupteur ou un bouton radio UI5 dans l'état voulu.

        Un simple clic inverse l'état : si la case était déjà cochée, il la décoche. Ce keyword
        regarde d'abord, ne clique que s'il le faut, et attend que l'écran montre le résultat. Il
        convient à ``sap.m.CheckBox``, ``sap.m.Switch``, ``sap.m.RadioButton`` et
        ``sap.m.ToggleButton`` (un bouton qui reste enfoncé). Pour cocher une ligne de table,
        prendre `Select Ui5 Table Row`.

        Arguments :
        - ``checked`` : ``${True}`` ou ``on`` pour cocher, ``${False}`` ou ``off`` pour décocher.
          Une valeur vide est refusée.
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``timeout`` : combien de temps attendre au plus à chaque étape ; sans lui, le délai par
          défaut (voir `Attendre la page`).
        - ``selector_parts`` : ce qui désigne le contrôle, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Un bouton radio ne se décoche pas : cocher l'autre choix de son groupe. Échoue quand le
        contrôle est désactivé ou en affichage seul, quand il est d'un autre type, et quand
        l'application défait le choix aussitôt. Un refus du serveur vient plus tard : appeler `Wait
        For Ui5 Idle`, puis `Ui5 Property Should Be`.

        Exemple :
        | `Set Ui5 Checked State`    ${True}    idSuffix=cb_in_toolbar
        | ${checked}=    `Get Ui5 Property`    selected    idSuffix=cb_in_toolbar
        | Should Be True    ${checked}
        """
        wanted = as_checked(checked)
        budget = float(timestr_to_secs(timeout if timeout is not None else self.ui5_timeout))
        control = self._within_reach(self._resolve_one(selector_parts, index, budget))
        state = self._wait_control_state(CHECKED_STATE_JS, control, budget,
                                         lambda s: not s["supported"] or (s["painted"] and (
                                             s["changeable"] or _in_state(wanted, s))), confirmed=True)
        named = "Le contrôle '%s' (%s)" % (control, state["type"])
        if not state["supported"]:
            raise AssertionError("%s n'a pas deux états : attendu sap.m.CheckBox, sap.m.Switch, "
                                 "sap.m.RadioButton ou sap.m.ToggleButton." % named)
        if _in_state(wanted, state):
            _refuse_a_stale_screen(named, state)
            return
        if not wanted and state["only_on"]:
            raise AssertionError("%s ne se décoche pas : cocher un autre bouton de son groupe." % named)
        if not state["changeable"]:
            raise AssertionError("%s est %s, en affichage ou désactivé : son état ne change pas."
                                 % (named, _name(state)))
        # Une case à trois états se coche au premier clic : il en faut un second pour la vider. Son
        # état passe par des valeurs intermédiaires (elle suit les cases qu'elle commande) : chaque
        # clic attend l'état qu'il doit donner, pas le premier changement.
        for expected in ((True, wanted) if state["partial"] and not wanted else (wanted,)):
            self._observe_requests()
            self._click_id(state["target"], budget)
            state = self._wait_control_state(
                CHECKED_STATE_JS, control, budget,
                lambda s, goal=expected: s["painted"] and _in_state(goal, s), confirmed=True)
        if not _in_state(wanted, state):
            raise AssertionError("%s est resté %s après le clic, attendu %s."
                                 % (named, _name(state), "coché" if wanted else "décoché"))
        _refuse_a_stale_screen(named, state)


def _refuse_a_stale_screen(named: str, state: dict) -> None:
    if not state["painted"]:
        raise AssertionError("%s est %s pour UI5, mais l'écran montre encore '%s'."
                             % (named, _name(state), state["shown"]))


def _in_state(checked: bool, state: dict) -> bool:
    return (state["checked"], state["partial"]) == (checked, False)


def _name(state: dict) -> str:
    return "partiellement coché" if state["partial"] else "coché" if state["checked"] else "décoché"
