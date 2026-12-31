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
from sapfx_common.com_safety import SessionDisconnectedError, raise_if_session_is_lost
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
        try:
            status = self.session.findById(_STATUSBAR)
            return message_identity(
                getattr(status, "MessageType", ""), getattr(status, "MessageId", ""),
                getattr(status, "MessageNumber", ""), getattr(status, "Text", ""),
                self._statusbar_parameters(status))
        except (AttributeError, com_error) as exc:
            raise_if_session_is_lost(exc, "la barre de statut ne se lit pas")
            raise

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
            except SessionDisconnectedError:    # rien ne la ramènera
                raise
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
        """Lit le message de la barre de statut, avec sa classe et son numéro.

        La barre de statut est la ligne de messages en bas de l'écran SAP GUI. Son texte est
        traduit, mais chaque message porte une classe et un numéro qui sont les mêmes dans toutes
        les langues : ``MO`` et ``402`` pour une table inconnue dans SE16. Pour vérifier un message
        connu, prendre `Status Message Should Be`. Quand seul le type compte, `Get Status Message`
        suffit.

        Arguments :
        - ``timeout`` : combien de temps attendre qu'un message s'affiche, ``10s`` par exemple. À
          donner après un enregistrement, dont le message peut tarder. Sans lui, la barre est lue
          une seule fois.

        Rend un dictionnaire :
        - ``type`` : ``S`` succès, ``W`` avertissement, ``E`` erreur, ``I`` information, ``A``
          abandon ;
        - ``class`` et ``number`` : la classe et le numéro du message ;
        - ``identity`` : les trois réunis, ``MO/E/402``, vide quand aucun message n'est affiché ;
        - ``text`` : le texte affiché ;
        - ``parameters`` : les valeurs insérées dans le texte, un nom de table par exemple.

        Sans message, le keyword n'échoue pas, même au bout du délai : vérifier ``identity``. Un
        message laissé par le geste précédent est rendu aussitôt.

        Exemple :
        | ${message}=    `Get Status Message Identity`    timeout=5s
        | Should Be Equal    ${message}[identity]    MO/E/402
        | Should Be Equal    ${message}[parameters][0]    ZZ_NO_SUCH_TABLE
        """
        # après un enregistrement, la barre peut être lue vide alors que SAP a déjà fait le travail
        # : c'est la raison d'être de `timeout`.
        if timeout is None:
            return self._read_status_identity()
        return self._wait_for_status_identity(lambda identity: bool(identity["identity"]), timeout)

    def status_message_should_be(self, message_class, message_number, message_type=None,
                                 timeout=None):
        """Vérifie quel message s'affiche dans la barre de statut, par sa classe et son numéro.

        La barre de statut est la ligne de messages en bas de l'écran SAP GUI. Le texte d'un message
        est traduit, sa classe et son numéro non. Pour les trouver, provoquer le message une fois et
        appeler `Get Status Message Identity`.

        Arguments :
        - ``message_class`` : la classe du message, ``MO`` par exemple.
        - ``message_number`` : son numéro, ``402`` par exemple. ``2`` et ``002`` se valent.
        - ``message_type`` : son type : ``S`` succès, ``W`` avertissement, ``E`` erreur, ``I``
          information, ``A`` abandon. Sans lui, tous conviennent.
        - ``timeout`` : combien de temps attendre ce message, ``10s`` par exemple. À donner après un
          enregistrement, ou quand l'ancien message est peut-être encore affiché. Sans lui, la barre
          est lue une seule fois.

        Rend le message lu, un dictionnaire comme celui de `Get Status Message Identity`. L'échec
        donne le message attendu et celui qui est affiché, avec son texte.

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
        """Vérifie que SAP refuse à l'utilisateur connecté de lancer une transaction.

        C'est le test d'un droit absent. Se connecter avec l'utilisateur à tester, puis appeler ce
        keyword : il lance la transaction et échoue si elle s'ouvre. Pour lancer une transaction qui
        doit s'ouvrir, prendre `Run Transaction`.

        Arguments :
        - ``transaction`` : le code de la transaction, ``SU01`` par exemple.
        - ``accepted_identities`` : les messages de refus acceptés, en liste ou séparés par des
          virgules. Le même refus en a deux selon l'écran de départ : ``S#/E/077`` depuis le menu
          SAP Easy Access, ``00/E/172`` depuis un écran vide. Sans lui, tout message d'erreur
          convient.

        Rend le message du refus, un dictionnaire comme celui de `Get Status Message Identity`, avec
        en plus l'écran où SAP est resté : ``program``, ``screen_number`` et ``transaction``.

        Échoue quand la transaction s'ouvre, quand SAP change d'écran ou affiche une fenêtre, et
        quand le message n'est pas une erreur. Une transaction qui n'existe pas échoue donc aussi :
        SAP répond par un message de type ``S``, qui ne prouve rien sur les droits.

        Un refus identique, resté affiché après un essai précédent, serait pris pour le nouveau.
        Comparer ``parameters``, qui contient le code de la transaction refusée.

        Exemple :
        | ${refusal}=    `Transaction Start Should Be Refused`    SEPM_SO
        | ...    accepted_identities=S#/E/077,00/E/172
        | Should Be Equal    ${refusal}[parameters][0]    SEPM_SO
        """
        # le même refus porte deux identités selon l'écran de départ, `S#/E/077` depuis SAP Easy
        # Access et `00/E/172` depuis l'écran vide S000, d'où une liste d'identités admises.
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
