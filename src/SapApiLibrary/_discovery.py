"""Mixin perception et preflight du canal API (il n'a pas d'ecran).

`Get Odata Metadata` (``$metadata`` v2/v4 parse : entity sets, cles,
proprietes, libelles ``sap:label``, capacites par entity set),
`Find Odata Property By Label` (le localisateur « libelle humain » cote API,
contrat d'ambiguite maison), `List Odata Services` (catalogue Gateway),
`Get Gateway Status` / `Gateway Should Be Active` / `Wait Until Api
Available` (chaque etat avec sa remediation NOMMEE, le cas fondateur etant
la Gateway desactivee d'un conteneur A4H re-cree) et `Lookup Business Term`.

Extrait de ``SapApiLibrary.py`` (convention #13).
"""
from __future__ import annotations

import time
from typing import Any, Optional

from robot.utils import timestr_to_secs

from sapfx_common import abap_components, cds_source, gateway_status, odata_error, odata_metadata
from sapfx_common.argument_types import ODataServicePathInput
from sapfx_common.polling import poll_until
from sapfx_common.vocabulary import lookup_as_dict

from ._http import _as_bool
from ._odata_read import OdataReadKeywords


class DiscoveryKeywords(OdataReadKeywords):
    """Mixin de :class:`SapApiLibrary` : perception et preflight du canal.
    Herite des lectures (`List Odata Services` lit le catalogue par
    `Get Odata Entities`)."""

    def get_odata_metadata(self, service_path: ODataServicePathInput, alias: str = "default",
                           refresh: bool = False) -> dict[str, Any]:
        """Lit la description d'un service OData : ses listes, leurs champs, leurs clés et ses
        opérations.

        C'est par là qu'on commence devant un service inconnu, en version 2 comme en version 4. Pour
        retrouver un champ par le libellé lu à l'écran, prendre `Find Odata Property By Label`.

        Arguments :
        - ``service_path`` : le chemin du service, ``/sap/opu/odata/sap/SEPMRA_SHOP`` par exemple.
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``refresh`` : la description est gardée en mémoire tant que la session est ouverte.
          ``True`` la relit.

        Rend un dictionnaire : ``version``, ``entity_sets``, ``function_imports``, ``actions`` et
        ``service_path``. Sous ``entity_sets``, chaque liste porte son nom, et :
        - ``keys`` : les champs de la clé, qui désigne un enregistrement ;
        - ``properties`` : chaque champ, avec ``type``, ``nullable``, ``label``, ``max_length``,
          ``precision`` et ``scale`` ;
        - ``capabilities`` : ce que le service laisse faire (``creatable``, ``updatable``,
          ``deletable``...) ;
        - ``declared_capabilities`` : les noms de celles que le service a lui-même écrites ;
        - ``entity_type`` et ``label``.

        Quand le service ne dit rien, ``creatable``, ``updatable`` et ``deletable`` valent
        ``True`` : sans leur nom dans ``declared_capabilities``, rien ne prouve que l'écriture
        marche.

        Échoue quand le service répond par une erreur, et quand sa réponse n'est pas une
        description : une page de connexion, souvent.

        Exemple :
        | ${meta}=    `Get Odata Metadata`    /sap/opu/odata/sap/SEPMRA_SHOP    alias=a4h
        | Dictionary Should Contain Key    ${meta}[entity_sets]    Products
        | Log    ${meta}[entity_sets][Products][keys]
        """
        session = self._session(alias)
        key = service_path.rstrip("/")
        if not _as_bool(refresh) and key in session.metadata_cache:
            return session.metadata_cache[key]
        status, _, body = self._request(
            alias, "GET", key + "/$metadata", None,
            headers={"Accept": "application/xml"})
        try:
            parsed = odata_metadata.parse_metadata(
                body.decode("utf-8-sig", errors="replace"))
        except ValueError as err:
            raise AssertionError(
                "%s (service '%s', statut %d)." % (err, service_path, status))
        parsed["service_path"] = key
        session.metadata_cache[key] = parsed
        return parsed

    def find_odata_property_by_label(self, service_path: ODataServicePathInput, label: str,
                                     alias: str = "default",
                                     entity_set: Optional[str] = None
                                     ) -> list[dict[str, Any]]:
        """Retrouve le nom technique d'un champ OData à partir de son libellé.

        L'écran affiche un libellé, une requête OData veut un nom technique. Le keyword fait le
        lien, dans la description que rend `Get Odata Metadata`.

        Arguments :
        - ``service_path`` : le chemin du service, ``/sap/opu/odata/sap/SEPMRA_SHOP`` par exemple.
        - ``label`` : le libellé, majuscules ou non. Un libellé identique l'emporte ; sans lui, ceux
          qui contiennent le texte sont pris.
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``entity_set`` : pour ne chercher que dans une liste du service, ``Products`` par exemple.

        Rend une liste de dictionnaires, un par champ trouvé : ``entity_set``, ``property`` (le nom
        technique), ``label``, ``type`` et ``match`` (``exact`` ou ``partial``). Un même libellé
        sert souvent dans plusieurs listes : donner ``entity_set``, ou vérifier la longueur du
        résultat avant de prendre le premier.

        Échoue quand rien ne correspond, en citant une vingtaine de libellés du service. Seuls les
        libellés écrits dans l'attribut ``sap:label`` sont lus : un service qui les décrit
        autrement, en version 4 surtout, fait échouer la recherche.

        Exemple :
        | ${hits}=    `Find Odata Property By Label`    /sap/opu/odata/sap/SEPMRA_SHOP    Price
        | ...    alias=a4h    entity_set=Products
        | Should Be Equal    ${hits}[0][property]    Price
        """
        metadata = self.get_odata_metadata(service_path, alias=alias)
        candidates = odata_metadata.find_property_by_label(
            metadata, label, entity_set)
        if not candidates:
            known = odata_metadata.known_labels(metadata)
            raise AssertionError(
                "Aucune propriété au libellé « %s » dans '%s'%s. Libellés "
                "connus (extrait) : %s. Explorer avec Get Odata Metadata."
                % (label, service_path,
                   " (entity set %s)" % entity_set if entity_set else "",
                   ", ".join(known) if known else
                   "aucun (service sans sap:label)"))
        return candidates

    def list_odata_services(self, alias: str = "default",
                            catalog_path: Optional[str] = None,
                            max_pages: int = 100,
                            **query: str) -> list[dict[str, Any]]:
        """Donne les services OData inscrits au catalogue du système.

        SAP Gateway, le composant d'un système ABAP qui sert OData, tient ce catalogue. Pour voir
        ensuite ce qu'un service contient, prendre `Get Odata Metadata`.

        Arguments :
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``catalog_path`` : le chemin du catalogue, s'il n'est pas à sa place habituelle
          (``/sap/opu/odata/iwfnd/catalogservice;v=2/ServiceCollection``).
        - ``max_pages`` : quand le système découpe son catalogue en pages, combien en lire au plus
          (100 par défaut). S'il en reste, un avertissement le dit.
        - ``query`` : les options OData, en arguments nommés et sans leur ``$`` : ``top=10``.

        Rend une liste de dictionnaires, un par service : ``id``, ``title``, ``technical_name``,
        ``service_url`` et ``version``.

        Un service inscrit ne répond pas forcément : lire sa description le vérifie. ``service_url``
        est l'adresse complète écrite par le système. Si son hôte n'est pas celui de la session, les
        autres keywords la refusent : garder alors le chemin seul.

        Échoue quand le catalogue ne répond pas ; `Get Gateway Status` dit pourquoi.

        Exemple :
        | ${services}=    `List Odata Services`    alias=a4h
        | Should Not Be Empty    ${services}
        | Log    ${services}[0][technical_name]
        """
        path = catalog_path or gateway_status.CATALOG_SERVICE_PATH
        query.setdefault("format", "json")
        entries = self.get_odata_entities(path, alias=alias, follow_next=True,
                                          max_pages=int(max_pages), **query)
        return odata_metadata.simplify_catalog_entries(entries)

    def get_abap_software_components(self, alias: str = "default") -> dict[str, Any]:
        """Lit par HTTP la release d'un système ABAP et la liste de ses composants logiciels.

        Utile pour vérifier à quel système on parle avant d'y écrire, quand on n'a ni SAP GUI ni
        RFC. Avec une connexion RFC, `Get Rfc Connection Attributes` donne aussi la release.

        Arguments :
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire : ``release``, celle du composant de base ``SAP_BASIS`` (``754`` par
        exemple), et ``components``, où chaque composant porte son nom et un dictionnaire
        ``release``, ``sp_package``, ``sp_level`` (le niveau de support package) et ``description``.

        La lecture passe par le service des outils de développement ABAP, sous ``/sap/bc/adt``. Il
        doit être activé dans la transaction SICF, et l'utilisateur autorisé à le lire : sinon le
        keyword échoue avec le statut HTTP. Il échoue aussi quand une page de connexion arrive à la
        place de la liste.

        Exemple :
        | ${components}=    `Get Abap Software Components`    alias=a4h
        | Should Be Equal    ${components}[release]    754
        """
        _, _, body = self._request(alias, "GET", abap_components.COMPONENTS_PATH,
                                   headers={"Accept": abap_components.ATOM_FEED})
        components = abap_components.parse_adt_components(body)
        return {"release": abap_components.abap_release(components),
                "components": components}

    def get_cds_header_annotations(self, name: str,
                                   alias: str = "default") -> dict[str, Any]:
        """Lit les annotations écrites en tête d'une vue CDS, avec leur valeur.

        Une vue CDS est une vue de la base définie dans un source ABAP. Ses annotations,
        ``@Analytics.dataExtraction.enabled: true`` par exemple, disent à SAP comment s'en servir.

        Arguments :
        - ``name`` : le nom de la vue, ``SEPM_I_PurchaseOrder`` par exemple, majuscules ou non.
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire dont les clés sont en majuscules, avec des points :
        ``${annotations}[ANALYTICS.DATACATEGORY]`` vaut ``#DIMENSION``. Toutes les valeurs sont du
        texte, ``true`` et ``false`` compris : comparer au texte ``true``, jamais au booléen. Une
        annotation à plusieurs valeurs rend une liste, et une annotation écrite sans valeur rend
        ``true``. Celles des champs de la vue et celles mises en commentaire n'y sont pas.

        La lecture passe par le service des outils de développement ABAP, sous ``/sap/bc/adt`` : il
        doit être activé dans la transaction SICF, et l'utilisateur autorisé. Échoue avec le statut
        HTTP quand la vue n'existe pas ou que l'accès est refusé, et quand la réponse n'est pas le
        source d'une vue CDS.

        Exemple :
        | ${annotations}=    `Get Cds Header Annotations`    SEPM_I_PurchaseOrder    alias=a4h
        | Should Be Equal    ${annotations}[ABAPCATALOG.SQLVIEWNAME]    SEPM_IPO
        """
        _, _, body = self._request(alias, "GET", cds_source.ddl_source_path(name),
                                   headers={"Accept": "text/plain"})
        texte = body.decode("utf-8", "replace") if isinstance(body, bytes) else str(body)
        try:
            return cds_source.header_annotations(texte)
        except ValueError as err:
            raise AssertionError("Vue CDS %s : %s" % (name, err)) from err

    def get_http_response(self, path: str, alias: str = "default",
                          max_chars: int = 20000,
                          headers: Optional[dict] = None,
                          **query: str) -> dict[str, Any]:
        """Lit une adresse du système et rend la réponse entière, même quand c'est une erreur.

        Pour vérifier un refus, ou lire autre chose que de l'OData : une page HTML, un fichier. Là
        où `Get Odata` échoue sur une erreur, celui-ci la rend au test, qui doit donc regarder
        ``status``.

        Arguments :
        - ``path`` : le chemin à lire, à la suite de l'adresse de la session.
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``max_chars`` : combien de caractères garder du corps de la réponse (20000 par défaut).
        - ``headers`` : des en-têtes HTTP pour cette seule requête, dans un dictionnaire.
          ``{'Accept': 'text/html'}`` demande une page au lieu du JSON habituel.
        - ``query`` : les paramètres de l'adresse, en arguments nommés. Les options OData s'écrivent
          sans leur ``$``.

        Rend un dictionnaire :
        - ``status`` : le statut HTTP, un nombre, ou ``None`` quand rien n'a répondu ;
        - ``error`` : la cause, dans ce cas : système éteint, ou renvoi vers un autre serveur, que
          la session refuse de suivre ;
        - ``headers`` et ``body`` : les en-têtes, et le corps en texte ;
        - ``truncated`` : ``True`` quand le corps a été coupé ;
        - ``url`` : l'adresse lue.

        Échoue seulement quand la session n'existe pas, ou quand ``path`` est l'adresse d'un autre
        serveur. `Classify Http Response` dit ensuite ce que la réponse représente.

        Exemple :
        | ${response}=    `Get Http Response`    /sap/opu/odata/sap/SEPMRA_SHOP/Products('AR-FB-1000')    alias=a4h    max_chars=200
        | Should Be Equal As Integers    ${response}[status]    200
        """
        status, resp_headers, body, truncated, error, url = \
            self._probe_response(alias, path, query or None,
                                 max_chars=int(max_chars),
                                 extra_headers=headers)
        return {"status": status,
                "headers": {str(k): str(v) for k, v in resp_headers.items()},
                "body": body, "truncated": bool(truncated),
                "error": error, "url": url}

    def classify_http_response(self, response: dict) -> str:
        """Dit ce que représente une réponse HTTP : des données, une page de connexion, un refus, une
        adresse absente.

        Un statut seul peut tromper : une page de connexion arrive souvent en 200, comme des
        données. Le keyword regarde aussi les en-têtes et la forme du corps.

        Arguments :
        - ``response`` : le dictionnaire que rend `Get Http Response`. Une réponse de ``Wait For
          Response``, de la bibliothèque Browser, convient aussi.

        Rend un mot :
        - ``data`` : des données ;
        - ``login_page`` : une page HTML à la place des données ;
        - ``forbidden`` : un refus (403). SAP Gateway répond aussi cela pour un service qui n'existe
          pas ;
        - ``missing_route`` : une adresse absente (404) ;
        - ``unknown_route`` : sur SAP BTP, un 404 où aucune application ne se trouve derrière
          l'adresse ;
        - ``dialog`` : une autre erreur 4xx, expliquée en JSON ;
        - ``soap_fault`` : une erreur SOAP, quel que soit le statut ;
        - ``unreachable`` : aucune réponse ;
        - ``other`` : tout le reste, dont les erreurs 500.

        Devant un 404, lire aussi une adresse inventée sur le même serveur. Si elle donne le même
        mot, le 404 ne dit rien de la première.

        Exemple :
        | ${response}=    `Get Http Response`    /sap/opu/odata/sap/ZZ_NO_SUCH_SERVICE/$metadata    alias=a4h
        | ${family}=    `Classify Http Response`    ${response}
        | Should Be Equal    ${family}    forbidden
        """
        return gateway_status.classify_http_response(
            response.get("status"), response.get("headers"),
            response.get("body") or "")

    def get_odata_error(self, response: dict) -> dict[str, Any]:
        """Lit l'erreur que SAP Gateway a écrite dans une réponse refusée.

        À employer après `Get Http Response`. SAP y met un code, qu'un test peut vérifier, et un
        message traduit, bon à lire seulement.

        Arguments :
        - ``response`` : le dictionnaire que rend `Get Http Response`.

        Rend un dictionnaire :
        - ``status`` et ``code`` : le statut HTTP et le code d'erreur ;
        - ``message_identity`` : le code encore, quand c'est un message SAP (``/IWFND/MED/170`` pour
          un service inexistant) ; vide sinon ;
        - ``transaction_id`` et ``timestamp`` : ce que la Gateway a noté dans son journal pour cette
          requête. `Read Gateway Error Log` retrouve l'entrée avec ``transaction_id=`` ;
        - ``service_id`` et ``service_version`` : le service visé ;
        - ``message`` : le texte, dans la langue de la connexion.

        Échoue quand la réponse n'est pas une erreur (statut inférieur à 400, ou aucune réponse), et
        quand son corps n'est pas une erreur OData. Si ce corps a été coupé, relire avec un
        ``max_chars`` plus grand.

        Exemple :
        | ${response}=    `Get Http Response`    /sap/opu/odata/sap/ZZ_SAPFX11_20261007165335/$metadata    alias=gw11
        | ${error}=    `Get Odata Error`    ${response}
        | Should Be Equal    ${error}[message_identity]    /IWFND/MED/170
        """
        return odata_error.parse_odata_error(response)

    def get_gateway_status(self, alias: str = "default",
                           catalog_path: Optional[str] = None) -> dict[str, Any]:
        """Dit si SAP Gateway, le composant qui sert les services OData, répond, et sinon ce qui l'en
        empêche.

        À lire quand tous les services échouent à la fois. Pour arrêter la suite dans ce cas,
        prendre `Gateway Should Be Active`.

        Arguments :
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``catalog_path`` : ce qu'on lit pour juger ; sans lui, le catalogue des services de la
          Gateway.

        Rend un dictionnaire, et n'échoue pas quand la Gateway est en panne : ``status``,
        ``http_status``, ``detail`` (la cause), ``remediation`` (quoi faire), ``catalog_path`` et
        ``base_url``. ``status`` vaut :
        - ``ok`` : tout va bien ;
        - ``gateway_inactive`` : la Gateway n'est pas activée. L'activité ``/IWFND/IWF_ACTIVATE`` du
          paramétrage SAP (SPRO) l'active ;
        - ``auth_failed`` : utilisateur, mot de passe ou clé refusés ;
        - ``backend_auth_failed`` : la clé d'API est bonne, c'est le système derrière qui refuse.
          Changer la clé n'y ferait rien ;
        - ``forbidden`` ou ``catalog_not_found`` : accès interdit (403), catalogue absent (404) ;
        - ``identity_provider_redirect`` ou ``login_page`` : le système renvoie vers une page de
          connexion. Ouvrir la session en OAuth2 ;
        - ``unreachable``, ``server_error`` ou ``unexpected`` : aucune réponse, erreur 500, autre
          cas.

        Exemple :
        | ${gateway}=    `Get Gateway Status`    alias=a4h
        | Should Be Equal    ${gateway}[status]    ok
        """
        session = self._session(alias)
        path = catalog_path or gateway_status.CATALOG_SERVICE_PATH
        code, headers, excerpt, _, error, _ = self._probe_response(
            alias, path, {"format": "json", "top": "1"})
        result = gateway_status.classify_gateway_probe(
            code, excerpt, error, headers=headers,
            edge_credential=session.api_key_header is not None)
        result["catalog_path"] = path
        result["base_url"] = session.base_url
        return result

    def gateway_should_be_active(self, alias: str = "default",
                                 catalog_path: Optional[str] = None) -> None:
        """Vérifie que SAP Gateway, le composant qui sert les services OData, répond.

        À mettre dans le Suite Setup, juste après `Open Api Session` : une adresse fausse, un mot de
        passe refusé ou une Gateway éteinte se voit là, une seule fois, et non dans chaque test.
        Pour lire l'état sans échouer, prendre `Get Gateway Status` ; pour un système qui démarre,
        `Wait Until Api Available`.

        Arguments :
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``catalog_path`` : ce qu'on lit pour juger ; sans lui, le catalogue des services de la
          Gateway. Un système sans ce catalogue demande un autre chemin.

        Échoue en donnant l'état, la cause et le remède.

        Exemple :
        | `Gateway Should Be Active`    alias=a4h
        """
        result = self.get_gateway_status(alias=alias, catalog_path=catalog_path)
        if result["status"] != "ok":
            raise AssertionError(gateway_status.format_gateway_failure(result))

    def wait_until_api_available(self, alias: str = "default",
                                 path: Optional[str] = None,
                                 timeout: str = "2m",
                                 poll: str = "2s") -> dict[str, Any]:
        """Attend qu'un système SAP en train de démarrer réponde aux requêtes HTTP.

        Un système ABAP met plusieurs minutes à démarrer. Une fois qu'il tourne, `Gateway Should Be
        Active` vérifie la même chose sans attendre.

        Arguments :
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``path`` : ce qu'on lit pour juger ; sans lui, le catalogue des services de la Gateway.
        - ``timeout`` : combien de temps attendre au plus, 2 minutes par défaut.
        - ``poll`` : le temps entre deux lectures, 2 secondes par défaut.

        Rend un dictionnaire : ``available`` (``True``), ``waited_seconds`` (le temps attendu, en
        secondes) et ``status`` (``ok``).

        Échoue à la fin du délai, avec la dernière réponse et le remède. Une connexion refusée
        (utilisateur, mot de passe ou clé) échoue tout de suite, au premier refus : attendre n'y
        changerait rien, et SAP verrouille un compte après quelques échecs. Corriger les
        identifiants donnés à `Open Api Session`, puis relancer.

        Exemple :
        | `Wait Until Api Available`    alias=a4h    timeout=2m
        """
        secs = timestr_to_secs(timeout)
        step = timestr_to_secs(poll)
        target = path or gateway_status.CATALOG_SERVICE_PATH
        started = time.monotonic()
        last: dict[str, Any] = {"status": "unknown", "detail": "aucune sonde"}

        session = self._session(alias)

        def probe() -> bool:
            code, headers, excerpt, _, error, _ = self._probe_response(
                alias, target, {"format": "json", "top": "1"})
            last.clear()
            last.update(gateway_status.classify_gateway_probe(
                code, excerpt, error, headers=headers,
                edge_credential=session.api_key_header is not None))
            if last["status"] == "auth_failed":
                # Relire compterait un échec de connexion de plus sur le compte.
                raise AssertionError(
                    "Connexion refusée (sonde %s) : arrêt dès la première "
                    "réponse, sans attendre %s. Insister ne la fera pas "
                    "accepter, et SAP verrouille un compte après quelques "
                    "échecs.\n%s" % (target, timeout,
                                     gateway_status.format_gateway_failure(last)))
            return last["status"] == "ok"

        if not poll_until(probe, secs, max(0.1, step)):
            raise AssertionError(
                "API toujours indisponible après %s (sonde %s).\n%s"
                % (timeout, target, gateway_status.format_gateway_failure(last)))
        return {"available": True,
                "waited_seconds": round(time.monotonic() - started, 2),
                "status": "ok"}

    def lookup_business_term(self, term: str, domain: Optional[str] = None,
                             threshold: float = 0.8) -> dict[str, Any]:
        """*DEPRECATED.* Prendre ``Lookup Business Term`` de ``sapfx_common.vocabulary``, qui rend le
        même résultat.

        Donne le nom technique SAP d'un terme métier, en français ou en anglais : ``fournisseur`` et
        ``vendor`` mènent au champ ``LIFNR`` de la table ``LFA1``. Rien n'est lu dans SAP. La
        recherche se fait dans un petit vocabulaire livré avec la bibliothèque : achats, ventes,
        finance et modèle de démonstration des vols. Pour changer de keyword, importer
        ``Library    sapfx_common.vocabulary`` ; celui-ci sera retiré.

        Arguments :
        - ``term`` : le terme cherché. Un synonyme ou le nom du champ ABAP convient aussi.
        - ``domain`` : pour ne chercher que dans un module SAP : ``MM``, ``SD``, ``FI`` ou
          ``FLIGHT``.
        - ``threshold`` : la ressemblance exigée, de 0 à 1. La valeur par défaut, 0.8, refuse les
          termes approchants.

        Rend un dictionnaire : ``canonical``, ``abap_field``, ``table``, ``domain``, ``synonyms``,
        ``description``, ``score`` et ``matched_via``.

        Échoue quand aucun terme n'est assez proche, ou quand plusieurs se valent, en les citant.

        Exemple :
        | ${entry}=    `Lookup Business Term`    customer
        | Should Be Equal    ${entry}[abap_field]    KUNNR
        """
        return lookup_as_dict(term, domain=domain, threshold=float(threshold))
