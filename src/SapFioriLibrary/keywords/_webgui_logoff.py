"""La déconnexion d'une session *WebGUI* (SAP GUI for HTML), quel que soit le bandeau.

Né de trois incidents du même déroulé, quand chaque suite l'écrivait elle-même :
361 s d'acharnement sur une cible, un bandeau introuvable après un geste sur une
liste SE16, et un échec à chaque run sur ABAP Platform 2023, dont le bandeau n'a pas la
même forme. Atteindre la barre de menus est l'affaire de ``_webgui_menus`` ; ici, la
convention SAP fixe les POSITIONS (System = avant-dernier menu de la barre, Log Off =
dernier item du menu System), jamais les libellés, traduits.

Une fenêtre ouverte par-dessus l'écran (`wnd[1]` et au-delà) COUVRE le bandeau : c'était
la cause de l'échec après un geste sur une liste SE16, retrouvée le 2026-12-27
(le double-clic ouvre « Details », F4 une aide). Elle est refermée d'abord, par son
bouton : F12 n'en ferme aucune dans le navigateur (mesuré sur trois dialogues, S/4HANA 1909).

La confirmation est le popup SPOP (``wnd[1]/usr/btnSPOP-OPTION1``) et la
fin de session se PROUVE : plus aucun élément ``lsdata``.
"""
from typing import TYPE_CHECKING, Any

from robot.api import logger
from robot.utils import timestr_to_secs

from sapfx_common.polling import error_headline, poll_until

from .._ui5_js import IFRAMES_PROBE_JS
from .._webgui_js import WEBGUI_COUNT_PROBE_JS

# La fenêtre la plus haute au-dessus de l'écran principal et les boutons visibles qu'elle
# porte (identifiants relatifs à la fenêtre) ; `window` 0 quand rien ne le couvre.
TOP_WINDOW_PROBE_JS = (
    "() => { const found = {}; let top = 0; "
    "document.querySelectorAll('[lsdata*=\"wnd[\"]').forEach(e => { "
    "if (e.offsetParent === null) return; "
    "const m = /wnd\\[(\\d+)\\]\\/([^\"']*)/.exec(e.getAttribute('lsdata') || ''); "
    "if (!m || Number(m[1]) < 1) return; const n = Number(m[1]); top = Math.max(top, n); "
    "(found[n] = found[n] || []).push(m[2]); }); "
    "return {window: top, buttons: Array.from(new Set((found[top] || [])"
    ".filter(x => /(^|\\/)btn[^\\/]*$/.test(x))))}; }")

# Ce qui referme une fenêtre sans rien accepter, dans l'ordre de `Dismiss Modal Window`
# (canal SAP GUI) : Annuler, puis la seconde réponse d'une question (« Non »). L'aide F4 du
# navigateur a son propre Annuler (`GuiSearchHelp`, relevé sur `abap2023` le 2026-12-30).
CLOSE_BUTTONS = ("tbar[0]/btn[12]", "shell/tbar/btnCLOSE", "usr/btnSPOP-OPTION2", "usr/btnSPOP-OPTION_CAN",
                 "usr/btnBUTTON_2")
# Le « Continuer » d'une fenêtre d'information (« Details » d'une ligne SE16 n'a pas
# d'Annuler). Une fenêtre qui porte ses propres boutons pose une question : il l'accepterait.
CONTINUE_BUTTON = "tbar[0]/btn[0]"
MAX_WINDOWS_TO_CLOSE = 5
# Cadres imbriqués suivis à la recherche de la session : un launchpad en compte deux.
MAX_FRAME_DEPTH = 5

CONFIRM_SID = "wnd[1]/usr/btnSPOP-OPTION1"


def system_menu_of(menus: list) -> str:
    """System = l'avant-dernier menu de la barre (convention SAP, mesurée sur 754 et
    758). Une barre de moins de deux menus ne le désigne pas : échec, jamais un clic
    au hasard."""
    if len(menus) < 2:
        raise AssertionError(
            "La barre de menus WebGUI porte %d menu(s) : System (avant-dernier) n'est "
            "pas désignable (%s)." % (len(menus), menus))
    return str(menus[-2])


def logoff_item_of(items: list) -> str:
    """Log Off = le dernier item du menu System (convention SAP). Un menu vide ne le
    désigne pas."""
    if not items:
        raise AssertionError("Le menu System du WebGUI ne s'est pas déroulé : aucun item visible.")
    return str(items[-1])


def close_button_of(window: int, buttons: list) -> str:
    """Le SID du bouton qui referme ``wnd[window]`` sans rien accepter. Une fenêtre qui
    n'en offre aucun n'est pas refermée au hasard : échec listant ses boutons."""
    chosen = next((one for one in CLOSE_BUTTONS if one in buttons), None)
    if chosen is None and CONTINUE_BUTTON in buttons and not any(
            one.startswith("usr/") for one in buttons):
        chosen = CONTINUE_BUTTON
    if chosen is None:
        raise AssertionError(
            "La fenêtre wnd[%d] couvre l'écran et n'offre aucun bouton qui la referme sans rien "
            "accepter (boutons : %s). Presser celui qui convient par Click Sid." % (window, buttons))
    return "wnd[%d]/%s" % (window, chosen)


class WebguiLogoffKeywords:
    """Mixin ajouté à :class:`SapFioriLibrary` : la déconnexion d'une session WebGUI,
    quel que soit le bandeau de la release ou de l'écran."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        def _await_last_answer(self, budget: float) -> float: ...
        def _browser(self) -> Any: ...
        def _browser_limit(self, seconds: float) -> Any: ...
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _scoped_selector(self, selector: str) -> str: ...
        def resolve_sid(self, sid: Any) -> Any: ...
        def _click_webgui(self, *args: Any, **kwargs: Any) -> Any: ...
        def _open_webgui_menu(self, *args: Any, **kwargs: Any) -> Any: ...
        def _open_webgui_menu_bar(self, *args: Any, **kwargs: Any) -> Any: ...
        def _webgui_menu_items(self, *args: Any, **kwargs: Any) -> Any: ...

    def log_off_webgui_session(self, timeout="20s") -> dict:
        """Déconnecte la session SAP GUI for HTML de la page, et vérifie qu'elle est finie.

        SAP GUI for HTML, ou WebGUI, affiche les transactions classiques dans le navigateur. Fermer
        l'onglet ne ferme pas la session sur le serveur : elle y reste jusqu'à son expiration. À
        placer dans le teardown. Pour un launchpad, prendre `Log Off Flp Session`.

        Arguments :
        - ``timeout`` : combien de temps attendre au plus à chaque étape (menu, clic, confirmation),
          20 secondes par défaut.

        Les fenêtres ouvertes par-dessus l'écran sont d'abord refermées, sans rien accepter. Une
        saisie non enregistrée est perdue.

        Rend un dictionnaire : ``closed_windows`` (les boutons qui ont refermé des fenêtres),
        ``elements_left`` (0), ``system_menu``, ``logoff_item`` et ``layout`` (la forme du menu
        trouvé).

        L'échec nomme l'étape atteinte ; la session reste alors ouverte sur le serveur.

        Une page sans WebGUI ne fait pas échouer : la session est déjà finie. Le keyword ne clique
        sur rien, rend ``layout`` vide et laisse un avertissement dans le journal. Il échoue en
        revanche quand la session est dans un cadre de la page où l'on n'est pas entré : appeler
        d'abord `Push Ui5 App Frame`. Un cadre qui ne se lit pas fait échouer aussi, parce que la
        session pourrait y être.

        Exemple :
        | ${logoff}=    `Log Off Webgui Session`    timeout=20s
        | Should Be Equal As Integers    ${logoff}[elements_left]    0
        """
        budget = float(timestr_to_secs(timeout))
        with self._browser_limit(budget) as browser:
            return self._leave_webgui(browser, budget)

    def _leave_webgui(self, browser: Any, budget: float) -> dict:
        step = "lecture du bandeau"
        try:
            # Deux lectures de suite : une page qui navigue est vide un instant.
            if not poll_until(lambda: self._webgui_element_count() != 0, 0, step=0.25, at_least=2):
                self._require_no_session_in_a_frame()
                return {"layout": "", "system_menu": "", "logoff_item": "",
                        "elements_left": 0, "closed_windows": []}
            step = "fermeture des fenêtres ouvertes"
            closed = self._close_open_windows(browser, budget)
            step = "ouverture de la barre de menus"
            bar = self._open_webgui_menu_bar(budget)
            system_menu = system_menu_of(bar["menus"])
            step = "ouverture du menu System"
            items = self._webgui_menu_items(system_menu) or self._open_webgui_menu(system_menu, budget)
            logoff_item = logoff_item_of(items)
            step = "clic sur Log Off"
            self._click_webgui(logoff_item)
            step = "confirmation"
            browser.click(self.resolve_sid(CONFIRM_SID))
            step = "fin de session"
            left = poll_until(lambda: self._webgui_element_count() == 0, budget, step=0.5)
            remaining = self._webgui_element_count()
            if not left:
                raise AssertionError(
                    "La session WebGUI est encore rendue après la confirmation (%d élément(s) "
                    "lsdata)." % remaining)
            return {"layout": bar["layout"], "system_menu": system_menu, "logoff_item": logoff_item,
                    "elements_left": remaining, "closed_windows": closed}
        except AssertionError as exc:
            raise AssertionError(
                "Déconnexion WebGUI non aboutie à l'étape « %s » : %s La session serveur est "
                "laissée à expirer." % (step, exc)) from exc
        except Exception as exc:  # noqa: BLE001 (une erreur de la bibliothèque Browser)
            raise AssertionError(
                "Déconnexion WebGUI non aboutie à l'étape « %s » : %s. La session serveur est "
                "laissée à expirer." % (step, error_headline(exc))) from exc

    def _require_no_session_in_a_frame(self) -> None:
        """La page ne porte aucune session : échoue si l'un de ses cadres, imbriqués compris, en porte
        une ou ne se lit pas, sinon avertit."""
        holder, unreadable = self._session_frame(len(self._evaluate(IFRAMES_PROBE_JS) or []))
        if holder:
            raise AssertionError(
                "la session WebGUI est dans un cadre de la page. Y entrer d'abord avec Push Ui5 App "
                "Frame, ou Push Ui5 Frame et le sélecteur « %s »." % holder)
        if unreadable:
            raise AssertionError(
                "la page n'affiche pas de session WebGUI, et %d de ses cadres ne se lit pas (« %s ») : "
                "rien ne dit si elle y est." % (len(unreadable), " », « ".join(unreadable)))
        logger.warn("Log Off Webgui Session n'a rien fermé : aucune session WebGUI dans la page ni dans ses "
                    "cadres.")

    def _session_frame(self, count: int, parent: str = "", depth: int = 1) -> tuple[str, list[str]]:
        """Le premier des ``count`` cadres de ``parent``, ou de leurs propres cadres, qui porte une
        session WebGUI (vide si aucun), et ceux qui ne se lisent pas."""
        unreadable: list[str] = []
        for index in range(count):
            frame = "%siframe >> nth=%d" % (parent, index)
            body = "%s >>> css=body" % self._scoped_selector(frame)
            try:
                if int(self._browser().evaluate_javascript(body, WEBGUI_COUNT_PROBE_JS, arg=None) or 0):
                    return frame, unreadable
                inner = len(self._browser().evaluate_javascript(body, IFRAMES_PROBE_JS, arg=None) or [])
            except Exception:  # noqa: BLE001 (nommé : un cadre illisible n'est pas un cadre vide)
                unreadable.append(frame)
                continue
            if inner and depth >= MAX_FRAME_DEPTH:
                unreadable.append(frame + " >>> iframe")
            elif inner:
                holder, missed = self._session_frame(inner, frame + " >>> ", depth + 1)
                unreadable.extend(missed)
                if holder:
                    return holder, unreadable
        return "", unreadable

    def dismiss_webgui_windows(self, timeout="20s") -> list:
        """Referme les fenêtres SAP ouvertes par-dessus l'écran d'une transaction, sans rien accepter.

        Une aide à la saisie, le détail d'une ligne ou une question bloquent l'écran qu'ils couvrent
        : la transaction n'écoute plus rien d'autre. Le keyword les referme toutes, la plus haute
        d'abord, par « Annuler », sinon par la seconde réponse d'une question, « Non » d'ordinaire.
        « Continuer » ne sert que pour une fenêtre d'information, qui ne demande rien.

        Arguments :
        - ``timeout`` : combien de temps attendre au plus la réponse de SAP, puis la fermeture de
          chaque fenêtre ; 20 secondes par défaut.

        Rend la liste des boutons pressés, ``wnd[1]/tbar[0]/btn[12]`` par exemple. Elle est vide
        quand aucune fenêtre n'était ouverte, ce qui n'est pas un échec.

        Échoue quand une fenêtre n'offre aucun de ces boutons, en listant les siens : presser le bon
        avec `Click Sid`. Échoue aussi quand la page n'affiche pas de transaction, ou quand celle-ci
        est dans un cadre où l'on n'est pas entré (`Push Ui5 App Frame`).

        Exemple :
        | `Click Sid`    wnd[0]/tbar[1]/btn[31]
        | `Sid Should Be Visible`    wnd[1]
        | ${pressed}=    `Dismiss Webgui Windows`
        | Length Should Be    ${pressed}    1
        """
        budget = float(timestr_to_secs(timeout))
        # -1 : la page navigue, elle se relit ; 0 est une réponse.
        poll_until(lambda: self._webgui_element_count() >= 0, budget, step=0.25)
        if self._webgui_element_count() <= 0:
            raise AssertionError("Aucune session WebGUI sur la page : aucune fenêtre SAP à refermer. Si "
                                 "le WebGUI est dans une iframe, Set Ui5 Frame d'abord.")
        with self._browser_limit(budget) as browser:
            return self._close_open_windows(browser, budget)

    def _close_open_windows(self, browser: Any, budget: float) -> list:
        """Referme les fenêtres au-dessus de l'écran, la plus haute d'abord, et rend les
        SID des boutons pressés. Une fermeture peut poser une question : elle est la
        fenêtre suivante, d'où une borne et non un seul passage."""
        self._await_last_answer(budget)
        pressed: list = []
        while True:
            top = self._top_window()
            if not top["window"]:
                return pressed
            if len(pressed) >= MAX_WINDOWS_TO_CLOSE:
                raise AssertionError("Une fenêtre reste ouverte après %d fermetures (%s)."
                                     % (len(pressed), pressed))
            sid = close_button_of(top["window"], top["buttons"])
            browser.click(self.resolve_sid(sid))
            if not self._top_window_changes(top, budget):
                raise AssertionError("La fenêtre wnd[%d] est restée ouverte après %s."
                                     % (top["window"], sid))
            pressed.append(sid)

    def _top_window_changes(self, before: dict, budget: float) -> bool:
        return bool(poll_until(lambda: self._top_window() != before, budget, step=0.25))

    def _top_window(self) -> dict:
        found = self._evaluate(TOP_WINDOW_PROBE_JS) or {}
        return {"window": int(found.get("window") or 0), "buttons": list(found.get("buttons") or [])}

    def _webgui_element_count(self) -> int:
        try:
            return int(self._evaluate(WEBGUI_COUNT_PROBE_JS) or 0)
        except Exception:  # noqa: BLE001 (page en cours de navigation)
            return -1
