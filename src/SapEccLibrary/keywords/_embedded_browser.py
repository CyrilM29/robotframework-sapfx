"""Pont contrôle-navigateur-embarqué (WebView2/CDP) vers la bibliothèque Browser.

Certains écrans SAP GUI/Business Client récents embarquent un contrôle
navigateur (Edge WebView2 : aide F1 moderne, certains écrans Business Client)
DANS une fenêtre SAP GUI classique. Idée documentée par RoboSAPiens (imbus,
Apache-2.0, voir NOTICE) : activer le débogage distant du contrôle WebView2
puis piloter la page qu'il héberge avec la bibliothèque Browser (Playwright) via
CDP (Chrome DevTools Protocol), sans jamais quitter la session SAP GUI ni le
canal ECC.

Ce mixin ne fait QUE le pont :

1. `Enable Embedded Browser Debugging` positionne la variable d'environnement
   lue par WebView2 à son démarrage : à appeler AVANT `Open Sap Logon` (ou tout
   lancement du client SAP), jamais après ;
2. `Get Embedded Browser Page Id` / `Switch To Embedded Browser Page` retrouvent
   puis activent, dans la bibliothèque Browser, la page hébergée par le contrôle
   embarqué (recherche par titre, sondée jusqu'à rendu).

Le pilotage lui-même (clic, saisie) reste celui de la bibliothèque Browser ;
même méthode d'accès (``BuiltIn().get_library_instance``) que
``SapFioriLibrary``, avec laquelle elle est déjà utilisée côté Fiori.

Prérequis (documentés, non automatisables depuis Robot) :

* Options SAP GUI (ou SAP Business Client) -> Interaction Design -> Control
  Settings -> Browser Control = Edge ;
* Edge (Chromium) et la bibliothèque Browser (``robotframework-browser``,
  extra ``web`` du projet) installés sur le poste ;
* la bibliothèque Browser importée dans la suite (``Library    Browser``).
"""
from typing import TYPE_CHECKING, Any, Optional

import os
import time

from robot.api import logger
from robot.libraries.BuiltIn import BuiltIn

from sapfx_common.polling import poll_until, retry_until

# Indicateurs Chromium ajoutés par WebView2 au démarrage : active le protocole
# DevTools distant sur `port`. WebView2 ne lit cette variable qu'à la création
# du contrôle (donc au lancement du process hôte SAP Logon/NWBC) -- d'où
# l'obligation d'appeler `Enable Embedded Browser Debugging` AVANT `Open Sap
# Logon`, jamais après.
_CDP_ARGS_TEMPLATE = ("--enable-features=msEdgeDevToolsWdpRemoteDebugging "
                     "--remote-debugging-port=%d")
_WEBVIEW2_ENV_VAR = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
_DEFAULT_CDP_PORT = 4711

_TRUTHY = ("1", "true", "yes", "on")


def _as_bool(value):
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in _TRUTHY


class EmbeddedBrowserKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Suppose ``self.default_timeout``/
    ``self.poll_interval`` (secondes, float), définis par ``__init__``."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        def _timeout_secs(self, *args: Any, **kwargs: Any) -> Any: ...
        def _acquire_scripting_engine(self) -> Any: ...
        poll_interval: Any
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...

    def enable_embedded_browser_debugging(self, port: int = _DEFAULT_CDP_PORT):
        """Prépare SAP GUI à laisser les tests conduire les pages web affichées dans ses écrans.

        Certains écrans SAP contiennent une page web, que les keywords ordinaires ne voient pas
        (voir `Contrôles navigateur embarqués`). Ce keyword ouvre un accès à ces pages ; `Switch To
        Embedded Browser Page` s'en sert ensuite.

        À appeler avant `Open Sap Logon` : SAP Logon ne lit ce réglage qu'à son démarrage. S'il
        tourne déjà, le keyword n'a aucun effet et l'écrit dans un avertissement ; fermer SAP Logon,
        puis le relancer.

        Arguments :
        - ``port`` : le numéro du port ouvert sur le poste, 4711 par défaut. En choisir un autre
          quand celui-ci est déjà pris.

        Rend ce numéro, à donner ensuite à `Switch To Embedded Browser Page` si on l'a changé. SAP
        GUI doit aussi afficher ces pages avec Edge, dans ses options : _Interaction Design_,
        _Control Settings_, _Browser Control_.

        Exemple :
        | ${port}=    `Enable Embedded Browser Debugging`
        | Should Be Equal As Integers    ${port}    4711
        | # then `Open Sap Logon`: SAP Logon reads the variable only when it starts
        """
        port = int(port)
        flags = _CDP_ARGS_TEMPLATE % port
        existing = os.environ.get(_WEBVIEW2_ENV_VAR, "").strip()
        if flags not in existing:
            os.environ[_WEBVIEW2_ENV_VAR] = ("%s %s" % (existing, flags)).strip()
            if self._acquire_scripting_engine() is not None:
                logger.warn(
                    "SAP Logon is already running: it read its environment when it started, so its "
                    "embedded browser controls will not open port %d. Close SAP Logon, then open it "
                    "again after this keyword." % port)
        return port

    def get_embedded_browser_page_id(self, title, port: int = _DEFAULT_CDP_PORT,
                                     exact: bool = False, timeout=None,
                                     element: Optional[str] = None):
        """Trouve une page web affichée dans un écran SAP GUI, et rend son identifiant sans l'activer.

        Sert à vérifier qu'une page est bien là, ou à garder son identifiant pour plus tard. Pour
        travailler dedans, `Switch To Embedded Browser Page` la trouve et l'active en un appel. La
        suite doit importer la bibliothèque Browser, et avoir appelé `Enable Embedded Browser
        Debugging` avant de lancer SAP Logon.

        Arguments :
        - ``title`` : le titre de la page, ou une partie, sans tenir compte des majuscules. Beaucoup
          de ces pages n'ont pas de titre : donner alors ``${EMPTY}`` et ``element``.
        - ``port`` : le port donné à `Enable Embedded Browser Debugging`, 4711 par défaut.
        - ``exact`` : ``True`` exige le titre entier.
        - ``timeout`` : combien de temps attendre la page au plus ; sans lui, le délai par défaut
          (voir `Attendre SAP`).
        - ``element`` : un sélecteur de la bibliothèque Browser, ``css=#enterButton`` par exemple ;
          seule compte la page qui porte cet élément.

        Rend un texte de la forme ``page=...``, celui qu'attend ``Switch Page`` de Browser. Échoue
        quand aucune page ne correspond, en donnant les titres ouverts, quand plusieurs
        correspondent (préciser avec ``element``), et quand l'accès aux pages ne répond pas :
        l'échec rappelle alors les trois réglages à vérifier.

        Exemple :
        | ${page}=    `Get Embedded Browser Page Id`    ${EMPTY}    element=css=#enterButton
        | Should Start With    ${page}    page=
        """
        browser = self._browser()
        timeout_secs = self._timeout_secs(timeout)
        deadline = time.monotonic() + timeout_secs
        exact = _as_bool(exact)
        self._last_page_check_error = None
        # La recherche ne porte que sur le navigateur que le PONT a rattaché : une
        # page web ouverte par la même suite n'est jamais candidate. Une connexion
        # tenue est réutilisée (en ouvrir une seconde écraserait son identifiant,
        # et `Disconnect From Embedded Browser` ne fermerait plus la première).
        bridged = getattr(self, "_embedded_browser_id", None)
        page_id = self._find_embedded_page_id(browser, title, exact, element) if bridged else None
        if page_id is None:
            if not bridged:
                self._connect_to_embedded_browser(browser, port, timeout_secs)
            page_id = poll_until(
                lambda: self._find_embedded_page_id(browser, title, exact, element),
                max(0.0, deadline - time.monotonic()), step=self.poll_interval)
        if not page_id:
            titles = self._embedded_page_titles(browser)
            hint = ("\nPages ouvertes :\n%s" % "\n".join("  - %s" % t for t in titles)
                   if titles else
                   "\n(Aucune page ouverte sur ce point de terminaison CDP.)")
            self.take_screenshot()
            carrying = " carrying element '%s'" % element if element else ""
            check_error = getattr(self, "_last_page_check_error", None)
            if check_error is not None:
                hint += "\nDernière vérification d'élément en erreur : %s" % check_error
            raise AssertionError(
                "No embedded browser page with a title matching '%s'%s within "
                "%.1fs (CDP endpoint http://localhost:%s). Is the SAP GUI/"
                "Business Client screen that renders it open, and was "
                "`Enable Embedded Browser Debugging` called BEFORE the SAP "
                "client started?%s" % (title, carrying, timeout_secs, port, hint))
        return page_id

    def switch_to_embedded_browser_page(self, title, port: int = _DEFAULT_CDP_PORT,
                                        exact: bool = False, timeout=None,
                                        element: Optional[str] = None):
        """Entre dans une page web affichée par SAP GUI : les keywords de la bibliothèque Browser
        agissent alors dedans.

        Après lui, ``Click``, ``Fill Text`` ou ``Get Text`` de Browser marchent dans cette page
        comme sur un site ordinaire, et les keywords de cette bibliothèque continuent d'agir sur SAP
        GUI. La suite doit importer Browser, et avoir appelé `Enable Embedded Browser Debugging`
        avant de lancer SAP Logon.

        Arguments :
        - ``title`` : le titre de la page, ou une partie, sans tenir compte des majuscules. Sans
          titre connu, donner ``${EMPTY}`` et ``element``.
        - ``port`` : le port donné à `Enable Embedded Browser Debugging`, 4711 par défaut.
        - ``exact`` : ``True`` exige le titre entier.
        - ``timeout`` : combien de temps attendre la page au plus ; sans lui, le délai par défaut
          (voir `Attendre SAP`).
        - ``element`` : un sélecteur de Browser que seule cette page porte, ``css=#enterButton`` par
          exemple.

        Rend l'identifiant de la page, ``page=...``. Échoue dans les mêmes cas que `Get Embedded
        Browser Page Id`.

        Avant de quitter l'écran SAP qui porte la page, appeler `Disconnect From Embedded Browser`.
        Sans cela, Browser s'arrête avec la page, et aucune autre page de SAP GUI n'est plus
        accessible jusqu'à la fin du run.

        Exemple :
        | ${page}=    `Switch To Embedded Browser Page`    ${EMPTY}    element=css=#enterButton
        | Should Start With    ${page}    page=
        """
        page_id = self.get_embedded_browser_page_id(title, port=port, exact=exact,
                                                     timeout=timeout, element=element)
        self._browser().switch_page(page_id)
        return page_id

    def disconnect_from_embedded_browser(self) -> bool:
        """Quitte la page web affichée par SAP GUI, sans la fermer.

        À appeler avant le geste SAP qui fait disparaître cette page : refermer un dialogue, revenir
        en arrière, changer de transaction. Si la page disparaît pendant que la bibliothèque Browser
        y est encore, celle-ci s'arrête, et tous ses keywords échouent ensuite. Quand c'est un clic
        dans la page qui la referme, prendre `Click Embedded Browser Element And Disconnect`.

        Les navigateurs ouverts par la suite pour des pages ordinaires ne sont pas touchés. `Switch
        To Embedded Browser Page` entre de nouveau dans une page quand il le faut.

        Rend vrai quand il y avait une page à quitter, faux sinon : on peut donc l'appeler dans un
        teardown sans condition.

        Exemple :
        | ${page}=    `Switch To Embedded Browser Page`    ${EMPTY}    element=css=#enterButton
        | ${closed}=    `Disconnect From Embedded Browser`
        | Should Be True    ${closed}
        """
        # si le contrôle WebView2 disparaît pendant que Browser y est rattachée, le processus
        # Playwright s'arrête (code 1) et toute connexion suivante échoue. Seul le navigateur
        # rattaché par le pont est fermé.
        browser_id = getattr(self, "_embedded_browser_id", None)
        if not browser_id:
            return False
        self._embedded_browser_id = None
        self._browser().close_browser(browser_id)
        return True

    def click_embedded_browser_element_and_disconnect(self, selector: str,
                                                      delay: str = "0.5s") -> bool:
        """Clique dans une page web de SAP GUI quand ce clic doit la faire disparaître.

        C'est le cas d'un bouton de validation qui referme le dialogue SAP où la page s'affiche. Un
        ``Click`` ordinaire de la bibliothèque Browser resterait attaché à une page détruite, et
        Browser s'arrêterait. Ce keyword programme le clic, quitte la page, et le clic part juste
        après. Pour tout autre clic dans la page, prendre ``Click``.

        Arguments :
        - ``selector`` : l'élément à cliquer, écrit comme pour la bibliothèque Browser,
          ``css=#enterButton`` par exemple. La page doit être active : `Switch To Embedded Browser
          Page` vient avant.
        - ``delay`` : le temps laissé entre la programmation et le clic, une demi-seconde par
          défaut.

        Rend vrai avant que le clic ne parte. Il ne dit donc rien du résultat : attendre ensuite
        l'effet dans SAP, avec `Modal Window Should Not Be Open` ou `Current Screen Should Be`, et
        ne pas revenir dans la page entre-temps. Échoue, sans rien avoir déclenché, quand l'élément
        n'est pas dans la page.

        Exemple :
        | ${page}=    `Switch To Embedded Browser Page`    ${EMPTY}    element=css=#enterButton
        | ${armed}=    `Click Embedded Browser Element And Disconnect`    selector=css=#enterButton
        | Should Be True    ${armed}
        """
        # un ``Click`` ordinaire attend la navigation pendant que SAP GUI détruit le contrôle ; le
        # clic est donc armé dans la page par un minuteur, et la déconnexion locale dispose de
        # ``delay`` pour passer avant lui.
        browser = self._browser()
        delay_ms = max(0, int(round(self._timeout_secs(delay) * 1000)))
        armed = browser.evaluate_javascript(
            selector,
            "(element) => { setTimeout(() => element.click(), %d); return true; }" % delay_ms)
        if armed is not True:
            raise AssertionError(
                "The click on '%s' could not be armed in the embedded page (got %r): "
                "nothing was triggered." % (selector, armed))
        self.disconnect_from_embedded_browser()
        return True

    # -- helpers (méthodes internes) ------------------------------------------

    def _browser(self):
        """Instance active de la bibliothèque Browser : message d'erreur clair
        si la suite a oublié de l'importer (même garde que côté
        ``SapFioriLibrary``)."""
        try:
            return BuiltIn().get_library_instance("Browser")
        except Exception as err:
            raise RuntimeError(
                "Embedded browser keywords need the Browser library imported "
                "in the suite (`Library    Browser`). Original error: %s" % err)

    def _connect_to_embedded_browser(self, browser, port, timeout_secs):
        """Le port n'écoute qu'une fois le premier contrôle WebView2 créé : une
        connexion refusée se retente dans le budget de l'appelant."""
        endpoint = "http://localhost:%d" % int(port)
        try:
            self._embedded_browser_id = retry_until(
                lambda: browser.connect_to_browser(endpoint, use_cdp=True),
                timeout_secs, step=self.poll_interval)
        except Exception as err:
            raise RuntimeError(
                "Could not reach the embedded browser control's CDP endpoint "
                "at http://localhost:%s within %.1fs. Checklist: SAP GUI options -> "
                "Interaction Design -> Control Settings -> Browser Control = "
                "Edge; `Enable Embedded Browser Debugging` called BEFORE the "
                "SAP client started; the transaction/screen rendering the "
                "control is open. Original error: %s" % (port, timeout_secs, err))

    def _embedded_pages(self, browser):
        bridged = getattr(self, "_embedded_browser_id", None)
        for info in browser.get_browser_catalog():
            if bridged and info.get("id") != bridged:
                continue
            for context in info.get("contexts", []) or []:
                for page in context.get("pages", []) or []:
                    yield page

    def _find_embedded_page_id(self, browser, title, exact, element=None):
        wanted = (title or "").strip().casefold()
        candidates = []
        for page in self._embedded_pages(browser):
            page_title = (page.get("title") or "").strip().casefold()
            if (page_title == wanted) if exact else (wanted in page_title):
                candidates.append(page)
        if element:
            candidates = [page for page in candidates
                          if self._page_has_element(browser, page.get("id"), element)]
        if len(candidates) > 1:
            listed = "\n".join("  - %s (title '%s')" % (page.get("url", ""), page.get("title", ""))
                               for page in candidates)
            raise AssertionError(
                "Several embedded browser pages match the title '%s'%s; name the "
                "one to use with `element=` (a selector that only it carries):\n%s"
                % (title, " and the element '%s'" % element if element else "", listed))
        return candidates[0].get("id") if candidates else None

    def _page_has_element(self, browser, page_id, element):
        """Vrai si la page ``page_id`` porte ``element`` ; la page active de la
        bibliothèque Browser est rendue telle qu'elle était. Une page qui se
        ferme pendant la lecture (le contrôle remplace la sienne) ne porte rien ;
        la cause est gardée pour le message d'échec, jamais avalée en silence."""
        previous = None
        try:
            previous = browser.switch_page(page_id)
            return int(browser.get_element_count(element)) > 0
        except Exception as err:
            self._last_page_check_error = "%s: %s" % (type(err).__name__, err)
            return False
        finally:
            if previous and previous != page_id and not str(previous).upper().startswith("NO "):
                try:
                    browser.switch_page(previous)
                except Exception:
                    pass

    def _embedded_page_titles(self, browser):
        try:
            return [page.get("title", "") for page in self._embedded_pages(browser)]
        except Exception:
            return []
