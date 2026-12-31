"""Mixin etat du canal web : repos reel, runtime, messages UI5.

`Wait For Ui5 Idle` (XHR/fetch instrumentes a l'injection + busy + calme
continu : « rendu » ne veut pas dire « donnees arrivees »),
`Ui5 Runtime Is Present` (la SEULE sonde qui n'injecte pas le bundle : une
observation ne doit rien modifier), `Get Ui5 Application State` (portee de
frame + runtime + messages en UN aller-retour de contexte RF) et
`Get Ui5 Messages` / `Ui5 Should Have No Messages Of Type` (assertion par
TYPE, convention #3 cote web). Aussi deux lectures d'etat de session :
`Get Session Cookie Summary` (cookies sans leur valeur, predicat
« expiration FUTURE » : la sentinelle 1969 d'un cookie de session ne passe
jamais pour une expiration), `Get Page Languages` (langue servie) et
`Get Ui5 Theme` (theme DEMANDE et theme APPLIQUE : ils divergent le temps
que le runtime echange ses feuilles de style).

Extrait de ``SapFioriLibrary.py`` (convention #13).
"""

import time

from robot.libraries.BuiltIn import BuiltIn
from robot.utils import secs_to_timestr, timestr_to_secs

from sapfx_common.polling import poll_until
from sapfx_common.web_cookies import summarize_cookies

from ._popups import describe_popups
from .._ui5_js import (
    GET_MESSAGES_JS,
    IDLE_STATE_JS,
    PAGE_LANGUAGES_PROBE_JS,
    UI5_READY_PROBE_JS,
    UI5_RUNTIME_PROBE_JS,
    UI5_THEME_PROBE_JS,
)
from .._ui5_theme import applied_theme_from
from typing import TYPE_CHECKING, Literal, Any



def _describe_idle_state(state):
    """L'état d'inactivité lisible : les compteurs, puis les requêtes en vol
    nommées avec leur âge (la plus ancienne d'abord)."""
    summary = {key: state.get(key) for key in ("pending", "busy", "quiet_ms")}
    requests = state.get("requests") or []
    if requests:
        named = ", ".join("%s (depuis %.1f s)" % (item.get("request"),
                                                  float(item.get("since_ms") or 0) / 1000.0)
                          for item in requests)
        return "%s ; en vol : %s" % (summary, named)
    if int(state.get("pending") or 0) > 0:
        return ("%s ; requêtes en vol non nommées (instrumentation posée par une "
                "version antérieure du bundle : recharger la page)" % summary)
    return str(summary)


#: Les états de chargement de PAGE que la bibliothèque Browser sait attendre.
LOAD_STATES = ("load", "domcontentloaded", "networkidle")


def _wait_for_page_load_state(load_state, budget):
    """Attend l'état de chargement de la page dans ``budget`` secondes et rend
    ce qu'il reste du budget, pour que les deux attentes n'en fassent qu'une.

    L'état ``networkidle`` de Playwright compte TOUTES les requêtes depuis la
    navigation, celles parties avant l'injection du bundle comprises : la
    moitié du repos que l'instrumentation XHR/fetch ne voit pas."""
    state = str(load_state).strip().lower()
    if state not in LOAD_STATES:
        raise ValueError("load_state=%r inconnu : %s, ou rien pour ne pas "
                         "l'attendre." % (load_state, ", ".join(LOAD_STATES)))
    started = time.monotonic()
    try:
        BuiltIn().run_keyword("Wait For Load State", state,
                              "timeout=%s" % secs_to_timestr(budget))
    except Exception as exc:      # noqa: BLE001 (Browser lève sa propre erreur)
        raise AssertionError(
            "La page n'a pas atteint l'état de chargement « %s » en %s : une "
            "requête partie pendant le chargement n'a pas répondu (un service "
            "lent appelé au démarrage de l'application), ou la page garde une "
            "connexion ouverte en permanence, que « networkidle » n'attendra "
            "jamais (alors ne pas passer load_state). Cause : %s"
            % (state, secs_to_timestr(budget), exc)) from exc
    return max(0.0, budget - (time.monotonic() - started))

class StateKeywords:
    """Mixin compose dans :class:`SapFioriLibrary` (voir ce module).
    Suppose la page active de Browser accessible via ``self._browser()``
    et la plomberie de ``_base.py`` disponible par composition."""

    if TYPE_CHECKING:
        # Contrat du composite, pour mypy seulement : les
        # keywords annotés font vérifier leurs corps.
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _page_errors(self) -> str: ...
        def _read_popups(self) -> Any: ...

    def wait_for_ui5_idle(self, timeout=None, settle="300 ms", load_state=None):
        """Attend que la page soit au repos : plus de requête en cours, plus d'indicateur de chargement
        visible.

        À placer après un geste qui fait voyager des données : lancer une recherche, trier,
        enregistrer. Le keyword regarde le réseau, il sert donc aussi sur une page WebGUI ou une
        page de Web Components. Il ne devine pas une requête qui partira plus tard : pour un premier
        affichage, prendre `Wait For Ui5 Ready` ; pour un contrôle, une table ou un message précis,
        l'attente qui porte son nom.

        Arguments :
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).
        - ``settle`` : la durée de calme exigée sans interruption, 300 ms par défaut. Un nombre sans
          unité se lit en secondes : écrire ``2s`` ou ``2000 ms``, jamais ``2000``.
        - ``load_state`` : à donner juste après un chargement ou un rechargement de page.
          ``networkidle`` attend d'abord que toute la page ait fini de charger, dans le même délai ;
          ``load`` et ``domcontentloaded`` existent aussi. Sans lui, une requête partie avant la
          première lecture de la page passe inaperçue.

        Rend un dictionnaire : ``pending`` (nombre de requêtes en cours), ``busy`` (``True`` si un
        indicateur est visible), ``quiet_ms`` (calme atteint) et ``requests`` (les plus anciennes
        requêtes encore en vol).

        L'échec nomme ces requêtes avec leur âge, le popup ouvert et les réponses en erreur reçues.
        Une page qui garde une connexion ouverte en permanence n'atteint jamais ``networkidle``.
        Pour une application dans un cadre, entrer d'abord dans son cadre (`Une application dans un
        cadre`).

        Exemple :
        | `Click Ui5 Control`    idSuffix=fe::FilterBar::Travel-btnSearch
        | ${idle}=    `Wait For Ui5 Idle`    settle=400 ms
        | Should Be Equal As Integers    ${idle}[pending]    0
        | Should Be Empty    ${idle}[requests]
        | ${idle}=    `Wait For Ui5 Idle`    timeout=180 s    settle=2 s    load_state=networkidle    # right after Reload
        | Should Be Empty    ${idle}[requests]
        """
        # raison de ``load_state``, mesurée sur un launchpad dont le service de recherche enchaîne
        # quatre requêtes pendant une minute : sans lui le calme était déclaré à 3,2 s, avec
        # ``networkidle`` à 63 s, chaîne finie.
        budget = timestr_to_secs(timeout if timeout is not None else self.ui5_timeout)
        settle_ms = timestr_to_secs(settle) * 1000.0
        if load_state:
            budget = _wait_for_page_load_state(load_state, budget)
        state = {}
        last_error = {}
        # Le calme d'AVANT l'appel ne prouve rien sur le geste qui vient d'être
        # fait : sa requête part quelques millisecondes après lui (14 ms mesurées
        # sur le WebGUI d'a4h le 2026-12-27, repos déclaré sur 562 ms de calme
        # antérieur). Un budget plus court que `settle` garde la moitié du budget.
        observed = min(settle_ms / 1000.0, budget / 2.0)
        started = time.monotonic()

        def _check():
            since_call = time.monotonic() - started
            try:
                result = self._evaluate(IDLE_STATE_JS) or {}
            except Exception as exc:      # noqa: BLE001 (sondage : on continue)
                last_error["error"] = exc
                return False
            last_error.clear()
            state.clear()
            state.update(result)
            return (not result.get("busy")
                    and int(result.get("pending") or 0) == 0
                    and float(result.get("quiet_ms") or 0) >= settle_ms
                    and since_call >= observed)

        step = min(self.poll_interval, observed) or self.poll_interval
        if not poll_until(_check, budget, step=step):
            # Le `settle` CALCULÉ est affiché : un nombre nu est des SECONDES
            # Robot (settle=2000 = 2 000 000 ms), et sans ce chiffre l'état
            # final (quiet_ms confortable, pending=0) semble contredire
            # l'échec au lieu de dénoncer l'unité.
            if state:
                detail = "dernier état : %s" % _describe_idle_state(state)
            elif "error" in last_error:
                exc = last_error["error"]
                detail = (
                    "dernier état : illisible, la sonde d'inactivité échoue "
                    "dans la portée courante (%s: %s ; portée de frame : %s). "
                    "Frame sans bundle évaluable (Set/Push Ui5 Frame manquant "
                    "ou de trop ?) ou page/contexte détruit : Get Page "
                    "Composition tranche."
                    % (type(exc).__name__, exc,
                       self.get_ui5_frame_stack() or "aucune"))
            else:
                detail = ("dernier état : illisible, la sonde d'inactivité "
                          "n'a rien rendu dans la portée courante (portée de "
                          "frame : %s)." % (self.get_ui5_frame_stack()
                                            or "aucune"))
            raise AssertionError(
                "La page n'est pas revenue au repos après %s (calme continu "
                "exigé : %d ms ; %s). Get Page Composition dit quelles "
                "technologies la page porte.%s%s"
                % (secs_to_timestr(budget), settle_ms, detail, self._open_popup_hint(),
                   self._page_errors()))
        return dict(state)

    def _open_popup_hint(self) -> str:
        """Une page sous un dialogue garde souvent son indicateur d'attente jusqu'à la réponse."""
        popups = self._read_popups()
        return "" if not popups else (
            " Popup %s : la page peut attendre sa réponse (Click Ui5 Dialog Button)."
            % describe_popups(popups).replace("ouverts", "ouvert"))

    def ui5_runtime_is_present(self):
        """Dit si la page affichée est une page SAPUI5, sans jamais faire échouer le test.

        SAPUI5 est la bibliothèque JavaScript avec laquelle sont faites la plupart des applications
        SAP Fiori. La question se pose avant les keywords ``Ui5`` quand la suite traverse des pages
        de nature différente : une page de connexion, une transaction WebGUI, une application. Le
        keyword lit la page, ou le cadre où l'on se trouve, telle qu'elle est à cet instant, et n'y
        change rien.

        Rend ``True`` ou ``False``. Une page qu'on ne peut pas lire rend ``False`` elle aussi. Un
        ``True`` dit que SAPUI5 est là, pas que la page a fini de se dessiner : `Wait For Ui5 Ready`
        attend ce moment-là. Pour savoir avec quoi la page est faite, prendre `Get Page
        Composition`.

        Exemple :
        | ${ui5}=    `Ui5 Runtime Is Present`
        | Should Be True    ${ui5}
        """
        return self._runtime_probe()[0]

    def _runtime_probe(self):
        """``(présent, cause)`` : la cause est vide quand la page a répondu, même
        « non », et porte l'erreur de Browser quand rien n'a pu lui être demandé."""
        try:
            return bool(self._evaluate(UI5_RUNTIME_PROBE_JS)), ""
        except Exception as exc:      # noqa: BLE001 (sonde : jamais d'échec)
            return False, str(exc).strip().split("\n", 1)[0] or type(exc).__name__

    def _page_answers(self):
        """La page active répond-elle, hors de toute portée de frame ? Une navigation
        en cours détruit le contexte de la lecture : la page est ouverte."""
        try:
            return bool(self._browser().evaluate_javascript(None, "() => true"))
        except Exception as exc:      # noqa: BLE001 (sonde : jamais d'échec)
            return "context was destroyed" in str(exc)

    def get_ui5_application_state(self):
        """Résume en une lecture où en est la page : le cadre visé, la présence de SAPUI5, les messages
        affichés.

        C'est un keyword de diagnostic. On l'appelle quand un test échoue sans qu'on comprenne
        pourquoi, ou pour écrire l'état de la page dans le journal. Il lit sans attendre et ne fait
        pas échouer le test.

        Rend un dictionnaire :
        - ``page_open`` : ``False`` quand aucune page ne répond ; ``page_error`` en donne alors la
          cause.
        - ``frame_stack`` : les cadres dans lesquels on est entré, du plus grand au plus petit ;
          vide sur la page principale.
        - ``frame_error`` : présent quand la page répond mais que le cadre visé ne se lit plus. `Set
          Ui5 Frame` sans argument ramène à la page principale.
        - ``ui5_runtime`` : ``True`` si la page est une page SAPUI5.
        - ``messages`` : les messages et les toasts, comme `Get Ui5 Messages` les rend. La clé
          manque sur une page sans SAPUI5 ; ``messages_error`` la remplace quand ils n'ont pas pu
          être lus.

        Exemple :
        | ${state}=    `Get Ui5 Application State`
        | Should Be True    ${state}[ui5_runtime]
        """
        # le runtime est sondé AVANT les messages, parce que lire les messages installe le bundle :
        # une page sans SAPUI5 ne doit pas être instrumentée. Et c'est UN keyword parce que chaque
        # keyword coûte un aller-retour de contexte Robot à travers le serveur MCP, plus cher que le
        # JavaScript.
        runtime, cause = self._runtime_probe()
        frames = self.get_ui5_frame_stack()
        answers = not cause or self._page_answers()
        if cause and answers and not frames:      # la page naviguait pendant la sonde
            runtime, cause = self._runtime_probe()
        state = {"frame_stack": frames, "page_open": answers, "ui5_runtime": runtime}
        if cause:
            state["frame_error" if answers and frames else "page_error"] = cause
        if runtime:
            try:
                state["messages"] = self.get_ui5_messages()
            except Exception as exc:      # noqa: BLE001 (état best-effort)
                state["messages_error"] = str(exc)
        return state

    def ui5_runtime_is_ready(self):
        """Dit si la page SAPUI5 a fini de travailler, sans attendre et sans faire échouer le test.

        La réponse est ``True`` quand SAPUI5 est chargé, qu'aucune mise à jour de l'écran n'est en
        attente et qu'aucun indicateur de chargement n'est visible. Elle sert à choisir un chemin
        dans un keyword, ou à écrire l'état de la page dans le journal.

        Ce n'est pas une attente : la page peut devenir prête une seconde plus tard. Pour attendre,
        prendre `Wait For Ui5 Ready` ; pour vérifier et faire échouer le test, `Ui5 Runtime Should
        Be Ready`.

        Rend ``True`` ou ``False``, ``False`` aussi pour une page qu'on ne peut pas lire. Un
        ``True`` ne dit rien des données encore en route vers la page, ni qu'un contrôle est dessiné
        : une page SAPUI5 encore vide rend ``True``.

        Exemple :
        | ${ready}=    `Ui5 Runtime Is Ready`
        | Should Be True    ${ready}
        """
        try:
            return bool(self._evaluate(UI5_READY_PROBE_JS))
        except Exception:      # noqa: BLE001 (sonde : jamais d'échec)
            return False

    def ui5_runtime_should_be_ready(self):
        """Vérifie que la page SAPUI5 a fini de travailler, à l'instant même.

        La page est lue une seule fois. L'échec dit que SAPUI5 est absent, qu'une mise à jour de
        l'écran est en attente ou qu'un indicateur de chargement est encore visible.

        Dans un test, c'est presque toujours `Wait For Ui5 Ready` qu'il faut : il laisse à la page
        le temps de se dessiner et il exige qu'un contrôle au moins soit affiché. Celui-ci sert
        quand la page doit déjà être prête et que le moindre retard est une anomalie. Pour une
        réponse ``True`` ou ``False`` sans échec, prendre `Ui5 Runtime Is Ready`.

        Une application ouverte dans un cadre ne se voit pas depuis la page principale : entrer
        d'abord dans son cadre avec `Push Ui5 App Frame`.

        Exemple :
        | Wait Until Keyword Succeeds    15s    0.5s    `Ui5 Runtime Should Be Ready`
        """
        if not self.ui5_runtime_is_ready():
            raise AssertionError(
                "Le moteur UI5 n'est pas (encore) inactif sur la portée "
                "courante : runtime absent, mise à jour d'UI en attente, ou "
                "indicateur d'occupation visible. `Get Page Composition` "
                "tranche si la page n'est pas UI5 du tout.")

    def get_session_cookie_summary(self):
        """Liste les cookies de la session du navigateur, sans jamais montrer leur valeur.

        Un cookie est une petite donnée que le site confie au navigateur ; celui d'une session SAP
        tient lieu d'identité une fois connecté. La liste sert à vérifier qu'une connexion a posé
        ses cookies, ou qu'une déconnexion les a retirés. La valeur reste absente du résultat et du
        journal, parce qu'elle suffirait à reprendre la session.

        Tous les cookies du contexte de navigation courant sont lus, y compris ceux d'un autre
        domaine, un portail d'authentification par exemple.

        Rend une liste triée par domaine puis par nom. Chaque entrée porte ``name``, ``domain`` et
        ``future_expiration`` : ``True`` quand le cookie a une date de fin à venir, ``False`` quand
        il disparaît à la fermeture du navigateur.

        Exemple :
        | ${cookies}=    `Get Session Cookie Summary`
        | Log    ${cookies}
        """
        try:
            from Browser.utils.data_types import CookieType
            kind = CookieType.dictionary
        except ImportError:               # Browser absent (fakes de test)
            kind = "dictionary"
        raw = self._browser().get_cookies(kind)
        return summarize_cookies(raw, time.time())

    def get_page_languages(self):
        """Lit la langue dans laquelle la page est servie, et celle que demande le navigateur.

        Les deux peuvent différer : un launchpad SAP suit d'ordinaire la langue de l'utilisateur,
        pas celle du navigateur. La lecture sert à vérifier un réglage de langue, ou à savoir
        pourquoi un test qui cherche un texte ne le trouve plus.

        Rend un dictionnaire :
        - ``document`` : la langue que la page déclare, ``fr`` ou ``en-US`` par exemple.
        - ``navigator`` : la langue du navigateur.

        La page, ou le cadre où l'on se trouve, est lue une seule fois, sans attendre. Juste après
        une navigation, attendre d'abord la page avec `Wait For Ui5 Ready`. Pour la langue
        enregistrée dans le compte de l'utilisateur, `Get Flp User` lit celle du launchpad.

        Exemple :
        | ${languages}=    `Get Page Languages`
        | Should Be Equal    ${languages}[document]    en
        """
        result = self._evaluate(PAGE_LANGUAGES_PROBE_JS)
        return result if isinstance(result, dict) else {"document": "",
                                                        "navigator": ""}

    def get_ui5_theme(self):
        """Lit le thème de la page : celui qui est demandé et celui qui est affiché.

        Un thème est l'habillage de SAP Fiori (couleurs, contrastes, arrondis). Il porte un nom
        technique, ``sap_horizon`` ou ``sap_horizon_dark`` par exemple, qui ne change pas avec la
        langue.

        Rend un dictionnaire :
        - ``requested`` : le thème que l'application a demandé.
        - ``applied`` : le thème dont les feuilles de style sont chargées. Il est vide pendant le
          changement, tant que la page mélange l'ancien et le nouveau.

        Les deux valeurs diffèrent donc un court instant après un changement de thème. Pour attendre
        que le nouveau soit affiché, prendre `Wait For Ui5 Theme`. Une feuille de style que le
        serveur a refusée compte comme chargée : ``applied`` ne prouve pas à lui seul que les
        couleurs sont là.

        Exemple :
        | ${theme}=    `Get Ui5 Theme`
        | Should Be Equal    ${theme}[applied]    sap_horizon
        """
        result = self._evaluate(UI5_THEME_PROBE_JS)
        if not isinstance(result, dict):
            return {"requested": "", "applied": ""}
        return {"requested": str(result.get("requested") or ""),
                "applied": applied_theme_from(result.get("classes"), result.get("sheets"))}

    def get_ui5_messages(self, include_toasts: bool = True):
        """Lit les messages de l'application SAPUI5 : erreurs et avertissements d'un côté, toasts de
        l'autre.

        Un toast est le petit message qui s'affiche quelques secondes puis disparaît. La page garde
        la trace des vingt derniers, on les lit donc même effacés ; l'enregistrement commence à la
        première lecture de la page par la bibliothèque.

        Arguments :
        - ``include_toasts`` : ``False`` pour ne lire que les messages ; la clé ``toasts`` manque
          alors.

        Rend un dictionnaire de deux listes :
        - ``messages`` : pour chacun ``id``, ``type`` (``Error``, ``Warning``, ``Success``,
          ``Information``, ``None``), ``message`` (le texte, traduit), ``code``, ``target`` (le
          champ concerné) et ``description``.
        - ``toasts`` : pour chacun ``text`` et ``time``, en millisecondes depuis 1970.

        La lecture est immédiate. Pour un message qui doit naître d'un geste, lire les messages
        avant ce geste, puis donner ce résultat à `Wait For Ui5 Message` ou à `Wait For Ui5 Toast`.
        Échoue sur une page sans SAPUI5.

        Exemple :
        | ${messages}=    `Get Ui5 Messages`
        | Should Be Empty    ${messages}[messages]
        """
        result = self._evaluate(GET_MESSAGES_JS)
        if result is None:
            raise AssertionError(
                "Pas de runtime UI5 sur la page/frame courante : Get Ui5 "
                "Messages lit le MessageManager UI5. Vérifier la portée de "
                "frame (Set/Push Ui5 Frame), sonder Ui5 Runtime Is Present "
                "avant l'appel, ou Get Page Composition pour le détail.")
        if not include_toasts:
            result.pop("toasts", None)
        return result

    def ui5_should_have_no_messages_of_type(self, message_type: Literal["Error", "Warning", "Success", "Information", "None"] = "Error"):
        """Vérifie que l'application n'affiche aucun message d'un type donné, une erreur par défaut.

        C'est la vérification à poser après un enregistrement : elle porte sur le type du message et
        non sur son texte, qui change avec la langue. Elle porte sur les messages de l'application,
        pas sur les toasts.

        Arguments :
        - ``message_type`` : ``Error`` (par défaut), ``Warning``, ``Success``, ``Information`` ou
          ``None``.

        L'échec donne le nombre de messages trouvés et le texte des cinq premiers. Échoue aussi sur
        une page sans SAPUI5.

        La page est lue une seule fois. Les messages du serveur arrivent avec sa réponse : placer
        `Wait For Ui5 Idle` avant, sinon la vérification passe sur une page qui n'a encore rien
        reçu. Autre piège, une application SAP Fiori elements garde ses messages pour elle tant que
        son dialogue d'erreur est ouvert. Vérifier aussi les popups, avec `Get Ui5 Open Popups`.

        Exemple :
        | `Ui5 Should Have No Messages Of Type`    Error
        """
        wanted = str(message_type).strip().casefold()
        result = self.get_ui5_messages()
        offending = [m for m in result.get("messages", [])
                     if str(m.get("type", "")).strip().casefold() == wanted]
        if offending:
            detail = "\n".join(
                "  - %s : %s" % (m.get("type"), m.get("message"))
                for m in offending[:5])
            raise AssertionError(
                "La page porte %d message(s) UI5 de type %s :\n%s"
                % (len(offending), message_type, detail))
