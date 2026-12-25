"""Mixin *barre de statut* : l'IDENTITÉ d'un message, pas seulement son type.

`Get Status Message` (module principal) rend le type et le texte localisé ;
ce mixin lit ce que ``wnd[0]/sbar`` expose en plus (mesuré le 2026-09-08 sur
ABAP 2023) : ``MessageId`` (la classe de message ABAP, complétée à droite sur
20 caractères), ``MessageNumber`` et ``MessageParameter(index)`` (une MÉTHODE,
les variables ``&`` du message). Deux refus différents du même écran, tous
deux de type ``E``, deviennent ainsi discernables sans un mot de texte
localisé (``MO/E/402`` contre ``MO/E/410``) : la convention #3 côté SAP GUI,
au même grain que `Rfc Should Fail With Message Id` côté RFC. Logique pure
dans ``sapfx_common.status_message``.
"""
import time
from typing import TYPE_CHECKING, Any

from pythoncom import com_error
from robot.api import logger
from robot.utils import timestr_to_secs

from sapfx_common import touch_log
from sapfx_common.polling import poll_until
from sapfx_common.robot_args import OptionalNameListInput, as_name_list
from sapfx_common.transaction_code import TransactionCodeInput
from sapfx_common.status_message import (
    format_identity_mismatch,
    identity_matches,
    message_identity,
)

_STATUSBAR = "wnd[0]/sbar"
_MAX_PARAMETERS = 4          # SAP porte quatre variables &1 à &4 dans un message
_POLL_SECONDS = 0.05         # une relecture de la barre coûte 10 à 20 ms (mesuré)


class StatusBarKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Suppose ``self.session`` connectée."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), déclaré pour mypy seulement :
        # `Transaction Start Should Be Refused` est annoté (type NameList),
        # donc son corps est vérifié.
        session: Any
        def _has_nav_prefix(self, transaction: str) -> bool: ...
        def _screen_identity_or_none(self) -> Any: ...
        def _modal_open(self) -> Any: ...
        def send_vkey(self, vkey_id: Any, window: int = 0) -> None: ...
        def wait_until_busy_done(self, timeout: Any = None) -> None: ...
        def take_screenshot(self, screenshot_name: str = ...) -> Any: ...

    def _statusbar_parameters(self, status):
        method = getattr(status, "MessageParameter", None)
        if method is None:
            return []
        parameters = []
        for index in range(_MAX_PARAMETERS):
            try:
                parameters.append(str(method(index) or ""))
            except (AttributeError, com_error, TypeError, ValueError):
                break
        return parameters

    def _read_status_identity(self):
        status = self.session.findById(_STATUSBAR)
        return message_identity(
            getattr(status, "MessageType", ""), getattr(status, "MessageId", ""),
            getattr(status, "MessageNumber", ""), getattr(status, "Text", ""),
            self._statusbar_parameters(status))

    def _wait_for_status_identity(self, accept, timeout):
        """Relit la barre jusqu'à une identité que ``accept`` admet, au plus
        ``timeout``, et rend la DERNIÈRE lue. Une barre illisible (session
        occupée) est relue ; si elle l'est encore au délai, sa panne remonte."""
        last = {"identity": None, "error": None}
        reads = 0

        def accepted():
            nonlocal reads
            reads += 1
            try:
                last.update(identity=self._read_status_identity(), error=None)
            except Exception as exc:    # noqa: BLE001 (relue, puis relevée au délai)
                last["error"] = exc
                return False
            return accept(last["identity"])

        started = time.monotonic()
        found = poll_until(accepted, timestr_to_secs(timeout), _POLL_SECONDS)
        if last["error"] is not None:
            raise last["error"]
        if reads > 1:
            logger.info("Barre de statut : %s, %s après %d ms et %d lectures." % (
                last["identity"]["identity"] or "aucun message identifié",
                "attendu" if found else "délai écoulé",
                round((time.monotonic() - started) * 1000), reads))
        return last["identity"]

    def get_status_message_identity(self, timeout=None):
        """L'IDENTITÉ du message de la barre de statut : dict JSON-safe
        ``{type, class, number, identity, text, parameters}`` où ``identity``
        vaut ``MO/E/402`` (classe/type/numéro, la forme du canal RFC) et reste
        VIDE quand aucun message n'est affiché. ``class`` est la classe de
        message ABAP (``MessageId``, padding de champ retiré : ``MO``),
        ``number`` son numéro, ``parameters`` les variables ``&`` ; ``text``
        n'est là que pour le lecteur. C'est l'ancre locale-safe d'un refus
        EXACT, là où `Get Status Message` ne donne que le type.

        ``timeout`` (``10s``) relit la barre tant qu'aucun message n'y est,
        au plus ce délai : à donner après un geste qui DOIT répondre par un
        message (une sauvegarde), la barre pouvant être lue vide alors que
        SAP a déjà fait le travail (mesuré le 2026-12-24 sur OB08). Sans
        ``timeout``, une seule lecture. Au délai, la dernière lecture est
        rendue, identité vide, jamais une erreur : l'appelant juge. Un message
        resté du geste PRÉCÉDENT est rendu aussitôt : quand le message attendu
        est connu, préférer `Status Message Should Be` avec ``timeout``.

        Exemple :
        | ${message}=    `Get Status Message Identity`    timeout=5s
        | Should Be Equal    ${message}[identity]    MO/E/402
        | Should Be Equal    ${message}[parameters][0]    ZZ_NO_SUCH_TABLE
        """
        if timeout is None:
            return self._read_status_identity()
        return self._wait_for_status_identity(lambda identity: bool(identity["identity"]), timeout)

    def status_message_should_be(self, message_class, message_number, message_type=None,
                                 timeout=None):
        """Échoue si la barre de statut ne porte pas le message de classe
        ``message_class`` et de numéro ``message_number`` (et du type
        ``message_type`` quand il est donné) : ``Status Message Should Be    MO
        402    E``. L'échec nomme l'attendu, l'identité lue et son texte, ou
        dit qu'aucun message n'est affiché. Retourne l'identité lue.

        ``timeout`` (``10s``) relit la barre jusqu'à CE message, au plus ce
        délai : à donner après une sauvegarde, dont le message peut n'arriver
        qu'une fois le travail fait, ou quand le message du geste précédent
        est encore affiché. Sans ``timeout``, une seule lecture.

        Exemple :
        | `Input Text`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    ZZ_NO_SUCH_TABLE
        | `Send Vkey`    0
        | `Status Message Should Be`    MO    402    E
        """
        def expected(identity):
            return identity_matches(identity, message_class, message_number, message_type)

        identity = (self._read_status_identity() if timeout is None
                    else self._wait_for_status_identity(expected, timeout))
        if not expected(identity):
            self.take_screenshot()
            raise AssertionError(
                format_identity_mismatch(identity, message_class, message_number, message_type))
        return identity

    def transaction_start_should_be_refused(
            self, transaction: TransactionCodeInput,
            accepted_identities: OptionalNameListInput = None):
        """Lance ``transaction`` et échoue sauf si son LANCEMENT est refusé :
        la transaction active n'est pas celle demandée et la barre de statut
        porte un message de type ``E`` ou ``A``. Rend l'identité du refus
        (celle de `Get Status Message Identity`) complétée de l'écran où la
        session est restée (``program``, ``screen_number``, ``transaction``).

        C'est le constat d'un refus d'autorisation au lancement (``S_TCODE``
        absent), là où `Run Transaction` échoue en capturant l'écran : un refus
        ATTENDU ne doit ni passer par une erreur rattrapée dans la suite, ni
        produire une capture dans un run vert. Une transaction qui démarre
        échoue en le disant ; un refus de type ``S`` ou ``W`` aussi (une
        transaction inexistante répond en ``S``, ce n'est pas un refus de
        droits).

        La session doit être restée sur son écran de départ, sans dialogue
        ouvert : une transaction qui démarre puis redirige ailleurs avec un
        message ``E`` n'est pas un refus de lancement.

        Limite connue : un message identique resté d'un essai précédent sur le
        même écran ne se distingue pas d'un refus neuf ; le paramètre du
        message (le code de transaction) est à confronter par l'appelant.

        ``accepted_identities`` (liste ou chaîne à virgules) restreint les
        identités admises. Le même refus en porte deux selon l'écran de départ,
        mesuré le 2026-10-07 sur la 758 : ``S#/E/077`` depuis l'accueil SAP
        Easy Access, ``00/E/172`` depuis l'écran vide ``S000``.

        Exemple :
        | ${refusal}=    `Transaction Start Should Be Refused`    SEPM_SO
        | ...    accepted_identities=S#/E/077,00/E/172
        | Should Be Equal    ${refusal}[parameters][0]    SEPM_SO
        """
        code = str(transaction).strip()
        okcode = code if self._has_nav_prefix(code) else "/n" + code
        expected = code[2:] if self._has_nav_prefix(code) and len(code) > 2 else code
        before = self._screen_identity_or_none()
        if before is None:
            raise AssertionError(
                "The SAP session is unreadable before starting '%s': a refusal "
                "could not be told from a session that is gone." % code)
        touch_log.record_transaction("SapEccLibrary", code)
        self.session.findById("wnd[0]/tbar[0]/okcd").text = okcode
        self.send_vkey(0)
        self.wait_until_busy_done()
        info = self.session.Info
        screen = {"program": str(info.Program), "screen_number": str(info.ScreenNumber),
                  "transaction": str(info.Transaction)}
        if screen["transaction"].upper().lstrip("/") == expected.upper().lstrip("/"):
            self.take_screenshot()
            raise AssertionError(
                "Transaction '%s' STARTED (%s/%s): a refusal was expected."
                % (expected, screen["program"], screen["screen_number"]))
        after = (screen["program"], screen["screen_number"], screen["transaction"])
        if after != before or self._modal_open():
            # Un refus de lancement laisse la session sur son écran de départ,
            # sans dialogue ; une transaction qui démarre puis redirige ailleurs
            # avec un message E n'est pas un refus de droits.
            self.take_screenshot()
            raise AssertionError(
                "Transaction '%s' did not start, but the session left its starting "
                "screen (%s -> %s%s): not a plain refusal at start."
                % (expected, "/".join(before) if before else "?", "/".join(after),
                   ", a dialog is open" if self._modal_open() else ""))
        identity = self.get_status_message_identity()
        if identity["type"] not in ("E", "A"):
            self.take_screenshot()
            raise AssertionError(
                "Transaction '%s' did not start, but the status bar carries no "
                "error (%s): not a refusal of rights. A transaction that does "
                "not exist answers with type S." % (expected, identity["identity"] or "no message"))
        accepted = [name.upper() for name in as_name_list(accepted_identities, "accepted_identities")]
        if accepted and identity["identity"].upper() not in accepted:
            self.take_screenshot()
            raise AssertionError(
                "Transaction '%s' was refused with %s (%s), not with one of %s."
                % (expected, identity["identity"], identity["text"], ", ".join(accepted)))
        result = dict(identity)
        result.update(screen)
        return result
