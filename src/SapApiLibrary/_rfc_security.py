"""Mixin des lectures de *posture de sécurité* par le canal RFC.

Ce que ces keywords ajoutent au canal : la configuration de sécurité d'un
système ABAP se lit par des paramètres de profil (``login/*``, ``gw/*``,
``rsau/*``, ``auth/*``) et par quelques tables d'administration, et aucun des
deux ne se laisse lire naïvement.

Le piège central, mesuré le 2026-08-29 sur les deux releases du poste :
``TH_GET_PARAMETER`` ne refuse PAS un paramètre inconnu. Il répond ``RC = 4``
et une chaîne vide, indiscernable d'un paramètre légitimement vide. Une
campagne qui lit la valeur sans regarder le code de retour est donc verte sur
un nom mal orthographié, et pire, elle affirme une absence de durcissement
qu'elle n'a jamais mesurée. `Read Profile Parameters` juge sur le code de
retour et rend ``unknown``, jamais une valeur vide ; `Profile Parameters
Should Be Defined` en fait une garde à poser en tête de campagne.

Logique pure (classification, verdicts, artefact, sentinelle) dans
``sapfx_common.security_baseline``, importable comme bibliothèque Robot par la
couche resources, sur le patron de ``sapfx_common.cross_channel``.

Ajouté à côté de `_rfc_reads.py` plutôt que dedans (convention #13).
"""
from __future__ import annotations

import json
from typing import Any, Iterable, Mapping, Optional

from sapfx_common import (
    rfc_tables,
    robot_args,
    security_baseline,
    security_inventory,
    user_provisioning,
)
from sapfx_common.robot_args import NameListInput, OptionalNameListInput

from ._rfc_extract import RfcExtractKeywords

#: Les comptes livrés par SAP dont l'état est un contrôle de sécurité en soi.
#: Universels (ils ne dépendent d'aucun site), donc un défaut de bibliothèque
#: et non du vocabulaire d'un projet ; surchargeable par l'appelant.
STANDARD_USERS = ("SAP*", "DDIC", "EARLYWATCH", "TMSADM", "SAPCPIC",
                  "SAPSUPPORT")


class RfcSecurityKeywords(RfcExtractKeywords):
    """Mixin de :class:`SapApiLibrary` : la posture de sécurité par RFC."""

    def _authorization_object_fields(self, authorization_object: str,
                                     alias: str) -> Optional[list[str]]:
        """Les champs que la cible déclare pour un objet d'autorisation (``TOBJ``),
        ``None`` si elle ne le connaît pas. Seul un objet trouvé est gardé pour la
        connexion : un objet absent est relu à chaque fois."""
        if not user_provisioning.fits_authorization_object(authorization_object):
            # plus long que TOBJ-OBJCT, il ne peut pas y être, et le chercher ferait
            # planter RFC_READ_TABLE côté serveur
            return None
        known: dict[str, list[str]] = self._rfc_connection_memory(alias).setdefault(
            "authorization_object_fields", {})
        if authorization_object not in known:
            columns = user_provisioning.AUTHORIZATION_FIELD_COLUMNS
            rows = self.read_rfc_table(
                "TOBJ", ["OBJCT", *columns], alias=alias,
                options="OBJCT = %s" % rfc_tables.abap_quote(authorization_object))
            if not rows:
                return None
            names = [str(rows[0].get(column, "")).strip() for column in columns]
            known[authorization_object] = [name for name in names if name]
        return known[authorization_object]

    def read_profile_parameters(self, parameters: NameListInput,
                                alias: str = "default") -> list[dict[str, Any]]:
        """Lit la valeur de réglages du serveur SAP, par exemple la longueur minimale des mots de
        passe.

        Un paramètre de profil est un réglage du serveur SAP, que l'on voit dans la transaction
        RZ11. Le keyword lit la valeur en vigueur, sans rien modifier. Pour refuser d'aller plus
        loin quand un paramètre n'a pas de valeur, prendre `Profile Parameters Should Be Defined`.

        Arguments :
        - ``parameters`` : les noms, en liste ou séparés par des virgules :
          ``login/min_password_lng``. Respecter les majuscules et les minuscules : ``LOGIN/...``
          n'est pas trouvé.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend une liste, dans l'ordre demandé, d'un dictionnaire par paramètre :
        - ``name`` : le nom ;
        - ``status`` : ``defined`` quand le paramètre a une valeur, ``unknown`` sinon ;
        - ``value`` : la valeur, toujours un texte (``6`` et non le nombre 6), ou ``None``.

        Un paramètre ``unknown`` ne vaut pas zéro : il est mal écrit, il n'existe pas dans cette
        version de SAP, ou personne ne l'a réglé. Le keyword ne dit pas lequel des trois.

        Exemple :
        | ${readings}=    `Read Profile Parameters`    login/min_password_lng,login/fails_to_user_lock
        | ...    alias=a4h
        | Should Be Equal    ${readings}[0][value]    6
        """
        # TH_GET_PARAMETER est sensible à la casse et rend RC=4 avec une chaîne vide pour un nom
        # inconnu ; d'où `as_name_list` (casse gardée) et jamais `as_field_list`. Un nom de plus de
        # 120 caractères est tronqué sans erreur.
        names = robot_args.as_name_list(parameters)
        if not names:
            raise ValueError(
                "Read Profile Parameters : aucun paramètre demandé. Passer une "
                "liste, une chaîne à virgules ou une liste-littérale.")
        readings = []
        for name in names:
            result = self.call_rfc("TH_GET_PARAMETER", alias=alias,
                                   PARAMETER_NAME=name)
            readings.append(security_baseline.classify_parameter(
                name, result.get("RC"), result.get("PARAMETER_VALUE")))
        return readings

    def profile_parameters_should_be_defined(self, parameters: NameListInput,
                                             alias: str = "default"
                                             ) -> list[dict[str, Any]]:
        """Vérifie que des réglages du serveur SAP ont bien une valeur, et rend ces valeurs.

        À poser en tête d'un contrôle de sécurité. Sans lui, un nom mal écrit ressemble à un réglage
        absent, et le test accuse le système au lieu de sa propre liste. Les paramètres de profil
        sont les réglages du serveur, visibles dans la transaction RZ11.

        Arguments :
        - ``parameters`` : les noms, en liste ou séparés par des virgules :
          ``login/min_password_lng``. Respecter les majuscules et les minuscules.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend la même liste que `Read Profile Parameters`, prête à être comparée aux valeurs
        attendues.

        Échoue en nommant les paramètres sans valeur. Trois causes possibles : une faute de frappe,
        une majuscule mise pour une minuscule, ou un paramètre que cette version de SAP ne connaît
        pas.

        Exemple :
        | ${readings}=    `Profile Parameters Should Be Defined`    rsau/enable,gw/acl_mode    alias=a4h
        | Should Be Equal    ${readings}[0][value]    1
        """
        readings = self.read_profile_parameters(parameters, alias=alias)
        unknown = [r["name"] for r in readings if r["status"] != "defined"]
        if unknown:
            raise AssertionError(
                f"{len(unknown)} paramètre(s) de profil sans valeur effective "
                f"sur cette cible : {', '.join(unknown)}.\n"
                f"Trois causes, aucune n'étant un défaut de durcissement : le "
                f"nom est mal orthographié, sa CASSE est fausse (le module est "
                f"sensible à la casse, LOGIN/... ne vaut pas login/...), ou le "
                f"paramètre est inconnu de cette release. Le module rend RC=4 "
                f"et une chaîne VIDE dans tous les cas, donc une lecture non "
                f"gardée les prendrait pour une valeur nulle.")
        return readings

    def read_standard_users_status(self, alias: str = "default",
                                   users: OptionalNameListInput = None,
                                   client: Optional[str] = None
                                   ) -> list[dict[str, Any]]:
        """Dit si les comptes livrés avec SAP existent et s'ils sont verrouillés.

        SAP installe des comptes que tout le monde connaît, ``SAP*`` et ``DDIC`` par exemple. Un
        contrôle de sécurité vérifie qu'ils ne servent plus. Le keyword lit leur état, sans essayer
        de se connecter ni rien modifier.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``users`` : les comptes à lire, en liste ou séparés par des virgules. Sans lui : ``SAP*``,
          ``DDIC``, ``EARLYWATCH``, ``TMSADM``, ``SAPCPIC`` et ``SAPSUPPORT``.
        - ``client`` : un numéro de mandant à recopier dans le résultat. Il ne change pas le mandant
          lu, qui reste celui de la connexion.

        Rend une liste d'un dictionnaire par compte demandé :
        - ``user`` et ``present`` : le nom en majuscules, et faux si le compte n'existe pas dans ce
          mandant ;
        - ``locked`` et ``reasons`` : vrai s'il est verrouillé, et par quoi ;
        - ``user_type``, ``user_group`` et ``last_logon`` : son type, son groupe et sa dernière
          connexion ;
        - ``uflag`` et ``client`` : le code de verrouillage de SAP et le mandant recopié.

        Un compte non verrouillé peut aussi être échu : `Read Account Usability` donne la réponse
        complète.

        Exemple :
        | ${accounts}=    `Read Standard Users Status`    alias=a4h    users=SAP*,DDIC
        | Should Be True    ${accounts}[0][present]
        """
        # la clause est découpée par `in_list_clauses` parce que RFC_READ_TABLE borne chaque ligne
        # d'OPTIONS à 72 caractères ; la liste par défaut en occupe 69.
        wanted = user_provisioning.normalize_names(users or STANDARD_USERS, "users")
        rows = self.read_rfc_table(
            "USR02", ["BNAME", "UFLAG", "CLASS", "USTYP", "TRDAT"],
            alias=alias,
            options=rfc_tables.in_list_clauses("BNAME", wanted))
        found = {str(row.get("BNAME", "")).strip(): row for row in rows}
        fiches = []
        for user in wanted:
            row = found.get(user)
            if row is None:
                fiches.append({"user": user, "present": False, "uflag": None,
                               "locked": None, "reasons": [],
                               "user_type": None, "user_group": None,
                               "last_logon": None, "client": client})
                continue
            lock = security_baseline.classify_user_lock(row.get("UFLAG"))
            fiches.append({
                "user": user,
                "present": True,
                "uflag": lock["uflag"],
                "locked": lock["locked"],
                "reasons": lock["reasons"],
                "user_type": str(row.get("USTYP", "")).strip(),
                "user_group": str(row.get("CLASS", "")).strip(),
                "last_logon": str(row.get("TRDAT", "")).strip(),
                "client": client,
            })
        return fiches

    def get_audit_configuration(self, alias: str = "default") -> dict[str, Any]:
        """Dit si le journal d'audit de sécurité de SAP est allumé et s'il a des filtres actifs.

        Ce journal garde la trace des connexions et des gestes sensibles (transaction RSAU_CONFIG).
        Il a besoin de deux choses : être allumé, et avoir au moins un filtre actif qui dit quoi
        enregistrer. Allumé sans filtre, il n'enregistre presque rien, alors que le paramètre
        ``rsau/enable`` laisse croire l'inverse. Lecture seule.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire :
        - ``verdict`` : ``filtering`` (allumé avec un filtre actif), ``armed_without_filter``
          (allumé sans filtre) ou ``disabled`` (éteint) ;
        - ``enabled`` et ``filtering`` : vrai ou faux, les deux conditions séparées ;
        - ``slots_declared`` et ``slots_active`` : le nombre de filtres prévus et de filtres actifs
          ;
        - ``version`` et ``file_status`` : des informations sur le journal, telles que SAP les
          donne.

        Le keyword lit le réglage, pas le contenu. Pour vérifier que des entrées sont vraiment
        écrites, prendre `Read Audit Log Coverage`.

        Exemple :
        | ${audit}=    `Get Audit Configuration`    alias=a4h
        | Should Be Equal    ${audit}[verdict]    armed_without_filter
        """
        # la date rendue par RSAU_GET_AUDIT_CONFIG est corrompue (année 0126), elle n'est donc pas
        # exposée.
        config = self.call_rfc("RSAU_GET_AUDIT_CONFIG", alias=alias)
        return security_inventory.classify_audit_configuration(config)

    def read_rfc_destination_inventory(self, alias: str = "default",
                                       types: OptionalNameListInput = None
                                       ) -> list[dict[str, Any]]:
        """Liste les connexions du système SAP vers d'autres systèmes, et dit lesquelles gardent un mot
        de passe.

        Une destination RFC est une connexion nommée vers un autre système, réglée dans la
        transaction SM59. Quand elle garde un utilisateur et un mot de passe, qui peut s'en servir
        entre dans l'autre système : c'est ce qu'un audit recherche. Le keyword dit qu'un mot de
        passe est enregistré, il ne le montre jamais.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``types`` : les types à garder, en liste ou séparés par des virgules : ``3`` pour les
          systèmes ABAP, ``G`` et ``H`` pour le web. Sans lui, tous.

        Rend une liste d'un dictionnaire par destination :
        - ``destination`` et ``type`` : le nom et le type ;
        - ``stored_logon`` : vrai si un utilisateur y est enregistré ;
        - ``stored_password`` : vrai si un mot de passe y est enregistré ;
        - ``target_host``, ``target_sysnr``, ``target_client``, ``target_port``, ``logon_user`` et
          ``logon_language`` : la cible et l'utilisateur.

        Les clés de la dernière ligne ne sont présentes que si la destination les déclare : lire
        ``target_host`` sans vérifier qu'il existe peut faire échouer le test. Une liste vide veut
        dire qu'aucune destination n'est de ce type.

        Exemple :
        | ${destinations}=    `Read Rfc Destination Inventory`    alias=a4h    types=3
        | Should Be Equal    ${destinations}[0][type]    3
        """
        rows = self.read_rfc_table(
            "RFCDES", ["RFCDEST", "RFCTYPE", "RFCOPTIONS"], alias=alias)
        wanted = user_provisioning.normalize_names(types, "types") if types else None
        fiches = []
        for row in rows:
            kind = str(row.get("RFCTYPE", "")).strip()
            if wanted is not None and kind not in wanted:
                continue
            fiches.append(security_inventory.classify_rfc_destination(
                row.get("RFCDEST", ""), kind, row.get("RFCOPTIONS", "")))
        return fiches

    def read_security_posture(self, path: str) -> dict[str, Any]:
        """Relit un relevé de sécurité enregistré dans un fichier JSON.

        Un relevé garde l'état des réglages de sécurité d'un système à un moment donné. Le relire
        sert à le comparer à l'état du jour, ou à vérifier un point dans un test qui n'a pas accès à
        SAP. Le keyword ne se connecte pas à SAP et n'écrit rien. Pour juger un réglage contre une
        valeur attendue, prendre `Confront Security Control`.

        Arguments :
        - ``path`` : le chemin du fichier.

        Rend le contenu du fichier, un dictionnaire, tel qu'il a été écrit. Un fichier modifié à la
        main sous Windows est accepté.

        Échoue si le fichier n'existe pas ou si son contenu n'est pas du JSON valide.

        Exemple :
        | ${posture}=    `Read Security Posture`    ${OUTPUT DIR}/posture-a4h.json
        | Should Be Equal As Integers    ${posture}[summary][total]    1
        """
        # lecture en utf-8-sig parce qu'un éditeur Windows laisse volontiers une marque d'ordre
        # d'octets, que `utf-8` refuse.
        with open(str(path), encoding="utf-8-sig") as handle:
            return dict(json.load(handle))


def controls_verdicts(controls: Iterable[Mapping[str, Any]],
                      readings: Iterable[Mapping[str, Any]]
                      ) -> list[dict[str, Any]]:
    """Raccourci interne vers la logique pure : confronte contrôles et mesures."""
    return security_baseline.evaluate_controls(controls, readings)
