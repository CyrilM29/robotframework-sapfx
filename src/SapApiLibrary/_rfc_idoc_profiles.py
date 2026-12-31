"""Mixin des PROFILS partenaire d'ALE/EDI du canal RFC (``EDP13`` sortant,
``EDP21`` entrant) : `Ensure Idoc Outbound Profile`,
`Ensure Idoc Inbound Profile`, `Remove Idoc Outbound Profile`,
`Remove Idoc Inbound Profile` et `Get Idoc Partner Profiles`.

Né du scénario 8 (IDoc sortant sur A4H 1909, 2026-10-01) : l'image ne livre
que les profils du système BW (``RSRQST``, ``RSINFO``, ``RSSEND``), donc
émettre un IDoc de vol suppose de provisionner DEUX profils, et le défaire
exige de ne toucher qu'à ceux que l'on a créés. Les modules ``EDI_AGREE_*``
écrivent sans écran ; la logique pure (liste blanche, profils protégés,
écarts) est dans ``sapfx_common.idoc_profiles``.

Typed.
"""
from __future__ import annotations

from typing import Any, Optional, Literal

from sapfx_common.robot_args import NameListInput
from sapfx_common import idoc_profiles

from ._rfc_reads import RfcReadKeywords


def abap_key(err: BaseException) -> str:
    """Le code d'exception ABAP d'une erreur pyrfc (``ENTRY_NOT_EXIST`` …),
    vide pour toute autre erreur."""
    return str(getattr(err, "key", "") or "")


class RfcIdocProfileKeywords(RfcReadKeywords):
    """Mixin de :class:`SapApiLibrary` : les profils partenaire d'IDoc."""

    def get_idoc_partner_profiles(self, direction: Literal["outbound", "inbound"] = "outbound",
                                  alias: str = "default") -> list[dict[str, str]]:
        """Liste les profils partenaires d'IDoc du système, sortants ou entrants.

        Un profil partenaire dit, pour un partenaire et un type de message, comment envoyer un IDoc
        ou quoi faire de celui qu'on reçoit. La transaction WE20 les montre. Lire la liste avant et
        après une suite prouve que la configuration est revenue à son état de départ.

        Arguments :
        - ``direction`` : ``outbound`` pour les profils d'envoi (par défaut), ``inbound`` pour ceux
          de réception.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend une liste triée de dictionnaires, vide quand il n'y en a aucun dans le mandant de la
        connexion. Tous portent ``partner``, ``partner_type``, ``message_type``,
        ``partner_function``, ``message_code``, ``message_function`` et ``test``. S'y ajoutent :
        - à l'envoi : ``idoc_type``, ``port``, ``output_mode`` et ``package_size`` ;
        - à la réception : ``process_code`` et ``processing``.

        Exemple :
        | ${profiles}=    `Get Idoc Partner Profiles`    outbound    alias=a4h
        | Should Not Be Empty    ${profiles}
        """
        side = str(direction).strip().lower()
        if side not in ("outbound", "inbound"):
            raise ValueError("direction vaut 'outbound' ou 'inbound', reçu %r." % (direction,))
        if side == "outbound":
            rows = self.read_rfc_table("EDP13", list(idoc_profiles.OUTBOUND_READ_FIELDS),
                                       alias=alias)
            return idoc_profiles.sort_profiles(
                [idoc_profiles.normalize_outbound(row) for row in rows])
        rows = self.read_rfc_table("EDP21", list(idoc_profiles.INBOUND_READ_FIELDS),
                                   alias=alias)
        return idoc_profiles.sort_profiles(
            [idoc_profiles.normalize_inbound(row) for row in rows])

    def ensure_idoc_outbound_profile(self, partner: str, message_type: str,
                                     idoc_type: str, port: str,
                                     allowed_message_types: NameListInput,
                                     partner_type: str = "LS",
                                     output_mode: str = "2",
                                     package_size: Any = "1",
                                     alias: str = "default") -> dict[str, Any]:
        """Crée le profil qui autorise l'envoi d'un type de message à un partenaire, s'il n'existe pas
        encore.

        Sans ce profil (transaction WE20), `Create Outbound Idoc` refuse de préparer un IDoc à
        l'envoi. Le keyword modifie la configuration du système, et l'enregistre aussitôt.

        Arguments :
        - ``partner``, ``partner_type`` : le destinataire et son genre, ``LS`` (système logique) par
          défaut.
        - ``message_type`` : le type de message, ``TXTRAW`` par exemple.
        - ``idoc_type`` : le type d'IDoc qui le transporte, ``TXTRAW01`` par exemple.
        - ``port`` : le port de sortie, tel que la transaction WE21 le nomme.
        - ``allowed_message_types`` : les types de message pour lesquels on accepte de créer un
          profil, en liste ou séparés par des virgules. Une liste vide refuse tout.
        - ``output_mode`` : quand SAP envoie les IDocs de ce profil : ``2``, par défaut, aussitôt ;
          ``4``, en les rassemblant pour un envoi groupé. ``1`` et ``3`` font la même chose que
          ``2`` et ``4``, et lancent en plus le programme externe attaché au port. Un IDoc de
          `Create Outbound Idoc` attend la transaction WE14 dans tous les cas.
        - ``package_size`` : combien d'IDocs par envoi, de 1 (par défaut) à 9999.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire : ``state``, qui vaut ``created`` ou ``present`` (un profil identique
        existait, rien n'est écrit), et ``key``, la clé du profil.

        Échoue quand un profil différent existe déjà, en donnant les écarts : il n'est jamais
        remplacé. Les types livrés ``RSRQST``, ``RSINFO`` et ``RSSEND`` sont toujours refusés.

        Pour revenir en arrière, `Remove Idoc Outbound Profile`, seulement si ``state`` valait
        ``created``.

        Exemple :
        | ${outbound}=    `Ensure Idoc Outbound Profile`    A4HCLNT001    TXTRAW    TXTRAW01    A000000001
        | ...    allowed_message_types=TXTRAW    alias=a4h
        """
        wanted_type = idoc_profiles.require_allowed(message_type, allowed_message_types)
        attributes = self.get_rfc_connection_attributes(alias)
        key = idoc_profiles.outbound_key(
            attributes.get("client", ""), partner, partner_type, wanted_type)
        record = idoc_profiles.outbound_record(
            key, idoc_type, port, output_mode, package_size,
            attributes.get("user", ""), attributes.get("language", "E"))
        existing = self._read_profile(
            "EDI_AGREE_OUT_MESSTYPE_READ", "REC_EDK13", "REC_EDD13", key, alias)
        label = idoc_profiles.profile_label(partner, partner_type, wanted_type)
        if existing is None:
            self.call_rfc("EDI_AGREE_OUT_MESSTYPE_INSERT", alias=alias, REC_EDP13=record)
            self.commit_bapi_transaction(alias)
            return {"state": "created", "key": label}
        diffs = idoc_profiles.profile_differences(
            existing, record, ("IDOCTYP", "RCVPOR", "OUTMOD", "PCKSIZ"))
        if diffs:
            raise AssertionError(
                "Le profil sortant %s/%s/%s existe déjà et DIFFÈRE de celui "
                "demandé (%s) ; il n'est pas écrasé. Le retirer à la main ou "
                "demander le profil tel qu'il est."
                % (label["partner"], label["partner_type"], wanted_type, "; ".join(diffs)))
        return {"state": "present", "key": label}

    def ensure_idoc_inbound_profile(self, partner: str, message_type: str,
                                    process_code: str, allowed_message_types: NameListInput,
                                    partner_type: str = "LS", processing: str = "1",
                                    alias: str = "default") -> dict[str, Any]:
        """Crée le profil qui dit quoi faire d'un type de message reçu d'un partenaire, s'il n'existe
        pas encore.

        Sans ce profil (transaction WE20), l'IDoc arrive en erreur, au statut 56, alors que l'envoi
        paraît réussi du côté de l'émetteur. Le keyword modifie la configuration du système, et
        l'enregistre aussitôt.

        Arguments :
        - ``partner``, ``partner_type`` : l'émetteur et son genre, ``LS`` (système logique) par
          défaut.
        - ``message_type`` : le type de message, ``TXTRAW`` par exemple.
        - ``process_code`` : le code du traitement à lancer à la réception : ``BAPI`` appelle une
          BAPI, ``TXT1`` envoie le texte à la boîte de l'utilisateur.
        - ``allowed_message_types`` : les types de message pour lesquels on accepte de créer un
          profil, en liste ou séparés par des virgules. Une liste vide refuse tout.
        - ``processing`` : ``1``, par défaut, traite l'IDoc dès son arrivée. ``3`` attend un
          programme de fond : l'IDoc reste au statut 64 jusque-là.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire : ``state``, qui vaut ``created`` ou ``present`` (un profil identique
        existait, rien n'est écrit), et ``key``, la clé du profil.

        Échoue quand un profil différent existe déjà, en donnant les écarts : il n'est jamais
        remplacé. Les types livrés ``RSRQST``, ``RSINFO`` et ``RSSEND`` sont toujours refusés.

        Pour revenir en arrière, `Remove Idoc Inbound Profile`, seulement si ``state`` valait
        ``created``.

        Exemple :
        | ${inbound}=    `Ensure Idoc Inbound Profile`    A4HCLNT001    TXTRAW    TXT1
        | ...    allowed_message_types=TXTRAW    processing=3    alias=a4h
        """
        wanted_type = idoc_profiles.require_allowed(message_type, allowed_message_types)
        attributes = self.get_rfc_connection_attributes(alias)
        key = idoc_profiles.inbound_key(
            attributes.get("client", ""), partner, partner_type, wanted_type)
        record = idoc_profiles.inbound_record(
            key, process_code, processing, attributes.get("user", ""),
            attributes.get("language", "E"))
        existing = self._read_profile(
            "EDI_AGREE_IN_MESSTYPE_READ", "REC_EDK21", "REC_EDD21", key, alias)
        label = idoc_profiles.profile_label(partner, partner_type, wanted_type)
        if existing is None:
            self.call_rfc("EDI_AGREE_IN_MESSTYPE_INSERT", alias=alias, REC_EDP21=record)
            self.commit_bapi_transaction(alias)
            return {"state": "created", "key": label}
        diffs = idoc_profiles.profile_differences(existing, record, ("EVCODE", "INMOD"))
        if diffs:
            raise AssertionError(
                "Le profil entrant %s/%s/%s existe déjà et DIFFÈRE de celui "
                "demandé (%s) ; il n'est pas écrasé."
                % (label["partner"], label["partner_type"], wanted_type, "; ".join(diffs)))
        return {"state": "present", "key": label}

    def remove_idoc_outbound_profile(self, partner: str, message_type: str,
                                     allowed_message_types: NameListInput,
                                     partner_type: str = "LS",
                                     alias: str = "default") -> dict[str, Any]:
        """Supprime un profil partenaire d'envoi d'IDoc.

        À mettre dans le teardown, pour retirer ce que `Ensure Idoc Outbound Profile` a créé. Le
        profil (transaction WE20) est retiré de la configuration du système, et la suppression est
        enregistrée aussitôt.

        Arguments :
        - ``partner``, ``partner_type`` : le destinataire et son genre, ``LS`` (système logique) par
          défaut.
        - ``message_type`` : le type de message.
        - ``allowed_message_types`` : les types de message qu'on accepte de retirer, en liste ou
          séparés par des virgules. Une liste vide refuse tout.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire : ``removed``, faux quand le profil n'existait déjà plus (sans échec),
        et ``key``, la clé du profil.

        Le keyword ne sait pas qui a créé le profil. Ne l'appeler que si ``state`` valait
        ``created``, sinon il retire la configuration de quelqu'un d'autre. Pour le remettre,
        rappeler `Ensure Idoc Outbound Profile` avec les mêmes valeurs. Les types livrés ``RSRQST``,
        ``RSINFO`` et ``RSSEND`` sont toujours refusés.

        Exemple :
        | `Remove Idoc Outbound Profile`    A4HCLNT001    TXTRAW    allowed_message_types=TXTRAW    alias=a4h
        """
        wanted_type = idoc_profiles.require_allowed(message_type, allowed_message_types)
        client = self.get_rfc_connection_attributes(alias).get("client", "")
        key = idoc_profiles.outbound_key(client, partner, partner_type, wanted_type)
        return self._delete_profile("EDI_AGREE_OUT_MESSTYPE_DELETE", "REC_EDK13",
                                    key, partner, partner_type, wanted_type, alias)

    def remove_idoc_inbound_profile(self, partner: str, message_type: str,
                                    allowed_message_types: NameListInput,
                                    partner_type: str = "LS",
                                    alias: str = "default") -> dict[str, Any]:
        """Supprime un profil partenaire de réception d'IDoc.

        À mettre dans le teardown, pour retirer ce que `Ensure Idoc Inbound Profile` a créé. Le
        profil (transaction WE20) est retiré de la configuration du système, et la suppression est
        enregistrée aussitôt. Les IDocs de ce type reçus ensuite arrivent en erreur.

        Arguments :
        - ``partner``, ``partner_type`` : l'émetteur et son genre, ``LS`` (système logique) par
          défaut.
        - ``message_type`` : le type de message.
        - ``allowed_message_types`` : les types de message qu'on accepte de retirer, en liste ou
          séparés par des virgules. Une liste vide refuse tout.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire : ``removed``, faux quand le profil n'existait déjà plus (sans échec),
        et ``key``, la clé du profil.

        Le keyword ne sait pas qui a créé le profil. Ne l'appeler que si ``state`` valait
        ``created``. Pour le remettre, rappeler `Ensure Idoc Inbound Profile` avec les mêmes
        valeurs. Les types livrés ``RSRQST``, ``RSINFO`` et ``RSSEND`` sont toujours refusés.

        Exemple :
        | `Remove Idoc Inbound Profile`    A4HCLNT001    TXTRAW    allowed_message_types=TXTRAW    alias=a4h
        """
        wanted_type = idoc_profiles.require_allowed(message_type, allowed_message_types)
        client = self.get_rfc_connection_attributes(alias).get("client", "")
        key = idoc_profiles.inbound_key(client, partner, partner_type, wanted_type)
        return self._delete_profile("EDI_AGREE_IN_MESSTYPE_DELETE", "REC_EDK21",
                                    key, partner, partner_type, wanted_type, alias)

    def _read_profile(self, function: str, key_param: str, out_param: str,
                      key: dict[str, str], alias: str) -> Optional[dict[str, Any]]:
        """Le profil lu par son module ``EDI_AGREE_*_READ``, ou ``None`` s'il
        n'existe pas (``ENTRY_NOT_EXIST``)."""
        try:
            result = self.call_rfc(function, alias=alias, **{key_param: key})
        except Exception as err:
            if abap_key(err) == "ENTRY_NOT_EXIST":
                return None
            raise
        return dict(result[out_param])

    def _delete_profile(self, function: str, key_param: str, key: dict[str, str],
                        partner: str, partner_type: str, message_type: str,
                        alias: str) -> dict[str, Any]:
        label = idoc_profiles.profile_label(partner, partner_type, message_type)
        try:
            self.call_rfc(function, alias=alias, **{key_param: key})
        except Exception as err:
            if abap_key(err) == "ENTRY_NOT_EXIST":
                return {"removed": False, "key": label}
            raise
        self.commit_bapi_transaction(alias)
        return {"removed": True, "key": label}
