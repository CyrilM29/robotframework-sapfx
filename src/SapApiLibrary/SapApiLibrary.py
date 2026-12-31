"""SapApiLibrary, le canal *API* du projet : OData (Gateway/CAP) et RFC.

Le troisième canal, à côté du GUI desktop (``SapEccLibrary``) et du web
(``SapFioriLibrary``). Raison d'être : un test SAP robuste *prépare et
vérifie ses données par l'API* et ne passe par l'écran que pour ce qu'il
teste vraiment : le setup/teardown GUI est lent et fragile, l'API est
rapide et déterministe. Le keyword métier type croise les canaux :
compter par SE16 ET par OData, puis exiger l'égalité (voir
``tests/robot/flagship_cross_paradigm.robot``).

Volontairement en *stdlib pure* (``urllib`` + ``http.cookiejar``) : aucune
dépendance nouvelle à épingler (la leçon pywin32 de la convention 6). Couvre :

* OData *v2* (Gateway embarqué ECC/S4 : enveloppe ``{"d": ...}``) et *v4*
  (CAP, S/4 moderne : ``{"value": [...]}``), mêmes keywords, détection de
  l'enveloppe ; CRUD complet (POST/PATCH/DELETE avec ``If-Match``), pagination
  server-driven suivie sur demande, function imports/actions, ``$batch``
  multipart (changeset atomique) ;
* la *fabrique de données de test* : entités créées enregistrées par
  session (``track=True``), nettoyage garanti en teardown
  (`Delete Created Entities`), création idempotente (`Ensure Odata Entity`) ;
* la *perception du canal* (il n'a pas d'écran) : ``$metadata`` parsé
  (`Get Odata Metadata`, entity sets/clés/libellés ``sap:label``), catalogue
  Gateway (`List Odata Services`), préflight actionnable
  (`Get Gateway Status` / `Gateway Should Be Active` /
  `Wait Until Api Available`) ;
* le protocole *CSRF* SAP (``X-CSRF-Token: Fetch`` puis rejeu du token et
  des cookies sur les écritures, re-fetch et rejeu UNE fois sur 403 CSRF) ;
* l'authentification *Basic*, *OAuth2 client credentials* (S/4 Cloud,
  BTP : ``token_url`` / ``client_id`` / ``client_secret``) et le *certificat
  client mTLS* (``client_cert`` / ``client_key``) ;
* le *RFC* en option : ``Call Rfc`` s'appuie sur `pyrfc` (SAP NW RFC SDK)
  s'il est installé, sinon échoue avec la marche à suivre ; jamais de
  dépendance dure à un SDK propriétaire. Au-dessus : le pattern *BAPI*
  (`Call Bapi` vérifie les BAPIRET2 par TYPE, `Commit/Rollback Bapi
  Transaction`) et `Wait For Background Job` (TBTCO via RFC_READ_TABLE).

Erreurs auto-corrigibles (politique maison) : un échec HTTP nomme le statut,
l'URL effective et le début du corps de réponse.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional, Union

from robot.api import logger
from robot.api.types import Secret
from robot.utils import timestr_to_secs

from sapfx_common.argument_types import API_CONVERTERS
from sapfx_common.library_extension import extend_library
from sapfx_common.robot_args import NameList
from sapfx_common.secrets import reveal_secret
from sapfx_common.session_context import current_execution_namespace
from sapfx_common.transaction_code import TransactionCode

from ._core import _ApiCore
from ._discovery import DiscoveryKeywords
from ._http import (  # noqa: F401  (re-exports : surface historique du module)
    _TRUTHY,
    _refuse_incomplete_credentials,
    _same_target,
    _ApiSession,
    _RequestError,
    _SameOriginRedirectHandler,
    _as_bool,
)
from ._odata_read import OdataReadKeywords
from ._odata_wait import OdataWaitKeywords
from ._odata_write import OdataWriteKeywords
from ._http_security import HttpSecurityKeywords
from ._rfc_system_time import RfcSystemTimeKeywords
from ._rfc_table_wait import RfcTableWaitKeywords

class SapApiLibrary(OdataWriteKeywords, DiscoveryKeywords,
                    OdataReadKeywords, OdataWaitKeywords, RfcTableWaitKeywords,
                    RfcSystemTimeKeywords, HttpSecurityKeywords, _ApiCore):
    """Teste SAP sans écran, par ses services OData et ses appels de fonctions à distance (RFC).

    Elle prépare et nettoie des données de test, vérifie en base ce qu'un écran a écrit, et teste les services eux-mêmes.
    OData passe par HTTP et ne demande rien d'autre. RFC, le protocole des modules fonction de SAP, demande un composant de
    plus, décrit sous `RFC et BAPI`.

    == Premiers pas ==
    | `Open Api Session`    http://my-sap-host:50000    user=MYUSER    password=${SAP_PASSWORD}    sap_client=001
    | ${count}=    `Get Odata Count`    /sap/opu/odata/sap/SEPMRA_SHOP/Products
    | Should Be True    ${count} > 0
    | `Close Api Session`

    Pour un mot de passe, déclarer la variable en ``Secret`` sur la ligne de commande (``-v "SAP_PASSWORD: Secret:..."``) :
    Robot Framework le masque alors dans tous les journaux.

    == Donner un nom à une connexion ==
    Chaque connexion a un nom, son ``alias``. `Open Api Session` (HTTP) et `Open Rfc Connection` (RFC) le donnent, les autres
    keywords s'en servent pour savoir à quel système parler. Une suite qui ne vise qu'un système peut l'oublier : sans
    ``alias``, le nom est ``default`` partout. Avec deux systèmes, nommer chacun (``alias=qa``, ``alias=dev``) et répéter le
    nom à chaque keyword. Les sessions HTTP et les connexions RFC sont rangées à part : un même nom peut servir aux deux.

    == Lire et écrire avec OData ==
    OData est le protocole des services derrière les applications SAP Fiori. Un *entity set* est une liste
    d'enregistrements (``Products``), une *entité* est l'un d'eux (``Products('HT-1000')``). `Get Odata Entities` lit une
    liste, `Get Odata Count` la compte, `Post Odata`, `Patch Odata` et `Delete Odata` créent, modifient et suppriment. Les
    versions 2 et 4 se lisent de la même façon, et le jeton de sécurité que SAP exige pour écrire (CSRF) est géré tout seul.

    `List Odata Services` donne les services du système, `Get Odata Metadata` ce qu'un service contient, `Find Odata
    Property By Label` le nom technique derrière un libellé. Quand tous les services répondent par une erreur, `Get Gateway
    Status` dit si le composant qui les sert est activé.

    == Préparer et retirer des données de test ==
    Avec ``track=True``, `Post Odata` retient ce qu'il crée, et `Delete Created Entities` retire le tout dans le teardown, le
    dernier créé d'abord. `Ensure Odata Entity` ne crée un enregistrement que s'il manque.

    == RFC et BAPI ==
    Un *module fonction* est un programme que SAP exécute pour un appelant extérieur ; une *BAPI* en est un que SAP publie
    pour un objet métier. `Open Rfc Connection`, `Call Rfc` et `Call Bapi` demandent le paquet Python ``pyrfc`` et le SAP
    NetWeaver RFC SDK, que SAP fournit à ses clients. Sans eux, le reste de la bibliothèque fonctionne, et `Open Rfc
    Connection` échoue en donnant la marche à suivre.

    `Read Rfc Table` lit les lignes d'une table de la base. `Call Bapi` juge les messages de la BAPI par leur type, jamais
    par leur texte, et une modification n'est enregistrée que par `Commit Bapi Transaction`.

    == Jobs de fond et IDocs ==
    `Schedule Background Job` lance un rapport en arrière-plan, `Wait For Background Job` attend sa fin, `Read Job Spool` lit
    la liste qu'il a imprimée.

    Un *IDoc* est le document que les systèmes SAP s'échangent. `Create Outbound Idoc` en crée un, `Wait For Idoc Status`
    attend son statut final, `Get Idoc Counterpart` retrouve l'IDoc entrant né de lui quand un système s'envoie à lui-même.
    Un IDoc sortant arrivé au statut 03 est parti ; il ne prouve pas que le destinataire l'a comptabilisé, ce que dit
    seulement le statut 53 de l'IDoc entrant.

    == Lire les réglages de sécurité ==
    Ces keywords lisent et ne changent rien. `Read Profile Parameters` distingue un paramètre qui n'existe pas d'un
    paramètre vide, `Read Standard Users Status` donne l'état des comptes livrés par SAP, `Read Rfc Destination Inventory`
    les destinations qui gardent un logon vers un autre système, `Get Audit Configuration` si le journal d'audit de sécurité
    enregistre vraiment quelque chose.
    """

    __version__ = "0.8.9"
    ROBOT_LIBRARY_SCOPE = "SUITE"
    ROBOT_LIBRARY_DOC_FORMAT = "ROBOT"
    # Types métier d'arguments (backlog 2.75) : Robot convertit, Libdoc publie
    # le type avec sa documentation et les formes d'entrée acceptées.
    ROBOT_LIBRARY_CONVERTERS = {NameList: NameList.from_value,
                                TransactionCode: TransactionCode.from_value, **API_CONVERTERS}

    def __init__(self, default_timeout: str = "30s") -> None:
        """``default_timeout`` : délai réseau par défaut des sessions ouvertes
        sans ``timeout`` explicite (chaîne de temps Robot : ``30s``, ``500 ms``)."""
        self.default_timeout = timestr_to_secs(default_timeout)
        self._sessions_by_namespace: dict[str, dict[str, _ApiSession]] = {}
        self._rfc_by_namespace: dict[str, dict[str, Any]] = {}

    def _api_sessions(self) -> dict[str, _ApiSession]:
        namespace = current_execution_namespace()
        return self._sessions_by_namespace.setdefault(namespace, {})

    def _rfc_connections(self) -> dict[str, Any]:
        namespace = current_execution_namespace()
        return self._rfc_by_namespace.setdefault(namespace, {})

    def open_api_session(self, base_url: str, user: Optional[str] = None,
                         password: Optional[Union[str, Secret]] = None,
                         sap_client: Optional[str] = None,
                         alias: str = "default", timeout: Optional[str] = None,
                         verify_tls: bool = True,
                         client_cert: Optional[str] = None,
                         client_key: Optional[str] = None,
                         token_url: Optional[str] = None,
                         client_id: Optional[str] = None,
                         client_secret: Optional[Union[str, Secret]] = None,
                         oauth_scope: Optional[str] = None,
                         api_key: Optional[Union[str, Secret]] = None,
                         api_key_header: str = "APIKey",
                         headers: Optional[dict] = None) -> str:
        """Déclare un système SAP à joindre par HTTP, avec de quoi s'y authentifier.

        À appeler dans le Suite Setup, avant tout keyword OData. Le système décide de
        l'authentification :
        - un système ABAP de test : ``user``, ``password`` et ``sap_client`` ;
        - un service cloud (SAP BTP, SAP S/4HANA Cloud), en OAuth2 : ``token_url``, ``client_id`` et
          ``client_secret``, lus dans sa clé de service ;
        - un système à certificat client : ``client_cert`` et ``client_key`` ;
        - le bac à sable SAP Business Accelerator Hub : ``api_key``.

        Arguments :
        - ``base_url`` : le protocole, l'hôte et le port : ``http://my-sap-host:50000``.
        - ``user``, ``password`` : le compte SAP et son mot de passe.
        - ``sap_client`` : le mandant ; sans lui, celui du système.
        - ``alias`` : le nom de la session (voir `Donner un nom à une connexion`). Un nom déjà pris
          est remplacé. Les données que `Delete Created Entities` doit supprimer suivent sur le
          même système ; ailleurs, un avertissement les compte.
        - ``timeout`` : le temps d'attente d'une réponse, 30 secondes sauf réglage à l'import.
        - ``verify_tls`` : ``False`` accepte le certificat auto-signé d'un système de test.
        - ``client_cert``, ``client_key`` : le fichier du certificat et, s'il est à part, celui de
          sa clé privée. Une clé protégée par un mot de passe est refusée.
        - ``token_url`` : l'adresse qui délivre les jetons OAuth2. OAuth2 l'emporte sur ``user``.
        - ``client_id``, ``client_secret`` : l'identifiant et le secret OAuth2.
        - ``oauth_scope`` : le périmètre, quand le service en exige un.
        - ``api_key``, ``api_key_header`` : la clé, et l'en-tête HTTP qui la porte.
        - ``headers`` : un dictionnaire d'en-têtes HTTP, joints à chaque requête.

        Rend l'alias, valable dans cette suite. Rien ne part encore : une adresse fausse ou un
        mauvais mot de passe se voit au premier appel, `Gateway Should Be Active` par exemple.
        Échoue quand la moitié des identifiants manque : ``user`` sans ``password``, ``client_id``
        sans ``token_url``.

        Exemple :
        | `Open Api Session`    http://localhost:50000    user=DEVELOPER    password=${SAP_PASSWORD}
        | ...    sap_client=001    alias=a4h
        | ${products}=    `Get Odata Count`    /sap/opu/odata/sap/SEPMRA_SHOP/Products    alias=a4h
        | Should Be True    ${products} > 0
        """
        alias = self._validate_alias(alias)
        _refuse_incomplete_credentials(user, password, token_url, client_id,
                                       client_secret, client_cert, client_key)
        secs = timestr_to_secs(timeout) if timeout else self.default_timeout
        tls_verified = _as_bool(verify_tls)
        if not tls_verified:
            logger.warn("TLS certificate verification is disabled for API session '%s'."
                        % alias)
        if user is not None and base_url.lower().startswith("http://"):
            logger.warn(
                "API session '%s' sends Basic credentials over plain http:// "
                "(cleartext). Acceptable on an isolated test system; prefer "
                "https:// anywhere else." % alias)
        if token_url and not client_id:
            raise ValueError(
                "OAuth2 client credentials : token_url fourni sans client_id "
                "(client_secret recommandé aussi).")
        if token_url and user is not None:
            logger.warn(
                "API session '%s' : Basic ET OAuth2 fournis, le token Bearer "
                "l'emporte sur l'en-tête Basic." % alias)
        if api_key is not None:
            if not (reveal_secret(api_key) or "").strip():
                raise ValueError(
                    "Open Api Session : api_key fourni mais vide. Une clé "
                    "vide enverrait l'en-tête sans authentifier, et l'échec "
                    "n'arriverait qu'au premier appel, sous la forme d'un "
                    "HTTP 401 muet sur sa cause.")
            if not api_key_header.strip():
                raise ValueError(
                    "Open Api Session : api_key_header vide (l'en-tête "
                    "attendu par le bac à sable api.sap.com est 'APIKey').")
            if base_url.lower().startswith("http://"):
                logger.warn(
                    "API session '%s' sends its API key over plain http:// "
                    "(cleartext). Acceptable on an isolated test system; "
                    "prefer https:// anywhere else." % alias)
        session = _ApiSession(
            base_url, user, password, sap_client, secs, tls_verified,
            client_cert=client_cert, client_key=client_key,
            token_url=token_url, client_id=client_id,
            client_secret=client_secret, oauth_scope=oauth_scope,
            api_key=api_key, api_key_header=api_key_header,
            extra_headers=headers)
        previous = self._api_sessions().get(alias)
        if previous is not None and _same_target(previous, session):
            session.created_entities = previous.created_entities
        elif previous is not None:
            self._warn_leftovers(alias, previous, "rouverte vers un autre système ou mandant")
        self._api_sessions()[alias] = session
        return alias

    @staticmethod
    def _warn_leftovers(alias: str, session: _ApiSession, event: str) -> None:
        """Avertit des données créées que plus aucune session ne suivra."""
        if session.created_entities:
            logger.warn(
                "API session '%s' %s avec %d entité(s) créée(s) non "
                "nettoyée(s), que la bibliothèque oublie (Delete Created "
                "Entities avant) : %s"
                % (alias, event, len(session.created_entities),
                   ", ".join(session.created_entities[:5])))

    def close_api_session(self, alias: str = "default") -> None:
        """Oublie une session HTTP, avec ses cookies et son jeton de sécurité.

        À appeler en fin de suite quand il faut n'en fermer qu'une. `Close All Api Sessions` les
        ferme toutes, connexions RFC comprises. Rien n'est envoyé au système, et un nom inconnu ne
        fait pas échouer le test.

        Arguments :
        - ``alias`` : la session à oublier (voir `Donner un nom à une connexion`).

        Appeler `Delete Created Entities` avant, si le test a créé des données avec ``track=True``.
        Sinon elles restent dans SAP et la bibliothèque ne sait plus les retrouver : un
        avertissement donne leur nombre et les cinq premières.

        Exemple :
        | `Close Api Session`    a4h
        """
        session = self._api_sessions().pop(alias, None)
        if session is not None:
            self._warn_leftovers(alias, session, "fermée")

    def close_all_api_sessions(self) -> None:
        """Oublie toutes les sessions HTTP de la suite et ferme ses connexions RFC.

        C'est le keyword du Suite Teardown, à placer après `Delete Created Entities`. Une connexion
        RFC oubliée ouverte garde un utilisateur connecté côté SAP. Pour fermer une seule session ou
        une seule connexion, prendre `Close Api Session` ou `Close Rfc Connection`.

        Il n'échoue pas. Un avertissement signale les données créées avec ``track=True`` qui n'ont
        pas été supprimées, et une connexion RFC qui s'est mal fermée.

        Exemple :
        | `Close All Api Sessions`
        """
        namespace = current_execution_namespace()
        sessions = self._sessions_by_namespace.pop(namespace, {})
        leftovers = {alias: len(session.created_entities)
                     for alias, session in sessions.items()
                     if session.created_entities}
        if leftovers:
            logger.warn(
                "Sessions API fermées avec des entités créées non nettoyées "
                "(Delete Created Entities avant le teardown) : %s"
                % ", ".join("%s (%d)" % item for item in sorted(leftovers.items())))
        self.close_all_rfc_connections()

    def close_all_rfc_connections(self) -> None:
        """Ferme toutes les connexions RFC de la suite.

        Chaque connexion ouverte par `Open Rfc Connection` garde un utilisateur connecté côté SAP
        tant qu'elle n'est pas fermée. Pour une seule, prendre `Close Rfc Connection` ; pour les
        sessions HTTP en même temps, `Close All Api Sessions`.

        Une connexion déjà morte donne un avertissement, et les suivantes se ferment quand même.
        Sans connexion ouverte, il ne se passe rien.

        Exemple :
        | `Close All Rfc Connections`
        """
        namespace = current_execution_namespace()
        connections = self._rfc_by_namespace.pop(namespace, {})
        self._forget_rfc_call_telemetry()
        for alias, connection in connections.items():
            try:
                connection.close()
            except Exception as exc:
                logger.warn("RFC connection '%s' did not close cleanly: %s"
                            % (alias, exc))

    def list_api_sessions(self) -> dict[str, Any]:
        """Donne les sessions HTTP et les connexions RFC ouvertes, et ce que chaque session HTTP a déjà
        fait.

        Utile pour comprendre un test qui parle à plusieurs systèmes. Aucun mot de passe, aucun
        jeton, aucune clé n'y figure.

        Rend un dictionnaire à deux clés. ``rfc_connections`` est la liste des noms de connexions
        RFC. ``api_sessions`` est une liste de dictionnaires, un par session HTTP, dans l'ordre des
        noms, avec :
        - ``alias``, ``base_url`` et ``sap_client`` : le nom, l'adresse et le mandant ;
        - ``authenticated`` : un utilisateur ou une clé d'API a été donné ;
        - ``oauth`` : la session passe par OAuth2 ;
        - ``csrf_token_cached`` : le jeton que SAP exige pour écrire a déjà été demandé ;
        - ``requests`` et ``errors`` : le nombre de requêtes envoyées, et de celles qui ont échoué ;
        - ``created_entities`` : le nombre de données créées que `Delete Created Entities`
          supprimera.

        ``authenticated`` dit que des identifiants ont été donnés, rien de plus : SAP peut encore
        les refuser.

        Exemple :
        | ${state}=    `List Api Sessions`
        | Should Be Equal    ${state}[api_sessions][0][alias]    a4h
        """
        return {
            "api_sessions": [
                {"alias": alias,
                 "base_url": session.base_url,
                 "sap_client": session.sap_client,
                 "authenticated": ("Authorization" in session.headers
                                   or session.api_key_header is not None),
                 "oauth": session.token_url is not None,
                 "csrf_token_cached": session.csrf_token is not None,
                 "requests": session.telemetry["requests"],
                 "errors": session.telemetry["errors"],
                 "created_entities": len(session.created_entities)}
                for alias, session in sorted(self._api_sessions().items())],
            "rfc_connections": sorted(self._rfc_connections()),
        }


if not TYPE_CHECKING:
    # Les keywords de l'atelier s'ajoutent ici quand ``_extension`` existe (dépôt
    # privé) ; la distribution publique n'a pas ce module et garde la classe telle
    # quelle.
    SapApiLibrary = extend_library(SapApiLibrary, __package__)
