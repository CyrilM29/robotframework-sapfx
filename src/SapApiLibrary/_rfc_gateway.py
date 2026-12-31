"""Mixin de la supervision de la Gateway SAP par RFC : `Read Gateway Error Log`,
`Get Gateway Error Log Entry`, `Wait For Gateway Error Log Entry`,
`Get Gateway Service Registration`, `Gateway Service Should Be Registered`
et `Get Icf Node Activation`.

Né du scénario 11 (2026-10-07, a4h, release 754) : la bibliothèque savait
dire si la Gateway répond (`Get Gateway Status`) et ce qu'un service déclare
(`Get Odata Metadata`), pas ce que la Gateway a ENREGISTRÉ (le registre
``/IWFND/I_MED_SRH`` que montre ``/IWFND/MAINT_SERVICE``) ni ce qu'elle a
JOURNALISÉ (le journal ``/IWFND/SU_ERRLOG`` que montre ``/IWFND/ERROR_LOG``).
Le journal regroupe les erreurs identiques : on y retrouve une requête par
son URI, jamais par un compte d'entrées. Logique pure dans
``sapfx_common.gateway_log``.

Typed.
"""
from __future__ import annotations

import time
from typing import Any, Optional

from robot.utils import timestr_to_secs

from sapfx_common import gateway_log
from sapfx_common.rfc_reads import build_options

from ._rfc_users import RfcUserKeywords


class RfcGatewayKeywords(RfcUserKeywords):
    """Mixin de :class:`SapApiLibrary` : registre et journal de la Gateway."""

    def read_gateway_error_log(self, alias: str = "default", uri_contains: Optional[str] = None,
                               message_id: Optional[str] = None, user: Optional[str] = None,
                               since: Optional[str] = None,
                               transaction_id: Optional[str] = None) -> list[dict[str, Any]]:
        """Lit le journal des erreurs que SAP Gateway a rencontrées en servant des services OData.

        SAP Gateway est le composant de SAP qui répond aux applications web en OData. Son journal,
        visible à l'écran par la transaction ``/IWFND/ERROR_LOG``, donne la cause d'un appel refusé
        quand l'application n'affiche qu'une erreur vague. Pour suivre une seule requête, prendre
        `Get Gateway Error Log Entry`.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`). C'est le
          premier argument : nommer tous les autres.
        - ``uri_contains`` : un morceau de l'adresse appelée, sans tenir compte des majuscules.
        - ``message_id`` : l'identifiant du message, ``/IWFND/MED/170`` par exemple.
        - ``user`` : l'utilisateur dont la requête a échoué.
        - ``since`` : ne rien lire avant ce moment, à l'heure du serveur, au format ``AAAA-MM-JJ
          hh:mm:ss`` ou ``AAAAMMJJhhmmss``. `Get Abap System Time` rend cette heure sous la clé
          ``at``.
        - ``transaction_id`` : l'identifiant de l'appel, celui que rend `Get Odata Error`.

        Rend une liste d'entrées, la plus récente à la fin. Les clés les plus utiles :
        - ``identity`` : l'identifiant du message ;
        - ``count`` : le nombre de fois où l'erreur s'est produite ;
        - ``first_seen`` et ``last_seen`` : la première et la dernière fois ;
        - ``request_uri``, ``service_name`` et ``user`` : la requête, le service et l'utilisateur ;
        - ``logged_http_status`` : le statut noté par SAP, parfois différent de celui que
          l'application a reçu ;
        - ``transaction_id`` : l'identifiant de l'appel.

        SAP regroupe la même erreur répétée : elle augmente ``count``, et n'ouvre une nouvelle
        entrée qu'après un certain temps. La longueur de la liste ne compte donc pas les erreurs.
        Aucune erreur trouvée rend une liste vide, sans échec.

        Exemple :
        | ${entries}=    `Read Gateway Error Log`    alias=gw11    message_id=/IWFND/MED/170
        | Should Not Be Empty    ${entries}
        """
        options = build_options([("USERNAME", user.strip().upper() if user else None)])
        if since:
            # filtré CÔTÉ SERVEUR (borne numérique, sans joker) : le journal
            # garde 14 jours d'entrées de tous les acteurs du système
            options.append(("AND " if options else "") + "TIMESTAMP GE %s" % gateway_log.iso_to_sap_timestamp(since))
        rows = self.read_rfc_table(gateway_log.ERROR_LOG_TABLE, gateway_log.ERROR_LOG_FIELDS,
                                   alias=alias, options=options or None)
        entries = [gateway_log.normalize_error_entry(r) for r in rows]
        return gateway_log.select_entries(entries, uri_contains=uri_contains, identity=message_id,
                                          since=since, transaction_id=transaction_id)

    def get_gateway_error_log_entry(self, uri_contains: str, alias: str = "default",
                                    since: Optional[str] = None) -> dict[str, Any]:
        """Retrouve l'erreur que SAP Gateway a notée pour une requête précise.

        À lire avant puis après l'appel OData que le test provoque. L'entrée n'existait pas et
        ``count`` vaut 1 : l'erreur est nouvelle. ``count`` a augmenté : la même adresse a échoué
        une fois de plus. Pour lire tout le journal, prendre `Read Gateway Error Log`
        ; pour laisser à SAP le temps d'écrire, `Wait For Gateway Error Log Entry`.

        Arguments :
        - ``uri_contains`` : un morceau de l'adresse appelée, assez précis pour ne désigner qu'une
          requête. Les majuscules ne comptent pas.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``since`` : ne rien lire avant ce moment, à l'heure du serveur, au format ``AAAA-MM-JJ
          hh:mm:ss``.

        Rend un dictionnaire. ``found`` dit si l'erreur existe ; si oui, il porte aussi les clés de
        `Read Gateway Error Log`, dont ``identity``, ``count`` et ``last_seen``. SAP étale parfois
        une même adresse sur plusieurs entrées : le keyword rend la plus récente, et ``count``
        additionne toutes les fois.

        Une entrée absente ne fait pas échouer le keyword. Un morceau d'adresse qui désigne deux
        requêtes différentes, ou la même faite par deux utilisateurs, le fait échouer en les
        nommant : allonger ce morceau, ou donner ``since``.

        Exemple :
        | ${entry}=    `Get Gateway Error Log Entry`    ZZ_SAPFX11_20261007165335    alias=gw11
        | Should Be Equal    ${entry}[identity]    /IWFND/MED/170
        """
        if not str(uri_contains or "").strip():
            raise ValueError("Get Gateway Error Log Entry : le fragment d'URI est vide, "
                             "il désignerait tout le journal.")
        entry = gateway_log.single_entry(
            self.read_gateway_error_log(alias=alias, uri_contains=uri_contains, since=since), uri_contains)
        return {"found": False, "uri_contains": uri_contains} if entry is None else {"found": True, **entry}

    def wait_for_gateway_error_log_entry(self, uri_contains: str, minimum_count: int = 1,
                                         timeout: str = "30s", poll: str = "1s",
                                         alias: str = "default", since: Optional[str] = None) -> dict[str, Any]:
        """Attend que SAP Gateway ait noté l'erreur d'une requête, et la rend.

        À poser après un appel OData dont on attend l'échec, car SAP n'écrit pas toujours son
        journal dans l'instant. Le journal est relu jusqu'à ce que l'entrée apparaisse.

        Arguments :
        - ``uri_contains`` : un morceau de l'adresse appelée, assez précis pour ne désigner qu'une
          requête.
        - ``minimum_count`` : le nombre de fois où l'erreur doit s'être produite, 1 par défaut.
          Quand l'entrée existait déjà, donner l'ancien ``count`` plus un.
        - ``timeout`` : combien de temps attendre au plus, 30 secondes par défaut.
        - ``poll`` : le temps entre deux lectures.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``since`` : ne rien lire avant ce moment, à l'heure du serveur, au format ``AAAA-MM-JJ
          hh:mm:ss``.

        Rend l'entrée, comme `Get Gateway Error Log Entry`.

        Échoue à la fin du délai, en disant si l'entrée est absente ou si son compteur est trop bas.
        Échoue aussitôt si le morceau d'adresse désigne plusieurs requêtes.

        Exemple :
        | ${entry}=    `Wait For Gateway Error Log Entry`    ZZ_SAPFX11_20261007165335    alias=gw11    timeout=30s
        | Should Be True    ${entry}[count] >= 1
        """
        wanted = int(minimum_count)
        deadline = time.monotonic() + timestr_to_secs(timeout)
        step = timestr_to_secs(poll)
        while True:
            last = self.get_gateway_error_log_entry(uri_contains, alias=alias, since=since)
            if last["found"] and int(last["count"]) >= wanted:
                return last
            if time.monotonic() >= deadline:
                state = ("absente" if not last["found"]
                         else "présente avec un compteur de %s" % last["count"])
                raise AssertionError(
                    "Aucune entrée du journal d'erreurs Gateway pour %r avec un compteur d'au moins %d "
                    "après %s : dernière lecture, entrée %s." % (uri_contains, wanted, timeout, state))
            time.sleep(step)

    def get_gateway_service_registration(self, service_name: str, version: int = 1,
                                         namespace: str = "", alias: str = "default") -> dict[str, Any]:
        """Dit si un service OData v2 est enregistré dans SAP Gateway, dans la version demandée.

        Un service OData v2 doit être enregistré dans SAP Gateway avant de répondre (transaction
        ``/IWFND/MAINT_SERVICE``). Les services v4 ont un autre registre, que ce keyword ne lit pas.
        À lire quand un appel OData échoue, pour savoir si le service manque ou si le défaut est
        ailleurs. Lecture seule.

        Arguments :
        - ``service_name`` : le nom technique du service, ``SEPMRA_PROD_MAN`` par exemple.
        - ``version`` : la version du service, 1 par défaut.
        - ``namespace`` : l'espace de noms du service, ``/IWBEP/`` par exemple. Vide pour la plupart
          des services.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire :
        - ``found`` : vrai si cette version du service est enregistrée ;
        - ``active_version`` : vrai si l'enregistrement est actif ;
        - ``registrations`` : les enregistrements trouvés, avec leur identifiant et leur version ;
        - ``service_name``, ``namespace`` et ``version`` : ce qui a été cherché.

        Un service absent ne fait pas échouer le keyword ; pour cela, prendre `Gateway Service
        Should Be Registered`. Un service enregistré peut ne pas répondre, si son adresse est
        désactivée par exemple : `Get Odata Metadata` prouve qu'il répond, `Get Icf Node Activation`
        que son adresse est active.

        Exemple :
        | ${reg}=    `Get Gateway Service Registration`    SEPMRA_PROD_MAN    alias=gw11
        | Should Be True    ${reg}[active_version]
        """
        name = str(service_name).strip().upper()
        if not name:
            raise ValueError("Get Gateway Service Registration : le nom de service est vide.")
        rows = self.read_rfc_table(gateway_log.REGISTRY_TABLE, gateway_log.REGISTRY_FIELDS, alias=alias,
                                   options=build_options([("SERVICE_NAME", name)]))
        return gateway_log.registration_verdict(rows, name, version=int(version), namespace=namespace)

    def gateway_service_should_be_registered(self, service_name: str, version: int = 1,
                                             namespace: str = "", alias: str = "default") -> dict[str, Any]:
        """Vérifie qu'un service OData v2 est enregistré et actif dans SAP Gateway.

        À poser en tête d'une suite qui dépend d'un service : l'échec dit que le système n'est pas
        prêt, avant que les tests n'accusent l'application. L'enregistrement est celui de la
        transaction ``/IWFND/MAINT_SERVICE``.

        Arguments :
        - ``service_name`` : le nom technique du service, ``SEPMRA_PROD_MAN`` par exemple.
        - ``version`` : la version du service, 1 par défaut.
        - ``namespace`` : l'espace de noms du service, ``/IWBEP/`` par exemple. Vide pour la plupart
          des services.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend l'enregistrement, comme `Get Gateway Service Registration`.

        Échoue en disant ce qui manque : le service n'est pas enregistré dans cette version, ou il
        l'est sans version active. Un service enregistré peut encore ne pas répondre : `Get Odata
        Metadata` le vérifie.

        Exemple :
        | `Gateway Service Should Be Registered`    SEPMRA_PROD_MAN    alias=gw11
        """
        reg = self.get_gateway_service_registration(service_name, version=version, namespace=namespace,
                                                    alias=alias)
        if not reg["found"]:
            raise AssertionError(
                "Le service %s (version %d) n'est pas enregistré dans la Gateway (%s) : l'enregistrer "
                "par /IWFND/MAINT_SERVICE." % (reg["service_name"], reg["version"], gateway_log.REGISTRY_TABLE))
        if not reg["active_version"]:
            raise AssertionError(
                "Le service %s (version %d) est enregistré sans version active : %s."
                % (reg["service_name"], reg["version"],
                   ", ".join("%s=%s" % (r["identifier"], r["is_active_flag"]) for r in reg["registrations"])))
        return reg

    def get_icf_node_activation(self, path: str, host: str = "DEFAULT_HOST",
                                alias: str = "default") -> dict[str, Any]:
        """Dit si une adresse web de SAP est active, et sinon ce qui la bloque.

        SAP range ses adresses web dans un arbre, l'ICF, que l'on voit dans la transaction SICF.
        Chaque partie de l'adresse y est un nœud, actif ou non, et un nœud inactif coupe tout ce qui
        est dessous. À lire quand une page ou un service répond par une erreur 403 ou 404. Lecture
        seule.

        Arguments :
        - ``path`` : le chemin de l'adresse, ``/sap/opu/odata`` par exemple.
        - ``host`` : l'hôte virtuel où chercher ; ``DEFAULT_HOST``, celui par défaut, convient
          presque toujours.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire :
        - ``found`` : vrai si le chemin existe ; sinon ``missing`` donne la première partie
          introuvable ;
        - ``active`` : vrai si le dernier nœud du chemin est actif ;
        - ``inactive_ancestors`` : les nœuds inactifs placés au-dessus de lui ;
        - ``path``, ``host`` et ``node_guid`` : le chemin, l'hôte et l'identifiant du nœud.

        L'adresse est servie quand ``active`` est vrai et que ``inactive_ancestors`` est vide :
        vérifier les deux. Les services OData v2 partagent tous le nœud ``/sap/opu/odata`` ; pour
        l'un d'eux en particulier, prendre `Get Gateway Service Registration`.

        Exemple :
        | ${node}=    `Get Icf Node Activation`    /sap/opu/odata    alias=gw11
        | Should Be True    ${node}[active]
        | Should Be Empty    ${node}[inactive_ancestors]
        """
        root, segments = gateway_log.split_icf_path(path, default_host=host)
        result: dict[str, Any] = {"path": "/" + "/".join(segments).lower(), "host": root, "found": False,
                                  "active": False, "inactive_ancestors": [], "node_guid": "", "missing": ""}
        # La racine d'un hôte virtuel a pour parent FFFF… (mesuré sur a4h).
        parent, node = "F" * 25, ""
        chain: list[tuple[str, str, str]] = []
        for position, segment in enumerate([root] + segments):
            if position:
                parent = node  # le parent d'un segment est le nœud du segment précédent
            rows = self.read_rfc_table("ICFSERVICE", ["ICF_NAME", "ICFPARGUID", "ICFNODGUID"], alias=alias,
                                       options=build_options([(gateway_log.icf_name_field(segment), segment),
                                                              ("ICFPARGUID", parent)]))
            if not rows:
                result["missing"] = segment
                return result
            # le nom STOCKÉ (généré pour un nom long) est la clé d'ICFSERVLOC
            chain.append((segment, str(rows[0]["ICF_NAME"]).strip(), parent))
            node = str(rows[0]["ICFNODGUID"]).strip()
        states = []
        for segment, stored, par in chain:
            loc = self.read_rfc_table("ICFSERVLOC", ["ICF_NAME", "ICFPARGUID", "ICFACTIVE"], alias=alias,
                                      options=build_options([("ICF_NAME", stored), ("ICFPARGUID", par)]))
            states.append((segment, gateway_log.icf_activation(loc, segment)))
        result.update(found=True, node_guid=node, active=states[-1][1],
                      inactive_ancestors=[n for n, active in states[:-1] if not active])
        return result

