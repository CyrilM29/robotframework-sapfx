"""Keywords d'amorçage de la connexion.

`Connect To Session`, `Connect To Existing Connection` et `Open Connection`
dérivent de robotframework-sapguilibrary 1.2.1 (Copyright Frank van der
Kuur, Apache License 2.0, voir NOTICE), absorbée et réécrite pour SAPFX le
2026-10-06, noms et signatures inchangés
(``tests/unit/test_upstream_compatibility.py``). Ce qui a changé :

* `Connect To Session` ne retient qu'un moteur de scripting qui RÉPOND : un
  Logon fermé laisse un moment son entrée dans la table des objets actifs,
  et l'amont gardait ce moteur mort ;
* `Connect To Existing Connection` cherche la connexion parmi TOUTES les
  connexions ouvertes (l'amont ne regardait que la première) ;
* `Open Connection` attend que la session existe avant de rendre la main.

L'amont supposait aussi le SAP Logon Pad *déjà en cours d'exécution* : ce
mixin peut lancer ``saplogon.exe`` lui-même (`Open Sap Logon`), attendre que
le moteur de scripting soit disponible, puis se connecter, pour un amorçage
de test entièrement autonome.

Rien ici ne communique avec un serveur réel tant qu'une connexion n'est pas
ouverte, ce qui rend la logique de lancement testable unitairement en
simulant ``subprocess`` et la recherche dans la table des objets actifs.
"""
from typing import TYPE_CHECKING, Any

import contextlib
import os
import subprocess
import time

import pythoncom
import win32com.client
from pythoncom import com_error
from robot.api import logger
from robot.utils import timestr_to_secs

from sapfx_common.com_safety import ensure_com_initialized
from sapfx_common.polling import poll_until, retry_call, retry_until
from sapfx_common.sap_logon_entries import mask_router_password, server_refusal

# Emplacements d'installation courants ; à remplacer via l'argument `path` ou la variable d'env SAPLOGON_PATH.
_DEFAULT_SAPLOGON_PATHS = (
    r"C:\Program Files\SAP\FrontEnd\SAPgui\saplogon.exe",        # SAP GUI 8.x (64-bit)
    r"C:\Program Files (x86)\SAP\FrontEnd\SAPGUI\saplogon.exe",  # SAP GUI 7.x (32-bit)
    r"C:\Program Files\SAP\FrontEnd\SAPGUI\saplogon.exe",
)


def _engine_is_alive(engine):
    """Vrai si le moteur de scripting répond encore. Un Logon fermé laisse un
    moment son entrée dans la table des objets actifs : l'objet obtenu se
    construit sans erreur et ne lève (« le serveur RPC n'est pas disponible »)
    qu'au premier usage."""
    try:
        return engine.Children.Count >= 0
    except (AttributeError, com_error):
        return False


class _PauseNotGiven(int):
    """Le défaut ``0`` d'``explicit_wait``, distinct d'un zéro donné : sans lui,
    s'attacher à SAP Logon effaçait la pause posée par `Set Explicit Wait`."""


_PAUSE_NOT_GIVEN = _PauseNotGiven(0)


class ConnectionKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        def _explicit_pause(self, *args: Any, **kwargs: Any) -> Any: ...
        def set_explicit_wait(self, *args: Any, **kwargs: Any) -> Any: ...
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...
        _DEFAULT_ALIAS: str
        def _session_registry(self) -> dict: ...
        def _unknown_logon_entry_hint(self, name: str) -> str: ...
        def _set_active_alias(self, alias: str) -> None: ...
        def _forget_dead_sap_sessions(self, own_logon_stopped: bool = False) -> list: ...

    def connect_to_session(self, explicit_wait=_PAUSE_NOT_GIVEN):
        """S'attache au SAP Logon qui tourne déjà sur le poste, sans ouvrir de connexion.

        SAP Logon est la fenêtre qui liste les systèmes SAP du poste ; c'est par lui qu'un programme
        conduit SAP GUI. Quand il est lancé avant les tests, ce keyword est la première étape, puis
        `Open Connection` ou `Open Connection By String` ouvre la connexion. Quand il ne l'est pas,
        `Open Sap Logon` le lance et s'y attache lui-même. Malgré son nom, le keyword ne donne accès
        à aucun écran : pour reprendre une session déjà ouverte, prendre `Attach To Open Session`.

        Arguments :
        - ``explicit_wait`` : une pause fixe après chaque action, écrite comme un délai (``2s``,
          ``500 ms``). ``0`` la supprime. Sans cet argument, la pause posée avant par `Set Explicit
          Wait` reste ; il n'y en a aucune au départ.

        Échoue quand aucun SAP Logon ne répond. S'il est encore en train de démarrer, `Connect To
        Session With Retry` fait plusieurs essais.

        Exemple :
        | `Connect To Session`
        | `Open Connection By String`    /H/vhcala4hci/S/3200
        | `Element Should Be Present`    wnd[0]/usr/pwdRSYST-BCODE
        """
        ensure_com_initialized()
        engine = self._acquire_scripting_engine()
        if engine is None:
            self.take_screenshot()
            raise Warning("Could not connect to Session, is Sap Logon Pad open?")
        self.sapapp = engine
        if explicit_wait is not _PAUSE_NOT_GIVEN:
            self.set_explicit_wait(explicit_wait)
        self._explicit_pause()

    def connect_to_existing_connection(self, connection_name):
        """Reprend une connexion SAP GUI déjà ouverte, désignée par le nom de son entrée dans SAP
        Logon.

        La bibliothèque agit ensuite dans la première session de cette connexion, c'est-à-dire sa
        première fenêtre SAP. Le keyword existe pour les suites écrites avec
        robotframework-sapguilibrary. Pour une suite neuve, `Attach To Open Session` fait le même
        travail en une ligne. Pour ouvrir une connexion nouvelle, prendre `Open Connection`.

        Arguments :
        - ``connection_name`` : la description de l'entrée dans SAP Logon, entière et avec les mêmes
          majuscules.

        Appeler `Connect To Session` avant : sans lui, le keyword échoue. Il échoue aussi quand
        aucune connexion ouverte ne porte ce nom, en listant celles qui existent. Une connexion
        ouverte par `Open Connection By String` n'a pas de description : seul `Attach To Open
        Session` peut la reprendre.

        Exemple :
        | `Connect To Session`
        | `Connect To Existing Connection`    A4H
        | ${transaction}=    `Get Current Transaction`
        | Should Be Equal    ${transaction}    SESSION_MANAGER
        """
        connections = self._engine_connections()
        wanted = str(connection_name).strip()
        names = []
        for index in range(connections.Count):
            connection = connections.ElementAt(index)
            description = str(getattr(connection, "Description", "") or "").strip()
            names.append(description or "(sans description)")
            if description == wanted:
                self.connection = connection
                self._bind_first_session(wanted)
                self._explicit_pause()
                return
        self.take_screenshot()
        raise ValueError("No existing connection for '%s' found. Connexions ouvertes : %s"
                         % (connection_name, ", ".join(names) or "aucune"))

    def open_connection(self, connection_name):
        """Ouvre une connexion enregistrée dans SAP Logon, désignée par son nom, comme un double-clic
        sur son entrée.

        Au retour, l'écran de logon est affiché et personne n'est connecté : `Log In To Sap` prend
        la suite. Pour un système qui n'a pas d'entrée dans SAP Logon, prendre `Open Connection By
        String`. Pour piloter plusieurs connexions dans le même test, `Open Sap Session` les ouvre
        chacune sous un nom.

        Arguments :
        - ``connection_name`` : la description complète de l'entrée, crochets et majuscules compris.
          `List Sap Logon Connections` donne la liste exacte.

        SAP Logon doit être lancé et la bibliothèque attachée (`Open Sap Logon` ou `Connect To
        Session`), sinon le keyword échoue. Il échoue aussi quand le nom est inconnu, en proposant
        les plus proches, quand le serveur ne répond pas, et quand la première session n'est pas
        apparue au bout du délai par défaut (voir `Attendre SAP`). Une entrée ajoutée pendant que
        SAP Logon tourne reste inconnue de lui : il ne lit ses fichiers qu'au démarrage. Le fermer,
        puis le relancer.

        Exemple :
        | `Connect To Session`
        | `Open Connection`    A4H
        | `Element Should Be Present`    wnd[0]/usr/txtRSYST-BNAME
        """
        if not hasattr(self.sapapp, "OpenConnection"):
            self.take_screenshot()
            raise Warning("Cannot find an open Sap Login Pad, is Sap Logon Pad open?")
        try:
            self.connection = self.sapapp.OpenConnection(connection_name, True)
        except com_error as error:
            self.take_screenshot()
            refusal = server_refusal(error)
            reason = ": " + refusal if refusal else (
                ", please check connection name." + self._unknown_logon_entry_hint(connection_name))
            raise ValueError("Cannot open connection '%s'%s" % (connection_name, reason)) from None
        self._wait_for_first_session(connection_name)
        self._explicit_pause()

    def _acquire_scripting_engine(self):
        """Le moteur de scripting SAP GUI acquis depuis la ROT pour le thread
        COURANT (``GetScriptingEngine`` du SAPGUI enregistré), ou ``None``.

        C'est la primitive du ré-attachement cross-thread du rail STA
        (``SapEccLibrary._touch_com_thread``) : un proxy COM STA ne se partage
        pas entre threads, mais chaque thread peut obtenir le SIEN par la ROT
        puis ``FindById(id de session)``. Même parcours que `Connect To
        Session`, sans toucher ``self.sapapp``."""
        engine = None
        for candidate, _error in self._scripting_engine_candidates():
            if candidate is not None and _engine_is_alive(candidate):
                engine = candidate
        return engine

    def _scripting_engine_candidates(self):
        """Les moteurs de scripting des SAPGUI enregistrés dans la table des
        objets actifs, pour le thread courant : une liste de couples
        ``(moteur, erreur)`` dont l'un vaut ``None``. Une entrée SAPGUI dont le
        moteur ne s'obtient pas garde son ERREUR au lieu de disparaître :
        l'acquisition l'ignore, la sonde de fermeture décide si elle prouve une
        absence (serveur disparu) ou une panne (serveur vivant illisible)."""
        ensure_com_initialized()
        try:
            rot = pythoncom.GetRunningObjectTable()
            enum = rot.EnumRunning()
        except (AttributeError, com_error) as exc:
            return [(None, exc)]
        found = []
        while True:
            try:
                monikers = enum.Next()
            except (AttributeError, com_error) as exc:
                # Les entrées suivantes ne seront pas lues : une entrée SAPGUI
                # vivante pourrait en faire partie, donc l'erreur est GARDÉE
                # (contre-revue indépendante du 2026-10-01).
                found.append((None, exc))
                break
            if not monikers:
                break
            try:
                name = monikers[0].GetDisplayName(pythoncom.CreateBindCtx(0), None)
            except (AttributeError, com_error) as exc:
                # Nom illisible : rien ne dit que ce n'est pas un SAPGUI.
                found.append((None, exc))
                continue
            if not name.endswith("SAPGUI"):
                continue
            try:
                obj = rot.GetObject(monikers[0])
                sapgui = win32com.client.Dispatch(
                    obj.QueryInterface(pythoncom.IID_IDispatch))
                found.append((sapgui.GetScriptingEngine, None))
            except (AttributeError, com_error) as exc:
                found.append((None, exc))
        return found

    def attach_to_open_session(self, connection_index: int = 0, session_index: int = 0):
        """Reprend une session SAP GUI déjà ouverte sur le poste, sans se reconnecter.

        Pratique pour mettre un test au point : on se connecte à la main, on amène SAP sur le bon
        écran, et la suite repart de là. Une connexion est le lien avec un système ; une session est
        une de ses fenêtres SAP. Une connexion peut en porter plusieurs. Le keyword s'attache
        lui-même à SAP Logon, `Connect To Session` est inutile avant. Pour ouvrir une connexion
        neuve, prendre `Open Connection`.

        Arguments :
        - ``connection_index`` : le rang de la connexion, compté à partir de 0 ; la première par
          défaut. `Get Open Sap Gui Connections` donne le rang de chacune.
        - ``session_index`` : le rang de la session dans cette connexion, compté à partir de 0 ; la
          première par défaut.

        Échoue quand SAP Logon n'est pas lancé, et quand il n'y a ni connexion ni session à ce rang,
        en disant combien sont ouvertes. Avec plusieurs systèmes ouverts sur le poste, le rang 0
        n'est pas forcément le bon : `System Identity Should Be` vérifie sur lequel on se trouve.

        Exemple :
        | `Attach To Open Session`    0    0
        | ${transaction}=    `Get Current Transaction`
        | Should Be Equal    ${transaction}    SESSION_MANAGER
        """
        # les suites générées par l'enregistreur bureau l'appellent en Suite Setup ; Connect To
        # Existing Connection ne peut pas le remplacer, une connexion ouverte par chaîne n'ayant pas
        # de description.
        self.connect_to_session()
        try:
            connections = self.sapapp.Children
            count = connections.Count
        except (AttributeError, com_error) as exc:
            raise RuntimeError(
                "Impossible de lister les connexions SAP GUI (%s) : "
                "SAP Logon est-il ouvert ?" % exc)
        index = int(connection_index)
        if count <= index:
            raise RuntimeError(
                "Aucune connexion SAP GUI ouverte à l'index %d (%d ouverte(s)) : "
                "ouvrez une session et connectez-vous avant le replay." % (index, count))
        sess_index = int(session_index)
        try:
            connection = connections(index)
            if connection.Children.Count <= sess_index:
                raise RuntimeError(
                    "La connexion %d n'a pas de session à l'index %d : "
                    "terminez le login avant le replay." % (index, sess_index))
            session = connection.Children(sess_index)
        except com_error as exc:
            # connexion/session refermée entre le comptage et l'accès (course)
            raise RuntimeError(
                "La connexion ou la session visée s'est refermée pendant le "
                "rattachement (%s) : relancez le replay avec SAP GUI ouvert." % exc)
        # posées ensemble, une fois la session prise : un rattachement raté ne laisse pas
        # au registre une connexion que `Close Sap Gui Connection` fermerait
        self.connection = connection
        self.session = session

    def open_sap_logon(self, path=None, timeout="30s"):
        """Lance SAP Logon et attend qu'il soit prêt à être piloté.

        SAP Logon est la fenêtre qui liste les systèmes SAP du poste. C'est la première étape d'une
        suite qui démarre d'un poste vide : `Open Connection` ou `Open Connection By String` vient
        juste après, sans `Connect To Session`. Quand SAP Logon est déjà lancé par quelqu'un
        d'autre, `Connect To Session` s'y attache. Appelé deux fois dans la même suite, le keyword
        garde le SAP Logon qu'il a déjà lancé.

        Arguments :
        - ``path`` : le chemin complet de ``saplogon.exe``. Sans lui, la variable d'environnement
          ``SAPLOGON_PATH``, puis les dossiers d'installation habituels. Un chemin qui ne mène à
          aucun fichier est refusé.
        - ``timeout`` : combien de temps attendre au plus que SAP Logon réponde, 30 secondes par
          défaut. `Set Default Timeout` ne change pas ce délai.

        Échoue quand ``saplogon.exe`` est introuvable ou quand SAP Logon ne répond pas dans le délai
        ; dans ce second cas, vérifier que le scripting est activé sur le poste (voir `Avant
        d'exécuter les tests`). En fin de suite, `Close Sap Logon` le referme.

        Exemple :
        | `Open Sap Logon`
        | `Connect To Session With Retry`
        | `Open Connection By String`    /H/vhcala4hci/S/3200
        | `Element Should Be Present`    wnd[0]/usr/txtRSYST-BNAME
        """
        exe = self._resolve_saplogon_path(path)
        own = getattr(self, "_saplogon_proc", None)
        if own is not None and own.poll() is None:
            # SAP Logon n'a qu'une instance : un second lancement passe la main
            # à la première et sort aussitôt. Garder SA poignée ferait perdre
            # celle du Logon vivant, que `Close Sap Logon` n'arrêterait plus.
            logger.info("SAP Logon Pad already started by this library (pid %s)." % own.pid)
            self._wait_for_scripting_engine(timeout)
            return
        logger.info("Launching SAP Logon Pad: %s" % exe)
        # Processus enfant ordinaire (Windows ne le tue pas avec le parent) ;
        # close_fds évite seulement d'hériter nos descripteurs. `Close Sap
        # Logon` en teardown reste la voie nominale pour l'arrêter.
        self._saplogon_proc = subprocess.Popen([exe], close_fds=True)
        self._wait_for_scripting_engine(timeout)

    def close_sap_logon(self):
        """Referme le SAP Logon lancé par `Open Sap Logon`, avec toutes les connexions ouvertes dedans.

        Sa place est dans le teardown de la suite, à côté d'`Open Sap Logon` dans le setup. Un SAP
        Logon déjà ouvert avant le test, ou lancé par un autre programme, n'est jamais touché : le
        keyword ne fait alors rien et passe. Pour fermer seulement la connexion du test, prendre
        `Close Sap Gui Connection` ; pour les sessions ouvertes sous un nom, `Close All Sap
        Sessions`.

        Les noms donnés par `Open Sap Session` aux sessions disparues redeviennent libres.

        Le keyword n'échoue pas quand SAP Logon met plus de cinq secondes à s'arrêter : il écrit un
        avertissement dans le journal. `Sap Gui Should Have No Open Connection` prouve qu'il ne
        reste rien d'ouvert.

        Exemple :
        | `Close Sap Logon`
        | `Sap Gui Should Have No Open Connection`    vhcala4hci
        """
        proc = getattr(self, "_saplogon_proc", None)
        if proc is not None and proc.poll() is None:
            logger.info("Terminating SAP Logon Pad (pid %s)." % proc.pid)
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                logger.warn("SAP Logon Pad (pid %s) did not exit within 5s of terminate()."
                           % proc.pid)
            # Ses sessions sont mortes avec lui : un alias resté « lié »
            # redeviendrait l'actif à la prochaine fermeture d'un autre alias.
            # Celle qui vit dans un Logon étranger, même occupée, est gardée.
            self._forget_dead_sap_sessions(own_logon_stopped=True)
        elif proc is not None:
            # Déjà sorti : arrêté sans ce keyword (ses sessions sont mortes), ou
            # sorti aussitôt en passant la main à un Logon étranger, qui
            # porte alors des sessions VIVANTES. Seule leur réponse tranche.
            self._forget_dead_sap_sessions()
        self._saplogon_proc = None
        # Un moteur mort avec ce Logon ferait réutiliser un proxy COM sans
        # serveur à la prochaine ouverture ; celui d'un Logon étranger reste bon.
        if proc is not None and not _engine_is_alive(self.sapapp):
            self.sapapp = -1

    def connect_to_session_with_retry(self, retries: int = 3, retry_interval="2s",
                                      explicit_wait=_PAUSE_NOT_GIVEN):
        """S'attache à SAP Logon en plusieurs essais, le temps qu'il finisse de démarrer.

        C'est `Connect To Session` pour un SAP Logon qu'un autre programme vient de lancer : un
        script du poste, un outil d'intégration. Après `Open Sap Logon`, qui attend déjà que SAP
        Logon réponde, il n'apporte rien de plus.

        Arguments :
        - ``retries`` : le nombre d'essais, 3 par défaut.
        - ``retry_interval`` : le temps entre deux essais, 2 secondes par défaut.
        - ``explicit_wait`` : une pause fixe après chaque action, comme dans `Connect To Session`.
          Sans cet argument, la pause en cours reste.

        Échoue quand le dernier essai échoue, avec la cause : le plus souvent, SAP Logon n'est pas
        lancé. Le keyword n'ouvre aucune connexion : `Open Connection` ou `Open Connection By
        String` vient ensuite.

        Exemple :
        | `Open Sap Logon`
        | `Connect To Session With Retry`    retries=5    retry_interval=1s
        | `Open Connection By String`    /H/vhcala4hci/S/3200
        | ${screen}=    `Get Current Screen`
        | Should Be Equal    ${screen}[program]    SAPMSYST
        """
        attempts = int(retries)

        def log_failure(attempt, err):  # Warning/ValueError tant que le Logon démarre
            logger.info("connect_to_session attempt %s/%s failed: %s"
                        % (attempt, attempts, err))

        try:
            with self._probing_without_screenshots():
                retry_call(lambda: self.connect_to_session(explicit_wait),
                           attempts=attempts, interval=timestr_to_secs(retry_interval),
                           on_error=log_failure)
        except Exception as last_error:
            self.take_screenshot()
            raise AssertionError(
                "Could not connect to a SAP session after %s attempts. Last error: %s"
                % (attempts, last_error)
            )

    def open_connection_by_string(self, connection_string, explicit_wait="0"):
        """Ouvre une connexion à un système SAP par l'adresse de son serveur, sans entrée dans SAP
        Logon.

        C'est la voie d'un poste neuf ou d'une machine d'intégration, où rien n'est enregistré.
        Quand le système a son entrée dans SAP Logon, `Open Connection` l'ouvre par son nom. Au
        retour, l'écran de logon est affiché et personne n'est connecté : `Log In To Sap` prend la
        suite.

        Arguments :
        - ``connection_string`` : l'adresse, sous la forme ``/H/my-sap-host/S/3200``. Le port est
          ``32`` suivi du numéro d'instance, un nombre à deux chiffres que donne l'administrateur
          SAP : ``3200`` pour l'instance ``00``.
        - ``explicit_wait`` : une seule pause, une fois la connexion ouverte ; aucune par défaut.
          Elle s'écrit comme un délai (``2s``) et ne ralentit pas les actions suivantes.

        SAP Logon doit être lancé et la bibliothèque attachée (`Open Sap Logon` ou `Connect To
        Session`), sinon le keyword échoue. Il échoue aussi quand le serveur ne répond pas à cette
        adresse, et quand la première session n'est pas apparue au bout du délai par défaut (voir
        `Attendre SAP`). Un mot de passe de routeur écrit dans l'adresse est masqué dans les
        messages d'échec.

        Exemple :
        | `Open Sap Logon`
        | `Open Connection By String`    /H/vhcala4hci/S/3200
        | ${screen}=    `Get Current Screen`
        | Should Be Equal    ${screen}[program]    SAPMSYST
        """
        if not hasattr(self.sapapp, "OpenConnectionByConnectionString"):
            self.take_screenshot()
            raise Warning("Not connected to the scripting engine; call `Connect To "
                          "Session` / `Open Sap Logon` first.")
        label = mask_router_password(connection_string)
        try:
            self.connection = self.sapapp.OpenConnectionByConnectionString(
                connection_string, True)
        except Exception as err:
            self.take_screenshot()
            raise ValueError("Cannot open connection '%s': %s" % (
                label, server_refusal(err) or mask_router_password(err))) from None

        self._wait_for_first_session(label)
        time.sleep(timestr_to_secs(explicit_wait))

    # -- helpers (méthodes internes) ------------------------------------------

    def _engine_connections(self):
        """Les connexions du moteur de scripting (collection COM), ou un
        ``Warning`` si `Connect To Session` n'a pas été appelé."""
        try:
            return self.sapapp.Children
        except (AttributeError, com_error):
            self.take_screenshot()
            raise Warning("Not connected to the scripting engine; call `Connect To "
                          "Session` / `Open Sap Logon` first.") from None

    def _bind_first_session(self, label):
        """Pose la première session de la connexion courante, ou échoue en
        disant que la connexion n'en a aucune (login pas encore terminé)."""
        try:
            if self.connection.Children.Count > 0:
                self.session = self.connection.Children(0)
                return
        except com_error:
            pass
        self.take_screenshot()
        raise ValueError("La connexion '%s' n'a aucune session ouverte." % label)

    def _wait_for_first_session(self, label):
        """Attend (jusqu'à ``default_timeout``) que la connexion qui vient
        d'être ouverte porte une session, puis la pose. La session est créée
        de façon asynchrone : COM peut refuser l'accès pendant l'amorçage."""
        def session_ready():
            try:
                if self.connection.Children.Count > 0:
                    self.session = self.connection.Children(0)
                    return True
            except Exception:
                pass    # connexion en cours d'amorçage : on re-sonde
            return False

        # self.default_timeout est déjà en secondes (converti une fois dans
        # SapEccLibrary.__init__).
        if poll_until(session_ready, self.default_timeout, step=0.5):
            return
        self.take_screenshot()
        raise AssertionError(
            "Connection '%s' opened but no session appeared within %s. Is the SAP "
            "system reachable and accepting dialog logons?"
            % (label, self.default_timeout))


    def _resolve_saplogon_path(self, path):
        if path:
            # Un repli lancerait un autre SAP Logon que celui demandé, sans le dire.
            if os.path.isfile(path):
                return path
            raise ValueError(
                "Could not locate saplogon.exe at the given path: '%s'. Correct `path=`, or leave it "
                "out to use SAPLOGON_PATH, then the usual installation folders." % path)
        candidates = []
        env_path = os.environ.get("SAPLOGON_PATH")
        if env_path:
            candidates.append(env_path)
        candidates.extend(_DEFAULT_SAPLOGON_PATHS)
        for candidate in candidates:
            if candidate and os.path.isfile(candidate):
                return candidate
        raise ValueError(
            "Could not locate saplogon.exe. Pass `path=` or set SAPLOGON_PATH. "
            "Tried: %s" % ", ".join(c for c in candidates if c)
        )

    def _wait_for_scripting_engine(self, timeout):
        """Interroge `Connect To Session` jusqu'à ce que le moteur réponde ou que le délai expire.

        Les tentatives PRÉMATURÉES sont attendues pendant le démarrage du
        Logon Pad : elles sondent sans capture d'écran (l'ancienne voie en
        prenait une à chaque tentative, soit 9 captures par démarrage réussi,
        relevé le 2026-09-28), et une seule capture est prise si l'attente
        échoue vraiment."""
        try:
            with self._probing_without_screenshots():
                retry_until(lambda: self.connect_to_session(),
                            timestr_to_secs(timeout), step=0.5)
        except Exception as last_error:
            self.take_screenshot()
            raise AssertionError(
                "SAP scripting engine did not become available within %s. Last error: %s"
                % (timeout, last_error)
            )

    @contextlib.contextmanager
    def _probing_without_screenshots(self):
        """Coupe la capture d'écran « sur erreur » le temps d'une SONDE dont
        les échecs sont attendus, puis rétablit le réglage de l'utilisateur."""
        previous = getattr(self, "take_screenshots", False)
        self.take_screenshots = False
        try:
            yield
        finally:
            self.take_screenshots = previous
