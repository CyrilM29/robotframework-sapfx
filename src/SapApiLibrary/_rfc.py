"""Mixin RFC et BAPI (optionnel) : pyrfc si installe, erreur actionnable sinon.

`Open Rfc Connection` / `Call Rfc` (SAP NW RFC SDK requis, jamais de
dependance dure), la perception du canal (`Get Rfc Channel Status`,
`Get Rfc Connection Attributes`, `Read Rfc Table`), la classification de ses
refus par code technique (`Rfc Should Fail With Code`) ou par identifiant de
message (`Rfc Should Fail With Message Id`). L'attente d'un job de fond
(`Wait For Background Job` et sa perception) vit dans ``_rfc_jobs.py`` :
une extraction du 2026-10-06, le fichier approchant la limite de 500
lignes (convention n°13).

Le pattern *BAPI* (`Call Bapi` jugé par TYPE de BAPIRET2,
`Commit/Rollback Bapi Transaction`, refus par identifiant de message) vit
dans le mixin voisin ``_bapi.py``.

Extrait de ``SapApiLibrary.py`` (convention #13).
"""
from __future__ import annotations

import time
from typing import Any

from robot.api import logger

from sapfx_common.robot_args import NameListInput
from sapfx_common.argument_types import RfcFunctionNameInput, TableNameInput
from sapfx_common import touch_log
from sapfx_common.policy_gate import gate_for
from sapfx_common import rfc_channel, rfc_tables
from sapfx_common.secrets import reveal_secret

from ._rfc_clause_guard import RfcClauseGuard

#: Les systèmes joints par ce PROCESSUS, par identifiant système : le cache des
#: descriptions du SDK NW RFC est propre au processus, la garde aussi.
_DESCRIPTION_CACHE = rfc_channel.DescriptionCacheGuard()


class RfcKeywords(RfcClauseGuard):
    """Mixin de :class:`SapApiLibrary` : le canal RFC/BAPI optionnel."""

    #: Les appels dont un refus peut être ATTENDU par `Rfc Should Fail With
    #: Code` : la cible est nommée par le keyword qui la porte, et résolue
    #: dans la bibliothèque elle-même (aucune indirection par le runner, donc
    #: un mot de passe de type `Secret` traverse intact).
    _EXPECTABLE_CALLS = {
        "open rfc connection": "open_rfc_connection",
        "call rfc": "call_rfc",
        "read rfc table": "read_rfc_table",
        "call bapi": "call_bapi",
        "wait for background job": "wait_for_background_job",
        # Les deux keywords d'extraction (mixin voisin `_rfc_extract`) : sans
        # eux, le refus du tampon de 512 octets sur le chemin d'extraction ne
        # pourrait s'asserter que par son TEXTE, donc de façon localisée.
        "extract rfc table": "extract_rfc_table",
        "count rfc table rows": "count_rfc_table_rows",
    }

    def get_rfc_channel_status(self) -> dict[str, Any]:
        """Dit si ce poste est équipé pour parler RFC, et ce qui lui manque sinon.

        Le RFC, protocole des modules fonction de SAP, demande deux composants que la bibliothèque
        n'installe pas (voir `RFC et BAPI`). Ce keyword les cherche sur le poste et n'échoue jamais
        : il sert à sauter une suite là où ils manquent. Pour échouer dans ce cas, prendre `Rfc
        Channel Should Be Available`.

        Rend un dictionnaire :
        - ``available`` : vrai quand le poste est équipé.
        - ``reason`` : ``ok``, ``module_absent`` (le paquet Python ``pyrfc`` n'est pas installé),
          ``runtime_absent`` (``pyrfc`` est là, la bibliothèque native de SAP manque) ou
          ``import_failed`` (une autre cause).
        - ``version`` : la version de ``pyrfc``, vide quand il manque.
        - ``detail`` : ce qui a été constaté, l'erreur d'origine quand un composant manque.
        - ``remediation`` : ce qu'il faut installer, vide quand tout est en place.

        Aucun système SAP n'est contacté. Un poste équipé ne prouve donc pas que SAP répond : c'est
        `Open Rfc Connection` qui le montre.

        Exemple :
        | ${channel}=    `Get Rfc Channel Status`
        | Skip If    not ${channel}[available]    ${channel}[remediation]
        """
        try:
            import pyrfc
        except Exception as err:   # ImportError, mais aussi OSError Windows
            return rfc_channel.unavailable_status(err)
        # Un import qui réussit ne suffit PAS : le __init__ de pyrfc 3.3.1
        # avale l'échec de chargement du runtime natif et rend un module sans
        # Connection (mesuré en CI le 2026-08-29). Le verdict lit le module.
        return rfc_channel.binding_status(pyrfc)

    def rfc_channel_should_be_available(self) -> dict[str, Any]:
        """Échoue quand ce poste n'est pas équipé pour parler RFC, en disant quoi installer.

        À placer en tête d'une suite dont le RFC est indispensable. Quand la suite peut s'en passer,
        lire l'état avec `Get Rfc Channel Status` et sauter les tests.

        L'échec donne la cause (le paquet Python ``pyrfc`` ou la bibliothèque native de SAP) et le
        remède. Aucun système SAP n'est contacté : `Open Rfc Connection` reste à faire.

        Rend le même dictionnaire que `Get Rfc Channel Status`, avec la version de ``pyrfc`` sous
        ``version``.

        Exemple :
        | `Rfc Channel Should Be Available`
        """
        status = self.get_rfc_channel_status()
        if not status["available"]:
            raise AssertionError(
                "Canal RFC indisponible (%s) : %s %s"
                % (status["reason"], status["detail"], status["remediation"]))
        return status

    def open_rfc_connection(self, alias: str = "default", **params: Any) -> str:
        """Ouvre une connexion RFC à un système SAP, à utiliser ensuite par les autres keywords RFC.

        Le RFC appelle des modules fonction de SAP sans passer par un écran (voir `RFC et BAPI`).
        Fermer la connexion dans le teardown, avec `Close Rfc Connection` ou `Close All Rfc
        Connections` : une connexion oubliée est une session utilisateur qui reste ouverte sur le
        serveur.

        Arguments :
        - ``alias`` : le nom à donner à la connexion (voir `Donner un nom à une connexion`).
        - ``params`` : les paramètres de connexion, en arguments nommés : ``ashost`` (la machine,
          ``my-sap-host``), ``sysnr`` (le numéro d'instance, deux chiffres), ``client`` (le mandant,
          trois chiffres), ``user``, ``passwd`` et ``lang``. ``password`` est accepté à la place de
          ``passwd``, pas en même temps.

        Rend l'alias.

        Échoue quand les composants RFC manquent, avec la marche à suivre, et quand SAP refuse la
        connexion. L'erreur d'origine reste en tête, suivie d'une cause probable : système arrêté ou
        injoignable, mot de passe ou utilisateur non transmis.

        Un ``client`` vide ne fait pas échouer : le serveur ouvre son mandant par défaut, et un
        avertissement le nomme. Rouvrir un alias déjà utilisé ferme l'ancienne connexion, une fois
        la nouvelle ouverte.

        Un mot de passe déclaré en ``Secret`` reste masqué dans les journaux.

        Exemple :
        | `Open Rfc Connection`    alias=a4h    ashost=localhost    sysnr=00    client=001
        | ...    user=DEVELOPER    passwd=${RFC_PASSWORD}    lang=EN
        """
        pyrfc = self._require_pyrfc()
        params = rfc_channel.normalize_connection_params(params)
        revealed = {name: reveal_secret(value) for name, value in params.items()}
        password = next((value for name, value in revealed.items()
                         if str(name).lower() == rfc_channel.PASSWORD_PARAMETER), None)
        try:
            connection = pyrfc.Connection(**revealed)
        except Exception as err:
            hints = (rfc_channel.missing_user_hint(err, params),
                     rfc_channel.missing_password_hint(err, params, bool(password)))
            rfc_channel.add_connection_hint(err, "\n".join(hint for hint in hints if hint))
            raise
        self._replace_rfc_connection(alias, connection)
        if rfc_channel.empty_client_notice(params, ""):
            read = getattr(connection, "get_connection_attributes", None)
            opened: dict[str, Any] = read() if read else {}
            logger.warn(rfc_channel.empty_client_notice(params, str(opened.get("client", ""))))
        self._record_rfc_partner(alias, connection)
        return alias

    def _replace_rfc_connection(self, alias: str, connection: Any) -> None:
        """Range ``connection`` sous ``alias`` et ferme celle qu'elle remplace : plus
        rien ne la fermerait, sa session resterait ouverte sur le serveur."""
        former = self._rfc_connections().get(alias)
        self._rfc_connections()[alias] = connection
        if former is None:
            return
        self._forget_rfc_call_telemetry(alias)
        try:
            former.close()
        except Exception as error:   # noqa: BLE001 : déjà morte, la nouvelle est ouverte
            logger.debug("Ancienne connexion RFC '%s' non refermée : %s" % (alias, error))

    def _record_rfc_partner(self, alias: str, connection: Any) -> tuple[str, tuple[str, ...]] | None:
        """L'identité du système joint par ``connection``, retenue pour la
        connexion et pour le processus (voir ``rfc_channel.DescriptionCacheGuard``)."""
        memory = self._rfc_connection_memory(alias)
        known = memory.get("partner_identity")
        if known is not None:
            return known
        attributes = getattr(connection, "get_connection_attributes", None)
        if attributes is None:
            return None
        known = rfc_channel.partner_identity(attributes())
        memory["partner_identity"] = known
        _DESCRIPTION_CACHE.record(*known)
        return known

    def _purge_shared_description(self, alias: str, connection: Any, function_name: str) -> None:
        """Retire du cache du SDK la description de ``function_name`` quand
        l'identifiant système de la connexion désigne, dans ce processus, plus
        d'un système : l'appel lit alors l'interface du serveur joint, jamais
        celle de l'autre."""
        # Seule l'ouverture par `Open Rfc Connection` retient une identité : une
        # connexion posée autrement (doublure de test) ne déclenche jamais de purge.
        known = self._rfc_connection_memory(alias).get("partner_identity")
        if known is None or not _DESCRIPTION_CACHE.is_ambiguous(known[0]):
            return
        remove = getattr(connection, "func_desc_remove", None)
        if remove is None:
            raise RuntimeError(
                "Deux systèmes d'identifiant %s sont joints par ce processus et le "
                "binding RFC ne sait pas retirer une description de son cache "
                "(func_desc_remove absent) : %s serait appelé avec l'interface de "
                "l'autre système." % (known[0], function_name))
        remove(known[0], function_name)

    def _require_pyrfc(self) -> Any:
        """Le module `pyrfc` UTILISABLE, ou une erreur actionnable qui nomme la
        cause et son remède. Le même verdict que `Get Rfc Channel Status` :
        un import qui réussit ne suffit pas (binding importable mais vide de
        ``Connection`` = runtime natif absent, voir
        ``rfc_channel.binding_status``)."""
        try:
            import pyrfc
        except Exception as err:
            status = rfc_channel.unavailable_status(err)
        else:
            status = rfc_channel.binding_status(pyrfc)
            if status["available"]:
                return pyrfc
        raise RuntimeError(
            "Le canal RFC a besoin de pyrfc et du runtime NW RFC (%s : %s). "
            "%s Les keywords OData, eux, fonctionnent sans."
            % (status["reason"], status["detail"], status["remediation"]))

    def get_rfc_connection_attributes(self, alias: str = "default") -> dict[str, Any]:
        """Lit l'identité du système joint par une connexion RFC : système, mandant, utilisateur,
        version.

        À faire avant d'écrire quoi que ce soit : une adresse mal réglée ouvre très bien une
        connexion, sur le mauvais système. Comparer ici ce qu'on a joint à ce qu'on voulait joindre.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire de textes. Les clés les plus utiles : ``sysId`` (l'identifiant du
        système), ``client`` (le mandant), ``user``, ``partnerRel`` (la version du système joint),
        ``partnerHost`` (la machine qui a répondu), ``kernelRel`` et ``sysNumber``. Deux systèmes
        peuvent porter le même ``sysId`` : regarder alors aussi la version et la machine.

        Échoue quand aucune connexion n'est ouverte sous cet alias.

        Exemple :
        | ${attributes}=    `Get Rfc Connection Attributes`    alias=a4h
        | Should Be Equal    ${attributes}[client]    001
        """
        connection = self._require_rfc_connection(alias, "Get Rfc Connection Attributes")
        attributes = connection.get_connection_attributes()
        return {str(name): str(value) for name, value in dict(attributes).items()}

    def read_rfc_table(self, table: TableNameInput, fields: NameListInput, alias: str = "default",
                       options: Any = None, rowcount: int = 0,
                       delimiter: str = "|", raw_as_hex: bool = False) -> list[dict[str, str]]:
        """Lit des lignes d'une table de la base SAP, sans ouvrir d'écran.

        Sert à vérifier ce qu'un écran ou un service a écrit. La lecture est immédiate : pour des
        lignes qui arrivent plus tard, prendre `Wait For Rfc Table Rows`. Les tables à mandant ne
        montrent que celui de la connexion.

        Arguments :
        - ``table`` : le nom technique, en majuscules (``SFLIGHT``).
        - ``fields`` : les champs à lire, en liste ou séparés par des virgules.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``options`` : la condition, en SQL ABAP : ``CARRID = 'LH'``. Une clause tient en 72
          caractères ; au-delà, donner une liste dont chaque élément suivant commence par ``AND`` ou
          ``OR``. Les valeurs s'écrivent comme la base les garde : une date ``AAAAMMJJ``, un numéro
          avec ses zéros. Sans condition, toute la table est lue.
        - ``rowcount`` : le nombre maximal de lignes ; 0, par défaut, les prend toutes. Rien ne
          signale qu'il en reste.
        - ``delimiter`` : le caractère qui sépare les valeurs pendant le transfert, ``|`` par
          défaut. En changer quand une valeur peut le contenir.
        - ``raw_as_hex`` : ``True`` lit en hexadécimal les champs binaires (un ``GUID``), refusés
          sinon ; les décimaux, dates et heures sont alors refusés à leur tour.

        Rend une liste de dictionnaires ``{champ: texte}``, sans les espaces de bord. Une liste vide
        dit qu'aucune ligne ne correspond.

        Échoue avant l'appel sans aucun champ demandé, sur une clause trop longue, ou sur une valeur
        plus longue que son champ. SAP refuse un champ mal orthographié par ``TABLE_WITHOUT_DATA``,
        un code qui accuse la table : le message nomme alors le champ, avec les plus proches de ceux
        qu'elle a. Le code ``DATA_BUFFER_EXCEEDED`` dit que la ligne dépasse 512 caractères : lire
        moins de champs à la fois.

        Exemple :
        | ${clients}=    `Read Rfc Table`    T000    MANDT,MTEXT    alias=a4h
        | ${lufthansa}=    `Read Rfc Table`    SCARR    CARRID,CARRNAME,CURRCODE    alias=a4h
        | ...    options=CARRID = 'LH'
        | Should Be Equal    ${lufthansa}[0][CURRCODE]    EUR
        | Run Keyword And Expect Error    GLOB:*TSTC-TCODE (CHAR 20)*
        | ...    `Read Rfc Table`    TSTC    TCODE    alias=a4h
        | ...    options=TCODE = '/IWXBE/R_EVENT_MONITOR'
        | ${partners}=    `Read Rfc Table`    BUT000    PARTNER,PARTNER_GUID    alias=a4h
        | ...    rowcount=1    raw_as_hex=True
        | Length Should Be    ${partners}[0][PARTNER_GUID]    32
        """
        names = rfc_tables.as_field_list(fields)
        if not names:
            raise ValueError("Read Rfc Table : aucun champ demandé dans %s. Nommer dans fields ceux à "
                             "lire, par exemple fields=MANDT,MTEXT." % table)
        clauses = rfc_tables.as_clause_list(options)
        params = rfc_tables.read_table_params(
            table, names, clauses, delimiter=delimiter, rowcount=int(rowcount))
        self._refuse_overlong_literals(table, clauses, alias)
        if raw_as_hex:
            params["USE_ET_DATA_4_RETURN"] = "X"
        try:
            result = self.call_rfc("RFC_READ_TABLE", alias=alias, **params)
        except Exception as err:
            self._name_unknown_fields(table, names, alias, err)
            raise
        omitted = rfc_tables._undelivered_fields(result, names)
        if omitted:
            raise AssertionError(rfc_tables._format_undelivered(str(table), omitted))
        if raw_as_hex:
            unsafe = rfc_tables._et_data_unsafe_fields(result)
            if unsafe:
                raise ValueError("raw_as_hex=True n'accepte que des champs texte, NUMC, RAW et "
                                 "entiers : %s seraient mis en forme selon l'utilisateur. Les lire "
                                 "sans raw_as_hex." % ", ".join(unsafe))
            return rfc_tables._parse_et_data(result, delimiter=delimiter)
        raw = rfc_tables.truncated_raw_fields(result)
        if raw:
            raise AssertionError(rfc_tables.format_truncated_raw(str(table), raw)
                                 + " Pour lire le RAW en entier : raw_as_hex=True.")
        return rfc_tables.parse_read_table(result, delimiter=delimiter)

    def rfc_should_fail_with_code(self, expected_code: str, keyword: str,
                                  *args: Any, **params: Any) -> dict[str, Any]:
        """Joue un appel RFC qui doit être refusé, et vérifie le code technique du refus.

        Un refus attendu se juge sur son code (``TABLE_NOT_AVAILABLE``, ``FU_NOT_FOUND``,
        ``RFC_LOGON_FAILURE``), qui ne change pas avec la langue. Plusieurs causes partagent parfois
        un même code : `Rfc Should Fail With Message Id` les départage. Pour un refus qu'une BAPI
        rend dans ses messages, prendre `Bapi Should Fail With Message Id`.

        Arguments :
        - ``expected_code`` : le code attendu, majuscules ou minuscules.
        - ``keyword`` : le keyword à jouer : `Open Rfc Connection`, `Call Rfc`, `Read Rfc Table`,
          `Count Rfc Table Rows`, `Call Bapi` ou `Wait For Background Job`.
        - ``args``, ``params`` : ses arguments, écrits comme pour l'appeler directement.

        Rend le détail du refus, un dictionnaire : ``code``, ``message``, ``message_id``
        (``DA/E/131`` par exemple, vide quand SAP n'en donne pas), ``message_class``,
        ``message_type``, ``message_number``, ``numeric_code`` et ``class``.

        Échoue quand l'appel réussit, et quand il est refusé avec un autre code, en donnant les
        deux. Une connexion ouverte par erreur est refermée avant l'échec.

        Exemple :
        | `Rfc Should Fail With Code`    TABLE_NOT_AVAILABLE    `Read Rfc Table`    ZZ_NO_SUCH_TABLE
        | ...    MANDT    alias=a4h
        | `Rfc Should Fail With Code`    FU_NOT_FOUND    `Call Rfc`    Z_NO_SUCH_FUNCTION    alias=a4h
        """
        expected = str(expected_code).strip()
        subject, error = self._provoke_rfc_failure(keyword, expected, args, params)
        if rfc_channel.rfc_error_code(error).upper() != expected.upper():
            raise AssertionError(
                rfc_channel.format_code_mismatch(subject, expected, error))
        return rfc_channel.describe_rfc_error(error)

    def rfc_should_fail_with_message_id(self, expected_message_id: str,
                                        keyword: str, *args: Any,
                                        **params: Any) -> dict[str, Any]:
        """Joue un appel RFC qui doit être refusé, et vérifie l'identifiant du message SAP.

        L'identifiant réunit la classe, le type et le numéro du message : ``DA/E/131``. Il est plus
        précis que le code que juge `Rfc Should Fail With Code`, que deux causes différentes peuvent
        partager. Pour un refus qu'une BAPI rend dans ses messages, prendre `Bapi Should Fail With
        Message Id`.

        Arguments :
        - ``expected_message_id`` : l'identifiant attendu, ``CLASSE/TYPE/NUMÉRO``, le numéro sur
          trois chiffres (``FL/E/046``).
        - ``keyword`` : le keyword à jouer : `Open Rfc Connection`, `Call Rfc`, `Read Rfc Table`,
          `Count Rfc Table Rows`, `Call Bapi` ou `Wait For Background Job`.
        - ``args``, ``params`` : ses arguments, écrits comme pour l'appeler directement.

        Rend le même dictionnaire que `Rfc Should Fail With Code`.

        Échoue quand l'appel réussit et quand un autre message sort, en donnant les deux. Certains
        refus n'ont aucun identifiant, un paramètre mal nommé par exemple : l'échec le dit, et c'est
        alors le code qu'il faut vérifier.

        Exemple :
        | `Rfc Should Fail With Message Id`    FL/E/046    `Call Rfc`    Z_NO_SUCH_FUNCTION    alias=a4h
        | `Rfc Should Fail With Message Id`    DA/E/131    `Read Rfc Table`    ZZ_NO_SUCH_TABLE    MANDT
        | ...    alias=a4h
        """
        expected = str(expected_message_id).strip()
        subject, error = self._provoke_rfc_failure(keyword, expected, args, params)
        described = rfc_channel.describe_rfc_error(error)
        if described["message_id"].upper() != expected.upper():
            raise AssertionError(
                rfc_channel.format_message_id_mismatch(subject, expected, error))
        return described

    def _provoke_rfc_failure(self, keyword: str, expected: str,
                             args: tuple[Any, ...],
                             params: dict[str, Any]) -> tuple[str, BaseException]:
        """Provoque l'appel ``keyword`` en ATTENDANT son échec, et rend
        ``(sujet, exception)``. Le socle commun des deux oracles de refus
        (`Rfc Should Fail With Code` et `Rfc Should Fail With Message Id`) :
        résolution de la cible, exécution, et le cas de l'appel qui RÉUSSIT là
        où un refus était attendu, qui mérite son propre message parce qu'un
        oracle vert parce que rien n'a échoué ne prouve rien."""
        target = self._EXPECTABLE_CALLS.get(
            " ".join(str(keyword).replace("_", " ").lower().split()))
        if target is None:
            raise ValueError(
                "Un oracle de refus RFC ne sait pas provoquer '%s'. Appels "
                "attendus en échec : %s." % (keyword, ", ".join(
                    sorted(name.title() for name in self._EXPECTABLE_CALLS))))
        subject = "L'appel « %s »" % str(keyword).strip()
        try:
            result = getattr(self, target)(*args, **params)
        except Exception as err:   # noqa: BLE001 : c'est le refus attendu
            return subject, err
        if target == "open_rfc_connection":
            # Une ouverture qui réussit là où un refus était attendu laisserait
            # une session utilisateur ouverte côté serveur : la refermer AVANT
            # de rapporter l'échec.
            self.close_rfc_connection(str(result))
        raise AssertionError(rfc_channel.format_missing_failure(subject, expected))

    def _require_rfc_connection(self, alias: str, keyword: str) -> Any:
        """La connexion RFC ``alias``, ou une erreur qui nomme le keyword
        d'ouverture (le refus le plus fréquent du canal : un alias jamais
        ouvert, ou déjà fermé par un teardown)."""
        connection = self._rfc_connections().get(alias)
        if connection is None:
            raise RuntimeError(
                "Aucune connexion RFC '%s' : appeler Open Rfc Connection "
                "d'abord (%s)." % (alias, keyword))
        return connection

    def call_rfc(self, function_name: RfcFunctionNameInput, alias: str = "default",
                 **params: Any) -> Any:
        """Appelle un module fonction de SAP et rend tout ce qu'il renvoie.

        Un module fonction est un programme que SAP sait exécuter pour un appelant extérieur ; la
        transaction SE37 montre ses paramètres. Pour une BAPI, préférer `Call Bapi`, qui échoue sur
        ses messages d'erreur : ici, ils sont rendus sans être jugés.

        Arguments :
        - ``function_name`` : le nom du module, ``STFC_CONNECTION`` par exemple. Il doit être
          appelable à distance.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``params`` : les paramètres du module, en arguments nommés, avec leur nom ABAP. Une
          structure est un dictionnaire, une table une liste de dictionnaires. Un paramètre
          numérique veut un vrai nombre, ``${3}`` : un texte n'est pas converti.

        Rend un dictionnaire, une clé par paramètre du module : les valeurs simples, les structures
        et les tables.

        Échoue quand le module n'existe pas, n'est pas appelable à distance ou lève une erreur. Le
        code de cette erreur se vérifie avec `Rfc Should Fail With Code`.

        Le keyword ne sait pas si le module lit ou écrit. S'il modifie des données, c'est à la suite
        de savoir comment les remettre en état.

        Exemple :
        | ${info}=    `Call Rfc`    RFC_SYSTEM_INFO    alias=a4h
        | Should Be Equal    ${info}[RFCSI_EXPORT][RFCSYSID]    A4H
        | ${echo}=    `Call Rfc`    STFC_CONNECTION    alias=a4h    REQUTEXT=hello
        | Should Be Equal    ${echo}[ECHOTEXT]    hello
        """
        connection = self._require_rfc_connection(alias, "Call Rfc")
        gate_for(self, "SapApiLibrary", "Approve Next Api Write").check_rfc(function_name, params)
        touch_log.record_rfc("SapApiLibrary", function_name, params)
        parameters = rfc_channel.plain_rfc_parameters(params)
        self._purge_shared_description(alias, connection, str(function_name))
        # La durée mesurée est celle de l'aller-retour seul : la garde et la
        # conversion des paramètres sont faites avant de lancer l'horloge.
        # perf_counter et non monotonic : sous Windows et Python 3.12 (le canal
        # RFC exige 3.10 à 3.12), monotonic n'avance que par pas de 15,625 ms.
        started = time.perf_counter()
        try:
            result = connection.call(function_name, **parameters)
        except Exception as err:
            self._record_rfc_call(alias, function_name, time.perf_counter() - started, err)
            raise
        self._record_rfc_call(alias, function_name, time.perf_counter() - started)
        return result

    def reset_rfc_server_context(self, alias: str = "default") -> None:
        """Vide la mémoire que le serveur SAP garde pour une connexion RFC, sans la fermer.

        Entre deux appels, SAP conserve des données en mémoire pour la connexion. Une BAPI peut
        alors rendre un objet tel qu'elle l'a lu la première fois, alors qu'un écran ou un service
        OData vient de le changer. Appeler ce keyword entre la modification et la relecture : la
        suite repart comme avec une connexion neuve.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Échoue quand aucune connexion n'est ouverte sous cet alias, ou quand le ``pyrfc`` installé
        ne connaît pas ce geste : fermer et rouvrir la connexion donne le même résultat.

        Exemple :
        | `Reset Rfc Server Context`    alias=abap2023
        | ${detail}=    `Call Rfc`    BAPI_EPM_SO_GET_DETAIL    alias=abap2023
        | ...    SO_ID=${{ {'SO_ID': '0500010039'} }}
        """
        # `BAPI_EPM_SO_GET_DETAIL` rendait encore une commande après sa suppression par un autre
        # canal, tant que le contexte n'était pas remis à zéro.
        connection = self._require_rfc_connection(alias, "Reset Rfc Server Context")
        reset = getattr(connection, "reset_server_context", None)
        if reset is None:
            raise AssertionError(
                "Le binding RFC de la connexion '%s' n'expose pas "
                "reset_server_context : fermer puis rouvrir la connexion pour "
                "repartir d'un contexte serveur vide." % alias)
        reset()

    def close_rfc_connection(self, alias: str = "default") -> None:
        """Ferme une connexion RFC.

        À mettre dans le teardown : une connexion oubliée reste une session utilisateur ouverte sur
        le serveur SAP. `Close All Rfc Connections` les ferme toutes d'un coup, `Close All Api
        Sessions` y ajoute les sessions HTTP.

        Arguments :
        - ``alias`` : la connexion à fermer (voir `Donner un nom à une connexion`).

        Sans connexion ouverte sous cet alias, le keyword ne fait rien et n'échoue pas.

        Exemple :
        | `Close Rfc Connection`    a4h
        """
        connection = self._rfc_connections().pop(alias, None)
        self._forget_rfc_call_telemetry(alias)
        if connection is not None:
            connection.close()
