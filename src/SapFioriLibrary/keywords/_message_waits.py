"""Attendre un MESSAGE de la page UI5 (erreur d'un champ, refus d'une sauvegarde).

Un message arrive avec la réponse du serveur, après le geste qui l'a causé, et le même texte
peut déjà être là depuis un geste précédent. `Wait For Ui5 Message` attend donc le message
NOUVEAU, reconnu à son instance, jamais à son texte : le texte est traduit, et une même
validation réémise par le serveur est un message neuf. C'est le pendant web de la barre de
statut SAP GUI, où l'on juge un type et une classe, jamais une phrase.
"""
import ast
import re
from typing import TYPE_CHECKING, Any, Optional

from robot.utils import timestr_to_secs

from sapfx_common.polling import error_headline, poll_until

from ._popups import describe_popups

MESSAGE_TYPES = ("Error", "Warning", "Success", "Information", "None")
_LISTED_MESSAGES = 10


def as_messages(value: Any) -> list:
    """Les messages d'un relevé de `Get Ui5 Messages`, donné entier, réduit à sa liste
    ``messages``, ou sous sa forme écrite en texte (ce qu'envoie un agent)."""
    given = value
    if isinstance(value, str) and value.strip():
        try:
            value = ast.literal_eval(value.strip())
        except (ValueError, SyntaxError):
            value = [None]
    if isinstance(value, dict):
        value = value.get("messages", [value])
    messages = list(value or [])
    if not all(isinstance(message, dict) and "id" in message for message in messages):
        raise ValueError("already_shown attend le relevé de `Get Ui5 Messages`, reçu : %r." % (given,))
    return messages


def new_messages(shown: Any, known: Any, message_type: str = "", target: str = "", code: str = "") -> list:
    """Les messages absents de ``known`` qui portent le type, la cible et le code demandés.
    Une cible se donne entière ou par sa fin : ``BeginDate`` vaut pour ``/Travel(...)/BeginDate``."""
    before = {message["id"] for message in known}
    return [message for message in shown if message["id"] not in before
            and (not message_type or message["type"] == message_type)
            and (not code or message["code"] == code)
            and (not target or message["target"] == target
                 or message["target"].endswith("/" + target.lstrip("/")))]


def _created(message: dict) -> int:
    """Le rang de création d'un message : UI5 numérote ses messages dans l'ordre, au bout de leur
    identifiant (``id-<instant>-<n>``), alors que sa liste est rangée par champ."""
    number = re.search(r"-(\d+)$", str(message["id"]))
    return int(number.group(1)) if number else -1


def most_severe(messages: list) -> dict:
    """Le message le plus grave ; à gravité égale, le plus récent."""
    def rank(message: dict) -> tuple:
        kind = message["type"]
        return (-MESSAGE_TYPES.index(kind) if kind in MESSAGE_TYPES else -len(MESSAGE_TYPES), _created(message))
    return dict(max(messages, key=rank).items())


def format_messages(messages: list) -> str:
    lines = ["  %s %s sur %s : %s" % (m["type"], m["code"] or "(sans code)", m["target"] or "(sans cible)",
                                      m["message"]) for m in messages[:_LISTED_MESSAGES]]
    if len(messages) > _LISTED_MESSAGES:
        lines.append("  ... et %d autres" % (len(messages) - _LISTED_MESSAGES))
    return "\n".join(lines) or "  aucun message"


class MessageWaitKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : attendre un message nouveau."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        ui5_timeout: Any
        def _page_errors(self) -> str: ...
        def get_ui5_messages(self, include_toasts: bool = True) -> Any: ...
        def get_ui5_open_popups(self) -> Any: ...

    def wait_for_ui5_message(self, already_shown=None, message_type: str = "", target: str = "",
                             code: str = "", timeout=None) -> dict:
        """Attend un nouveau message de l'application, une erreur de champ ou un refus du serveur, et
        le rend.

        Un message reste attaché à la page et porte un type, un code et un champ visé, qui ne
        changent pas avec la langue. Pour le petit texte qui s'efface tout seul, prendre `Wait For
        Ui5 Toast` ; pour vérifier qu'il n'y a aucune erreur, `Ui5 Should Have No Messages Of Type`.

        Arguments :
        - ``already_shown`` : ce que `Get Ui5 Messages` a rendu juste avant le geste. Le keyword
          attend alors un message qui n'y figure pas, même si le texte est identique. Sans lui, un
          ancien message répond tout de suite.
        - ``message_type`` : ``Error``, ``Warning``, ``Success``, ``Information`` ou ``None``.
        - ``target`` : le champ visé, par son chemin entier ou sa fin, ``BeginDate`` par exemple.
        - ``code`` : l'identifiant technique du message, exact.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).

        Rend un dictionnaire : ``id``, ``type``, ``code``, ``message``, ``target`` et
        ``description``. Quand un geste en cause plusieurs, c'est le plus grave, et le plus récent à
        gravité égale.

        L'échec liste les messages de la page et les popups ouverts. Le piège est là : une
        application SAP Fiori elements garde ses messages pour elle tant que son dialogue d'erreur
        est ouvert. Le fermer d'abord, avec `Click Ui5 Dialog Button` puis `Wait For Ui5 Popup To
        Close`.

        Exemple :
        | ${before}=    `Get Ui5 Messages`
        | `Click Ui5 Control`    idSuffix=StandardAction::Save
        | ${popup}=    `Wait For Ui5 Popup`    kind=dialog
        | `Click Ui5 Dialog Button`    0
        | `Wait For Ui5 Popup To Close`    ${popup}
        | ${message}=    `Wait For Ui5 Message`    ${before}    message_type=Error    target=BeginDate
        | Should Not Be Empty    ${message}[message]
        """
        kind = str(message_type or "").strip().capitalize()
        if kind and kind not in MESSAGE_TYPES:
            raise ValueError("message_type attend l'un de %s, reçu : %r." % (", ".join(MESSAGE_TYPES), message_type))
        known, field, technical = as_messages(already_shown), str(target or ""), str(code or "")
        found: list = []
        shown: Optional[list] = None
        error = ""

        def check() -> bool:
            nonlocal found, shown, error
            try:
                shown = list(self.get_ui5_messages()["messages"])
            except Exception as failure:  # noqa: BLE001 (page qui navigue : relue)
                error = error_headline(failure)
                return False
            found = new_messages(shown, known, kind, field, technical)
            return bool(found)

        budget = timestr_to_secs(timeout if timeout is not None else self.ui5_timeout)
        if poll_until(check, budget, step=self.poll_interval):
            return most_severe(found)
        if shown is None:
            raise AssertionError("Aucun message lu en %g s, la page ne se lit pas (%s)." % (budget, error))
        wanted = ", ".join("%s %s" % pair for pair in
                           (("type", kind), ("cible", field), ("code", technical)) if pair[1])
        raise AssertionError("Aucun %smessage%s en %g s.%s%s Messages de la page :\n%s" % (
            "nouveau " if known else "", " (%s)" % wanted if wanted else "", budget,
            self._holding_popups(), self._page_errors(), format_messages(shown)))

    def _holding_popups(self) -> str:
        """La phrase qui nomme les popups ouverts, vide sans popup. Mesuré le 2026-12-29 sur une
        page Fiori Elements : zéro message pendant tout le dialogue d'erreur, quatre dans la
        seconde qui suit sa fermeture."""
        try:
            popups = self.get_ui5_open_popups()
        except Exception:  # noqa: BLE001 (complète un échec, n'en est jamais la cause)
            return ""
        return " Popups %s ; un dialogue ouvert peut retenir les messages, le fermer d'abord." % (
            describe_popups(popups)) if popups else ""
