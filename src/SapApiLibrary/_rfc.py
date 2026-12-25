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
        """État du canal RFC sur ce poste, *sans jamais échouer* : le
        préflight à poser avant d'ouvrir quoi que ce soit, et le pendant RFC de
        `Gateway Should Be Active`.

        Retourne ``{"available": bool, "reason", "version", "detail",
        "remediation"}``. ``reason`` distingue les deux absences qui n'ont pas
        le même remède : ``module_absent`` (le binding `pyrfc` n'est pas
        installé, souvent parce que l'interpréteur dépasse 3.12) et
        ``runtime_absent`` (le binding est là, la bibliothèque native NW RFC
        manque). Une suite RFC s'en sert pour se SAUTER proprement là où le
        canal n'existe pas, au lieu de rougir là où rien n'est cassé.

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
        """Échoue si le canal RFC n'est pas utilisable sur ce poste, en nommant
        la cause ET son remède. Variante assertive de `Get Rfc Channel
        Status` : à poser quand l'absence du canal EST une anomalie (sinon,
        lire le statut et sauter).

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
        """Ouvre une connexion RFC via `pyrfc` (``ashost=``, ``sysnr=``,
        ``client=``, ``user=``, ``passwd=``...). Échec explicite avec la marche
        à suivre si `pyrfc`/le SDK NW RFC ne sont pas installés : le RFC reste
        *optionnel*, rien d'autre dans la bibliothèque n'en dépend. Une cible
        injoignable (connexion refusée, délai dépassé, hôte inconnu) échoue
        avec l'erreur `pyrfc` d'origine, même classe et même code
        ``RFC_COMMUNICATION_FAILURE``, suivie de sa cause et de son remède
        (« l'instance SAP ou son conteneur est-il démarré ? ») : le rouge reste
        un rouge, jamais un saut.

        Le mot de passe se passe en ``passwd=``, le nom du runtime NW RFC ;
        ``password=``, le nom des autres canaux de la bibliothèque, est accepté
        et transmis comme ``passwd=`` (le runtime l'ignorait en silence et la
        connexion partait sans mot de passe) ; les deux à la fois échouent.
        Une ouverture refusée alors qu'aucun mot de passe n'a été transmis
        (``passwd`` absent ou vide, ni SSO, ni certificat, ni SNC) nomme cette
        cause et son remède à la suite de l'erreur d'origine ; de même sans
        utilisateur (``user``). Un ``client=`` vide n'est pas refusé par le
        serveur, qui ouvre son mandant par défaut : un avertissement le nomme.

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
        self._rfc_connections()[alias] = connection
        if rfc_channel.empty_client_notice(params, ""):
            read = getattr(connection, "get_connection_attributes", None)
            opened: dict[str, Any] = read() if read else {}
            logger.warn(rfc_channel.empty_client_notice(params, str(opened.get("client", ""))))
        self._record_rfc_partner(alias, connection)
        return alias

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
        """Les attributs de la connexion RFC ``alias``, tels que le canal les
        rend : ``sysId``, ``client``, ``user``, ``partnerRel`` (release du
        système joint), ``kernelRel``, ``sysNumber``, ``language`` …

        C'est la *perception d'identité* du canal sans écran : un canal
        ouvert ne dit pas encore vers QUOI. Une campagne qui ne prouve pas
        l'identité de sa cible peut être verte contre le mauvais système, ce
        que ce dépôt a déjà vécu côté web avec un nom d'hôte partagé. Les
        valeurs sont converties en chaînes (retour JSON-safe, servable à un
        agent).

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
        """Lit une table par ``RFC_READ_TABLE`` et rend une liste de dicts
        ``{champ: valeur}`` : le miroir sans écran de `Read Grid` (ECC) et de
        `Read Business Entities` (OData).

        ``fields`` : liste, ou chaîne séparée par des virgules. La lecture est
        toujours PROJETÉE (on ne rapatrie que les champs utiles) et bornée par
        ``rowcount`` (0 = tout). ``options`` : une clause de sélection ou une
        liste de clauses, chacune limitée à 72 caractères par le module ABAP,
        limite vérifiée AVANT tout appel réseau (au-delà, découper en clauses
        ``AND``).

        Une valeur PLUS LONGUE que le champ qu'elle compare est REFUSÉE avant
        l'appel, en nommant le champ et sa longueur : SAP ne répondrait pas
        « aucune ligne », il s'arrêterait par ``SAPSQL_DATA_LOSS`` en laissant un
        dump (754) ou refuserait la clause sans dire quel champ (758,
        ``OPTION_NOT_VALID``). Mesuré le 2026-12-25 : texte, NUMC, RAW, date
        écrite ``2016-11-18`` au lieu de ``20161118``, heure écrite ``12:00:00``.
        Contrôlés : les comparaisons, ``IN`` et ``BETWEEN`` ; ``LIKE`` n'en a pas
        besoin. Une clause d'une autre forme et un champ numérique décimal ou
        entier sont transmis sans contrôle. Coût : une lecture de métadonnées
        (environ 1,5 ms) par champ comparé et par connexion.

        Piège de diagnostic du canal, mesuré : un nom de champ inexistant sort
        en ``TABLE_WITHOUT_DATA``, un code qui accuse la TABLE d'être vide
        alors qu'elle est pleine et que le fautif est le champ. Vérifier
        l'orthographe des champs avant de conclure à une absence de données.

        Un champ que le module ne rend pas est REFUSÉ en le nommant : il OMET
        sans erreur ce qu'il ne sait pas livrer (mesuré le 2026-10-19 sur
        ``ESH_ADM_PARAM-VALUE``, un champ chaîne court ``SSTR``), si bien que les
        lignes rendues n'en auraient pas la clé et qu'une lecture par nom la
        prendrait pour une valeur absente ou vide.

        Un champ RAW (``TYPE X`` : GUID, ``NODE_KEY``) est REFUSÉ : le module le
        rend tronqué à la moitié de sa valeur, et deux lignes différentes
        peuvent alors porter la même valeur visible (mesuré sur A4H). Avec
        ``raw_as_hex=True``, la lecture passe par le mode ``ET_DATA`` du module
        (``USE_ET_DATA_4_RETURN``), qui rend le RAW EN ENTIER en hexadécimal
        (mesuré le 2026-10-18 sur 754 : 32 caractères pour un RAW 16 là où la
        lecture ordinaire en rend 16) ; ce mode met en forme les nombres, dates
        et heures selon l'utilisateur (``21.203`` pour un INT4), donc il
        n'accepte que des champs texte, NUMC, RAW et entiers (ramenés à leurs
        chiffres), et refuse les décimaux, dates et heures en les nommant. Les caractères NUL de
        fin d'un champ texte (écrits par certains clients NW RFC) sont retirés.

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
        clauses = rfc_tables.as_clause_list(options)
        params = rfc_tables.read_table_params(
            table, rfc_tables.as_field_list(fields), clauses,
            delimiter=delimiter, rowcount=int(rowcount))
        self._refuse_overlong_literals(table, clauses, alias)
        if raw_as_hex:
            params["USE_ET_DATA_4_RETURN"] = "X"
        result = self.call_rfc("RFC_READ_TABLE", alias=alias, **params)
        omitted = rfc_tables._undelivered_fields(result, rfc_tables.as_field_list(fields))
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
        """Vérifie qu'un appel RFC échoue avec le *code technique* attendu
        (``TABLE_NOT_AVAILABLE``, ``FU_NOT_FOUND``, ``RFC_LOGON_FAILURE`` …), et
        retourne la fiche du refus.

        C'est la convention n°3 appliquée au canal RFC : le code est stable
        d'un système et d'une langue à l'autre, le message ne l'est pas. Un
        `Run Keyword And Expect Error` ne peut pas rendre ce service, il ne
        voit que le texte.

        ``keyword`` nomme l'appel attendu en échec parmi ceux de cette
        bibliothèque : `Open Rfc Connection`, `Call Rfc`, `Read Rfc Table`,
        `Call Bapi`, `Wait For Background Job`. Les arguments qui suivent sont
        ceux de ce keyword, transmis intacts : un mot de passe de type `Secret`
        reste un `Secret`, et rien n'est journalisé.

        Deux échecs distincts, à dessein : l'appel a réussi (le refus attendu
        ne se produit plus), ou il a échoué avec un AUTRE code (les deux codes
        sont nommés). Un refus sans code technique, comme les gardes propres à
        la bibliothèque, n'est jamais confondu avec un refus du serveur.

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
        """Vérifie qu'un appel RFC échoue avec l'*identifiant de message*
        attendu (``DA/E/131``, ``AD/E/718``, ``FL/E/046`` …), et retourne la
        fiche du refus.

        Complément FIN de `Rfc Should Fail With Code`, et tout aussi
        indépendant de la langue : le code technique est stable mais grossier,
        alors que la classe, le type et le numéro du message ABAP désignent le
        refus exact. Les asserter ensemble caractérise un refus sans jamais
        toucher à son libellé (convention n°3).

        Mêmes arguments que `Rfc Should Fail With Code` : ``keyword`` nomme
        l'appel attendu en échec, les arguments qui suivent sont les siens et
        traversent intacts. Un refus qui ne porte AUCUN identifiant de message
        (refus du runtime client, garde de la bibliothèque) échoue en le
        disant, plutôt que de se comparer à du vide. Le refus d'une BAPI dans
        sa table ``RETURN`` n'est pas une exception RFC : l'asserter par
        `Bapi Should Fail With Message Id`.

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
        """Appelle le module fonction ``function_name`` sur la connexion RFC
        ``alias`` (ouverte par `Open Rfc Connection`) et retourne le résultat
        (dict pyrfc).

        Deux règles de la frontière Robot vers ABAP, la première tenue ici, la
        seconde à la charge de l'appelant : les structures et les tables sont
        ramenées à des types nus (un dictionnaire construit dans une suite est
        un ``DotDict``, que `pyrfc` refuse pour un paramètre de structure) ;
        en revanche un paramètre NUMÉRIQUE doit être passé comme un vrai
        nombre (``${3}``, pas ``3``), car deviner le type d'après la forme de
        la chaîne corromprait les champs caractère numériques, où ``'0400'``
        est un numéro de liaison et non l'entier 400.

        Deux systèmes de MÊME identifiant joints par le même processus (les
        deux conteneurs du banc s'appellent ``A4H``) se confondraient dans le
        cache des descriptions du SDK, qui est rangé par identifiant : un module
        décrit sur l'un serait appelé sur l'autre avec la première interface
        (mesuré le 2026-11-19 : ``EXTUID_GET``, propre à la 758, refusé côté
        client après une description lue sur la 754). Dès qu'un identifiant
        désigne deux systèmes, la description est retirée du cache avant chaque
        appel, ce qui coûte un aller-retour de métadonnées ; un seul système par
        identifiant ne coûte rien.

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
        """Remet à zéro le CONTEXTE SERVEUR de la connexion RFC ``alias`` sans
        la fermer : les tampons des groupes de fonctions déjà appelés sur cette
        connexion sont vidés, comme pour une nouvelle connexion.

        Mesuré le 2026-10-07 sur la 758 (scénario 10) : sur une connexion qui a
        déjà lu une commande EPM par ``BAPI_EPM_SO_GET_DETAIL``, la même BAPI
        rend ENCORE la commande après sa suppression par un autre canal ; la
        lecture n'est fidèle qu'après une remise à zéro (ou sur une connexion
        neuve). À appeler entre un geste fait ailleurs et sa relecture par BAPI.
        Un binding RFC qui n'expose pas cette remise à zéro échoue en le disant.

        Exemple :
        | `Reset Rfc Server Context`    alias=abap2023
        | ${detail}=    `Call Rfc`    BAPI_EPM_SO_GET_DETAIL    alias=abap2023
        | ...    SO_ID=${{ {'SO_ID': '0500010039'} }}
        """
        connection = self._require_rfc_connection(alias, "Reset Rfc Server Context")
        reset = getattr(connection, "reset_server_context", None)
        if reset is None:
            raise AssertionError(
                "Le binding RFC de la connexion '%s' n'expose pas "
                "reset_server_context : fermer puis rouvrir la connexion pour "
                "repartir d'un contexte serveur vide." % alias)
        reset()

    def close_rfc_connection(self, alias: str = "default") -> None:
        """Ferme la connexion RFC ``alias`` (silencieux si absente).

        Exemple :
        | `Close Rfc Connection`    a4h
        """
        connection = self._rfc_connections().pop(alias, None)
        self._forget_rfc_call_telemetry(alias)
        if connection is not None:
            connection.close()
