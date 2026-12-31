"""La VALEUR d'un élément *WebGUI* (SAP GUI for HTML) désigné par son SID.

Le moteur *sid* clique (`Click Sid`), remplit (`Fill Sid Input`) et attend (`Sid Should Be
Visible`) ; ce mixin LIT : la saisie d'un champ (``value``) ou, pour un élément affiché, son
texte. `Resolve Sid` vise l'élément porteur le plus profond, puisqu'une cellule de table control
porte son SID deux fois (la ``TD`` et son contenu).
"""
from typing import TYPE_CHECKING, Any

from robot.utils import timestr_to_secs

from sapfx_common.gui_element_id import GuiElementIdInput
from sapfx_common.polling import poll_until

# Une saisie se lit par sa propriété ``value`` (champ, zone de texte, liste) ; tout
# autre élément par son texte rendu. Un mot de passe ne quitte pas la page.
READ_VALUE_JS = (
    "(e) => { const t = String(e.tagName || '').toUpperCase(); "
    "if (String(e.type || '').toLowerCase() === 'password') return null; "
    "if (t === 'INPUT' || t === 'TEXTAREA' || t === 'SELECT') return String(e.value || ''); "
    "return String(e.innerText || e.textContent || ''); }")


class WebguiValueKeywords:
    """Mixin de :class:`SapFioriLibrary` : la lecture d'un élément WebGUI par SID."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        ui5_timeout: Any
        poll_interval: Any
        def _await_last_answer(self, budget: float) -> float: ...
        def _browser(self, *args: Any, **kwargs: Any) -> Any: ...
        def resolve_sid(self, sid: Any) -> Any: ...

    def get_sid_value(self, sid: GuiElementIdInput, timeout=None) -> str:
        """Rend ce qu'affiche un élément du WebGUI, désigné par l'identifiant qu'il porte dans SAP GUI.

        Pour une transaction SAP GUI classique affichée dans le navigateur : le contenu d'un champ, le texte
        choisi dans une liste déroulante, un libellé, la cellule d'un tableau de saisie. Quand un libellé est
        affiché à côté du champ, `Read Webgui Fields` le lit par ce nom, sans identifiant, et dit aussi si une
        case est cochée. Une grille ALV se lit en entier avec `Read Webgui Grid`.

        Arguments :
        - ``sid`` : l'identifiant que l'élément porte dans SAP GUI, ``wnd[0]/usr/ctxtDATABROWSE-TABLENAME`` par
          exemple.
        - ``timeout`` : le temps d'attente maximal ; sans lui, le délai par défaut (voir `Attendre la page`).
          ``0`` lit tout de suite, utile pour enchaîner les cellules d'un écran qui ne bouge plus.

        Attend d'abord la réponse de SAP au dernier geste, sinon l'écran montrerait encore l'ancienne valeur,
        puis l'élément lui-même.

        Rend un texte tel qu'affiché, sans espaces de bord : ``1.234,50`` reste écrit au format de l'utilisateur.
        Un champ vide rend un texte vide.

        Échoue quand aucun élément de la page ne porte cet identifiant, quand plusieurs le portent, et sur un mot
        de passe, qui ne se lit pas.

        Exemple :
        | `Fill Sid Input`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    T000
        | ${value}=    `Get Sid Value`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME
        | Should Be Equal    ${value}    T000
        """
        selector = self.resolve_sid(sid)
        browser = self._browser()
        budget = self._await_last_answer(float(timestr_to_secs(self.ui5_timeout if timeout is None else timeout)))

        def count() -> int:
            try:
                return int(browser.get_element_count(selector))
            except Exception:  # noqa: BLE001 (page en cours de rendu)
                return 0

        found = poll_until(count, budget, step=float(self.poll_interval))
        if not found:
            raise AssertionError("Aucun élément WebGUI ne porte le SID %s." % sid)
        if found > 1:
            raise AssertionError(
                "%d éléments WebGUI distincts, non emboîtés, portent le SID %s : la valeur "
                "à lire est ambiguë." % (found, sid))
        value = browser.evaluate_javascript(selector, READ_VALUE_JS)
        if value is None:
            raise AssertionError("Le SID %s désigne un mot de passe : sa valeur ne se lit pas." % sid)
        return str(value).strip()
