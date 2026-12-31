"""Le message de la barre de statut d'une session *WebGUI* (SAP GUI for HTML).

Le miroir web de `Get Status Message` : le TYPE du message, qui ne dépend pas de la
langue, et son texte. La barre publie les deux dans son ``lsdata``, même vide (relevé
live 2026-12-28, S/4HANA 1909, programme de démonstration ``DEMO_MESSAGES``) :
``messageType`` y vaut ``Error``, ``Warning``, ``OK`` ou rien.

Un message de type I ou A n'y passe pas : SAP l'ouvre dans une fenêtre (``wnd[1]``).
Une attente qui n'aboutit pas la nomme donc, au lieu de dire que rien n'est venu.
La classe et le numéro du message, que SAP GUI donne, ne sont pas dans la page.

Le message du geste PRÉCÉDENT reste affiché jusqu'à la réponse de SAP au suivant : une
attente commence donc par le repos de la page, sans quoi l'ancien répondrait pour le nouveau
(la requête part une quarantaine de millisecondes après le clic, relevé live sur S/4HANA 2023).
"""
from typing import TYPE_CHECKING, Any, Optional

from robot.utils import timestr_to_secs

from sapfx_common.polling import poll_until

from .._webgui_js import WEBGUI_DIALOG_TEXT_PROBE_JS, WEBGUI_STATUS_PROBE_JS

# Ce que la barre publie, et la lettre SAP du même type (`Get Status Message`).
MESSAGE_TYPES = {"": "", "ERROR": "E", "WARNING": "W", "OK": "S"}


def status_letter(published: Any) -> str:
    """La lettre SAP d'un ``messageType`` publié. Un type inconnu est rendu tel quel :
    ni une barre vide, ni un type deviné."""
    raw = str(published or "").strip()
    return MESSAGE_TYPES.get(raw.upper(), raw)


def status_matches(status: tuple, message_type: str, contains: Any) -> bool:
    """Vrai quand la barre porte un message de ce type, et ``contains`` dans son texte."""
    return status[0] == message_type and str(contains or "").lower() in str(status[1]).lower()


class WebguiStatusKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : lire et vérifier la barre de statut
    d'une session WebGUI."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        ui5_timeout: Any
        def _await_last_answer(self, budget: float) -> float: ...
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...

    def get_webgui_status_message(self, timeout=None) -> tuple:
        """Lit le message affiché dans la barre de statut d'une transaction ouverte dans le navigateur.

        La barre de statut est la ligne de messages en bas de l'écran SAP. Elle dit si le geste a
        réussi, avec un type qui est le même dans toutes les langues et un texte traduit. Quand on
        sait quel type attendre, prendre `Webgui Status Message Should Be`, qui vérifie en une
        ligne.

        Arguments :
        - ``timeout`` : combien de temps attendre la réponse de SAP, puis un message. Sans lui, la
          barre est lue tout de suite : elle peut encore montrer le message du geste précédent.

        Rend deux valeurs, le type et le texte : ``S`` (succès), ``W`` (avertissement) ou ``E``
        (erreur). Les deux sont vides quand la barre ne porte aucun message, même après l'attente.

        Un message d'information ou d'abandon n'est pas dans la barre : SAP l'ouvre dans une
        fenêtre. Quand cette fenêtre retire la barre de la page, le keyword échoue en donnant son
        texte. Il échoue aussi quand la page n'affiche pas de transaction, ou quand celle-ci est
        dans un cadre où l'on n'est pas entré.

        Exemple :
        | `Fill Sid Input`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    ZZ_NO_SUCH_TABLE
        | `Click Sid`    wnd[0]/tbar[1]/btn[7]
        | ${type}    ${text}=    `Get Webgui Status Message`    timeout=10s
        | Should Be Equal    ${type}    E
        """
        return self._wait_webgui_status(lambda status: bool(status[0]), timeout)

    def webgui_status_message_should_be(self, message_type: str, contains=None,
                                        timeout=None) -> tuple:
        """Vérifie que la barre de statut d'une transaction porte un message du type attendu.

        La barre de statut est la ligne de messages en bas de l'écran SAP. À placer après un geste
        dans une transaction ouverte dans le navigateur : le keyword attend d'abord la réponse de
        SAP, il ne se trompe donc pas avec le message d'avant. Pour lire le message sans rien
        vérifier, prendre `Get Webgui Status Message`.

        Arguments :
        - ``message_type`` : ``S`` (succès), ``W`` (avertissement) ou ``E`` (erreur).
        - ``contains`` : un morceau que le texte doit contenir, majuscules ou minuscules. Le texte
          est traduit : y chercher une valeur, un nom de table ou un numéro de document, plutôt
          qu'une phrase.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).

        Rend le type et le texte lus.

        L'échec donne le message trouvé, et le texte de la fenêtre ouverte s'il y en a une. SAP
        affiche en effet les messages d'information et d'abandon dans une fenêtre : les types ``I``
        et ``A`` sont refusés.

        Exemple :
        | `Fill Sid Input`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    ZZ_NO_SUCH_TABLE
        | `Click Sid`    wnd[0]/tbar[1]/btn[7]
        | `Webgui Status Message Should Be`    E    contains=ZZ_NO_SUCH_TABLE
        """
        wanted = str(message_type or "").strip().upper()
        if wanted not in ("S", "W", "E"):
            raise ValueError("Type de message %r : la barre de statut WebGUI ne porte que S (succès), "
                             "W (avertissement) et E (erreur). Un message I ou A s'ouvre dans une "
                             "fenêtre, dont les champs se lisent par leur SID." % (message_type,))
        status = self._wait_webgui_status(lambda one: status_matches(one, wanted, contains),
                                          timeout if timeout is not None else self.ui5_timeout)
        if not status_matches(status, wanted, contains):
            raise AssertionError("Message de statut WebGUI attendu : type %s%s ; lu : %s.%s" % (
                wanted, " contenant %r" % str(contains) if contains else "",
                "type %s, texte %r" % status if status[0] else "aucun message",
                self._webgui_dialog_hint()))
        return status

    def _wait_webgui_status(self, accept: Any, timeout: Any) -> tuple:
        """La dernière lecture de la barre, dès que ``accept`` l'admet ou au délai ; avec un
        délai, la page est d'abord attendue au repos. Une page qui ne se lit pas n'est pas une
        barre vide : au délai, elle échoue."""
        last: dict = {"status": None, "error": None}

        def accepted() -> bool:
            try:
                last.update(status=self._read_webgui_status(), error=None)
            except Exception as error:  # noqa: BLE001 (page en cours de rendu : relue)
                last.update(status=None, error=error)
            return last["status"] is not None and accept(last["status"])

        budget = 0.0 if timeout is None else self._await_last_answer(float(timestr_to_secs(timeout)))
        poll_until(accepted, budget, step=self.poll_interval)
        if last["status"] is None:
            # Une fenêtre ouverte retire la barre de la page (relevé live, S/4HANA 1909).
            raise AssertionError("Aucune barre de statut WebGUI sur la page%s.%s" % (
                " (%s)" % last["error"] if last["error"] else "",
                self._webgui_dialog_hint() or " La session est-elle ouverte ? Si le WebGUI est dans "
                                              "une iframe, Set Ui5 Frame d'abord."))
        return last["status"]

    def _read_webgui_status(self) -> Optional[tuple]:
        """``(lettre, texte)``, ou ``None`` quand la page ne porte aucune barre."""
        found = self._evaluate(WEBGUI_STATUS_PROBE_JS)
        if not isinstance(found, dict):
            return None
        letter = status_letter(found.get("type"))
        return letter, str(found.get("text") or "") if letter else ""

    def _webgui_dialog_hint(self) -> str:
        """Ce que dit la fenêtre ouverte par-dessus l'écran, pour un message d'échec."""
        try:
            text = str(self._evaluate(WEBGUI_DIALOG_TEXT_PROBE_JS) or "")
        except Exception:  # noqa: BLE001 (une aide au diagnostic ne masque pas l'échec)
            return ""
        return (" Une fenêtre est ouverte par-dessus l'écran (un message I ou A s'affiche ainsi) : %r."
                % text) if text else ""
