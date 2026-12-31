"""Mixin de l'ATTENTE d'un statut d'IDoc et du lien sortant/entrant :
`Wait For Idoc Status` et `Get Idoc Counterpart`.

L'attente est le point où un test d'intégration asynchrone ment le plus
facilement : il prend un statut d'erreur pour un statut « en cours » et attend
jusqu'au délai, ou il prend un statut hors barème pour un succès.
`Wait For Idoc Status` juge par CODE (jamais le texte localisé), échoue tout de suite
sur un statut d'erreur en nommant le code réel, et dit à quel geste manquant
tient un délai dépassé. Verdicts et messages purs dans
``sapfx_common.idoc_status``, sur le patron de `Wait For Background Job`.

`Get Idoc Counterpart` relie un IDoc sortant à l'IDoc ENTRANT que son
bouclage tRFC a créé (ou l'inverse) par le TID de la transaction, jamais par
proximité d'horodatage.

Typed.
"""
from __future__ import annotations

import time
from typing import Any, Optional

from robot.utils import timestr_to_secs

from sapfx_common.argument_types import IdocNumberInput
from sapfx_common import idoc, idoc_status, rfc_channel

from ._http import _as_bool
from ._rfc_idoc import RfcIdocKeywords


class RfcIdocWaitKeywords(RfcIdocKeywords):
    """Mixin de :class:`SapApiLibrary` : attendre un statut, relier deux IDocs."""

    def wait_for_idoc_status(self, docnum: IdocNumberInput, expected: Any = "success",
                             timeout: str = "30s", poll: str = "1s",
                             alias: str = "default",
                             raise_on_failure: bool = True) -> dict[str, Any]:
        """Attend qu'un IDoc arrive au statut voulu, et échoue dès qu'il tombe en erreur.

        Un IDoc est le document que les systèmes SAP s'échangent ; son statut, un code de deux
        chiffres, dit où il en est. Pour lire ce statut sans attendre, prendre `Get Idoc Status`.

        Arguments :
        - ``docnum`` : le numéro de l'IDoc, avec ou sans ses zéros de tête.
        - ``expected`` : ``success``, par défaut, accepte les statuts de réussite (03, 12, 16, 41,
          53). Sinon, un ou plusieurs codes : ``53``, ``03,12``, ou un code d'erreur quand c'est lui
          qu'on attend.
        - ``timeout`` : combien de temps attendre au plus, 30 secondes par défaut.
        - ``poll`` : le temps entre deux lectures, 1 seconde par défaut.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``raise_on_failure`` : ``False`` rend le résultat au lieu d'échouer, pour examiner un
          refus attendu.

        Rend un dictionnaire : ``docnum``, ``status``, ``category``, ``state`` (``reached``,
        ``error``, ``unmapped``, ``missing``, ``timeout`` ou ``unreadable``), ``reached``,
        ``waited_seconds``, ``history`` (la liste des statuts successifs) et ``read_error``,
        l'erreur de la dernière lecture, vide quand elle a abouti.

        Échoue tout de suite sur un statut d'erreur, un statut inconnu de la bibliothèque, un IDoc
        inexistant ou une lecture que SAP refuse ; une liaison réseau coupée est retentée. Au bout
        du délai, le message dit ce qui fait d'ordinaire avancer l'IDoc : au statut 30, l'envoyer
        par la transaction WE14 ; au statut 64, le traiter par BD87.

        Un IDoc sortant s'arrête à 03, envoyé. Pour prouver que le destinataire l'a enregistré,
        attendre 53 sur l'IDoc entrant, que trouve `Get Idoc Counterpart`.

        Exemple :
        | ${inbound}=    `Wait For Idoc Status`    6    expected=53    timeout=30s    alias=a4h
        | Should Be Equal    ${inbound}[state]    reached
        """
        number = idoc.normalize_docnum(docnum)
        idoc_status.parse_expected(expected)
        seconds = timestr_to_secs(timeout)
        started = time.monotonic()
        state: dict[str, Any] = {
            "verdict": {"state": "waiting", "status": "", "category": "unmapped"}, "history": []}

        def probe() -> bool:
            rows = self.read_rfc_table("EDIDC", ["DOCNUM", "STATUS"], alias=alias,
                                       options=["DOCNUM EQ '%s'" % number])
            state["verdict"] = idoc_status.wait_verdict(
                rows[0].get("STATUS", "") if rows else "", expected)
            if state["verdict"]["state"] == "waiting":
                return False
            state["history"] = self._idoc_history(number, alias)
            return True

        lost: Optional[Exception] = None
        refused = False
        try:
            lost = rfc_channel.poll_rfc(probe, seconds, timestr_to_secs(poll))
        except Exception as error:   # noqa: BLE001 : relevé plus bas, ou rendu à qui l'a demandé
            lost, refused = error, True
        verdict = state["verdict"]
        outcome = verdict["state"]
        if outcome == "waiting":
            outcome = "unreadable" if refused else "timeout"
        waited = round(time.monotonic() - started, 2)
        if outcome == "timeout" and lost is None:
            try:
                state["history"] = self._idoc_history(number, alias)
            except Exception as error:   # noqa: BLE001 : le délai dépassé reste le verdict
                lost = error
        must_raise = _as_bool(raise_on_failure)
        if must_raise and lost is not None and outcome in ("unreadable", "reached"):
            raise lost
        result: dict[str, Any] = {
            "docnum": number, "status": verdict["status"],
            "category": verdict["category"], "state": outcome,
            "reached": outcome == "reached", "waited_seconds": waited,
            "history": state["history"], "read_error": str(lost or "")}
        if outcome == "reached" or not must_raise:
            return result
        message = (idoc_status.format_wait_timeout(number, timeout, verdict, state["history"], expected)
                   if outcome == "timeout" else
                   idoc_status.format_wait_failure(number, verdict, state["history"], expected))
        if lost is not None:
            message += " Dernière erreur RFC : %s." % lost
        raise AssertionError(message)

    def get_idoc_counterpart(self, docnum: IdocNumberInput, timeout: str = "30s",
                             poll: str = "1s",
                             alias: str = "default") -> dict[str, Any]:
        """Trouve l'IDoc entrant né d'un IDoc sortant, quand un système SAP s'envoie un document à
        lui-même.

        L'envoi crée un second IDoc, avec son propre numéro et son propre statut : le premier dit
        que le document est parti, le second qu'il a été traité. Le keyword relie les deux par
        l'identifiant de l'envoi, que SAP inscrit dans leur historique. Il marche dans les deux
        sens, tant que les deux IDocs sont dans le système de la connexion.

        Arguments :
        - ``docnum`` : le numéro de l'un des deux, avec ou sans ses zéros de tête.
        - ``timeout`` : combien de temps attendre l'autre au plus, 30 secondes par défaut.
        - ``poll`` : le temps entre deux lectures, 1 seconde par défaut.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire : ``docnum``, ``tid`` (l'identifiant de l'envoi), ``counterpart`` (le
        numéro de l'autre IDoc), ``counterpart_direction`` (``1`` sortant, ``2`` entrant) et
        ``counterpart_status``, son statut à cet instant. Pour attendre qu'il soit traité, donner
        son numéro à `Wait For Idoc Status`.

        Échoue tout de suite quand l'IDoc n'a pas encore été envoyé, en donnant son statut. Échoue
        au bout du délai quand l'autre n'arrive pas : la transaction SM58 montre les envois bloqués.
        Échoue aussi quand plusieurs correspondent, en les listant.

        Exemple :
        | ${link}=    `Get Idoc Counterpart`    5    alias=a4h
        | Should Be Equal    ${link}[counterpart_status]    53
        """
        number = idoc.normalize_docnum(docnum)
        history = self._idoc_history(number, alias)
        tids = idoc_status.tids_of(history)
        if not tids:
            current = self.read_rfc_table(
                "EDIDC", ["STATUS"], alias=alias, options=["DOCNUM EQ '%s'" % number])
            raise AssertionError(
                "L'IDoc %s n'a aucun TID dans son historique (statut %s) : il "
                "n'a pas été expédié, donc aucun IDoc lié n'existe encore."
                % (number, current[0]["STATUS"] if current else "inexistant"))
        found: dict[str, Any] = {"by_tid": {}}

        def probe() -> bool:
            # TOUS les TID à chaque sondage : un IDoc retransmis en porte
            # plusieurs, et s'arrêter au premier ignorerait en silence
            # l'entrant du second.
            by_tid: dict[str, list[str]] = {}
            for tid in tids:
                rows = self.read_rfc_table(
                    "EDIDS", ["DOCNUM", "COUNTR", "STATUS"], alias=alias,
                    options=["TID EQ '%s'" % tid])
                candidates = idoc_status.counterpart_candidates(number, rows)
                if candidates:
                    by_tid[tid] = candidates
            found["by_tid"] = by_tid
            return bool(by_tid)

        lost = rfc_channel.poll_rfc(probe, timestr_to_secs(timeout), timestr_to_secs(poll))
        by_tid = found["by_tid"]
        if not by_tid:
            raise AssertionError(
                "Aucun IDoc lié à %s (TID %s) après %s : l'envoi tRFC n'a pas "
                "créé son vis-à-vis (moniteur SM58, destination du port).%s"
                % (number, ", ".join(tids), timeout,
                   " Dernière erreur RFC : %s." % lost if lost else ""))
        candidates = sorted({other for others in by_tid.values() for other in others})
        if len(candidates) > 1:
            raise AssertionError(
                "Plusieurs IDocs sont liés à %s (%s) : %s. Départager par le "
                "type de message ou la direction."
                % (number, "; ".join("TID %s -> %s" % (tid, ", ".join(others))
                                     for tid, others in sorted(by_tid.items())),
                   ", ".join(candidates)))
        found["tid"] = next(iter(sorted(by_tid)))
        other = candidates[0]
        row = self.read_rfc_table(
            "EDIDC", ["DOCNUM", "STATUS", "DIRECT"], alias=alias,
            options=["DOCNUM EQ '%s'" % other])
        return {"docnum": number, "tid": found["tid"], "counterpart": other,
                "counterpart_direction": row[0]["DIRECT"] if row else "",
                "counterpart_status": row[0]["STATUS"] if row else ""}

    def _idoc_history(self, docnum: str, alias: str) -> list[dict[str, str]]:
        """L'historique ``EDIDS`` d'un IDoc, dans l'ordre des compteurs."""
        rows = self.read_rfc_table(
            "EDIDS", list(idoc_status.HISTORY_FIELDS), alias=alias,
            options=["DOCNUM EQ '%s'" % docnum])
        return sorted(rows, key=lambda row: str(row.get("COUNTR", "")))
