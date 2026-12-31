"""Mixin preuve de fermeture : quelles connexions SAP GUI restent ouvertes.

`Get Open Sap Gui Connections` lit les connexions dans le moteur de
scripting (énumération de la table des objets actifs, partagée avec
l'acquisition du moteur dans ``_connection.py``) sans toucher l'état de la
bibliothèque ni capturer l'écran ; `Sap Gui Should Have No Open Connection`
en fait la garde de fin de campagne. Extrait de ``_connection.py`` le
2026-10-06 (convention #13), quand les keywords de connexion repris de
robotframework-sapguilibrary l'ont rejoint.
"""
from pythoncom import com_error
from robot.utils import timestr_to_secs

from sapfx_common.com_safety import is_dead_server_error
from sapfx_common.polling import poll_until
from sapfx_common.sap_logon_entries import mask_router_password


def _raise_unless_dead(error, what):
    """Ne laisse passer qu'une panne qui PROUVE que le serveur COM a disparu
    (``sapfx_common.com_safety.DEAD_SERVER_HRESULTS``) ; toute autre lève :
    un objet vivant mais illisible n'est jamais un objet absent."""
    if isinstance(error, com_error) and is_dead_server_error(error):
        return
    raise RuntimeError(
        "SAP GUI illisible (%s : %s) : impossible de conclure qu'aucune "
        "connexion n'est ouverte." % (what, error))



class ConnectionProbeKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Lecture seule."""

    def get_open_sap_gui_connections(self):
        """Donne la liste des connexions SAP GUI ouvertes sur le poste, sans en changer aucune.

        Une connexion est le lien ouvert avec un système SAP ; les sessions sont ses fenêtres. Le
        keyword répond à « qu'est-ce qui est ouvert, et à quel rang ? », avant `Attach To Open
        Session` par exemple. Il marche sans `Connect To Session`, et voit aussi les connexions
        ouvertes à la main ou par un autre programme. Pour vérifier qu'un test n'en a laissé aucune,
        prendre `Sap Gui Should Have No Open Connection`.

        Rend une liste de dictionnaires, un par connexion :
        - ``index`` : le rang de la connexion, compté à partir de 0, celui qu'attend `Attach To Open
          Session` ;
        - ``description`` : le nom de son entrée dans SAP Logon, vide quand elle a été ouverte par
          son adresse ;
        - ``connection_string`` : l'adresse du serveur ;
        - ``sessions`` : le nombre de ses fenêtres SAP ;
        - ``engine`` : le rang du SAP Logon qui la porte, 0 sur un poste ordinaire, où un seul
          tourne.

        La liste est vide quand rien n'est ouvert ou que SAP Logon ne tourne pas. Échoue quand SAP
        GUI est occupé ou ne se laisse pas lire : une liste vide ne cache donc jamais une lecture
        ratée.

        Exemple :
        | ${connections}=    `Get Open Sap Gui Connections`
        | Should Contain    ${connections}[0][connection_string]    vhcala4hci
        """
        found = []
        for engine_index, (engine, error) in enumerate(self._scripting_engine_candidates()):
            if engine is None:
                _raise_unless_dead(error, "moteur de scripting")
                continue
            try:
                connections = engine.Children
                count = connections.Count
            except (AttributeError, com_error) as exc:
                _raise_unless_dead(exc, "connexions du moteur")
                continue
            for index in range(count):
                try:
                    connection = connections.ElementAt(index)
                    record = {
                        "engine": engine_index,
                        "index": index,
                        "description": str(getattr(connection, "Description", "") or "").strip(),
                        # SAP GUI préfixe la chaîne d'une espace, et la
                        # description est VIDE pour une connexion ouverte par
                        # chaîne (mesuré) : les deux sont rendues.
                        "connection_string": mask_router_password(
                            getattr(connection, "ConnectionString", "") or "").strip(),
                        "sessions": int(connection.Children.Count),
                    }
                except (AttributeError, com_error) as exc:
                    _raise_unless_dead(exc, "connexion %d" % index)
                    continue   # connexion refermée pendant la lecture
                found.append(record)
        return found

    def _what_holds_the_connection(self, record):
        """Qui est connecté et quel dialogue arrête la connexion ``record``, pour le
        seul message d'échec : rien n'est rendu de ce qui ne se lit pas."""
        try:
            engine, _error = list(self._scripting_engine_candidates())[record["engine"]]
            session = engine.Children.ElementAt(record["index"]).Children.ElementAt(0)
            user = str(session.Info.User or "").strip()
            windows = session.Children.Count
            dialog = str(session.Children.ElementAt(windows - 1).Text) if windows > 1 else ""
        except Exception:    # noqa: BLE001 (un détail illisible ne cache pas la connexion ouverte)
            return ""
        return "%s%s" % (", utilisateur %s" % user if user else ", personne de connecté",
                         ", arrêtée sur le dialogue « %s »" % dialog if dialog else "")

    def sap_gui_should_have_no_open_connection(self, connection=None, timeout="5s"):
        """Vérifie qu'aucune connexion SAP GUI ne reste ouverte sur le poste.

        À placer en fin de suite, après `Close Sap Gui Connection` ou `Close Sap Logon` : une
        connexion oubliée reste ouverte pour la suite d'après, qui peut agir dans la mauvaise
        fenêtre. SAP GUI met parfois un instant à se fermer, le keyword relit donc jusqu'à ne plus
        rien trouver. Pour lire la liste sans faire échouer le test, prendre `Get Open Sap Gui
        Connections`.

        Arguments :
        - ``connection`` : ne regarder que les connexions dont le nom ou l'adresse contient ce
          texte, sans tenir compte des majuscules. Sans lui, toutes comptent, y compris celles que
          quelqu'un a ouvertes à la main sur le même poste.
        - ``timeout`` : combien de temps attendre la fermeture au plus, 5 secondes par défaut.

        Rend la liste des connexions restées ouvertes, donc toujours vide quand le keyword passe.
        Échoue en nommant chaque connexion restante, avec son rang, son adresse et l'utilisateur
        connecté. Pour s'en débarrasser, la reprendre par son rang avec `Attach To Open Session`,
        puis la fermer avec `Close Sap Gui Connection`. Échoue aussi quand SAP GUI ne se laisse pas
        lire.

        Exemple :
        | `Run Transaction`    /nex
        | `Sap Gui Should Have No Open Connection`    vhcala4hci
        """
        wanted = mask_router_password(connection).strip().casefold() if connection not in (None, "") else ""
        state = {"open": [], "error": None}

        def closed():
            try:
                state["open"] = [
                    c for c in self.get_open_sap_gui_connections()
                    if not wanted or wanted in c["description"].casefold()
                    or wanted in c["connection_string"].casefold()]
            except RuntimeError as error:
                state["error"] = error
                return False
            state["error"] = None
            return not state["open"]

        if poll_until(closed, timestr_to_secs(timeout), self.poll_interval):
            return []
        if state["error"] is not None:
            raise AssertionError("Fermeture SAP GUI NON constatée après %s : %s"
                                 % (timeout, state["error"]))
        raise AssertionError(
            "Connexion(s) SAP GUI restée(s) ouverte(s)%s après %s : %s. Cause probable : un run "
            "précédent arrêté avant son teardown (tué, plantage), ou un autre programme qui se sert "
            "de SAP GUI sur ce poste. Remède : la refermer (`Attach To Open Session    "
            "connection_index=<index>` puis `Run Transaction    /nex`, ou fermer sa fenêtre, seule voie "
            "quand un dialogue l'arrête), ou ne "
            "viser que la sienne avec connection=<extrait de sa chaîne> si un autre flux s'en sert."
            % (" (filtre %r)" % wanted if wanted else "", timeout,
               "; ".join("index %s : %s (%s, %s session(s)%s)"
                         % (c.get("index"), c.get("description") or "sans description",
                            c.get("connection_string") or "chaîne inconnue", c.get("sessions"),
                            self._what_holds_the_connection(c))
                         for c in state["open"])))
