"""Attendre un TOAST (``sap.m.MessageToast``), le message qui s'efface tout seul.

Un toast s'affiche environ trois secondes : le chercher à l'écran, c'est parfois arriver
après lui. La page garde donc les vingt derniers dès la première lecture de `Get Ui5
Messages`, et c'est là que ce keyword les lit.

Un toast NOUVEAU se reconnaît à lui-même (texte et heure), jamais à un compte : au-delà de
vingt, le compte ne monte plus, et un rechargement de la page le remet à zéro.
"""
import ast
from typing import TYPE_CHECKING, Any, Optional

from robot.utils import timestr_to_secs

from sapfx_common.polling import error_headline, poll_until


def as_toasts(value: Any) -> list:
    """Les toasts d'un relevé de `Get Ui5 Messages`, donné entier, réduit à sa liste
    ``toasts``, ou sous sa forme écrite en texte (ce qu'envoie un agent)."""
    given = value
    if isinstance(value, str) and value.strip():
        try:
            value = ast.literal_eval(value.strip())
        except (ValueError, SyntaxError):
            value = [None]
    if isinstance(value, dict):
        value = value.get("toasts", [value])
    toasts = list(value or [])
    if not all(isinstance(toast, dict) and "text" in toast for toast in toasts):
        raise ValueError("already_shown attend le relevé de `Get Ui5 Messages`, reçu : %r." % (given,))
    return toasts


def new_toasts(shown: Any, known: Any, contains: str = "") -> list:
    """Les toasts qui ne sont pas parmi ``known``, dans l'ordre, et portent ``contains``."""
    before = {(toast["text"], toast.get("time")) for toast in known}
    return [toast for toast in shown if (toast["text"], toast.get("time")) not in before
            and contains.casefold() in str(toast["text"]).casefold()]


class ToastKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : attendre un toast nouveau."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        ui5_timeout: Any
        def get_ui5_messages(self, include_toasts: bool = True) -> Any: ...

    def wait_for_ui5_toast(self, already_shown=None, contains: str = "", timeout=None) -> dict:
        """Attend un toast, le petit message qui s'affiche quelques secondes après un geste, et rend
        son texte.

        Un toast confirme souvent un enregistrement, puis s'efface tout seul. Le keyword le retrouve
        même s'il a déjà quitté l'écran, la page gardant la trace des vingt derniers. Pour une
        erreur de champ ou un refus du serveur, qui restent affichés, prendre `Wait For Ui5
        Message`.

        Arguments :
        - ``already_shown`` : ce que `Get Ui5 Messages` a rendu juste avant le geste. Le keyword
          attend alors un toast qui n'y figure pas. Sans lui, un toast plus ancien répond tout de
          suite à la place du nouveau.
        - ``contains`` : une partie du texte attendu, majuscules ou minuscules. Ce texte est traduit
          : préférer un numéro de document à une phrase.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).

        Rend un dictionnaire : ``text``, et ``time`` en millisecondes depuis 1970. Quand plusieurs
        toasts correspondent, c'est le dernier. L'échec liste ceux que la page a montrés.

        La lecture faite avant le geste sert aussi à mettre la page à l'écoute : un toast parti
        avant toute lecture ne se retrouve pas.

        Exemple :
        | ${before}=    `Get Ui5 Messages`
        | `Click Ui5 Control`    controlType=sap.m.Button
        | ${toast}=    `Wait For Ui5 Toast`    ${before}
        | Should Not Be Empty    ${toast}[text]
        """
        known = as_toasts(already_shown)
        text = str(contains or "")
        found: list = []
        heard: Optional[list] = None
        error = ""

        def check() -> bool:
            nonlocal found, heard, error
            try:
                heard = list(self.get_ui5_messages()["toasts"])
            except Exception as failure:  # noqa: BLE001 (page qui navigue : relue)
                error = error_headline(failure)
                return False
            found = new_toasts(heard, known, text)
            return bool(found)

        budget = timestr_to_secs(timeout if timeout is not None else self.ui5_timeout)
        if poll_until(check, budget, step=self.poll_interval):
            return dict(found[-1])
        if heard is None:
            raise AssertionError("Aucun toast lu en %g s, la page ne se lit pas (%s)." % (budget, error))
        raise AssertionError("Aucun %stoast%s en %g s (%s)." % (
            "nouveau " if known else "", " contenant %r" % text if text else "", budget,
            "entendus : " + ", ".join(repr(toast["text"]) for toast in heard) if heard else "aucun entendu"))
