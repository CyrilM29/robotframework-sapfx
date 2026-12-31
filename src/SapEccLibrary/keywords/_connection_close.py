"""Fermer VRAIMENT une connexion SAP GUI, sans passer par l'OK-code.

Né de la bascule d'un banc d'essai vers un autre hôte (2026-12-26). Un teardown
qui envoie ``/nex`` et tait l'échec ne ferme pas toujours : un écran qui ignore cet
OK-code, un dialogue qui l'arrête ou une session terminée côté serveur laissaient
la connexion ouverte, et la suite suivante échouait à l'ouverture.

``GuiConnection.CloseConnection`` n'a pas besoin de l'écran. Mesuré le 2026-12-26
sur S/4HANA 1909 (SAP GUI 8.00) : fermée aussitôt côté client, quel que soit
l'écran ou le nombre de modes ; côté serveur, la session et ses verrous ont
disparu en moins d'une demi-seconde. Comme ``/nex``, elle perd une saisie non
enregistrée, sans la demander.
"""
from typing import TYPE_CHECKING, Any, Optional

from pythoncom import com_error
from robot.api import logger
from robot.utils import timestr_to_secs

from sapfx_common.com_safety import is_dead_server_error, is_disconnected_error
from sapfx_common.polling import poll_until
from sapfx_common.sap_logon_entries import mask_router_password


#: Le temps laissé aux sessions fermées pour se dire déconnectées (0,3 s mesurées).
_FORGET_SECONDS = 3.0


def _is_gone(error: Exception) -> bool:
    """Vrai si l'erreur PROUVE que l'objet COM n'existe plus. Un SAP GUI occupé ou
    une panne passagère ne prouve rien."""
    return is_disconnected_error(error) or is_dead_server_error(error)


def _open_sessions(connection: Any) -> Optional[int]:
    """Le nombre de sessions de la connexion, ``None`` s'il est ILLISIBLE : un état
    inconnu n'est jamais pris pour une fermeture. Mesuré : l'objet d'une connexion
    fermée répond encore ; son id retombe à ``/app/``, sauf quand le serveur avait
    déjà terminé la session, où il garde ``/app/con[0]``. Le nombre de sessions, lui,
    tombe à zéro dans les deux cas."""
    try:
        return int(connection.Children.Count)
    except (AttributeError, com_error) as exc:
        return 0 if _is_gone(exc) else None


def _state(count: Optional[int]) -> str:
    return "état illisible" if count is None else "%d session(s)" % count


def _record(connection: Any) -> dict[str, Any]:
    return {"description": str(getattr(connection, "Description", "") or "").strip(),
            "connection_string": mask_router_password(getattr(connection, "ConnectionString", "") or "").strip(),
            "sessions": int(connection.Children.Count)}


def _is_named(record: dict[str, Any], wanted: str) -> bool:
    return wanted in (record["description"].casefold(), record["connection_string"].casefold())


def _label(record: dict[str, Any]) -> str:
    return record["description"] or record["connection_string"] or "connexion sans nom"


class ConnectionCloseKeywords:
    """Mixin ajouté à :class:`SapEccLibrary` : fermer une connexion SAP GUI."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement.
        session: Any
        poll_interval: float
        def _scripting_engine_candidates(self) -> list: ...
        def _forget_dead_sap_sessions(self, own_logon_stopped: bool = False) -> list: ...
        def _is_unbound(self, value: Any) -> bool: ...
        def _active_alias(self) -> str: ...
        def _active_slot(self) -> dict: ...
        def _session_registry(self) -> dict: ...
        def _session_is_lost(self, slot: Any, lost_without_engine: bool = False) -> bool: ...
        def _slot_bound(self, slot: Any) -> bool: ...
        def get_open_sap_gui_connections(self) -> list: ...

    def _connections_named(self, text: str) -> list:
        """Les connexions ouvertes (objets COM) dont la description ou la chaîne EST
        ``text``. Un fragment ne suffit pas : ``/S/320`` désignerait à la fois
        ``/S/3200`` et ``/S/3201``, donc la connexion d'un autre système."""
        wanted = mask_router_password(text).strip().casefold()
        found: list = []

        def read() -> bool:
            """Chaque connexion est relue sur l'OBJET repris : une autre qui se ferme
            entre-temps décale les rangs, et le rang désignerait sa voisine."""
            found.clear()
            records = self.get_open_sap_gui_connections()
            engines = [engine for engine, _error in self._scripting_engine_candidates()]
            try:
                for record in filter(lambda one: _is_named(one, wanted), records):
                    taken = engines[record["engine"]].Children.ElementAt(record["index"])
                    if not _is_named(_record(taken), wanted):
                        return False
                    found.append(taken)
            except (AttributeError, IndexError, com_error):
                return False
            if not found and records:
                logger.warn("Aucune connexion n'est exactement %r, rien n'est fermé ; ouvertes : %s."
                            % (text, ", ".join(sorted(set(map(_label, records))))))
            return True

        if not poll_until(read, _FORGET_SECONDS, self.poll_interval):
            raise AssertionError("Les connexions SAP GUI du poste changent pendant leur lecture : "
                                 "rien n'est fermé. Refaire l'appel.")
        return found

    def _active_connection(self) -> list:
        """La connexion de la session active, liste vide s'il n'y en a pas ou si
        elle a disparu. Prise à la SESSION, jamais cherchée par son id : deux SAP
        Logon ont chacun leur ``/app/con[0]``. Une session qui ne répond pas sans
        prouver sa disparition fait échouer : rendre une liste vide dirait « rien à
        fermer » d'une connexion restée ouverte. Un mode fermé ne dit rien de sa
        connexion, qui peut en porter d'autres : le registre la garde, elle est lue."""
        session = self.session
        if self._is_unbound(session):
            return []
        found: list = []
        errors: list = []

        def read() -> bool:
            try:
                connection = session.Parent
            except (AttributeError, com_error) as exc:
                errors.append(exc)
                if not (_is_gone(exc) or self._active_session_is_lost()):
                    return False
                connection = self._active_slot().get("connection")
                if self._is_unbound(connection):
                    return True
            count = _open_sessions(connection)
            found[:] = [connection] if count else []
            return count is not None

        if not poll_until(read, _FORGET_SECONDS, self.poll_interval):
            raise AssertionError(
                "La session active '%s' ne répond pas, et rien ne prouve qu'elle est fermée : "
                "sa connexion est dans un état inconnu%s. La désigner par sa chaîne de connexion, "
                "ou refaire l'appel." % (self._active_alias(),
                                         " (%s)" % errors[-1] if errors else ""))
        return found

    def _active_session_is_lost(self) -> bool:
        slot = self._session_registry().get(self._active_alias())
        return self._slot_bound(slot) and self._session_is_lost(slot)

    def _aliases_of(self, connections: list) -> set:
        """Les alias dont la session appartient à une de ces connexions."""
        ids = {str(connection.Id) for connection in connections}
        found = set()
        for alias, slot in self._session_registry().items():
            if self._slot_bound(slot):
                try:
                    if str(slot["session"].Parent.Id) in ids:
                        found.add(alias)
                except (AttributeError, com_error):
                    continue
        return found

    def _forget_closed_aliases(self, aliases: set) -> bool:
        self._forget_dead_sap_sessions()
        return not aliases & set(self._session_registry())

    def close_sap_gui_connection(self, connection: Optional[str] = None,
                                 timeout: str = "10s") -> list:
        """Ferme une connexion SAP GUI avec toutes ses fenêtres, et vérifie qu'elle a disparu.

        C'est la fin normale d'un test, dans son teardown. Le keyword ne passe pas par l'écran : un
        dialogue resté ouvert ou une session déjà terminée par le serveur ne l'arrêtent pas, alors
        que `Run Transaction` avec ``/nex`` échoue dans ces cas. SAP Logon, lui, reste ouvert :
        `Close Sap Logon` le ferme. Pour fermer une seule fenêtre et garder les autres, prendre
        `Close Sap Session`.

        Arguments :
        - ``connection`` : le nom exact de l'entrée dans SAP Logon, ou l'adresse exacte, sans tenir
          compte des majuscules. Toutes les connexions qui portent ce texte sont fermées, même
          ouvertes à la main ou par un autre programme. Sans lui, seule la connexion du test l'est.
        - ``timeout`` : combien de temps attendre la fermeture au plus, 10 secondes par défaut.

        Rend la liste des connexions fermées, chacune avec ``description``, ``connection_string`` et
        ``sessions``, le nombre de fenêtres qu'elle avait. La liste est vide quand il n'y avait rien
        à fermer, et le keyword passe. Quand aucune connexion ouverte ne porte le nom donné, un
        avertissement du journal liste celles qui le sont : un nom mal écrit se voit là.

        Une saisie non enregistrée est perdue, SAP ne pose aucune question. Échoue quand la
        fermeture n'est pas prouvée à temps ; si un programme long tient la session, donner un
        ``timeout`` plus grand.

        Exemple :
        | ${closed}=    `Close Sap Gui Connection`
        | Length Should Be    ${closed}    1
        | `Sap Gui Should Have No Open Connection`    /S/3200
        """
        if connection is not None and not str(connection).strip():
            raise ValueError("connection : texte vide, il désignerait toutes les connexions du "
                             "poste. Ne rien donner pour la connexion active.")
        targets = (self._active_connection() if connection is None
                   else self._connections_named(str(connection)))
        closed = [_record(target) for target in targets]
        aliases = self._aliases_of(targets)
        errors = []
        for target in targets:
            try:
                target.CloseConnection()
            except (AttributeError, com_error) as exc:
                errors.append(str(exc))    # jugé par la relecture, pas par l'appel
        if not poll_until(lambda: all(_open_sessions(target) == 0 for target in targets),
                          timestr_to_secs(timeout), self.poll_interval):
            left = [(record, _open_sessions(target))
                    for target, record in zip(targets, closed, strict=True)]
            raise AssertionError("Connexion(s) SAP GUI dont la fermeture n'est pas prouvée après "
                                 "%s : %s%s" % (timeout, "; ".join(
                                     "%s (%s)" % (_label(record), _state(count))
                                     for record, count in left if count != 0),
                                     " ; " + " ; ".join(errors) if errors else "")
                                 + ". Un programme long peut tenir la session : refaire l'appel "
                                   "avec un timeout plus long, sinon Close Sap Logon.")
        # La session d'une connexion à peine fermée rend d'abord une panne quelconque,
        # puis « déconnecté de ses clients », seule preuve de sa disparition.
        if not poll_until(lambda: self._forget_closed_aliases(aliases), _FORGET_SECONDS,
                          self.poll_interval):
            logger.warn("Connexion fermée, mais alias encore au registre : %s. Sa session n'a pas "
                        "dit sa disparition, ou elle appartient à un autre SAP Logon."
                        % ", ".join(sorted(aliases & set(self._session_registry()))))
        logger.info("Connexion(s) SAP GUI fermée(s) : %s."
                    % (", ".join(map(_label, closed)) or "aucune"))
        return closed
