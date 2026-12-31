"""Mixin lectures OData : GET, comptage, fonctions, ``$batch``, sondes.

`Get Odata` / `Get Odata Entities` (enveloppes v2 ``d.results`` et v4
``value`` detectees, pagination server-driven suivie sur demande),
`Get Odata Count`, `Call Odata Function`, `Post Odata Batch` (multipart
v2 ET v4, changeset atomique) et `Probe Odata Entity Sets` (la sonde
d'existence TOLERANTE : consigne statut HTTP et code technique OData par
entity set au lieu de s'arreter au premier refus).

Extrait de ``SapApiLibrary.py`` (convention #13).
"""
from __future__ import annotations

import json
import urllib.parse
from typing import Any, Optional, Literal

from robot.api import logger

from sapfx_common.robot_args import NameListInput
from sapfx_common.argument_types import ODataPathInput, ODataServicePathInput
from sapfx_common import robot_args, touch_log
from sapfx_common.cross_channel import odata_error_code
from sapfx_common.odata_batch import build_batch, parse_batch_response

from ._core import _ApiCore
from ._http import _BODY_EXCERPT, _as_bool, _header, _local_reference


class OdataReadKeywords(_ApiCore):
    """Mixin de :class:`SapApiLibrary` : les lectures du canal OData."""

    def get_odata(self, path: ODataPathInput, alias: str = "default",
                  **query: str) -> Any:
        """Lit une adresse OData et rend la réponse JSON du service telle quelle.

        C'est le keyword pour un seul enregistrement, désigné par sa clé. Pour une liste, `Get Odata
        Entities` rend directement les lignes ; pour un nombre, prendre `Get Odata Count` ; pour
        lire une erreur sans faire échouer le test, `Get Http Response`.

        Arguments :
        - ``path`` : le chemin à lire, clé comprise :
          ``/sap/opu/odata/sap/SEPMRA_SHOP/Products('HT-1000')``. Une adresse complète est acceptée
          sur le serveur de la session, refusée ailleurs.
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``query`` : les options OData, en arguments nommés et sans leur ``$`` :
          ``select=Id,Name``, ``expand=Supplier``, ``filter=Price gt 100``, ``orderby``, ``top``,
          ``skip``, ``search``, ``count``, ``inlinecount``, ``format``. Un autre nom part tel quel
          dans l'adresse.

        Rend un dictionnaire. En version 2, les champs sont sous la clé ``d``
        (``${product}[d][Name]``) ; en version 4, ils sont à la racine (``${travel}[Description]``).

        Échoue quand le service répond par une erreur, avec le statut HTTP (404 pour une clé
        inconnue) et le début de la réponse. Échoue aussi quand la réponse n'est pas du JSON : c'est
        souvent une page de connexion.

        Exemple :
        | ${product}=    `Get Odata`    /sap/opu/odata/sap/SEPMRA_SHOP/Products('AR-FB-1000')    alias=a4h
        | Should Be Equal    ${product}[d][Name]    Ring Binder - Green
        """
        status, _, body = self._request(alias, "GET", path, query)
        return self._decode_json(body, status, path)

    def get_odata_entities(self, path: ODataPathInput, alias: str = "default",
                           follow_next: bool = False, max_pages: int = 100,
                           **query: str) -> list:
        """Lit une liste OData et rend ses enregistrements, un dictionnaire par ligne.

        La forme est la même en version 2 et en version 4. Pour attendre une donnée qui tarde à
        paraître, prendre `Wait For Odata Entities` ; pour un nombre, `Get Odata Count`.

        Arguments :
        - ``path`` : le chemin de l'entity set (la liste),
          ``/sap/opu/odata/sap/SEPMRA_SHOP/Products`` par exemple.
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``follow_next`` : ``True`` lit aussi les pages suivantes, quand le service découpe sa
          réponse.
        - ``max_pages`` : avec ``follow_next``, combien de pages lire au plus (100 par défaut). S'il
          en reste, un avertissement le dit.
        - ``query`` : les options OData, en arguments nommés et sans leur ``$`` : ``top=5``,
          ``select=Id,Name``, ``filter=Price gt 100``.

        Rend une liste, vide quand rien ne correspond. Un chemin qui porte une clé rend une liste
        d'un seul élément.

        Le piège est la liste incomplète. Un service peut n'envoyer que ses premiers
        enregistrements : sans ``follow_next=True``, un avertissement le dit quand il annonce une
        suite. Un service qui coupe sans l'annoncer se démasque avec `Get Odata Count`.

        Échoue quand le service répond par une erreur, avec le statut HTTP et le début de la
        réponse.

        Exemple :
        | ${products}=    `Get Odata Entities`    /sap/opu/odata/sap/SEPMRA_SHOP/Products    alias=a4h
        | ...    top=5    select=Id,Name,Price
        | Dictionary Should Contain Key    ${products}[0]    Price
        | ${all}=    `Get Odata Entities`    /sap/opu/odata/sap/SEPMRA_SHOP/Products    alias=a4h
        | ...    select=Id    follow_next=True    max_pages=5
        """
        entities, next_link = self._read_first_page(path, alias, query)
        if not next_link:
            return entities
        if not _as_bool(follow_next):
            logger.warn(
                "Get Odata Entities : liste incomplète sur '%s', %d "
                "enregistrement(s) lu(s) et le service annonce une page "
                "suivante. follow_next=True lit la suite, Get Odata Count "
                "donne le nombre total." % (path, len(entities)))
            return entities
        session = self._session(alias)
        base_for_join = self._build_url(session, path, None)
        pages = 1
        while next_link:
            if pages >= int(max_pages):
                logger.warn(
                    "Lecture de '%s' tronquée à %d page(s) (%d entités lues), "
                    "un lien de page suivante reste non suivi : augmenter "
                    "max_pages pour tout lire." % (path, pages, len(entities)))
                break
            target = urllib.parse.urljoin(
                base_for_join, _local_reference(next_link, session.base_url))
            status, _, body = self._request(alias, "GET", target, None)
            payload = self._decode_json(body, status, target)
            entities.extend(self._extract_entities(payload, target))
            next_link = self._next_link(payload)
            pages += 1
        return entities

    def _read_first_page(self, path: str, alias: str,
                         query: dict[str, str]) -> tuple[list, Optional[str]]:
        """Les enregistrements de la première page, et le lien de la suivante quand le
        service en annonce une."""
        payload = self.get_odata(path, alias=alias, **query)
        return self._extract_entities(payload, path), self._next_link(payload)

    @staticmethod
    def _extract_entities(payload: Any, path: str) -> list:
        if isinstance(payload, dict):
            envelope = payload.get("d", payload)
            if isinstance(envelope, dict) and isinstance(
                    envelope.get("results"), list):
                return list(envelope["results"])
            if isinstance(payload.get("value"), list):
                return list(payload["value"])
            return [envelope]
        if isinstance(payload, list):
            return list(payload)
        raise AssertionError(
            "Réponse OData inattendue pour '%s' : ni enveloppe v2 (d.results) "
            "ni v4 (value), reçu %r" % (path, type(payload).__name__))

    @staticmethod
    def _next_link(payload: Any) -> Optional[str]:
        """Lien de page suivante server-driven : ``d.__next`` (v2) ou
        ``@odata.nextLink`` (v4), ``None`` sinon."""
        if not isinstance(payload, dict):
            return None
        envelope = payload.get("d")
        if isinstance(envelope, dict) and envelope.get("__next"):
            return str(envelope["__next"])
        link = payload.get("@odata.nextLink")
        return str(link) if link else None

    def get_odata_count(self, entity_path: ODataPathInput, alias: str = "default",
                        **query: str) -> int:
        """Compte les enregistrements d'une liste OData, sans les lire.

        Le service compte lui-même : le résultat porte sur toute la liste, même quand `Get Odata
        Entities` n'en rend qu'une page.

        Arguments :
        - ``entity_path`` : le chemin de l'entity set (la liste),
          ``/sap/opu/odata/sap/SEPMRA_SHOP/Products`` par exemple. Le keyword ajoute ``/$count`` au
          bout : un filtre écrit dans le chemin ne marcherait pas.
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``query`` : les options OData, en arguments nommés et sans leur ``$``, le filtre surtout :
          ``filter=Price gt 100``.

        Rend un nombre entier, 0 compris.

        Échoue quand le service répond par une erreur, et quand sa réponse n'est pas un nombre. Dans
        ce second cas, le message montre le début du texte reçu : une page de connexion, le plus
        souvent. Sur un service à brouillons, le compte ne porte que sur les enregistrements actifs.

        Exemple :
        | ${count}=    `Get Odata Count`    /sap/opu/odata/sap/SEPMRA_SHOP/Products    alias=a4h
        | ${expensive}=    `Get Odata Count`    /sap/opu/odata/sap/SEPMRA_SHOP/Products    alias=a4h
        | ...    filter=Price gt 100
        | Should Be True    ${expensive} <= ${count}
        """
        path = "%s/$count" % entity_path.rstrip("/")
        status, _, body = self._request(alias, "GET", path, query,
                                        headers={"Accept": "text/plain"})
        text = body.decode("utf-8-sig", errors="replace").strip()
        # Le texte ENTIER doit être l'entier : extraire les chiffres d'une
        # réponse quelconque (page de login HTML, message d'erreur) fabriquerait
        # un comptage plausible et donc un faux positif de test silencieux.
        if not text.isdigit():
            raise AssertionError(
                "$count sur '%s' n'a pas retourné un entier (statut %d) : %r "
                "(réponse non numérique : page de login ou d'erreur ? "
                "vérifier base_url, l'authentification et le chemin)."
                % (entity_path, status, text[:_BODY_EXCERPT]))
        return int(text)

    def call_odata_function(self, path: ODataPathInput, method: Literal["GET", "POST"] = "GET",
                            payload: Any = None, alias: str = "default",
                            csrf_fetch_path: Optional[str] = None,
                            if_match: Optional[str] = None,
                            **query: str) -> Any:
        """Appelle une fonction ou une action publiée par un service OData, pour réceptionner une
        commande par exemple.

        Certaines opérations SAP ne sont ni la lecture ni l'écriture d'une liste. Le service les
        publie sous le nom de *function import* en version 2, de fonction (qui lit) ou d'action (qui
        modifie SAP) en version 4. `Get Odata Metadata` donne leurs noms.

        Arguments :
        - ``path`` : le chemin du service, suivi du nom de l'opération.
        - ``method`` : ``GET`` pour lire (par défaut), ``POST`` pour modifier.
        - ``payload`` : ce que l'opération attend dans le corps de la requête, en JSON ou dans un
          dictionnaire. Ignoré avec ``GET``.
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``csrf_fetch_path`` : avant le premier ``POST`` d'une session, où demander le jeton de
          sécurité. Sans lui, à ``path``, sans aucun paramètre, puis à la racine du service si cette
          lecture est refusée.
        - ``if_match`` : l'ETag de l'enregistrement visé, le repère de sa version. À donner quand
          SAP répond par un statut 428 ; ``*`` convient.
        - ``query`` : les paramètres de l'opération, en arguments nommés. Un texte se donne entre
          apostrophes : ``PurchaseOrder='300000001'``.

        Rend la réponse JSON du service, un dictionnaire vide quand il ne renvoie rien.

        Échoue quand SAP refuse, avec le statut HTTP et le début de la réponse. Une action modifie
        SAP, et la session ne retient pas ce qu'elle crée : `Register Created Entity` l'ajoute au
        nettoyage.

        Exemple :
        | ${response}=    `Call Odata Function`    /sap/opu/odata/sap/SEPMRA_PO_MAN/SEPMRA_C_PO_PurOrdGoodsreceipt
        | ...    method=POST    csrf_fetch_path=/sap/opu/odata/sap/SEPMRA_PO_MAN/    alias=a4h
        | ...    PurchaseOrder='${purchase_order}'    DraftUUID=guid'00000000-0000-0000-0000-000000000000'
        | ...    IsActiveEntity=true
        | Log    ${response}[d][PurchaseOrderOverallStatus]
        """
        # `csrf_fetch_path` désigne une adresse sûre pour le GET nu qui demande le jeton : envoyé sur
        # une fonction non liée à paramètres obligatoires, il échoue (« Invalid Function Import
        # Parameter ») et coûte une requête de plus à la racine du service.
        # `if_match` existe parce qu'une action RAP liée comme `Discard` répond 428 sans `If-Match`,
        # alors que `DELETE` sur le brouillon est refusé en 422.
        verb = str(method).upper().strip()
        if verb == "GET":
            return self.get_odata(path, alias=alias, **query)
        body = None
        if payload is not None:
            body = payload if isinstance(payload, (str, bytes)) else json.dumps(payload)
        extra = None if if_match in (None, "", "None") else {"If-Match": str(if_match)}
        status, _, raw = self._write_request(
            alias, verb, path, query, body, extra_headers=extra,
            csrf_fetch_path=csrf_fetch_path)
        if status == 204 or not raw.strip():
            return {}
        return self._decode_json(raw, status, path)

    def post_odata_batch(self, service_path: ODataServicePathInput, operations: Any,
                         alias: str = "default", atomic: bool = True,
                         fail_on_error: bool = True) -> list[dict[str, Any]]:
        """Envoie plusieurs opérations OData en une seule requête, avec des écritures qui passent
        toutes ou aucune.

        Cet envoi groupé s'appelle un batch, et le groupe d'écritures liées un changeset. Il sert à
        poser un jeu de données complet. Pour une seule création, prendre `Post Odata`.

        Arguments :
        - ``service_path`` : le chemin du service, ``/sap/opu/odata/sap/SEPMRA_SHOP`` par exemple.
        - ``operations`` : une liste de dictionnaires, ou la même liste en JSON. Chacun porte
          ``method`` (``GET``, ``POST``, ``PATCH``, ``PUT``, ``MERGE``, ``DELETE``) et ``path``, à
          partir du service (``Products('HT-1000')``) ; au besoin ``payload`` et ``headers``.
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``atomic`` : par défaut, une écriture refusée annule toutes les autres. ``False`` les rend
          indépendantes.
        - ``fail_on_error`` : par défaut, une seule opération refusée fait échouer le keyword.
          ``False`` rend les réponses, à vérifier dans le test.

        Rend la liste des réponses, des dictionnaires ``status``, ``reason``, ``headers``, ``body``
        et ``json``.

        Les réponses suivent l'ordre des opérations. Placer les lectures avant ou après toutes les
        écritures : un changeset n'en contient pas, et une lecture entre deux écritures est refusée
        avant tout envoi, sauf avec ``atomic=False``. Un changeset que SAP refuse ne rend qu'une
        réponse pour toutes ses écritures.

        Avec ``atomic=False``, les écritures acceptées restent dans SAP même quand le keyword
        échoue. La session ne retient aucune création d'un batch : passer par `Register Created
        Entity` pour le nettoyage.

        Exemple :
        | ${responses}=    `Post Odata Batch`    /sap/opu/odata/sap/SEPMRA_SHOP
        | ...    [{"method": "GET", "path": "Products/$count"}, {"method": "GET", "path": "Suppliers/$count"}]
        | ...    alias=a4h
        | Should Be Equal As Integers    ${responses}[0][status]    200
        """
        if isinstance(operations, str):
            try:
                operations = json.loads(operations)
            except json.JSONDecodeError as err:
                raise ValueError(
                    "Post Odata Batch : 'operations' n'est ni une liste ni du "
                    "JSON valide (%s)." % err)
        body, content_type = build_batch(operations, atomic=_as_bool(atomic))
        root = service_path.rstrip("/")
        status, headers, raw = self._write_request(
            alias, "POST", root + "/$batch", None, body,
            extra_headers={"Content-Type": content_type},
            csrf_fetch_path=root + "/")
        touch_log.record_batch("SapApiLibrary", root, operations)
        responses = parse_batch_response(raw, _header(headers, "Content-Type") or "")
        failures = [r for r in responses if r["status"] >= 400]
        if failures and _as_bool(fail_on_error):
            detail = "; ".join(
                "HTTP %d %s : %s" % (r["status"], r["reason"], r["body"][:120])
                for r in failures[:3])
            raise AssertionError(
                "$batch sur '%s' : %d opération(s) sur %d en échec (batch "
                "HTTP %d). Premières erreurs : %s"
                % (service_path, len(failures), len(responses), status, detail))
        return responses

    def probe_odata_entity_sets(self, service_path: ODataServicePathInput, entity_sets: NameListInput,
                                alias: str = "default",
                                max_entity_sets: int = 50) -> dict[str, Any]:
        """Compte plusieurs listes d'un service OData en une requête, en notant celles qui refusent de
        répondre.

        Pour faire le tour d'un service, ou voir ce qu'un utilisateur a le droit d'y lire. Une liste
        refusée ne fait pas échouer le test, à la différence de `Get Odata Count`. Rien n'est
        modifié dans SAP.

        Arguments :
        - ``service_path`` : le chemin du service, ``/sap/opu/odata/sap/SEPMRA_SHOP`` par exemple.
        - ``entity_sets`` : les listes à compter, séparées par des virgules (``Products,Suppliers``)
          ou dans une liste Robot. `Get Odata Metadata` donne leurs noms.
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``max_entity_sets`` : combien de listes compter au plus (50 par défaut).

        Rend un dictionnaire : ``service_path``, ``probed`` et ``truncated``. ``probed`` porte un
        dictionnaire par liste, dans l'ordre donné : ``entity_set``, ``status`` (le statut HTTP),
        ``reason``, ``count`` et ``error_code`` (le code d'erreur du service, vide sinon).

        Un ``count`` à ``None`` dit que la lecture a été refusée, un ``0`` que la liste est vide.
        ``truncated`` vaut ``True`` quand ``max_entity_sets`` a laissé des listes de côté.

        Échoue quand le service entier ne répond pas, ou quand il ne donne pas une réponse par
        liste.

        Exemple :
        | ${probe}=    `Probe Odata Entity Sets`    /sap/opu/odata/sap/SEPMRA_SHOP    Products,Suppliers    alias=a4h
        | Should Be Equal As Integers    ${probe}[probed][0][status]    200
        """
        names = robot_args.as_name_list(entity_sets, "entity_sets")
        try:
            limit = int(str(max_entity_sets).strip())
        except (TypeError, ValueError):
            limit = 0
        if limit < 1:
            raise AssertionError(
                "Probe Odata Entity Sets : max_entity_sets doit être un entier "
                "strictement positif.")
        kept, truncated = names[:limit], len(names) > limit
        if not kept:
            return {"service_path": service_path, "probed": [],
                    "truncated": truncated}
        operations = [{"method": "GET", "path": "%s/$count" % name}
                      for name in kept]
        responses = self.post_odata_batch(service_path, operations,
                                          alias=alias, fail_on_error=False)
        if len(responses) != len(kept):
            # Attribuer des verdicts à des réponses décalées serait pire que
            # de ne rien rendre : chaque entity set hériterait du statut du
            # voisin, et le rapport serait vert et faux.
            raise AssertionError(
                "Probe Odata Entity Sets : le $batch a renvoyé %d réponse(s) "
                "pour %d opération(s) ; les verdicts ne peuvent pas être "
                "attribués sans risque d'inversion."
                % (len(responses), len(kept)))
        probed: list[dict[str, Any]] = []
        for name, response in zip(kept, responses, strict=True):
            status = int(response.get("status", 0))
            body = str(response.get("body", "")).strip()
            count = int(body) if status < 400 and body.isdigit() else None
            probed.append({
                "entity_set": name,
                "status": status,
                "reason": str(response.get("reason", "")),
                "count": count,
                "error_code": odata_error_code(response.get("json")),
            })
        if truncated:
            logger.warn(
                "Probe Odata Entity Sets : sondage borné à %d entity set(s) "
                "sur %d ; les suivants restent NON sondés (jamais un compte "
                "nul) : augmenter max_entity_sets pour tout couvrir."
                % (limit, len(names)))
        return {"service_path": service_path, "probed": probed,
                "truncated": truncated}
