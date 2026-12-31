"""Mixin ecritures OData et fabrique de donnees de test.

`Post Odata` / `Patch Odata` / `Delete Odata` (protocole CSRF automatique,
``If-Match`` gere), et la fabrique : ``track=True`` memorise chaque entite
creee par session, `Ensure Odata Entity` cree seulement si absent,
`Delete Created Entities` nettoie en teardown (ordre inverse, rapport
JSON-safe). ``_entity_uri`` resout l'URI annoncee par le serveur contre le
SERVICE, pas la base de session (lecon cap-sflight 2026-08-19 : un
``Location`` relatif au service supprimait a la racine, 404 et donnee
laissee en place).

Extrait de ``SapApiLibrary.py`` (convention #13).
"""
from __future__ import annotations

import http.client
import json
import urllib.parse
from typing import Any, Optional

from sapfx_common import row_waits
from sapfx_common.argument_types import ODataPathInput

from robot.api import logger

from ._core import _ApiCore
from ._http import (
    _ApiSession,
    _as_bool,
    _header,
    _local_reference,
)


class OdataWriteKeywords(_ApiCore):
    """Mixin de :class:`SapApiLibrary` : ecritures et fabrique de donnees."""

    def post_odata(self, path: ODataPathInput, payload: Any, alias: str = "default",
                   track: bool = False, **query: str) -> Any:
        """Crée un enregistrement par un service OData.

        L'écriture vise un entity set (une liste d'enregistrements, ``Products`` par exemple), et
        SAP y ajoute une entité, c'est-à-dire un enregistrement. Pour ne créer que ce qui manque,
        prendre `Ensure Odata Entity` ; pour plusieurs écritures qui passent ensemble, `Post Odata
        Batch`.

        Arguments :
        - ``path`` : le chemin de l'entity set, à la suite de l'adresse de la session.
        - ``payload`` : les valeurs de l'enregistrement, en JSON ou dans un dictionnaire.
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``track`` : ``True`` retient l'enregistrement créé, et `Delete Created Entities` le
          supprime en fin de test.
        - ``query`` : des paramètres à ajouter à l'adresse, en arguments nommés.

        Rend la réponse du service, avec les valeurs que SAP a calculées : sous la clé ``d`` en
        version 2 (``${product}[d][Id]``), directement en version 4 (``${travel}[TravelUUID]``). Le
        dictionnaire est vide quand le service ne renvoie rien.

        Sans ``track``, l'enregistrement reste dans SAP. Quand le service ne dit pas où il l'a
        rangé, un avertissement demande de donner son chemin à `Register Created Entity`.

        Échoue quand SAP refuse, avec le statut HTTP et le début de la réponse, où se lit la raison.
        À la première écriture, la session demande d'abord le jeton de sécurité : à ``path``, puis à
        la racine du service si cette liste ne se lit pas.

        Exemple :
        | ${travel}=    `Post Odata`    /processor/Travel    {"Description": "Created by an example"}
        | ...    alias=cap
        | Should Not Be Empty    ${travel}[TravelUUID]
        """
        body = payload if isinstance(payload, (str, bytes)) else json.dumps(payload)
        status, headers, raw = self._write_request(alias, "POST", path, query, body)
        result: Any = {}
        if status != 204 and raw.strip():
            result = self._decode_json(raw, status, path)
        if _as_bool(track):
            session = self._session(alias)
            uri = self._entity_uri(session, result, headers,
                                   self._build_url(session, path, None))
            if uri:
                session.created_entities.append(uri)
                logger.info("Entité créée suivie pour nettoyage : %s" % uri)
            else:
                logger.warn(
                    "Post Odata track=True : impossible d'identifier l'URI de "
                    "l'entité créée (ni __metadata.uri, ni @odata.id, ni "
                    "Location) : appeler Register Created Entity avec son "
                    "chemin pour garantir le nettoyage.")
        return result

    def patch_odata(self, path: ODataPathInput, payload: Any, alias: str = "default",
                    if_match: Optional[str] = "*", **query: str) -> Any:
        """Modifie des champs d'un enregistrement par un service OData.

        Seuls les champs donnés changent. SAP ne garde pas leur ancienne valeur pour le test : la
        lire avant avec `Get Odata`, s'il faut la remettre à la fin.

        Arguments :
        - ``path`` : le chemin de l'enregistrement, avec sa clé (ce qui le distingue des autres)
          entre parenthèses : ``/sap/opu/odata/sap/SEPMRA_SHOP/Products('HT-1000')``.
        - ``payload`` : les champs à changer et leur nouvelle valeur, en JSON ou dans un
          dictionnaire.
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``if_match`` : l'ETag de l'enregistrement, un repère que le service change à chaque
          modification. Par défaut, ``*`` écrit dans tous les cas. Avec l'ETag lu juste avant
          (``@odata.etag`` en version 4), SAP refuse d'écraser le changement d'un autre. ``${NONE}``
          n'envoie rien.
        - ``query`` : des paramètres à ajouter à l'adresse, en arguments nommés.

        Rend un dictionnaire vide le plus souvent, sinon la réponse du service. Relire
        l'enregistrement avec `Get Odata` prouve que la valeur a changé.

        Échoue quand SAP refuse, avec le statut HTTP et le début de la réponse : 404 pour une clé
        inconnue, 412 pour un ETag dépassé.

        Exemple :
        | `Patch Odata`    ${path}    {"Description": "Changed by an example"}    alias=cap
        | ${travel}=    `Get Odata`    ${path}    alias=cap
        | Should Be Equal    ${travel}[Description]    Changed by an example
        """
        body = payload if isinstance(payload, (str, bytes)) else json.dumps(payload)
        status, _, raw = self._write_request(
            alias, "PATCH", path, query, body,
            extra_headers=self._if_match_header(if_match))
        if status == 204 or not raw.strip():
            return {}
        return self._decode_json(raw, status, path)

    def delete_odata(self, path: ODataPathInput, alias: str = "default",
                     if_match: Optional[str] = "*", **query: str) -> Any:
        """Supprime un enregistrement par un service OData.

        La suppression est sans retour. Pour retirer en une fois tout ce qu'un test a créé, prendre
        `Post Odata` avec ``track=True``, puis `Delete Created Entities`.

        Arguments :
        - ``path`` : le chemin de l'enregistrement, avec sa clé entre parenthèses :
          ``/sap/opu/odata/sap/SEPMRA_SHOP/Products('HT-1000')``.
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``if_match`` : l'ETag de l'enregistrement, un repère que le service change à chaque
          modification. Par défaut, ``*`` supprime dans tous les cas ; l'ETag lu juste avant fait
          refuser la suppression si l'enregistrement a changé depuis. ``${NONE}`` n'envoie rien.
        - ``query`` : des paramètres à ajouter à l'adresse, en arguments nommés.

        Rend un dictionnaire vide le plus souvent, sinon la réponse du service.

        Échoue quand SAP refuse, avec le statut HTTP et le début de la réponse, et quand
        l'enregistrement n'existe pas (404).

        Exemple :
        | `Delete Odata`    ${path}    alias=cap
        | Run Keyword And Expect Error    *    `Get Odata`    ${path}    alias=cap
        """
        status, _, raw = self._write_request(
            alias, "DELETE", path, query, None,
            extra_headers=self._if_match_header(if_match))
        if status == 204 or not raw.strip():
            return {}
        return self._decode_json(raw, status, path)

    @staticmethod
    def _if_match_header(if_match: Optional[str]) -> Optional[dict[str, str]]:
        if if_match in (None, "", "None"):
            return None
        return {"If-Match": str(if_match)}

    def ensure_odata_entity(self, entity_path: ODataPathInput, payload: Any,
                            alias: str = "default",
                            create_path: Optional[str] = None,
                            track: bool = False) -> dict[str, Any]:
        """Crée un enregistrement par OData, seulement s'il n'existe pas encore.

        Pour préparer une donnée dont le test a besoin, sans se demander si un test précédent l'a
        déjà laissée. Un enregistrement présent reste tel quel, même quand ses valeurs diffèrent de
        ``payload`` : vérifier celles qui comptent, ou les poser avec `Patch Odata`.

        Arguments :
        - ``entity_path`` : le chemin de l'enregistrement, avec sa clé entre parenthèses :
          ``/sap/opu/odata/sap/SEPMRA_SHOP/Products('HT-1000')``.
        - ``payload`` : les valeurs à créer, clé comprise, en JSON ou dans un dictionnaire.
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``create_path`` : la liste où créer. Sans lui, ``entity_path`` sans sa clé.
        - ``track`` : ``True`` retient l'enregistrement pour `Delete Created Entities`, s'il vient
          d'être créé. Un enregistrement qui était déjà là n'est jamais retenu.

        Rend un dictionnaire : ``created`` (``True`` ou ``False``) et ``entity``, la réponse du
        service (sous la clé ``d`` en version 2).

        Échoue quand le service refuse la lecture ou la création, avec le statut HTTP et le début de
        la réponse.

        Exemple :
        | ${result}=    `Ensure Odata Entity`    /sap/opu/odata/sap/SEPMRA_SHOP/Products('AR-FB-1000')
        | ...    {"Id": "AR-FB-1000"}    alias=a4h
        | Should Not Be True    ${result}[created]
        """
        status, _, body = self._request(alias, "GET", entity_path, None,
                                        allowed_errors=(404,))
        if status != 404:
            return {"created": False,
                    "entity": self._decode_json(body, status, entity_path)}
        target = create_path or row_waits.entity_set_of(entity_path)
        if not target:
            raise ValueError(
                "Ensure Odata Entity : impossible de déduire l'entity set "
                "(le chemin ne finit pas par une clé '(…)') : fournir "
                "create_path.")
        entity = self.post_odata(target, payload, alias=alias, track=track)
        return {"created": True, "entity": entity}

    def register_created_entity(self, entity_path: str,
                                alias: str = "default") -> None:
        """Ajoute un enregistrement à la liste de ceux que `Delete Created Entities` supprimera.

        Utile pour une donnée créée autrement que par `Post Odata` avec ``track=True`` : par un
        écran, par `Post Odata Batch`, par un service qui ne dit pas l'adresse de ce qu'il crée.

        Arguments :
        - ``entity_path`` : le chemin de l'enregistrement, avec sa clé, tel que `Delete Odata` le
          prend.
        - ``alias`` : la session qui le supprimera (voir `Donner un nom à une connexion`).

        Le chemin est noté sans être vérifié : une clé fausse ne se voit qu'à la suppression. Donner
        le chemin seul, ou une adresse sur le même serveur que la session. Un chemin vide fait
        échouer.

        Exemple :
        | `Register Created Entity`    ${path}    alias=cap
        """
        path = str(entity_path).strip()
        if not path:
            raise ValueError("Register Created Entity : chemin vide.")
        self._session(alias).created_entities.append(path)

    def build_draft_entity_path(self, entity_set: str, key_field: str,
                                key_value: str,
                                active: str = "false") -> str:
        """Écrit le chemin d'un enregistrement sur un service OData qui travaille avec des brouillons.

        Beaucoup d'applications SAP Fiori enregistrent d'abord un brouillon, puis l'activent. Un
        même enregistrement a alors deux états, et sa clé dit lequel on vise :
        ``Travel(TravelUUID=...,IsActiveEntity=false)``. Le keyword assemble ce texte et n'appelle
        pas SAP.

        Arguments :
        - ``entity_set`` : le chemin de la liste, ``/processor/Travel`` par exemple.
        - ``key_field`` : le nom du champ clé, que donne `Get Odata Metadata`.
        - ``key_value`` : la valeur de la clé, reprise telle quelle. Une clé de type texte se donne
          avec ses apostrophes, ``'HT-1000'``.
        - ``active`` : ``false`` pour le brouillon (par défaut), ``true`` pour l'enregistrement
          actif.

        Rend le chemin, à donner à `Get Odata`, `Patch Odata` ou `Register Created Entity`. Un nom
        de liste ou de champ vide fait échouer.

        Une création sur un tel service donne un brouillon, que `Get Odata Count` ne compte pas : un
        nombre inchangé ne prouve donc pas que le nettoyage est fait. Certains services ABAP
        refusent aussi de supprimer un brouillon (422). Il s'abandonne alors par leur action
        ``Discard``, avec `Call Odata Function` et ``if_match=*``.

        Exemple :
        | ${path}=    `Build Draft Entity Path`    /processor/Travel    TravelUUID    ${travel}[TravelUUID]
        | Should End With    ${path}    IsActiveEntity=false)
        """
        path = str(entity_set).strip().rstrip("/")
        if not path:
            raise ValueError("Build Draft Entity Path : entity_set vide.")
        field = str(key_field).strip()
        if not field:
            raise ValueError("Build Draft Entity Path : key_field vide.")
        return "%s(%s=%s,IsActiveEntity=%s)" % (
            path, field, str(key_value).strip(), str(active).strip())

    def get_created_entities(self, alias: str = "default") -> list[str]:
        """Donne les enregistrements que `Delete Created Entities` supprimera.

        Ce sont ceux créés avec ``track=True`` par `Post Odata` ou `Ensure Odata Entity`, et ceux
        ajoutés par `Register Created Entity`. Utile pour vérifier, avant la fin du test, que rien
        n'a été oublié.

        Arguments :
        - ``alias`` : la session qui les a créés (voir `Donner un nom à une connexion`).

        Rend une liste d'adresses ou de chemins, dans l'ordre de création, vide quand rien n'est
        retenu. La liste vient de la mémoire de la session : elle ne dit pas si l'enregistrement
        existe encore dans SAP.

        Exemple :
        | ${created}=    `Get Created Entities`    alias=cap
        | Length Should Be    ${created}    1
        """
        return list(self._session(alias).created_entities)

    def delete_created_entities(self, alias: str = "default",
                                strict: bool = False) -> dict[str, Any]:
        """Supprime de SAP les enregistrements que la session a retenus, le dernier créé d'abord.

        À placer dans le teardown, avant `Close Api Session`. La session retient ce que `Post Odata`
        et `Ensure Odata Entity` créent avec ``track=True``, et ce qu'on lui donne par `Register
        Created Entity`. L'ordre inverse retire une ligne avant la commande qui la porte.

        Arguments :
        - ``alias`` : la session qui a créé les données (voir `Donner un nom à une connexion`).
        - ``strict`` : par défaut, une suppression refusée donne un avertissement et le test reste
          vert. ``True`` fait échouer, une fois toutes les suppressions tentées.

        Rend un dictionnaire : ``deleted``, la liste des adresses supprimées, et ``failed``, une
        liste de dictionnaires ``uri`` et ``error``.

        Une suppression refusée n'arrête pas les autres. L'enregistrement reste retenu : `Get Created
        Entities` le montre, et un second appel réessaie, une fois le verrou libéré par exemple.

        Un 404 vient parfois d'une ligne que SAP a supprimée avec la commande qui la portait :
        retenir la commande seule. Il vient aussi d'un service à brouillons, qui annonce une adresse
        où il ne répond pas. Donner alors le bon chemin à `Register Created Entity`, avec `Build
        Draft Entity Path`, au lieu de ``track=True``.

        Exemple :
        | ${report}=    `Delete Created Entities`    alias=cap    strict=True
        | Log    ${report}
        """
        session = self._session(alias)
        report: dict[str, Any] = {"deleted": [], "failed": []}
        for uri in reversed(session.created_entities[:]):
            try:
                self.delete_odata(uri, alias=alias)
            except (AssertionError, ValueError, OSError, http.client.HTTPException) as err:
                # Une adresse d'un autre serveur, une clé qui porte un espace ou une
                # connexion coupée ne disent rien des enregistrements suivants.
                report["failed"].append({"uri": uri, "error": str(err)[:300]})
            else:
                session.created_entities.remove(uri)
                report["deleted"].append(uri)
        if report["failed"]:
            logger.warn(
                "Delete Created Entities : %d suppression(s) en échec sur %d "
                "(détail dans le rapport retourné) ; ces enregistrements restent "
                "retenus, un second appel réessaie. Une URI suivie est celle "
                "que le SERVEUR a annoncée (Location / @odata.id / "
                "__metadata.uri) et elle n'est pas toujours adressable : un "
                "service OData v4 draft-enabled répond par exemple "
                "\"Travel.drafts('...')\" alors que seule la clé composite "
                "\"Travel(TravelUUID=...,IsActiveEntity=false)\" existe. Sur "
                "un 404, enregistrer le chemin qui répond avec Register "
                "Created Entity plutôt que de compter sur Post Odata "
                "track=True."
                % (len(report["failed"]),
                   len(report["failed"]) + len(report["deleted"])))
        else:
            logger.info("Delete Created Entities : %d entité(s) supprimée(s)."
                        % len(report["deleted"]))
        if report["failed"] and _as_bool(strict):
            raise AssertionError(
                "Delete Created Entities (strict) : %d suppression(s) en "
                "échec : %s" % (len(report["failed"]),
                                "; ".join(f["uri"] for f in report["failed"])))
        return report

    def _entity_uri(self, session: _ApiSession, payload: Any,
                    headers: Optional[dict],
                    request_url: Optional[str] = None) -> Optional[str]:
        """URI de l'entité créée : ``__metadata.uri`` (v2), ``@odata.id``
        (v4) ou en-tête ``Location`` ; ramenée en chemin relatif quand son
        origine diffère de la session (reverse-proxy).

        Une URI *relative* se résout contre l'URL de la REQUÊTE (RFC 3986),
        jamais contre la base de session : un service OData v4 répond
        ``Location: Travel.drafts('…')``, relatif au service. Recollée à la
        base, elle perdait son préfixe de service et la suppression partait
        sur la racine (404), laissant la donnée derrière elle alors que le
        ``$count`` des entités actives, lui, semblait restauré."""
        uri: Optional[str] = None
        if isinstance(payload, dict):
            envelope = payload.get("d", payload)
            if isinstance(envelope, dict):
                metadata = envelope.get("__metadata")
                if isinstance(metadata, dict):
                    uri = metadata.get("uri")
                uri = uri or envelope.get("@odata.id")
            if not uri:
                uri = payload.get("@odata.id")
        uri = uri or _header(headers, "Location")
        if not uri:
            return None
        uri = str(uri)
        if request_url and not uri.startswith(("http://", "https://")):
            uri = urllib.parse.urljoin(request_url, uri)
        return _local_reference(uri, session.base_url)
