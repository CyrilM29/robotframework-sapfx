"""Attendre la PAGE UI5 elle-même, sans boucle chez l'appelant : prête, et dans son thème.

- `Wait For Ui5 Ready` : le moteur est chargé et inactif, et la page a dessiné quelque
  chose. Un moteur chargé ne prouve aucun rendu : entre le démarrage du runtime et la
  première vue, il est déjà « inactif » sur une page encore vide, et l'étape suivante
  part trop tôt.
- `Wait For Ui5 Theme` : les feuilles du thème sont arrivées. Le runtime annonce le
  nouveau thème bien avant que l'écran ne le montre.

Lectures pures : rien n'est injecté dans la page (à la différence de `Wait For Ui5 Idle`,
qui observe le réseau).
"""
from typing import TYPE_CHECKING, Any

from robot.utils import timestr_to_secs

from sapfx_common.polling import error_headline, poll_until

# Ce qui manque à une page pour être prête, lu d'un coup : l'échec le nomme.
UI5_READINESS_PROBE_JS = (
    "() => { const s = window.sap; const state = {runtime: false, dirty: false, busy: 0, controls: 0}; "
    "if (!(s && s.ui)) return state; "
    "let element = null; "
    "try { element = s.ui.require && s.ui.require('sap/ui/core/Element'); } catch (e) {} "
    "const core = s.ui.getCore ? s.ui.getCore() : null; "
    "state.runtime = !!(core || element); "
    "state.dirty = !!(core && typeof core.getUIDirty === 'function' && core.getUIDirty()); "
    "state.busy = Array.from(document.querySelectorAll("
    "'.sapUiLocalBusyIndicator, .sapMBusyDialog, #sapUiBusyIndicator'))"
    ".filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 "
    "&& getComputedStyle(e).visibility !== 'hidden'; }).length; "
    "state.controls = document.querySelectorAll('[data-sap-ui]').length; "
    "return state; }")


def missing_for_ready(state: Any, minimum: int) -> str:
    """Ce qui empêche encore la page d'être prête, vide quand elle l'est."""
    if not isinstance(state, dict):
        return "la page ne se lit pas"
    if not state.get("runtime"):
        return "aucun runtime UI5 sur la portée courante"
    if state.get("dirty"):
        return "une mise à jour de l'écran est en attente"
    if state.get("busy"):
        return "%d indicateur(s) d'occupation visible(s)" % int(state["busy"])
    drawn = int(state.get("controls") or 0)
    if drawn < minimum:
        return "%d contrôle(s) dessiné(s) pour %d attendu(s)" % (drawn, minimum)
    return ""


class PageWaitKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : attendre la page UI5 et son thème."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        ui5_timeout: Any
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _served_document(self) -> str: ...
        def get_ui5_theme(self) -> dict: ...

    def wait_for_ui5_ready(self, timeout=None, minimum_controls: int = 1) -> None:
        """Attend que la page SAPUI5 soit prête : chargée, dessinée, sans indicateur de chargement.

        C'est l'attente à placer après l'ouverture d'une page ou d'une application, avant le premier
        geste. Elle ne regarde pas les échanges avec le serveur : quand le test a besoin des
        données, continuer avec `Wait For Ui5 Table Rows` pour une table, ou `Wait For Ui5 Idle`
        pour le reste.

        Arguments :
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).
        - ``minimum_controls`` : combien de contrôles doivent être dessinés, 1 par défaut. Un
          launchpad, la page d'accueil des applications SAP Fiori, se construit par morceaux : lui
          demander davantage, ``50`` par exemple, évite de partir trop tôt.

        L'échec dit ce qui manque : SAPUI5 absent, mise à jour en attente, indicateur visible, trop
        peu de contrôles. Il donne aussi le titre de la page et l'erreur du serveur, quand la page
        affichée est une page d'erreur.

        Quand SAPUI5 est annoncé absent alors que l'application est à l'écran, elle est sans doute
        dans un cadre : y entrer avec `Push Ui5 App Frame`, puis recommencer.

        Exemple :
        | `Wait For Ui5 Ready`    timeout=30s
        | `Ui5 Control Should Be Visible`    controlType=sap.m.SearchField
        """
        minimum = int(minimum_controls)
        last: dict[str, Any] = {"missing": "la page ne se lit pas", "ready_reads": 0}

        def ready() -> bool:
            try:
                state = self._evaluate(UI5_READINESS_PROBE_JS)
            except Exception as error:  # noqa: BLE001 (page qui navigue : relue)
                state = None
                last["missing"] = "la page ne se lit pas (%s)" % error_headline(error)
            else:
                last["missing"] = missing_for_ready(state, minimum)
            last["ready_reads"] = 0 if last["missing"] else last["ready_reads"] + 1
            return bool(last["ready_reads"] >= 2)

        budget = timestr_to_secs(timeout if timeout is not None else self.ui5_timeout)
        if not poll_until(ready, budget, step=self.poll_interval, at_least=2):
            raise AssertionError(
                "La page UI5 n'est pas prête après %g s : %s. Si l'application est dans une iframe, "
                "Set Ui5 Frame d'abord ; Get Page Composition dit ce que la page porte."
                % (budget, last["missing"] or "elle ne le reste pas d'une lecture à la suivante")
                + self._served_document())

    def wait_for_ui5_theme(self, theme=None, timeout=None) -> dict:
        """Attend que la page affiche un thème, et non qu'elle vienne seulement de le demander.

        Un thème est l'habillage de SAP Fiori (couleurs, contrastes). Quand on en change,
        l'application annonce le nouveau tout de suite, mais l'écran garde l'ancien tant que les
        feuilles de style ne sont pas arrivées. À placer avant une capture d'écran, ou après un
        changement de thème dans les réglages.

        Arguments :
        - ``theme`` : le nom technique du thème, ``sap_horizon_dark`` par exemple. Sans lui, on
          attend que la page affiche le thème demandé en dernier, quel qu'il soit.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).

        Rend un dictionnaire, ``requested`` et ``applied``, comme `Get Ui5 Theme`. L'échec donne les
        deux : un ``requested`` différent de ce qu'on attend dit que le changement n'a pas été
        demandé ; un ``applied`` vide, que les feuilles de style n'ont pas fini d'arriver.

        Exemple :
        | ${theme}=    `Wait For Ui5 Theme`    sap_horizon
        | Should Be Equal    ${theme}[requested]    sap_horizon
        """
        wanted = str(theme or "").strip()
        last: dict = {"requested": "", "applied": ""}

        def applied() -> bool:
            try:
                last.update(self.get_ui5_theme())
            except Exception:  # noqa: BLE001 (page qui navigue : relue)
                last.update(requested="", applied="")
            # Sans thème nommé, l'ancien encore affiché ne répond pas pour le nouveau.
            return bool(last["applied"]) and last["applied"] == (wanted or last["requested"])

        budget = timestr_to_secs(timeout if timeout is not None else self.ui5_timeout)
        if not poll_until(applied, budget, step=self.poll_interval):
            raise AssertionError(
                "Thème UI5 %s non affiché après %g s : demandé au runtime %r, affiché %r (vide : "
                "feuilles de style encore en chargement, ou de plusieurs thèmes)."
                % (wanted or "de la page", budget, last["requested"], last["applied"]))
        return dict(last)
