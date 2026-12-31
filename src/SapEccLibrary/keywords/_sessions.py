"""Registre de sessions SAP GUI nommées : multi-session par alias, en sécurité.

L'API SAP GUI Scripting est nativement multi-session : un moteur de scripting
(``sapapp``) porte N connexions (systèmes/utilisateurs différents), chacune
jusqu'à 6 sessions/fenêtres (limite serveur ``rdisp/max_alt_modes``). La
bibliothèque n'en exposait qu'UNE (``self.session``). Ce mixin ajoute un
*registre par alias*, le pattern `Open Api Session` du canal API, et
`New Context`/`Switch` de la bibliothèque Browser::

    Open Sap Session      erp_qa    connection_string=/H/hosta/S/3200
    Create Gui Session    verif                 # 2e fenêtre, même connexion, sans re-login
    Switch Sap Session    erp_qa
    ...
    Close All Sap Sessions                      # Suite Teardown

Les deux cas « deux sessions live » sont couverts :

* *même connexion* (poser un verrou dans l'une, vérifier dans l'autre) :
  `Create Gui Session`, l'équivalent scripté de ``/o``, AUCUN nouveau login,
  donc jamais de popup multi-logon ;
* *deux systèmes/utilisateurs* : `Open Sap Session` avec sa propre chaîne de
  connexion et, optionnellement, ses identifiants.

Rails de sûreté (le « en sécurité » du multi-session) :

* *Affinité de thread (COM STA)* : les objets SAP GUI appartiennent au thread
  qui les a créés. Le registre mémorise ce thread ; un accès depuis un autre
  thread initialise COM défensivement (marshaling, le mode dont dépendent les
  state providers rf-mcp), et ``SAPFX_STRICT_COM_THREAD=1`` transforme ce cas
  en erreur actionnable. Le multi-session est un *multiplexage* (une session
  active à la fois, bascule explicite), jamais du parallélisme de threads.
* *Identifiants* : ``password`` accepte le type ``Secret`` de Robot
  Framework 7.4 et n'est jamais journalisé.
* *Teardown isolé* : `Close Sap Session` ne ferme QUE la session visée ; les
  autres alias et le Logon Pad partagé restent debout. La connexion n'est
  fermée que si plus aucun alias ne la référence.
"""
from typing import TYPE_CHECKING, Any

from robot.api import logger
from robot.api.types import Secret
from robot.utils import timestr_to_secs

from sapfx_common.com_safety import is_dead_server_error, is_wrong_thread_error
from sapfx_common.polling import poll_until

from ._multiple_logon_dialog import OtherLogons


# Le temps que met une session fermée à dire qu'elle n'existe plus.
_CLOSED_SECONDS = 3


class SessionKeywords:
    """Mixin ajouté à :class:`SapEccLibrary` (registre multi-session par alias)."""

    if TYPE_CHECKING:
        # Contrat attendu du composite (SapEccLibrary) : le registre d'alias vit
        # à côté des propriétés ``session``/``connection`` dans SapEccLibrary.py,
        # les keywords d'amorçage viennent de ConnectionKeywords.
        # Déclaré ici pour mypy seulement (mixin en duck-typing, convention du dépôt).
        _DEFAULT_ALIAS: str
        default_timeout: float
        session: Any
        connection: Any
        def _session_registry(self) -> dict: ...
        def _active_alias(self) -> str: ...
        def _set_active_alias(self, alias: str) -> None: ...
        def open_connection_by_string(self, connection_string: str) -> None: ...
        def open_connection(self, connection_name: str) -> None: ...
        def log_in_to_sap(self, *args: Any, **kwargs: Any) -> None: ...

    def open_sap_session(self, alias, connection_string=None, connection_name=None,
                         user=None, password: "str | Secret | None" = None,
                         client=None, language=None, other_logons: OtherLogons = "keep"):
        """Ouvre une nouvelle connexion à un système SAP, lui donne un nom et en fait la session
        active.

        À prendre quand un test travaille dans plusieurs sessions : deux systèmes, ou deux
        utilisateurs. Le nom sert ensuite à passer de l'une à l'autre avec `Switch Sap Session`.
        Pour une seule connexion, `Open Connection` et `Log In To Sap` suffisent. Pour une deuxième
        fenêtre du même utilisateur, `Create Gui Session` évite une nouvelle connexion.

        Arguments :
        - ``alias`` : le nom à donner à la session, libre, ``acheteur`` par exemple. Refusé s'il
          désigne déjà une session ouverte.
        - ``connection_string`` : l'adresse du serveur, comme dans `Open Connection By String`.
        - ``connection_name`` : le nom de l'entrée dans SAP Logon, comme dans `Open Connection`.
          Donner l'un des deux, jamais les deux.
        - ``user``, ``password``, ``client``, ``language`` : de quoi se connecter, comme dans `Log
          In To Sap`. Sans ``user``, l'écran de logon reste affiché.
        - ``other_logons`` : si l'utilisateur est déjà connecté ailleurs, ``keep``, par défaut,
          garde ses autres connexions ; ``end`` les termine, et leurs saisies non enregistrées sont
          perdues.

        Rend le nom de la session. SAP Logon doit être lancé et la bibliothèque attachée (`Open Sap
        Logon` ou `Connect To Session`, une fois par suite). Échoue comme `Open Connection`, `Open
        Connection By String` et `Log In To Sap` : la connexion ouverte est alors refermée, et la
        session d'avant redevient active.

        Exemple :
        | `Open Sap Logon`
        | `Open Sap Session`    erp    connection_string=/H/vhcala4hci/S/3200
        | ...    user=DEVELOPER    password=${SAP_PASSWORD}    client=001    other_logons=keep
        | ${transaction}=    `Get Current Transaction`
        | Should Be Equal    ${transaction}    SESSION_MANAGER
        """
        alias = self._validate_session_alias(alias)
        registry = self._session_registry()
        self._require_free_alias(alias)
        if bool(connection_string) == bool(connection_name):
            raise ValueError(
                "Provide exactly one of connection_string= (/H/host/S/32NN) or "
                "connection_name= (a SAP Logon entry description).")
        previous = self._active_alias()
        self._set_active_alias(alias)
        try:
            if connection_string:
                self.open_connection_by_string(connection_string)
            else:
                self.open_connection(connection_name)
            if user is not None:
                self.log_in_to_sap(user, password, client, language, other_logons)
        except Exception:
            # rollback : jamais d'alias fantôme, de bascule silencieuse, ni de
            # fenêtre orpheline que plus aucun alias n'atteint.
            self._close_unreachable_connection(registry.pop(alias, None))
            self._set_active_alias(previous)
            raise
        logger.info("SAP session '%s' opened and active." % alias)
        return alias

    def create_gui_session(self, alias, timeout=None):
        """Ouvre une deuxième fenêtre SAP sur la connexion active, sans se reconnecter.

        Même système, même utilisateur, une autre transaction : de quoi enregistrer une donnée dans
        une fenêtre et la vérifier dans l'autre. Un utilisateur fait de même en tapant ``/oSE16``
        dans le champ de commande. La nouvelle fenêtre devient la session active ; `Switch Sap
        Session` revient à la première. Pour un autre utilisateur ou un autre système, prendre `Open
        Sap Session`.

        Arguments :
        - ``alias`` : le nom à donner à la nouvelle session, libre. Refusé s'il désigne déjà une
          session ouverte.
        - ``timeout`` : combien de temps attendre la fenêtre au plus ; sans lui, le délai par défaut
          (voir `Attendre SAP`).

        Rend le nom de la session. La session de départ garde le sien ; ouverte sans nom, elle
        s'appelle ``default``.

        Échoue quand aucune session n'est ouverte. Échoue aussi quand la fenêtre n'apparaît pas à
        temps : SAP limite le nombre de fenêtres par connexion (paramètre serveur
        ``rdisp/max_alt_modes``, six au plus). Fermer celles qui ne servent plus avec `Close Sap
        Session`.

        Exemple :
        | `Create Gui Session`    second
        | ${sessions}=    `List Sap Sessions`
        | Should Be Equal    ${sessions}[-1][alias]    second
        | Should Be True    ${sessions}[-1][active]
        """
        alias = self._validate_session_alias(alias)
        registry = self._session_registry()
        active = registry.get(self._active_alias())
        if self._slot_bound(active) and self._session_is_lost(active):
            raise AssertionError(
                "The active SAP session '%s' no longer exists, nothing to branch from: "
                "reopen it first (Open Sap Session, after Open Sap Logon and Connect To "
                "Session if SAP Logon was closed)." % self._active_alias())
        self._require_free_alias(alias)
        connection = self.connection
        base_session = self.session
        if self._is_unbound(connection) or self._is_unbound(base_session):
            raise AssertionError(
                "No active SAP connection/session to branch from: open one "
                "first (Open Connection / Open Sap Session).")
        before = int(connection.Children.Count)
        base_session.createSession()
        budget = timestr_to_secs(timeout) if timeout is not None else self.default_timeout

        def new_session():
            try:
                count = int(connection.Children.Count)
                if count > before:
                    return connection.Children(count - 1)
            except Exception:
                pass    # fenêtre en cours de création : Children peut être transitoirement illisible
            return None

        created = poll_until(new_session, budget, step=0.5)
        if not created:
            raise AssertionError(
                "createSession() produced no new session within %ss: the "
                "per-connection session limit may be reached (server parameter "
                "rdisp/max_alt_modes, 6 max), or the server refuses new modes."
                % budget)
        registry[alias] = {"connection": connection}
        self._set_active_alias(alias)
        self.session = created       # via le setter : binde aussi le thread COM propriétaire
        logger.info("SAP session '%s' created on the active connection." % alias)
        return alias

    def switch_sap_session(self, alias):
        """Passe d'une session SAP à une autre : les keywords suivants agissent dans celle qu'on nomme.

        Une seule session est active à la fois. Tant qu'on n'en change pas, chaque saisie, chaque
        clic et chaque lecture vont dans la même fenêtre. `List Sap Sessions` montre les sessions
        ouvertes et où en est chacune, `Get Active Sap Session` dit laquelle est active.

        Arguments :
        - ``alias`` : le nom donné par `Open Sap Session` ou `Create Gui Session`. Une session
          ouverte sans nom, par `Open Connection` par exemple, s'appelle ``default``.

        Rend ce même nom. Échoue quand il ne désigne aucune session, en donnant ceux qui existent.

        Exemple :
        | `Switch Sap Session`    erp
        | `Run Transaction`    SE16
        | `Switch Sap Session`    second
        | ${transaction}=    `Get Current Transaction`
        | Should Be Equal    ${transaction}    SESSION_MANAGER
        """
        alias = self._validate_session_alias(alias)
        registry = self._session_registry()
        if not self._slot_bound(registry.get(alias)):
            known = sorted(a for a in registry if self._slot_bound(registry[a]))
            raise ValueError(
                "Unknown SAP session alias '%s'. Connected aliases: %s. Open "
                "one with Open Sap Session / Create Gui Session."
                % (alias, ", ".join(known) or "<none>"))
        self._set_active_alias(alias)
        logger.info("Active SAP session: '%s'." % alias)
        return alias

    def get_active_sap_session(self):
        """Donne le nom de la session SAP dans laquelle les keywords agissent en ce moment.

        Utile avant un changement de session, pour y revenir ensuite avec `Switch Sap Session`, ou
        pour vérifier au début d'un keyword partagé qu'on est au bon endroit. Pour connaître aussi
        l'utilisateur et la transaction de chaque session, prendre `List Sap Sessions`.

        Rend un texte : le nom donné par `Open Sap Session` ou `Create Gui Session`, ``default``
        pour une session ouverte sans nom, et un texte vide quand aucune session n'est ouverte.

        Un nom ne prouve pas que la session répond encore : `Get System Identity` lit le système et
        l'utilisateur à l'écran.

        Exemple :
        | ${alias}=    `Get Active Sap Session`
        | Should Be Equal    ${alias}    erp
        """
        alias = self._active_alias()
        return alias if self._slot_bound(self._session_registry().get(alias)) else ""

    def list_sap_sessions(self):
        """Liste les sessions SAP ouvertes par la suite, avec l'utilisateur et la transaction de
        chacune.

        À prendre pour comprendre où en est un test à plusieurs sessions, ou vérifier qu'une session
        répond encore. Seules les sessions de la suite y figurent ; pour toutes celles du poste,
        prendre `Get Open Sap Gui Connections`.

        Rend une liste de dictionnaires, triée par nom :
        - ``alias`` : le nom de la session ;
        - ``active`` : vrai pour celle où les keywords agissent ;
        - ``connected`` : faux quand la session n'existe plus ;
        - ``system``, ``client``, ``user``, ``transaction`` : où elle se trouve. Ces quatre clés
          manquent quand la session n'est pas connectée ou ne se laisse pas lire à cet instant.

        Une session ouverte sans nom s'appelle ``default``. La liste est vide quand aucune session
        n'est ouverte ; le keyword n'échoue pas.

        Exemple :
        | ${sessions}=    `List Sap Sessions`
        | Should Be Equal    ${sessions}[-1][alias]    erp
        | Should Be Equal    ${sessions}[-1][user]    DEVELOPER
        """
        entries = []
        for alias, slot in sorted(self._session_registry().items()):
            if not self._slot_bound(slot):      # la place de ``default``, sans session
                continue
            entry = {"alias": alias, "active": alias == self._active_alias(), "connected": True}
            try:
                info = slot["session"].Info
                entry["system"] = str(info.SystemName)
                entry["client"] = str(info.Client)
                entry["user"] = str(info.User)
                entry["transaction"] = str(info.Transaction)
            except Exception as exc:
                # Serveur disparu : la session n'est plus connectée (relu : la
                # première panne après l'arrêt ne le dit pas encore). Toute
                # autre panne (Info partiel, occupé) : best-effort.
                if is_dead_server_error(exc) or self._session_is_lost(slot):
                    entry["connected"] = False
                    for key in ("system", "client", "user", "transaction"):
                        entry.pop(key, None)
            entries.append(entry)
        return entries

    def close_sap_session(self, alias=None):
        """Ferme une session SAP et garde les autres ouvertes.

        Pour finir avec une fenêtre ouverte par `Create Gui Session` ou `Open Sap Session` pendant
        que le test continue ailleurs. En fin de suite, `Close All Sap Sessions` les ferme toutes
        d'un coup. Pour fermer une connexion avec toutes ses fenêtres et prouver qu'elle a disparu,
        prendre `Close Sap Gui Connection`.

        Arguments :
        - ``alias`` : le nom de la session à fermer ; sans lui, la session active.

        Rend vrai quand la fenêtre est fermée, faux quand SAP GUI a refusé. Un faux ne fait pas
        échouer le test : un avertissement du journal en donne la raison, et la session garde son
        nom, pour qu'on puisse y revenir et recommencer.

        Quand la session fermée était l'active, une autre prend sa place, la première par ordre
        alphabétique : nommer la suivante avec `Switch Sap Session` évite les surprises. Échoue
        quand le nom ne désigne aucune session ouverte.

        Exemple :
        | `Close Sap Session`    second
        | ${alias}=    `Get Active Sap Session`
        | Should Be Equal    ${alias}    erp
        """
        registry = self._session_registry()
        alias = self._validate_session_alias(alias) if alias else self._active_alias()
        if not self._slot_bound(registry.get(alias)):
            known = sorted(a for a in registry if self._slot_bound(registry[a]))
            raise ValueError(
                "Unknown or unbound SAP session alias '%s'. Connected aliases: "
                "%s." % (alias, ", ".join(known) or "<none>"))
        if not self._close_window(registry[alias], alias):
            return False
        del registry[alias]
        if alias == self._active_alias():
            self._activate_a_remaining_session()
        return True

    def close_all_sap_sessions(self):
        """Ferme toutes les sessions SAP ouvertes par la suite, y compris celle ouverte sans nom.

        Fait pour le teardown d'une suite à plusieurs sessions. Chaque session est fermée à part :
        une qui ne répond plus n'empêche pas de fermer les autres. SAP Logon reste ouvert, `Close
        Sap Logon` le ferme. Les connexions ouvertes à la main ou par un autre programme ne sont pas
        touchées.

        Rend la liste des noms réellement fermés. Le keyword n'échoue pas : une session qu'il n'a
        pas pu fermer manque dans la liste et garde son nom, et un avertissement du journal en donne
        la raison. `Sap Gui Should Have No Open Connection`, appelé juste après, prouve que rien
        n'est resté ouvert.

        Exemple :
        | ${closed}=    `Close All Sap Sessions`
        | List Should Contain Value    ${closed}    erp
        | `Sap Gui Should Have No Open Connection`    vhcala4hci
        """
        registry = self._session_registry()
        closed = []
        for alias in sorted(registry):
            if not self._slot_bound(registry[alias]):
                del registry[alias]
            elif self._close_window(registry[alias], alias, all_closing=True):
                del registry[alias]
                closed.append(alias)
        self._activate_a_remaining_session()
        return closed

    # -- helpers (méthodes internes) ------------------------------------------

    def _activate_a_remaining_session(self):
        registry = self._session_registry()
        remaining = sorted(a for a in registry if self._slot_bound(registry[a]))
        self._set_active_alias(remaining[0] if remaining else self._DEFAULT_ALIAS)

    def _close_window(self, slot, alias, all_closing=False):
        """Ferme la fenêtre de ``slot`` et dit si elle n'existe plus. À défaut de la
        fenêtre, la connexion est fermée, sauf quand un autre alias s'en sert encore
        et doit survivre (``all_closing`` : tous partent). Un échec avertit."""
        session, connection = slot.get("session"), slot.get("connection")
        try:
            connection.CloseSession(session.Id)
            return True
        except Exception as err:    # noqa: BLE001 (jugée ci-dessous)
            cause = str(err)
        shared = any(other is not slot and other.get("connection") is connection
                     for other in self._session_registry().values())
        if all_closing or not shared:
            try:
                connection.CloseConnection()
                return True
            except Exception as err:    # noqa: BLE001 (jugée ci-dessous)
                cause += " / %s" % err
        # Une session à peine fermée rend d'abord une panne quelconque, puis seulement la preuve.
        if poll_until(lambda: self._session_is_lost(slot), _CLOSED_SECONDS, self.poll_interval):
            return True
        logger.warn("Could not close SAP session '%s', its window is still open and keeps its "
                    "name: %s" % (alias, cause))
        return False

    @staticmethod
    def _validate_session_alias(alias):
        alias = str(alias).strip()
        if not alias:
            raise ValueError("SAP session alias must be a non-empty string.")
        return alias

    @staticmethod
    def _is_unbound(value):
        """Vrai pour les sentinelles « pas de session » (``-1`` upstream, None)."""
        return value is None or isinstance(value, int)

    @classmethod
    def _slot_bound(cls, slot):
        return bool(slot) and not cls._is_unbound(slot.get("session"))

    @staticmethod
    def _session_server_is_gone(session):
        """Vrai si la lecture de ``session`` prouve que son SAP Logon a disparu.
        Lue DEUX fois : mesuré le 2026-12-23 sur a4h, le premier appel après
        l'arrêt peut rendre « échec de l'appel de procédure distante », qui ne
        le prouve pas, et le suivant « serveur RPC non disponible »."""
        for _ in range(2):
            try:
                str(session.Id)
            except Exception as exc:    # noqa: BLE001 (occupée, autre thread : pas une preuve)
                if is_dead_server_error(exc):
                    return True
            else:
                return False
        return False

    def _close_unreachable_connection(self, slot):
        """Ferme la connexion de ``slot``, déjà hors du registre : laissée ouverte,
        elle restait dans SAP Logon et faisait rougir la suite suivante."""
        connection = (slot or {}).get("connection")
        if self._is_unbound(connection):
            return
        try:
            connection.CloseConnection()
        except Exception as exc:    # noqa: BLE001 (l'échec d'origine prime)
            logger.warn("Could not close the connection of the failed session: %s" % exc)

    def _session_is_lost(self, slot, lost_without_engine=False):
        """Vrai si la session de ``slot`` n'existe plus, PREUVE à l'appui : son
        SAP Logon a disparu, ou le moteur de scripting ne trouve plus son id
        (fermée par ``/nex``, ou lue depuis un autre thread, deux pannes de la
        même forme). Une session occupée ou illisible n'est pas perdue.
        ``lost_without_engine`` : notre Logon vient d'être arrêté et plus aucun
        moteur ne répond, rien ne peut donc vivre encore."""
        session, session_id = slot["session"], slot.get("session_id")
        if self._session_server_is_gone(session):
            return True
        try:
            str(session.Id)
            return False
        except Exception as exc:    # noqa: BLE001 (jugée ci-dessous)
            if not is_wrong_thread_error(exc) or not session_id:
                return False
        try:
            engine = self._acquire_scripting_engine()
        except Exception:    # noqa: BLE001 (aucun moteur ne répond)
            return lost_without_engine
        try:
            return engine.FindById(session_id, False) is None
        except Exception as exc:    # noqa: BLE001
            return is_dead_server_error(exc)

    def _require_free_alias(self, alias):
        """Échoue si ``alias`` porte une session ; un alias dont la session
        n'existe plus est libre (il restait pris jusqu'à `Close Sap Logon`)."""
        registry = self._session_registry()
        slot = registry.get(alias)
        if not self._slot_bound(slot):
            return
        if not self._session_is_lost(slot):
            raise ValueError(
                "SAP session alias '%s' is already connected. Close it first "
                "(Close Sap Session) or pick another alias." % alias)
        del registry[alias]
        logger.info("SAP session alias '%s' was dead (its session no longer exists): reused." % alias)

    def _forget_dead_sap_sessions(self, own_logon_stopped=False):
        """Retire du registre les alias dont la session n'existe plus, et eux
        seulement : une session vivante, occupée ou illisible est gardée.
        ``own_logon_stopped`` : notre Logon vient d'être arrêté. Si l'alias
        actif en faisait partie, une session encore liée prend sa place, sinon
        ``default``. Rend les alias retirés."""
        registry = self._session_registry()
        dead = [alias for alias in sorted(registry) if self._slot_bound(registry[alias])
                and self._session_is_lost(registry[alias], own_logon_stopped)]
        for alias in dead:
            del registry[alias]
        if dead:
            logger.info("SAP sessions that no longer exist, forgotten: %s." % ", ".join(dead))
        if self._active_alias() in dead:
            remaining = sorted(a for a in registry if self._slot_bound(registry[a]))
            self._set_active_alias(remaining[0] if remaining else self._DEFAULT_ALIAS)
        return dead
