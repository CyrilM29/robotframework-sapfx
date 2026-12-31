"""Plomberie partagee des mixins Fiori (prive) : evaluation JS, retries.

Le socle que tous les mixins atteignent par composition : acces a la page
active de Browser (``_browser``), evaluation JS dans la portee de frame
courante (``_evaluate`` / ``_eval_scope``), boucle de resolution avec sondage
(``_resolve``), action avec relance (``_act_with_retry``), choix d'un match
(``_pick*``), attente de visibilite par enum interne (``_wait_visible`` : la
conversion d'arguments RF n'existe pas via ``get_library_instance``), capture
PNG (``_page_png``) et les reglages dynamiques `Set Ui5 Timeout` /
`Set Poll Interval` (ancienne valeur retournee, restaurable en teardown).

Extrait de ``SapFioriLibrary.py`` (convention #13).
"""

import time
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, Iterator, Optional

from robot.api import logger
from robot.libraries.BuiltIn import BuiltIn
from robot.utils import secs_to_timestr, timestr_to_secs

from sapfx_common.polling import poll_until, retry_until

from .._field_typing import type_text
from .._page_errors import FAILED_REQUESTS_JS, click_obstacle, failed_requests_sentence
from .._shown_names import ambiguous_name, unknown_name
from .._ui5_js import (
    DESCRIBE_CONTROLS_JS,
    IDLE_STATE_JS,
    RESOLVE_ROLE_JS,
    VISIBLE_NAMES_JS,
)
from .._ui5_runtime import (
    build_control_selector,
    selector_to_json,
)

# Titre et statut HTTP du document servi, sans rien injecter ; statut 0 quand le navigateur
# ne l'expose pas (page d'une autre origine, lecture hors navigation).
SERVED_DOCUMENT_JS = (
    "() => { const n = performance.getEntriesByType('navigation')[0]; "
    "return [String(document.title || '').slice(0, 120), (n && n.responseStatus) || 0]; }"
)

# Les champs qu'un sélecteur désigne, chacun par ce qui permet de le désigner seul.
FIELD_NAMES_JS = (
    "(fields) => fields.map((field) => { const r = field.getBoundingClientRect(); "
    "return (field.id || field.name || field.tagName.toLowerCase() + ' sans identifiant') "
    "+ (r.width || r.height ? '' : ' (masqué)'); })"
)


class PermanentFailure(AssertionError):
    """Un échec que l'attente ne répare pas (syntaxe refusée, désignation ambiguë) : il
    traverse les relances et tombe tout de suite."""

    ROBOT_SUPPRESS_NAME = True


#: Le remède d'un sélecteur que le navigateur refuse, par moteur.
_SELECTOR_REMEDIES = {
    "Sélecteur CSS": "Corriger css=, ou désigner l'élément par role= et name=.",
    "Chemin XPath": "`Get Ui5 Xpath` donne un chemin correct pour un contrôle connu.",
}


def accepted(answer: Any) -> Any:
    """La réponse d'un résolveur de la page, ou l'échec immédiat d'un sélecteur que le
    navigateur refuse : il ne désignera jamais rien."""
    if isinstance(answer, dict) and answer.get("refused"):
        raise PermanentFailure("%s refusé par le navigateur : %s %s" % (
            answer["what"], answer["refused"], _SELECTOR_REMEDIES[answer["what"]]))
    return answer


class FioriBase:
    """Mixin compose dans :class:`SapFioriLibrary` (voir ce module).
    Suppose la page active de Browser accessible via ``self._browser()``
    et la plomberie de ``_base.py`` disponible par composition."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        def wait_for_ui5_idle(self, *args: Any, **kwargs: Any) -> Any: ...
        def _within_reach(self, target: str) -> str: ...

    #: Poses par ``SapFioriLibrary.__init__`` ; declares ici pour mypy.
    ui5_timeout: float
    poll_interval: float

    def set_ui5_timeout(self, timeout):
        """Change le délai d'attente par défaut de la bibliothèque, et rend l'ancien.

        Ce délai est celui des keywords qui cherchent ou attendent quelque chose dans la page quand
        on ne leur donne pas de ``timeout`` (voir `Attendre la page`). Il vaut 15 secondes au
        départ. L'allonger autour d'une application lente évite de répéter ``timeout`` à chaque
        ligne ; pour un seul keyword, mieux vaut lui donner son propre ``timeout``.

        Arguments :
        - ``timeout`` : le nouveau délai, ``45s`` ou ``2 min`` par exemple. Un nombre sans unité se
          lit en secondes.

        Rend l'ancien délai, écrit dans le même format : le garder dans une variable et le remettre
        à la fin, dans le teardown. Le réglage vaut pour la suite en cours ; la suivante repart de
        la valeur donnée à l'import. Un délai mal écrit échoue et laisse l'ancien en place.

        Exemple :
        | ${previous}=    `Set Ui5 Timeout`    45s
        | `Set Ui5 Timeout`    ${previous}
        """
        previous = secs_to_timestr(timestr_to_secs(self.ui5_timeout))
        timestr_to_secs(timeout)   # valide la chaîne AVANT de l'adopter
        self.ui5_timeout = timeout
        return previous

    def set_poll_interval(self, interval):
        """Change le temps que la bibliothèque laisse entre deux lectures de la page quand elle attend,
        et rend l'ancien.

        Une attente relit la page à intervalle régulier, tous les quarts de seconde au départ. Il
        est rare d'avoir à y toucher : on allonge l'intervalle quand le navigateur est distant et
        que chaque lecture coûte cher, on le raccourcit pour réagir plus vite. Pour attendre plus
        longtemps, c'est `Set Ui5 Timeout` qu'il faut.

        Arguments :
        - ``interval`` : le nouvel intervalle, ``0.5s`` ou ``250 ms`` par exemple. Un nombre sans
          unité se lit en secondes.

        Rend l'ancien intervalle, à remettre à la fin. Le réglage vaut pour la suite en cours.

        La bibliothèque SapEccLibrary a un keyword du même nom. Dans une suite qui importe les deux,
        Robot Framework ne sait pas lequel choisir : écrire ``SapFioriLibrary.Set Poll Interval``.

        Exemple :
        | ${previous}=    `Set Poll Interval`    0.5s
        | `Set Poll Interval`    ${previous}
        """
        previous = secs_to_timestr(self.poll_interval)
        self.poll_interval = timestr_to_secs(interval)
        return previous

    def _page_png(self):
        """Capture PNG de la page active via la bibliothèque Browser :
        ``return_as=bytes`` quand disponible (Browser récents), sinon repli
        sur le fichier retourné par `Take Screenshot`. Stubbable en test.

        Le repli fichier LIT le chemin déjà rendu quand Browser en a rendu un
        malgré ``return_as=bytes`` : il ne reprend jamais une seconde capture,
        qui montrerait un autre instant de la page que celle qu'on croit
        décrire (et paierait deux fois le coût)."""
        browser = self._browser()
        raw = None
        try:
            from Browser.utils.data_types import ScreenshotReturnType
        except ImportError:                 # Browser absent (fakes de test) ou
            pass                            # arborescence interne déplacée
        else:
            try:
                raw = browser.take_screenshot(
                    return_as=ScreenshotReturnType.bytes, log_screenshot=False)
            except TypeError:               # Browser sans log_screenshot...
                try:
                    raw = browser.take_screenshot(
                        return_as=ScreenshotReturnType.bytes)
                except TypeError:           # ...ou sans return_as du tout
                    raw = None
        if isinstance(raw, (bytes, bytearray)):
            return bytes(raw)
        path = raw if isinstance(raw, str) else browser.take_screenshot()
        with open(path, "rb") as fh:
            return fh.read()

    @staticmethod
    def _decode_image_to_gray(image_bytes):
        """PNG → matrice de gris, la même frontière image que le canal ECC
        (impl partagée ``sapfx_common.visual_baseline``, Pillow importé à
        l'appel seulement). Stubbable en test."""
        from sapfx_common.visual_baseline import decode_image_to_gray
        return decode_image_to_gray(image_bytes)

    # -- internes -------------------------------------------------------------

    def _eval_scope(self):
        """Sélecteur Browser du contexte d'exécution JS : ``<frame> >>> css=body``
        quand une iframe est ciblée (`Set Ui5 Frame`), sinon ``None`` (page).
        Avec un sélecteur, Browser passe l'élément résolu à la fonction et
        l'exécute dans le contexte JS de SA frame ; voir `build_call`."""
        return ("%s >>> css=body" % self._ui5_frame) if self._ui5_frame else None

    def _evaluate(self, js, arg=None):
        """Exécute une fonction du bundle dans le bon contexte (page ou frame)."""
        return self._browser().evaluate_javascript(self._eval_scope(), js, arg=arg)

    def _observe_requests(self) -> None:
        """Fait observer les requêtes de la page AVANT un geste : une attente du repos posée
        après lui ne verrait pas celle qui est déjà partie. Jamais un échec : le geste qui
        suit dira ce qui ne va pas."""
        try:
            self._evaluate(IDLE_STATE_JS)
        except Exception:  # noqa: BLE001 (page qui navigue : le geste tranche)
            return

    def _await_last_answer(self, budget: float) -> float:
        """Attend la réponse du serveur au dernier geste (la page au repos) et rend ce qui
        reste du délai : avant elle, l'écran montre encore l'état d'avant. Un délai nul
        demande une lecture immédiate, il n'attend rien."""
        if budget <= 0:
            return 0.0
        deadline = time.monotonic() + budget
        self.wait_for_ui5_idle(timeout=budget)
        return max(0.0, deadline - time.monotonic())

    def _served_document(self) -> str:
        """Ce que le navigateur affiche, à ajouter au message d'une attente vaine : un
        serveur en panne sert « Application Server Error » là où l'on attendait une
        application (relevé live 2026-12-28 : trois minutes d'attente sans le dire)."""
        try:
            title, status = self._evaluate(SERVED_DOCUMENT_JS)
        except Exception:  # noqa: BLE001 (complément du message, jamais la cause)
            return ""
        answered = ", réponse HTTP %s" % status if int(status or 0) >= 400 else ""
        return " La page affichée a pour titre « %s »%s.%s" % (title, answered, self._page_errors())

    def _page_errors(self) -> str:
        """Les réponses en erreur reçues par la page (`_page_errors.py`), à ajouter au message
        d'un échec ; vide quand il n'y en a pas, ou quand la page ne se lit pas."""
        try:
            return failed_requests_sentence(self._evaluate(FAILED_REQUESTS_JS))
        except Exception:  # noqa: BLE001 (complément du message, jamais la cause)
            return ""

    def _scoped_selector(self, selector):
        """Préfixe un sélecteur Browser avec la frame ciblée (chaînage ``>>>``)."""
        return "%s >>> %s" % (self._ui5_frame, selector) if self._ui5_frame else selector

    def _resolve(self, js, arg, description, timeout=None):
        """Exécute ``js`` (un résolveur du bundle) dans la page, en sondant jusqu'à ce qu'il
        retourne au moins un identifiant de contrôle ou que ``timeout`` (défaut :
        ``ui5_timeout``) soit écoulé.

        Les applications Fiori rendent les vues de manière asynchrone, donc un contrôle
        n'est souvent pas dans l'arbre au moment où le noyau UI5 est prêt. Le sondage est
        l'équivalent web du `Wait Until Element Present` ECC ; jamais une pause fixe.
        Retourne une liste d'identifiants (potentiellement vide). Un sélecteur que le
        navigateur refuse échoue tout de suite.
        """
        def _check():
            try:
                return self._evaluate(js, arg=arg) or []
            except Exception:
                # transitoire pendant un re-rendu Fiori : le sondage doit continuer,
                # pas s'interrompre sur la première erreur JS (contrat de poll_until).
                return []

        budget = timestr_to_secs(timeout if timeout is not None else self.ui5_timeout)
        return accepted(poll_until(_check, budget, step=self.poll_interval))

    def _resolve_one(self, selector_parts: dict, index: int, budget: Any = None,
                     noun: str = "control") -> str:
        """L'identifiant du contrôle UI5 désigné par les critères de `Resolve Ui5 Control`,
        attendu jusqu'à ``budget`` ; échec qui dit ce que la page porte.

        Un nom affiché (``label=``) que deux contrôles portent n'en désigne aucun : l'attente
        continue, un écran qui s'en va le montre encore un instant, puis échoue."""
        selector = build_control_selector(**selector_parts)
        payload = selector_to_json(selector)
        seconds = float(timestr_to_secs(budget if budget is not None else self.ui5_timeout))
        deadline = time.monotonic() + seconds
        ids = self._resolve(RESOLVE_ROLE_JS, payload, str(selector), timeout=seconds)
        if not ids:
            raise AssertionError("No UI5 %s matched %s on the current page.%s"
                                 % (noun, selector, self._relaxed_hint(selector_parts)))
        if len(ids) > 1 and "label" in selector and not int(index):
            def alone() -> list:
                nonlocal ids
                ids = self._resolve(RESOLVE_ROLE_JS, payload, str(selector), timeout=0) or ids
                return ids if len(ids) == 1 else []
            if not poll_until(alone, max(0.0, deadline - time.monotonic()), step=self.poll_interval):
                self._refuse_an_ambiguous_name(selector, ids)
        if len(ids) > 1:
            logger.info("%s matched %s controls; using index %s." % (selector, len(ids), index))
        return str(self._pick_id(ids, int(index), selector, noun=noun))

    def _refuse_an_ambiguous_name(self, selector: dict, ids: list) -> None:
        raise PermanentFailure(ambiguous_name(selector, self._evaluate(DESCRIBE_CONTROLS_JS, arg=ids) or []))

    def _wait_control_state(self, js: str, control: str, budget: float, ready, *,
                            confirmed: bool = False) -> dict:
        """L'état du contrôle lu par ``js``, dès qu'il remplit ``ready`` ou au bout du délai :
        l'appelant juge ce qu'il reçoit. ``confirmed`` demande deux lectures de suite
        identiques. Échoue seulement si le contrôle a disparu."""
        last: dict = {}

        def check() -> bool:
            nonlocal last
            before = last
            try:
                last = dict(self._evaluate(js, arg=control) or {})
            except Exception:  # noqa: BLE001 (rendu en cours : la lecture suivante tranche)
                return False
            return (bool(last) and not last.get("missing") and bool(ready(last))
                    and (not confirmed or last == before))

        poll_until(check, budget, step=self.poll_interval, at_least=2 if confirmed else 1)
        if not last or last.get("missing"):
            raise AssertionError("Le contrôle '%s' n'est plus dans la page : elle l'a redessiné sous un "
                                 "autre identifiant, ou quittée.%s" % (control, self._page_errors()))
        return last

    @contextmanager
    def _browser_limit(self, seconds: float) -> Iterator[Any]:
        """La bibliothèque Browser, bornée à ``seconds`` le temps du bloc, puis remise.

        Sa portée par défaut est la SUITE : un délai que l'utilisateur a posé pour un seul
        test y serait recopié et le resterait pour tous les suivants. Pendant un test, la
        borne ne vit donc que dans la portée du test."""
        browser = self._browser()
        during = "Test" if getattr(browser, "is_test_case_running", False) else "Suite"
        try:
            from Browser.utils.data_types import Scope
            scope: Any = Scope[during]
        except ImportError:   # Browser absent : une doublure de test a répondu à sa place
            scope = during
        previous = browser.set_browser_timeout("%.3fs" % seconds, scope)
        try:
            yield browser
        finally:
            browser.set_browser_timeout(previous, scope)

    def _click_id(self, dom_id: str, budget: Optional[float] = None) -> None:
        self._click_within('[id="%s"]' % dom_id, budget)

    def _click_within(self, css: str, budget: Optional[float] = None, modifiers: tuple = (), **options: Any) -> None:
        """Clique en ``budget`` secondes au plus (`Set Ui5 Timeout` par défaut), au lieu du
        délai propre à Browser. L'échec nomme l'élément et ce qui le couvre."""
        limit = max(0.1, float(timestr_to_secs(self.ui5_timeout) if budget is None else budget))
        selector = self._scoped_selector("css=" + css)
        self._within_reach(css)
        try:
            with self._browser_limit(limit) as browser:
                if modifiers:
                    from Browser.utils.data_types import MouseButton
                    browser.click_with_options(selector, MouseButton.left, *modifiers, **options)
                elif options:
                    browser.click_with_options(selector, **options)
                else:
                    browser.click(selector)
        except Exception as failure:  # noqa: BLE001 (l'erreur de Playwright, dite en clair)
            raise AssertionError("Le clic sur %s n'a pas abouti en %g s : %s.%s" % (
                css, limit, click_obstacle(failure), self._page_errors())) from None

    def _act_with_retry(self, action, description):
        """Exécute ``action`` en la retentant sur exception, bornée par ``ui5_timeout``.

        ``action`` doit ré-résoudre son élément à chaque appel (le passer en lambda)
        afin qu'une nouvelle tentative reparte d'un id frais : c'est ce qui absorbe les
        *stale elements* après un re-rendu Fiori. Le budget de relance est borné dans
        le temps (pas par un nombre fixe de tentatives) afin de couvrir réellement
        ``ui5_timeout``, y compris pour un re-rendu qui se stabilise après plus d'une
        seconde. La dernière erreur est relevée si le délai s'épuise ; un `PermanentFailure`
        l'est tout de suite, une relance le redirait."""
        def attempt():
            try:
                return action(), None
            except PermanentFailure as failure:
                return None, failure

        try:
            result, refused = retry_until(attempt, timestr_to_secs(self.ui5_timeout),
                                          step=self.poll_interval)
        except Exception as last:
            raise AssertionError("Could not %s after retries. Last error: %s"
                                 % (description, last))
        if refused is not None:
            raise refused
        return result

    def _pick_id(self, ids, index, description, noun="control"):
        """Sélectionne ``ids[index]`` avec un message d'erreur explicite (jamais un
        ``IndexError`` brut) si la résolution n'a rien trouvé ou si ``index`` dépasse.
        Partagé par tous les mots-clés qui résolvent puis indexent une liste de
        correspondances (`_pick`, `get_ui5_xpath`, `read_ui5_table`)."""
        if not ids:
            raise AssertionError("No UI5 %s matched %s on the current page.%s"
                                 % (noun, description, self._page_errors()))
        try:
            return ids[int(index)]
        except IndexError:
            raise AssertionError(
                "%s matched %s %s(s); index %s is out of range."
                % (description, len(ids), noun, index))

    def _pick(self, ids, index, description):
        dom_id = self._pick_id(ids, index, description)
        if len(ids) > 1:
            logger.info("%s matched %s controls; using index %s." % (description, len(ids), index))
        # Sélecteur d'attribut (pas `id=`, qui n'est pas un moteur Playwright) afin que
        # les identifiants UI5 contenant `--`/`__` soient résolus correctement.
        # Préfixé par la frame ciblée le cas échéant (Set Ui5 Frame).
        return self._scoped_selector('css=[id="%s"]' % dom_id)

    def _pick_wc(self, paths, index, description, noun="web component"):
        """Pendant WC/DOM de `_pick` : les correspondances sont des CHEMINS CSS
        light-DOM (pas des ids : les hôtes WC et les éléments DOM génériques
        n'en ont souvent pas)."""
        path = self._pick_id(paths, index, description, noun=noun)
        if len(paths) > 1:
            logger.info("%s matched %s %s(s); using index %s."
                        % (description, len(paths), noun, index))
        return self._scoped_selector("css=%s" % path)

    def _relaxed_hint(self, selector_parts):
        """Suffixe de message d'erreur AUTO-CORRIGIBLE quand un sélecteur role ne
        matche rien : re-sonde (sans attente) avec le ``controlType`` seul pour
        dire si le type est rendu du tout, et combien : l'agent (ou l'humain)
        sait immédiatement si ce sont les propriétés qui ont dérivé ou si le
        contrôle n'existe pas. Best-effort : jamais d'erreur masquée."""
        if selector_parts.get("label"):
            try:
                names = self._evaluate(VISIBLE_NAMES_JS) or []
            except Exception:  # noqa: BLE001 (complément du message, jamais la cause)
                names = []
            return unknown_name(selector_parts["label"], names) + self._page_errors()
        ctype = selector_parts.get("controlType")
        if not ctype or len(selector_parts) <= 1:
            return (" Call Get Ui5 Page Tree (mode=diff after the first call) "
                    "to inspect the rendered controls." + self._page_errors())
        try:
            ids = self._evaluate(
                RESOLVE_ROLE_JS,
                arg=selector_to_json(build_control_selector(controlType=ctype))) or []
        except Exception:
            return ""
        if not ids:
            return (" No control of type %s is rendered at all: wrong screen, "
                    "or the view is still loading.%s" % (ctype, self._page_errors()))
        return (" %d control(s) of type %s ARE rendered; the other selector "
                "parts (properties/bindingPath/idSuffix) likely diverged; call "
                "Get Ui5 Page Tree to compare." % (len(ids), ctype))

    def _wait_visible(self, selector, timeout=None):
        """Attend qu'un sélecteur soit visible via Browser, en passant l'état
        sous sa forme *enum* (``ElementState.visible``) : en appel Python
        direct (``get_library_instance``), la conversion d'arguments de Robot
        n'a pas lieu et l'API interne de Browser rejette la chaîne ``"visible"``
        (KeyError, attrapé live par le smoke hybride). ``timeout`` accepte une
        chaîne de temps Robot et est converti en ``timedelta`` pour la même
        raison. Repli chaîne si Browser n'est pas installé (fakes de test)."""
        try:
            from Browser.utils.data_types import ElementState
            state = ElementState.visible
        except ImportError:
            state = "visible"
        kwargs = {}
        if timeout is not None:
            from datetime import timedelta
            kwargs["timeout"] = timedelta(seconds=timestr_to_secs(timeout))
        self._browser().wait_for_elements_state(selector, state, **kwargs)

    def _type_into(self, selector, text):
        """Remplit le champ ``selector``, et recommence si la page a repris le focus pendant
        la frappe (`_field_typing`). Un ``Secret`` ne traverse aucun journal. Un bloc qui
        porte plusieurs champs est refusé : Playwright n'en choisit aucun, et aucune relance
        n'y changerait rien."""
        try:
            type_text(self._browser(), selector, text)
        except Exception as failure:
            if "strict mode violation" not in str(failure):
                raise
            fields = self._browser().evaluate_javascript(selector, FIELD_NAMES_JS, all_elements=True)
            raise PermanentFailure(
                "Le bloc désigné porte %d champs de saisie : %s. En désigner un seul, par son "
                "propre contrôle, ou par `Fill Dom Input` avec id= et l'un de ces identifiants."
                % (len(fields), ", ".join(str(name) for name in fields[:10])
                   + (", ..." if len(fields) > 10 else ""))) from None

    def _browser(self):
        """Retourne l'instance active de la bibliothèque Browser, avec un message d'erreur
        explicite si la suite a oublié de l'importer."""
        try:
            return BuiltIn().get_library_instance("Browser")
        except Exception as err:
            raise RuntimeError(
                "SapFioriLibrary needs the Browser library imported in the suite "
                "(`Library    Browser`). Original error: %s" % err
            )
