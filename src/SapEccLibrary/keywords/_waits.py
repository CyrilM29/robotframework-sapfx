"""Keywords d'attente et de synchronisation.

robotframework-sapguilibrary ne proposait qu'une pause *fixe* après chaque
keyword (`Set Explicit Wait`, absorbé ici le 2026-10-06, Apache License 2.0,
voir NOTICE). C'est fragile : soit on perd du temps (attente trop longue), soit
les tests sont instables (attente trop courte). Ce mixin ajoute une vraie
synchronisation basée sur deux propriétés de la SAP GUI Scripting API :

* `session.Busy` vaut ``True`` pendant qu'un aller-retour serveur est en cours.
* `session.findById(id, False)` retourne ``None`` (au lieu de lever une exception)
  quand le second argument est ``False`` : idéal pour sonder l'existence d'un élément.

Ces keywords sont la méthode recommandée pour attendre ; réservez `Set Explicit Wait`
aux démos et au débogage. Les boucles de sondage/relance elles-mêmes vivent dans
``sapfx_common.polling`` (partagées avec le canal Fiori).
"""
from typing import TYPE_CHECKING, Any

import time

from robot.utils import secs_to_timestr, timestr_to_secs

from sapfx_common.com_safety import (
    SessionDisconnectedError,
    describe_com_failure,
    is_dead_server_error,
    is_disconnected_error,
    raise_if_session_is_lost,
)
from sapfx_common.polling import poll_until, retry_call
from sapfx_common.gui_element_id import GuiElementIdInput

from .._no_session import NoSapSessionError


class WaitKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Suppose que ``self.session`` est une
    GuiSession connectée (définie par `Connect To Session`) et que
    ``self.default_timeout`` / ``self.poll_interval`` (secondes, float) existent."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        session: Any
        def click_element(self, *args: Any, **kwargs: Any) -> Any: ...
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...

    def wait_until_busy_done(self, timeout=None):
        """Attend que SAP GUI ait fini de travailler et accepte de nouveau une action.

        C'est l'attente de tous les jours, à la place d'un ``Sleep``. À appeler après chaque geste
        qui part au serveur (Entrée, un enregistrement, l'exécution d'un rapport) et avant de lire
        l'écran obtenu. `Run Transaction` l'appelle déjà.

        Arguments :
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre SAP`). Un rapport long demande un délai à lui, ``5 min`` par exemple.

        SAP GUI disponible ne dit pas quel écran il affiche : un message d'erreur rend la main aussi
        vite qu'un succès. Pour vérifier l'écran, ajouter `Current Screen Should Be` ou `Wait Until
        Element Present`.

        Échoue quand SAP travaille encore au bout du délai. Quand la session est fermée, il échoue
        tout de suite, sans attendre.

        Exemple :
        | `Send Vkey`    0
        | `Wait Until Busy Done`    timeout=30s
        """
        last_error = {}

        def idle():
            try:
                busy = self.session.Busy
            except NoSapSessionError:
                raise
            except Exception as exc:  # noqa: BLE001
                # session momentanément indisponible pendant l'aller-retour :
                # on retente, MAIS on garde la dernière cause pour le message
                # d'échec (relevé live 2026-09-07 : une panne COM cross-thread
                # sortait en « still busy » sur un écran au repos). Une session
                # FERMÉE, elle, arrête la sonde : rien ne la ramènera.
                last_error["exc"] = exc
                if is_disconnected_error(exc):
                    return True
                # Une session DISPARUE du moteur (connexion fermée par F12 sur
                # le dialogue de connexion, mesuré le 2026-10-07) répond par une
                # AttributeError de proxy : sans ce constat, l'échec accusait
                # un thread étranger au bout de tout le délai.
                if self._session_is_gone():
                    last_error["exc"] = SessionDisconnectedError(
                        "the session is no longer in the scripting engine")
                    return True
                return False
            last_error.pop("exc", None)
            return not busy

        polled = poll_until(idle, self._timeout_secs(timeout), step=self.poll_interval)
        cause = last_error.get("exc")
        if cause is not None and is_disconnected_error(cause):
            raise SessionDisconnectedError(
                "SAP session is gone: %s" % describe_com_failure(cause)) from cause
        if not polled:
            self.take_screenshot()
            if cause is not None:
                raise AssertionError(
                    "SAP session could not be probed for %s seconds: the Busy "
                    "probe kept failing, so the screen may be idle. Last error: %s"
                    % (self._timeout_secs(timeout), describe_com_failure(cause)))
            raise AssertionError(
                "SAP session was still busy after %s seconds." % self._timeout_secs(timeout)
            )

    def wait_until_element_present(self, element_id: GuiElementIdInput, timeout=None, interval="0.2s"):
        """Attend qu'un élément apparaisse à l'écran.

        À prendre quand on sait ce que l'écran suivant doit montrer : un champ, un bouton, ou une
        fenêtre comme ``wnd[1]``. Pour attendre seulement que SAP ait fini, `Wait Until Busy Done`
        ne demande aucun identifiant. Pour poser la question sans attendre, prendre `Element Is
        Present`.

        Arguments :
        - ``element_id`` : l'identifiant de l'élément (voir `Trouver l'identifiant d'un élément`).
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre SAP`).
        - ``interval`` : le temps entre deux lectures, 0,2 seconde par défaut.

        Rend l'objet SAP GUI de l'élément, qui ne sert à rien dans un test : ignorer cette valeur,
        et lire le contenu avec `Get Value`.

        Échoue quand l'élément n'est pas apparu à temps, en nommant l'écran affiché à ce moment-là.
        C'est la première chose à regarder : le plus souvent, SAP est resté sur un autre écran que
        celui attendu.

        Exemple :
        | `Wait Until Element Present`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    timeout=10s
        """
        # l'objet COM rendu ne doit pas traverser rf-mcp (RPC_E_WRONG_THREAD à la sérialisation) ;
        # en dernière étape d'un lot piloté par un agent, prendre Element Should Be Present.
        element = poll_until(
            lambda: self._find(element_id, raise_on_missing=False),
            self._timeout_secs(timeout), step=timestr_to_secs(interval))
        if element is None:
            self._require_answering_session(element_id)
            self.take_screenshot()
            raise AssertionError(self._with_screen_identity(
                "Element '%s' did not appear within %s seconds.%s"
                % (element_id, self._timeout_secs(timeout),
                   self._closest_matches_hint(element_id)))
            )
        return element

    def wait_until_element_value_is(self, element_id: GuiElementIdInput, expected, timeout=None, interval="0.2s"):
        """Attend qu'un champ affiche la valeur voulue.

        Pour un écran que SAP met à jour après coup : un statut, un compteur, un total recalculé.
        Pour une comparaison immédiate, `Element Value Should Be` suffit.

        Arguments :
        - ``element_id`` : l'identifiant de l'élément (voir `Trouver l'identifiant d'un élément`).
        - ``expected`` : la valeur attendue, exactement celle que rend `Get Value`, majuscules et
          espaces compris. Pour une case ou un bouton radio, ``checked`` ou ``unchecked``.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre SAP`).
        - ``interval`` : le temps entre deux lectures, 0,2 seconde par défaut.

        Le keyword relit l'écran, il ne le rafraîchit pas : quand SAP n'affiche la nouvelle valeur
        qu'après un bouton d'actualisation, c'est au test de le presser. Échoue au bout du délai, en
        donnant la dernière valeur lue.

        Exemple :
        | `Input Text`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    T000
        | `Wait Until Element Value Is`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    T000    timeout=5s
        """
        state = {"last": None}

        def value_matches():
            element = self._find(element_id, raise_on_missing=False)
            if element is None:
                return False
            state["last"] = self.get_value(element_id)
            return state["last"] == expected

        if not poll_until(value_matches, self._timeout_secs(timeout),
                          step=timestr_to_secs(interval)):
            self._require_answering_session(element_id)
            self.take_screenshot()
            raise AssertionError(
                "Element '%s' value was '%s', expected '%s' after %s seconds."
                % (element_id, state["last"], expected, self._timeout_secs(timeout))
            )

    def click_element_with_retry(self, element_id: GuiElementIdInput, retries: int = 3, interval="0.3s"):
        """Clique sur un élément dès qu'il est là et que SAP est disponible, en plusieurs essais.

        Pour les écrans qui se redessinent, où un bouton disparaît un instant avant de revenir.
        Partout ailleurs, `Click Element` suffit et dit plus vite ce qui ne va pas.

        Arguments :
        - ``element_id`` : l'identifiant de l'élément (voir `Trouver l'identifiant d'un élément`).
        - ``retries`` : le nombre d'essais, 3 par défaut.
        - ``interval`` : le temps entre deux essais, 0,3 seconde par défaut.

        Un essai regarde si l'élément est à l'écran et si SAP a fini de travailler. Le clic, lui,
        part une seule fois : une erreur survenue après son départ fait échouer le keyword, qui ne
        recommence pas. Il n'attend pas la réponse du serveur : `Wait Until Busy Done` vient après.

        Échoue quand l'élément n'est pas prêt au dernier essai, en disant pourquoi. Pour une attente
        en secondes plutôt qu'en nombre d'essais, prendre `Wait Until Element Present`, puis `Click
        Element`.

        Exemple :
        | `Click Element With Retry`    wnd[0]/tbar[1]/btn[7]
        | `Wait Until Busy Done`
        | ${screen}=    `Get Current Screen`
        | Should Be Equal    ${screen}[program]    /1BCDWB/DBT000
        """
        def ready():
            if self._find(element_id, raise_on_missing=False) is None:
                raise LookupError("element '%s' is not present" % element_id)
            if self.session.Busy:
                raise RuntimeError("SAP is still busy")

        try:
            retry_call(ready, attempts=retries, interval=timestr_to_secs(interval))
        except Exception as last:
            self._require_answering_session(element_id)
            self.take_screenshot()
            raise AssertionError(
                "Could not click '%s' after %s attempts. Last error: %s"
                % (element_id, retries, last)
            )
        # hors des essais : une erreur levée ici peut suivre un clic déjà parti,
        # et un second enregistrement serait pire que l'échec
        self.click_element(element_id)

    def set_default_timeout(self, timeout):
        """Change le délai par défaut des keywords qui attendent SAP.

        Ce délai s'applique partout où ``timeout`` n'est pas donné, et à l'ouverture d'une connexion
        (voir `Attendre SAP`). À augmenter dans le setup d'une suite qui parle à un système lent.
        Pour une seule attente longue, donner plutôt son ``timeout`` au keyword concerné.

        Arguments :
        - ``timeout`` : le nouveau délai, écrit comme partout dans Robot Framework : ``45s``, ``2
          min``.

        Rend l'ancien délai, ``30 seconds`` par exemple, à garder dans une variable pour le remettre
        ensuite. Le réglage vaut jusqu'à la fin de la suite ; la suivante repart du délai d'origine.
        Quelques keywords ont leur propre délai et l'ignorent, `Open Sap Logon` par exemple : leur
        explication le dit.

        Exemple :
        | ${previous}=    `Set Default Timeout`    2 min
        | Should Be Equal    ${previous}    30 seconds
        | `Set Default Timeout`    ${previous}
        """
        previous = secs_to_timestr(self.default_timeout)
        self.default_timeout = timestr_to_secs(timeout)
        return previous

    def set_explicit_wait(self, speed):
        """Ajoute une pause fixe après chaque action, pour suivre un test à l'œil.

        Sert à une démonstration ou à la mise au point, quand SAP va trop vite pour qu'on voie ce
        qui se passe. À ne pas employer pour attendre SAP : une pause fixe est trop courte un jour
        de lenteur et perd du temps tous les autres. Prendre alors `Wait Until Busy Done` ou `Wait
        Until Element Present`.

        Arguments :
        - ``speed`` : la durée de la pause, en secondes (``1.5``) ou écrite comme un délai (``500
          ms``). ``0`` la supprime.

        Rend l'ancienne pause, à garder pour la remettre ensuite. La pause reste jusqu'au prochain
        appel qui la change. Une durée négative ou illisible est refusée.

        Exemple :
        | ${previous}=    `Set Explicit Wait`    500 ms
        | `Input Text`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    T000
        | `Set Explicit Wait`    ${previous}
        """
        try:
            seconds = timestr_to_secs(str(speed).strip())
        except ValueError:
            raise ValueError("Durée '%s' illisible : donner des secondes (1, 1.5) ou "
                             "une durée Robot (500 ms, 3 seconds, 2 min)." % speed) from None
        if seconds < 0:
            raise ValueError("Durée '%s' négative : une pause se compte en secondes "
                             "positives ou nulles." % speed)
        previous = secs_to_timestr(getattr(self, "explicit_wait", 0.0))
        self.explicit_wait = float(seconds)
        return previous

    def _explicit_pause(self):
        """La pause de `Set Explicit Wait` après une action ; aucune quand elle
        vaut zéro (le défaut)."""
        delay = getattr(self, "explicit_wait", 0.0)
        if delay > 0:
            time.sleep(delay)

    def set_poll_interval(self, interval):
        """Règle le temps que la bibliothèque laisse passer entre deux lectures quand elle attend SAP.

        La valeur d'origine est 0,1 seconde. L'allonger allège un poste chargé ou un accès lent ;
        chaque attente peut alors durer un peu plus que nécessaire. Pour changer la durée maximale
        d'une attente, c'est `Set Default Timeout`.

        Arguments :
        - ``interval`` : le temps entre deux lectures, ``0.5s`` ou ``250 ms`` par exemple.

        Rend l'ancienne valeur, à garder pour la remettre ensuite. Le réglage vaut jusqu'à la fin de
        la suite, pour `Wait Until Busy Done`, la vérification des écrans et des fenêtres, et la
        fermeture des connexions. Les keywords qui ont leur propre ``interval``, comme `Wait Until
        Element Present`, l'ignorent.

        Exemple :
        | ${previous}=    `Set Poll Interval`    0.5s
        | `Set Poll Interval`    ${previous}
        """
        previous = secs_to_timestr(self.poll_interval)
        self.poll_interval = timestr_to_secs(interval)
        return previous

    def element_is_present(self, element_id: GuiElementIdInput):
        """Dit si un élément est à l'écran, sans attendre et sans faire échouer le test.

        Fait pour un ``IF`` : un dialogue qui ne s'ouvre qu'une fois sur deux, un bouton qui dépend
        des droits. Pour exiger la présence, prendre `Element Should Be Present` ; pour l'attendre,
        `Wait Until Element Present` ; pour vérifier une disparition, `Element Should Not Be
        Present`.

        Arguments :
        - ``element_id`` : l'identifiant de l'élément (voir `Trouver l'identifiant d'un élément`).
          ``wnd[1]`` teste la présence d'une fenêtre ouverte par-dessus l'écran.

        Rend vrai ou faux, d'après l'écran à cet instant. Appelé trop tôt après un clic, il répond
        faux pour un élément qui va arriver : placer `Wait Until Busy Done` avant. Un identifiant
        mal écrit donne toujours faux, lui aussi.

        Échoue seulement quand la session SAP ne répond pas, parce qu'on ne peut alors rien
        conclure.

        Exemple :
        | ${popup}=    `Element Is Present`    wnd[1]
        | Should Not Be True    ${popup}
        """
        # remplace ``Run Keyword And Return Status Element Should Be Present``, qui écrivait une
        # capture à chaque absence, donc une image par run vert pour une fenêtre facultative.
        try:
            element = self.session.findById(element_id, False)
        except Exception as exc:   # noqa: BLE001 : re-levé en nommant la cause
            raise AssertionError(
                "Présence de '%s' illisible : la session ne répond pas (%s). "
                "Rien ne peut en être conclu, ni présent ni absent."
                % (element_id, exc)) from exc
        return element is not None

    # -- helpers (méthodes internes) ------------------------------------------

    def _find(self, element_id, raise_on_missing=True):
        """`findById` sous la forme silencieuse (second argument ``False``) pour que
        le sondage ne lève pas d'exception. Retourne ``None`` si absent et que
        ``raise_on_missing`` est False."""
        try:
            element = self.session.findById(element_id, False)
        except NoSapSessionError:       # rien à attendre : aucun écran ne viendra
            raise
        except Exception as exc:
            if is_dead_server_error(exc):
                raise_if_session_is_lost(exc, "rien ne dit si l'élément '%s' est à l'écran" % element_id)
            element = None
        if element is None and raise_on_missing:
            self.take_screenshot()
            raise ValueError(self._with_screen_identity(
                "Cannot find element with id '%s'." % element_id))
        return element

    def _require_answering_session(self, element_id):
        """Avant d'accuser l'écran au bout d'une attente : la session répond-elle encore ? Fermée
        depuis l'écran de connexion, elle rend une ``AttributeError`` de proxy, que l'attente a
        relue jusqu'au délai."""
        try:
            self.session.findById(element_id, False)
        except Exception as exc:  # noqa: BLE001 (seule une session perdue compte ici)
            raise_if_session_is_lost(exc, "rien ne dit si l'élément '%s' est à l'écran" % element_id)

    def _session_is_gone(self):
        """Vrai si la session active a DISPARU du moteur de scripting : son id
        (``/app/con[0]/ses[0]``, mémorisé quand la session a été posée) n'y
        est plus trouvé, ou le moteur lui-même est mort. Faux sans id connu
        ou sur toute autre panne : jamais « fermée » sans preuve."""
        slot_of = getattr(self, "_active_slot", None)
        session_id = slot_of().get("session_id") if slot_of else None
        engine = getattr(self, "sapapp", None)
        if not session_id or engine is None or isinstance(engine, int):
            return False
        try:
            return engine.FindById(session_id, False) is None
        except Exception as exc:  # noqa: BLE001
            return is_dead_server_error(exc)

    def _wait_until_closed_or_idle(self, timeout=None):
        """L'attente d'un OK-code qui FERME la session (``/nex``, ``/nend``) :
        rend la main dès que la session a disparu du moteur ou qu'elle est
        revenue au repos. Mesuré le 2026-10-06 sur A4H : fermée depuis
        l'écran de CONNEXION, la session morte répond à la sonde de ``Busy``
        par une ``AttributeError`` de proxy (« <unknown>.Busy ») et non par
        ``RPC_E_DISCONNECTED`` ; l'attente ordinaire la sondait 30 s puis
        échouait en accusant un thread étranger."""
        def settled():
            if self._session_is_gone():
                return True
            try:
                return not self.session.Busy
            except Exception as exc:  # noqa: BLE001
                return is_disconnected_error(exc) or self._session_is_gone()

        if not poll_until(settled, self._timeout_secs(timeout), step=self.poll_interval):
            raise AssertionError(
                "SAP session neither closed nor returned to idle after %s seconds."
                % self._timeout_secs(timeout))

    #: Écrans de départ d'une session : un ``/n`` qui y reste n'a rien ignoré.
    _START_TRANSACTIONS = ("SESSION_MANAGER", "S000", "SMEN")

    def _screen_identity_or_none(self):
        """``(programme, dynpro, transaction)`` de la session, ``None`` si
        elle est illisible (fermée, déconnectée)."""
        try:
            info = self.session.Info
            return (str(info.Program), str(info.ScreenNumber), str(info.Transaction))
        except Exception:  # noqa: BLE001
            return None

    def _modal_open(self):
        try:
            return str(self.session.ActiveWindow.Type) == "GuiModalWindow"
        except Exception:  # noqa: BLE001
            return False

    def _logoff_confirmation_open(self):
        """La confirmation de ``/nend`` reconnue à sa STRUCTURE (mesurée sur la
        758) : dialogue ``SAPLSPO1`` (``POPUP_TO_CONFIRM``) avec son bouton
        ``SPOP-OPTION1``, jamais n'importe quelle modale (une erreur en est une
        aussi)."""
        if not self._modal_open():
            return False
        try:
            program = str(self.session.Info.Program)
            # la modale du DESSUS : /nend lancé sous une modale déjà ouverte
            # empile sa confirmation en wnd[2] (ou plus haut), jamais en wnd[1]
            top = str(self.session.ActiveWindow.Id).rsplit("/", 1)[-1]
            button = self.session.findById("%s/usr/btnSPOP-OPTION1" % top, False)
        except Exception:  # noqa: BLE001
            return False
        return program == "SAPLSPO1" and button is not None

    def _require_session_closed(self, okcode, settle=None):
        """Après ``/nex`` (ou ``/nend``) : la session doit avoir DISPARU, ou,
        pour ``/nend``, montrer SA confirmation de déconnexion. Une session
        restée ouverte et au repos est un OK-code IGNORÉ, jamais un succès.
        La disparition est attendue jusqu'au délai de la bibliothèque (10 s au
        plus) : une fermeture lente n'est pas un OK-code ignoré."""
        wait = min(self._timeout_secs(None), 10.0) if settle is None else settle
        if okcode.lower() == "/nend" and self._logoff_confirmation_open():
            return
        if poll_until(lambda: self._session_is_gone()
                      or self._screen_identity_or_none() is None
                      or (okcode.lower() == "/nend" and self._logoff_confirmation_open()),
                      wait, step=self.poll_interval):
            return
        identity = self._screen_identity_or_none()
        raise AssertionError(
            "OK-code %s was not processed: the SAP session is still open on "
            "%s. Some screens ignore system OK-codes (SU25 Step 1's selection "
            "screen on release 758); close the connection instead, or leave "
            "the screen with its own button first."
            % (okcode, "/".join(identity) if identity else "an unreadable screen"))

    def _require_left_screen(self, before):
        """Après ``/n`` : la session doit avoir quitté l'écran de départ de
        la commande, sauf si elle y était déjà (écran d'accueil) ou qu'un
        dialogue s'est ouvert (« les données seront perdues »)."""
        after = self._screen_identity_or_none()
        if before is None or after is None or after != before:
            return
        if after[2].upper() in self._START_TRANSACTIONS or self._modal_open():
            return
        raise AssertionError(
            "OK-code /n was not processed: the SAP session is still on %s. "
            "Some screens ignore system OK-codes (SU25 Step 1's selection "
            "screen on release 758)." % "/".join(after))

    def _timeout_secs(self, timeout):
        return self.default_timeout if timeout is None else timestr_to_secs(timeout)

    def _with_screen_identity(self, message):
        """Suffixe un message d'absence par l'IDENTITÉ de l'écran actif.

        Même raisonnement (et même implémentation) que du côté des keywords
        d'absence immédiate : « l'élément n'est pas apparu » ne distingue pas
        un localisateur périmé, un rendu trop lent et un écran qui n'est pas
        celui qu'on croit. C'est cette 3e cause que la ligne
        ``# screen <Programme>/<Transaction>/<Numéro>`` tranche, et l'attente
        est le chemin d'absence DOMINANT des suites (convention 2 : on attend,
        on ne dort pas). Best-effort : le mixin peut être utilisé isolément
        (tests unitaires) et le calcul ne masque jamais l'erreur d'origine."""
        absence = getattr(self, "_absence_message", None)
        if absence is None:
            return message
        try:
            return absence(message)
        except Exception:                       # noqa: BLE001 (best-effort)
            return message

    def _closest_matches_hint(self, element_id):
        """Suffixe de message d'erreur listant les ids présents les plus proches
        (erreur auto-corrigible : un agent, ou un humain, corrige le
        localisateur sans repasser par une perception complète). Best-effort :
        ne masque jamais l'erreur d'origine si le calcul échoue, et vide si le
        mixin healing n'est pas composé (usage isolé du mixin en tests)."""
        get_closest = getattr(self, "get_closest_element_ids", None)
        if get_closest is None:
            return ""
        try:
            scored = get_closest(element_id, limit=5)
        except Exception:
            return ""
        lines = ["  - %s  (similarité %d%%)" % (cid, round(score * 100))
                 for cid, score in scored if score >= 0.05]
        if not lines:
            return ""
        return "\nClosest ids on the current screen:\n%s" % "\n".join(lines)
