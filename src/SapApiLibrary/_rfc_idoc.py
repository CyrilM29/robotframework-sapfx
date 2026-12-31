"""Mixin de la CRÉATION et de la manipulation d'IDocs par le canal RFC :
`Create Outbound Idoc`, `Describe Idoc Segment`, `Describe Idoc Type`,
`Set Idoc Status`, `Read Idoc Segments` et `Delete Idoc`.

Avant le scénario 8 (IDoc sortant sur A4H 1909, 2026-10-01), la bibliothèque
savait LIRE le statut d'un IDoc (`Get Idoc Status`) mais ni en créer ni en
expédier un : le test d'intégration asynchrone le plus classique de SAP
n'avait aucun point d'entrée. Ce mixin assemble ce que les modules ``EDI_*``
rendent possible à distance. L'expédition (le passage de 30 à 03) n'en fait
PAS partie : aucun module accessible à distance relevé ne remplace le moniteur
WE14 (rapport ``RSEOUT00``), geste d'écran qui reste dans la couche resources.

Logique pure dans ``sapfx_common.idoc`` et ``sapfx_common.idoc_status``.
Piège commun : les modules ``EDI_DOCUMENT_*`` sont ÉTATFULS (un document
ouvert vit dans le contexte de la connexion), donc toute la séquence part sur
UNE connexion, et un échec entre l'ouverture et la clôture remet le contexte
à zéro (sinon le document resterait verrouillé).

Typed.
"""
from __future__ import annotations

from typing import Any, Optional

from sapfx_common.argument_types import IdocNumberInput
from sapfx_common.robot_args import NameListInput
from sapfx_common import idoc, idoc_profiles, idoc_status

from ._http import _as_bool
from ._rfc_idoc_profiles import RfcIdocProfileKeywords, abap_key


class RfcIdocKeywords(RfcIdocProfileKeywords):
    """Mixin de :class:`SapApiLibrary` : créer, décrire, lire, supprimer un IDoc."""

    def create_outbound_idoc(self, message_type: str, idoc_type: str,
                             receiver_port: str, receiver_partner: str,
                             segments: Any, receiver_partner_type: str = "LS",
                             sender_partner: Optional[str] = None,
                             sender_port: Optional[str] = None,
                             ready_for_dispatch: bool = True,
                             alias: str = "default") -> dict[str, Any]:
        """Crée dans SAP un IDoc sortant, le document qu'un système SAP envoie à un autre.

        Le document est enregistré, pas envoyé : c'est la transaction WE14 qui expédie les IDocs au
        statut 30. Un IDoc est fait de segments, des lignes nommées qui s'emboîtent ; `Describe Idoc
        Type` montre lesquels, et `Describe Idoc Segment` leurs champs. Voir `Jobs de fond et
        IDocs`.

        Arguments :
        - ``message_type`` : le type de message, ce que le document veut dire (``TXTRAW``).
        - ``idoc_type`` : le type d'IDoc, sa structure (``TXTRAW01``).
        - ``receiver_port`` : le port de sortie, tel que la transaction WE21 le nomme.
        - ``receiver_partner``, ``receiver_partner_type`` : le système destinataire et son genre,
          ``LS`` (système logique) par défaut.
        - ``segments`` : une liste de dictionnaires, chacun avec ``segment`` (le nom), ``fields``
          (les valeurs) et, s'il en a, ``children`` (les segments emboîtés).
        - ``sender_partner``, ``sender_port`` : l'émetteur ; par défaut, le système logique du
          mandant et ``SAP`` suivi de l'identifiant du système. Comme les autres noms, ils passent
          en majuscules.
        - ``ready_for_dispatch`` : vrai par défaut : l'IDoc est mis au statut 30, prêt à partir. Il
          faut alors un profil partenaire (`Ensure Idoc Outbound Profile`). ``False`` le laisse au
          statut 01.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire : ``docnum`` (le numéro, à garder), ``status``, ``message_type``,
        ``idoc_type``, ``segment_count``, ``created_date`` et ``created_time``.

        Échoue avant toute écriture sur un segment ou un champ inconnu, mal placé ou manquant, sur
        une valeur trop longue, et sans profil. Si SAP refuse le document plus tard, l'IDoc existe
        déjà : le message donne son numéro.

        Pour revenir en arrière, `Delete Idoc`. Un texte propre au test, placé dans un segment, aide
        à le retrouver.

        Exemple :
        | &{fields}=    Create Dictionary    TLINE=Hello from an example
        | &{segment}=    Create Dictionary    segment=E1TXTRW    fields=${fields}
        | @{segments}=    Create List    ${segment}
        | ${idoc}=    `Create Outbound Idoc`    TXTRAW    TXTRAW01    A000000001    A4HCLNT001
        | ...    ${segments}    receiver_partner_type=LS    alias=a4h
        | Log    ${idoc}[docnum]
        """
        # le numéro rendu est celui de la CLÔTURE ; l'identifiant de l'ouverture est provisoire et
        # en diffère.
        specs = idoc.parse_segments(segments)
        attributes = self.get_rfc_connection_attributes(alias)
        client = attributes.get("client", "")
        syntax = self._idoc_syntax(idoc_type, alias)
        layouts = {name: self._segment_layout(name, alias)
                   for name in idoc.collect_segment_names(specs)}
        rows = idoc.flatten_segments(specs, layouts, syntax)
        if sender_partner is None:
            sender_partner = idoc.resolve_logical_system(
                self.read_rfc_table("T000", ["MANDT", "LOGSYS"], alias=alias), client)
        if sender_port is None:
            sender_port = idoc.default_sender_port(attributes.get("sysId", ""))
        dispatch = _as_bool(ready_for_dispatch)
        profile = self._outbound_profile_for(
            client, receiver_partner, receiver_partner_type, message_type,
            alias, required=dispatch)
        control = idoc.control_record(
            client, message_type, idoc_type, receiver_port, receiver_partner,
            sender_partner, sender_port, receiver_partner_type,
            output_mode=str((profile or {}).get("OUTMOD") or "2"))
        closed = self._write_idoc(control, rows, alias)
        created = closed["IDOC_CONTROL"]
        docnum = idoc.normalize_docnum(created["DOCNUM"])
        self.commit_bapi_transaction(alias)
        if int(closed.get("SYNTAX_RETURN") or 0) != 0:
            raise AssertionError(
                "L'IDoc %s a été créé mais le contrôle de syntaxe de la "
                "clôture a échoué (SYNTAX_RETURN=%s) : il est resté au statut "
                "d'erreur. Le retirer par Delete Idoc."
                % (docnum, closed.get("SYNTAX_RETURN")))
        status = "01"
        if dispatch:
            try:
                status = self.set_idoc_status(docnum, "30", alias=alias)["status"]
            except Exception as err:
                raise AssertionError(
                    "L'IDoc %s a été créé (statut 01) mais la pose du statut 30 "
                    "a échoué : %s. Le reprendre par Set Idoc Status ou le "
                    "retirer par Delete Idoc." % (docnum, err)) from err
        return {"docnum": docnum, "status": status,
                "message_type": control["MESTYP"], "idoc_type": control["IDOCTP"],
                "segment_count": len(rows),
                "created_date": str(created.get("CREDAT", "")).strip(),
                "created_time": str(created.get("CRETIM", "")).strip()}

    def describe_idoc_segment(self, segment: str,
                              alias: str = "default") -> dict[str, Any]:
        """Donne les champs d'un segment d'IDoc, avec leur longueur et leur position.

        Un segment est une ligne nommée d'un IDoc, le document que les systèmes SAP s'échangent. À
        lire avant de remplir ``fields`` dans `Create Outbound Idoc` : les noms sont ceux que le
        système connaît.

        Arguments :
        - ``segment`` : le nom du segment, ``E1TXTRW`` par exemple. La transaction WE31 les montre.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire : ``segment``, ``length`` (la longueur totale) et ``fields``, une liste
        de dictionnaires ``name``, ``offset``, ``length`` et ``type``. Les longueurs sont en
        caractères, et ``offset`` se compte à partir de 0.

        Échoue quand le segment n'existe pas dans ce système.

        Exemple :
        | ${segment}=    `Describe Idoc Segment`    E1TXTRW    alias=a4h
        | Should Be Equal As Integers    ${segment}[length]    72
        """
        name = str(segment).strip().upper()
        layout = self._segment_layout(name, alias)
        return {"segment": name, "length": idoc.layout_length(layout), "fields": layout}

    def describe_idoc_type(self, idoc_type: str,
                           alias: str = "default") -> list[dict[str, Any]]:
        """Donne les segments d'un type d'IDoc, et comment ils s'emboîtent.

        Un type d'IDoc est la structure d'un document échangé entre systèmes SAP : quels segments il
        contient, dans quel ordre, combien de fois. À lire avant d'écrire ``segments`` pour `Create
        Outbound Idoc`.

        Arguments :
        - ``idoc_type`` : le type d'IDoc, ``TXTRAW01`` par exemple. La transaction WE30 les montre.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend une liste, un dictionnaire par segment :
        - ``segment`` : son nom ;
        - ``parent`` : le segment qui le contient, vide à la racine ;
        - ``mandatory`` : vrai quand il est obligatoire ;
        - ``min``, ``max`` : combien de fois il peut apparaître (999999999 veut dire sans limite) ;
        - ``level`` : son niveau dans l'arbre.

        Pour les champs d'un segment, `Describe Idoc Segment`. Échoue quand le type n'existe pas
        dans ce système.

        Exemple :
        | ${syntax}=    `Describe Idoc Type`    TXTRAW01    alias=a4h
        | Should Be Equal    ${syntax}[0][segment]    E1TXTRW
        """
        return self._idoc_syntax(idoc_type, alias)

    def set_idoc_status(self, docnum: IdocNumberInput, status: Any, alias: str = "default",
                        repid: str = "SAPFX") -> dict[str, Any]:
        """Ajoute un statut à un IDoc, sans attendre que SAP le fasse.

        Le statut d'un IDoc est un code de deux chiffres qui dit où il en est. En pratique, ce
        keyword sert à passer au statut 30, prêt à partir, un IDoc créé avec
        ``ready_for_dispatch=False``.

        Arguments :
        - ``docnum`` : le numéro de l'IDoc, avec ou sans ses zéros de tête.
        - ``status`` : le code à écrire.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``repid`` : l'origine inscrite à côté du statut dans l'historique, ``SAPFX`` par défaut,
          30 caractères au plus.

        Rend un dictionnaire : ``docnum``, ``status_before`` et ``status``.

        Les statuts de réussite (03, 12, 16, 41, 53) sont refusés : un test qui les écrirait
        lui-même ne prouverait rien. Échoue aussi quand l'IDoc n'existe pas, ou qu'un autre
        utilisateur le tient verrouillé.

        L'ancien statut reste dans l'historique de l'IDoc. Pour le remettre, rappeler le keyword
        avec ``status_before``, sauf si c'était une réussite. L'heure inscrite est celle de la
        dernière modification de l'IDoc, pas celle de l'appel.

        Exemple :
        | ${result}=    `Set Idoc Status`    ${idoc}[docnum]    02    alias=a4h
        """
        code = idoc_status.refuse_success_status(status)
        number = idoc.normalize_docnum(docnum)
        opened = False
        try:
            try:
                control = self.call_rfc("EDI_DOCUMENT_OPEN_FOR_PROCESS", alias=alias,
                                        DOCUMENT_NUMBER=number)["IDOC_CONTROL"]
            except Exception as err:
                raise AssertionError(_open_failure(number, abap_key(err))) from err
            opened = True
            before = str(control.get("STATUS", "")).strip()
            record = {"DOCNUM": number, "STATUS": code, "REPID": str(repid)[:30],
                      "LOGDAT": control.get("UPDDAT") or control.get("CREDAT", ""),
                      "LOGTIM": control.get("UPDTIM") or control.get("CRETIM", "")}
            self.call_rfc("EDI_DOCUMENT_STATUS_SET", alias=alias,
                          DOCUMENT_NUMBER=number, IDOC_STATUS=record)
            self.call_rfc("EDI_DOCUMENT_CLOSE_PROCESS", alias=alias,
                          DOCUMENT_NUMBER=number)
            opened = False
        except BaseException:
            if opened:
                self._reset_rfc_context(alias)
            raise
        self.commit_bapi_transaction(alias)
        return {"docnum": number, "status_before": before, "status": code}

    def read_idoc_segments(self, docnum: IdocNumberInput, alias: str = "default",
                           decode: bool = False) -> list[dict[str, Any]]:
        """Lit le contenu d'un IDoc, segment par segment.

        Sert à vérifier ce qu'un IDoc transporte vraiment, reçu ou envoyé. `Read Rfc Table` ne sait
        pas lire ce contenu, dont les lignes sont trop longues pour lui.

        Arguments :
        - ``docnum`` : le numéro de l'IDoc, avec ou sans ses zéros de tête.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``decode`` : ``True`` découpe chaque segment champ par champ. Sans lui, le segment est un
          seul texte.

        Rend une liste, un dictionnaire par segment, dans l'ordre du document :
        - ``segment`` : son nom ;
        - ``segnum``, ``parent`` : son numéro et celui du segment qui le contient, sur six chiffres
          (``000000`` à la racine) ;
        - ``level`` : son niveau dans l'arbre ;
        - ``data`` : son contenu, sans les espaces de fin ;
        - ``fields`` : un dictionnaire ``{champ: valeur}``, avec ``decode=True`` seulement.

        La liste est vide quand l'IDoc n'a pas de segment. Échoue quand l'IDoc n'existe pas, ou
        qu'un autre utilisateur le tient verrouillé.

        Exemple :
        | ${segments}=    `Read Idoc Segments`    6    alias=a4h    decode=True
        | Should Be Equal    ${segments}[0][segment]    E1SCU_CHG
        """
        # `EDID4` n'est pas lisible par `RFC_READ_TABLE` (un champ de 1000 caractères), d'où la
        # lecture par les fonctions d'IDoc.
        number = idoc.normalize_docnum(docnum)
        try:
            self.call_rfc("EDI_DOCUMENT_OPEN_FOR_READ", alias=alias,
                          DOCUMENT_NUMBER=number)
        except Exception as err:
            raise AssertionError(_open_failure(number, abap_key(err))) from err
        try:
            try:
                containers = self.call_rfc("EDI_SEGMENTS_GET_ALL", alias=alias,
                                           DOCUMENT_NUMBER=number)["IDOC_CONTAINERS"]
            except Exception as err:
                if abap_key(err) != "END_OF_DOCUMENT":
                    raise
                containers = []
        finally:
            try:
                self.call_rfc("EDI_DOCUMENT_CLOSE_READ", alias=alias,
                              DOCUMENT_NUMBER=number)
            except Exception:
                self._reset_rfc_context(alias)
        segments: list[dict[str, Any]] = []
        layouts: dict[str, Any] = {}
        for row in containers:
            name = str(row.get("SEGNAM", "")).strip()
            entry: dict[str, Any] = {
                "segment": name, "segnum": str(row.get("SEGNUM", "")).strip(),
                "parent": str(row.get("PSGNUM", "")).strip(),
                "level": str(row.get("HLEVEL", "")).strip(),
                "data": str(row.get("SDATA", "")).rstrip()}
            if _as_bool(decode):
                if name not in layouts:
                    layouts[name] = self._segment_layout(name, alias)
                entry["fields"] = idoc.decode_sdata(layouts[name], row.get("SDATA", ""))
            segments.append(entry)
        return segments

    def delete_idoc(self, docnum: IdocNumberInput, allowed_message_types: NameListInput,
                    alias: str = "default") -> dict[str, Any]:
        """Supprime un IDoc de SAP, définitivement.

        À mettre dans le teardown d'une suite qui crée des IDocs. La suppression est enregistrée
        aussitôt, et rien ne ramène le document : lire d'abord ce qu'on veut garder.

        Arguments :
        - ``docnum`` : le numéro de l'IDoc, avec ou sans ses zéros de tête.
        - ``allowed_message_types`` : les types de message qu'on accepte de supprimer, en liste ou
          séparés par des virgules. C'est la protection contre un mauvais numéro : un IDoc d'un
          autre type est refusé, et une liste vide refuse tout.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire. Après une suppression : ``docnum``, ``deleted`` (vrai),
        ``message_type``, ``status_before`` et ``direction`` (``1`` sortant, ``2`` entrant). Si
        l'IDoc n'existait déjà plus : ``docnum``, ``deleted`` (faux) et ``reason``, sans échec.

        Un IDoc envoyé au même système en a créé un second, entrant : le chercher avec `Get Idoc
        Counterpart` avant de supprimer le premier.

        Exemple :
        | ${deletion}=    `Delete Idoc`    ${idoc}[docnum]    allowed_message_types=TXTRAW    alias=a4h
        """
        # la suppression a marché sans exception depuis les statuts 03, 51, 56 et 62.
        number = idoc.normalize_docnum(docnum)
        rows = self.read_rfc_table(
            "EDIDC", ["DOCNUM", "STATUS", "DIRECT", "MESTYP"], alias=alias,
            options=["DOCNUM EQ '%s'" % number])
        if not rows:
            return {"docnum": number, "deleted": False, "reason": "absent"}
        message_type = idoc_profiles.require_in_list(rows[0].get("MESTYP", ""),
                                                       allowed_message_types)
        try:
            self.call_rfc("EDI_DOCUMENT_DELETE", alias=alias, DOCUMENT_NUMBER=number)
        except Exception as err:
            raise AssertionError(
                "L'IDoc %s (statut %s) n'a pas pu être supprimé : %s."
                % (number, rows[0].get("STATUS", "?"),
                   abap_key(err) or str(err))) from err
        self.commit_bapi_transaction(alias)
        return {"docnum": number, "deleted": True, "message_type": message_type,
                "status_before": str(rows[0].get("STATUS", "")).strip(),
                "direction": str(rows[0].get("DIRECT", "")).strip()}

    # --- internes ---------------------------------------------------------

    def _idoc_syntax(self, idoc_type: str, alias: str) -> list[dict[str, Any]]:
        try:
            result = self.call_rfc("EDI_IDOC_SYNTAX_GET", alias=alias,
                                   PI_IDOCTYP=str(idoc_type).strip().upper())
        except Exception as err:
            if abap_key(err) == "SYNTAX_NOT_FOUND":
                raise AssertionError(
                    "Le type d'IDoc %s n'existe pas sur la cible (WE30)." % idoc_type) from err
            raise
        return idoc.syntax_tree(result["PT_SYNTAX_TABLE"])

    def _segment_layout(self, segment: str, alias: str) -> list[dict[str, Any]]:
        try:
            result = self.call_rfc("DDIF_FIELDINFO_GET", alias=alias, TABNAME=segment)
        except Exception as err:
            if abap_key(err) == "NOT_FOUND":
                raise AssertionError(
                    "Le segment %s n'existe pas dans le dictionnaire de la "
                    "cible (WE31)." % segment) from err
            raise
        return idoc.segment_layout(result["DFIES_TAB"])

    def _outbound_profile_for(self, client: str, partner: str, partner_type: str,
                              message_type: str, alias: str,
                              required: bool) -> Optional[dict[str, Any]]:
        """Le profil sortant de (partenaire, type de message), ou ``None``. Si
        ``required``, son absence est un refus AVANT toute écriture."""
        key = idoc_profiles.outbound_key(client, partner, partner_type, message_type)
        profile = self._read_profile("EDI_AGREE_OUT_MESSTYPE_READ", "REC_EDK13",
                                     "REC_EDD13", key, alias)
        if profile is None and required:
            raise AssertionError(
                "Aucun profil sortant pour %s/%s et le type de message %s : "
                "l'IDoc ne pourrait pas être expédié. Le provisionner par "
                "Ensure Idoc Outbound Profile, ou créer l'IDoc avec "
                "ready_for_dispatch=${False}."
                % (str(partner).strip(), str(partner_type).strip(),
                   str(message_type).strip()))
        return profile

    def _write_idoc(self, control: dict[str, str], rows: list[dict[str, str]],
                    alias: str) -> dict[str, Any]:
        """Ouvre, remplit et clôt le document sur UNE connexion. Un échec
        après l'ouverture remet le contexte à zéro : rien n'est écrit tant que
        la clôture n'a pas eu lieu."""
        opened = False
        try:
            identifier = self.call_rfc("EDI_DOCUMENT_OPEN_FOR_CREATE", alias=alias,
                                       IDOC_CONTROL=control)["IDENTIFIER"]
            opened = True
            for row in rows:
                try:
                    self.call_rfc("EDI_SEGMENT_ADD_NEXT", alias=alias,
                                  IDENTIFIER=identifier,
                                  IDOC_CONTAINER=dict(row, DOCNUM=identifier))
                except Exception as err:
                    raise AssertionError(
                        "Le segment %s (n° %s) est refusé par EDI_SEGMENT_ADD_NEXT "
                        "(%s) ; rien n'est écrit." % (
                            row["SEGNAM"], row["SEGNUM"], abap_key(err) or err)) from err
            closed = self.call_rfc("EDI_DOCUMENT_CLOSE_CREATE", alias=alias,
                                   IDENTIFIER=identifier)
            opened = False
            return dict(closed)
        except BaseException:
            if opened:
                self._reset_rfc_context(alias)
            raise

    def _reset_rfc_context(self, alias: str) -> None:
        """Remet à zéro le contexte de la connexion (un document ouvert reste
        sinon verrouillé) ; sans effet si la connexion est déjà partie."""
        connection = self._rfc_connections().get(alias)
        reset = getattr(connection, "reset_server_context", None)
        if reset is not None:
            try:
                reset()
            except Exception:
                pass


def _open_failure(docnum: str, key: str) -> str:
    causes = {
        "DOCUMENT_NOT_EXIST": "l'IDoc n'existe pas",
        "DOCUMENT_FOREIGN_LOCK": "l'IDoc est verrouillé par un autre utilisateur",
        "DOCUMENT_IS_ALREADY_OPEN": "l'IDoc est déjà ouvert sur cette connexion",
        "DOCUMENT_NUMBER_INVALID": "le numéro est invalide"}
    return "L'IDoc %s ne s'ouvre pas : %s (%s)." % (
        docnum, causes.get(key, "cause non documentée"), key or "erreur inconnue")
