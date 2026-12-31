"""Changer de transaction dans une session *WebGUI* (SAP GUI for HTML), sans en ouvrir une autre.

La seule voie connue était l'adresse (``~transaction=SE16``) : chaque navigation ouvre une
NOUVELLE session sur le serveur et y laisse l'ancienne. Le champ de commande de SAP GUI est
pourtant dans la page, seulement masqué par ses parents (relevé live 2026-12-28, S/4HANA
1909) : rendu visible le temps de la saisie, il accepte ``/nSE16`` comme SAP GUI, dans la
même session, et SAP le masque de nouveau en répondant.

Comme `Run Transaction` sur SAP GUI, le verdict ne vient jamais du texte de la barre de
statut, traduit : la transaction ACTIVE, lue dans le bandeau, est comparée à celle demandée.
Elle ne dit rien quand la transaction demandée était déjà active. La réponse de SAP se
reconnaît alors au champ de commande : il garde l'OK-code jusqu'à elle, et elle le vide
(relevé live 2026-12-28, S/4HANA 2023).
"""
import re
import time
from typing import TYPE_CHECKING, Any

from robot.utils import timestr_to_secs

from sapfx_common import touch_log
from sapfx_common.polling import poll_until
from sapfx_common.transaction_code import TransactionCodeInput, bare_transaction, transaction_touched

OKCODE_SELECTOR = 'css=[lsdata*="wnd[0]/tbar[0]/okcd"]'

# Rend visibles les parents masqués du champ de commande. `found` à faux : pas de champ, donc
# pas de session WebGUI sur la page.
SHOW_OKCODE_JS = (
    "() => { const field = document.querySelector('[lsdata*=\"wnd[0]/tbar[0]/okcd\"]'); "
    "for (let e = field; e && e !== document.body; e = e.parentElement) { "
    "const style = getComputedStyle(e); "
    "if (style.display === 'none') e.style.setProperty('display', 'inline-block', 'important'); "
    "if (style.visibility === 'hidden') e.style.setProperty('visibility', 'visible', 'important'); } "
    "return {found: !!field}; }")

# Ce que le champ de commande porte encore : l'OK-code tant que SAP n'a pas répondu, vide
# ensuite. `null` : le champ n'est pas dans la page (rendu en cours).
OKCODE_LEFT_JS = (
    "() => { const field = document.querySelector('[lsdata*=\"wnd[0]/tbar[0]/okcd\"]'); "
    "return field ? String(field.value || '') : null; }")

# Les écrans d'accueil : `/n` y revient, et n'en bouge pas quand on y est déjà.
HOME_TRANSACTIONS = ("SMEN", "SESSION_MANAGER", "S000")


def okcode_for(transaction: Any) -> tuple:
    """``(OK-code à saisir, transaction attendue)`` pour un code ou un OK-code. ``/n`` n'en
    attend aucune. Les OK-codes qui ferment la session ou en ouvrent une autre sont refusés :
    ce keyword reste dans LA session de la page."""
    text = str(transaction).strip()
    code = bare_transaction(text)
    if code == "/N":
        return "/n", ""
    if code in ("/NEX", "/NEND"):
        raise ValueError("%s ferme la session WebGUI : utiliser `Log Off Webgui Session`, qui prouve "
                         "la fin de session." % text)
    wanted = transaction_touched(text)
    if wanted is None or re.match(r"^/(?:\*|[oO](?![A-Za-z0-9_]*/))", text):
        raise ValueError("%r ne démarre aucune transaction dans la session courante : donner un code "
                         "(SE16), un OK-code (/nSE16) ou /n." % text)
    return "/n" + wanted, wanted


def transaction_reached(active: str, wanted: str, before: str) -> bool:
    """La transaction active est-elle celle demandée ? Pour ``/n`` : l'accueil, ou au moins
    une autre transaction que celle quittée (un compte peut avoir sa propre transaction de
    départ)."""
    if wanted:
        return active.upper().lstrip("/") == wanted.lstrip("/")
    return bool(active) and (active.upper() in HOME_TRANSACTIONS or active != before)


class WebguiTransactionKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : lancer une transaction dans la session
    WebGUI de la page."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        ui5_timeout: Any
        def _browser(self, *args: Any, **kwargs: Any) -> Any: ...
        def _browser_limit(self, seconds: float) -> Any: ...
        def _type_into(self, *args: Any, **kwargs: Any) -> Any: ...
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _scoped_selector(self, *args: Any, **kwargs: Any) -> Any: ...
        def _top_window(self) -> dict: ...
        def _webgui_dialog_hint(self) -> str: ...
        def get_webgui_session_identity(self, timeout: Any = None) -> dict: ...
        def get_webgui_status_message(self, timeout: Any = None) -> tuple: ...
        def wait_for_ui5_idle(self, *args: Any, **kwargs: Any) -> Any: ...

    def run_webgui_transaction(self, transaction: TransactionCodeInput, timeout=None) -> dict:
        """Lance une transaction dans la session SAP GUI for HTML ouverte, et vérifie qu'elle a
        démarré.

        SAP GUI for HTML, ou WebGUI, affiche les transactions classiques dans le navigateur. Le
        keyword tape le code dans le champ de commande de SAP, même quand la page le cache, et reste
        dans la même session. Rouvrir la page avec ``~transaction=`` dans l'adresse crée au
        contraire une session de plus sur le serveur à chaque fois.

        Arguments :
        - ``transaction`` : le code, ``SE16`` ou ``/nSE16`` ; ``/n`` seul ramène à l'écran
          d'accueil. ``/nex``, qui ferme la session, et ``/o``, qui en ouvre une autre, sont refusés
          : pour se déconnecter, prendre `Log Off Webgui Session`.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).

        Rend un dictionnaire, le même que `Get Webgui Session Identity` : ``system_id``, ``client``
        (le mandant), ``user``, ``transaction``, ``program`` et ``screen``.

        L'écran en cours est quitté : une saisie non enregistrée est perdue. Lancer la transaction
        déjà ouverte la recommence depuis le début.

        Échoue avec le message de la barre de statut quand le code est inconnu ou interdit à cet
        utilisateur. Échoue avant toute saisie quand une fenêtre couvre l'écran : la refermer avec
        `Dismiss Webgui Windows`.

        Exemple :
        | ${session}=    `Run Webgui Transaction`    SE16
        | Should Be Equal    ${session}[transaction]    SE16
        | `Sid Should Be Visible`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME
        """
        okcode, wanted = okcode_for(transaction)
        deadline = time.monotonic() + float(
            timestr_to_secs(timeout if timeout is not None else self.ui5_timeout))

        def left() -> float:
            return max(0.1, deadline - time.monotonic())

        top = self._top_window()
        if top["window"]:
            raise AssertionError(
                "La fenêtre wnd[%d] est ouverte par-dessus l'écran : SAP attend sa réponse et "
                "ignorerait %s. La refermer d'abord (boutons : %s)."
                % (top["window"], okcode, ", ".join(top["buttons"]) or "aucun"))
        before = self.get_webgui_session_identity(timeout=left())["transaction"]
        # Le premier repos installe l'observation des requêtes : le second voit donc celle
        # que la touche Entrée déclenche.
        self.wait_for_ui5_idle(timeout=left())
        touch_log.record_transaction("SapFioriLibrary", okcode)
        with self._browser_limit(left()):
            self._send_webgui_okcode(okcode)
        self.wait_for_ui5_idle(timeout=left())
        return self._require_webgui_transaction(okcode, wanted, before, left())

    def _send_webgui_okcode(self, okcode: str) -> None:
        shown = self._evaluate(SHOW_OKCODE_JS)
        if not (isinstance(shown, dict) and shown.get("found")):
            raise AssertionError(
                "Aucun champ de commande SAP sur la page : la session WebGUI est-elle ouverte ? Si "
                "le WebGUI est dans une iframe, Set Ui5 Frame d'abord.")
        field = self._scoped_selector(OKCODE_SELECTOR)
        browser = self._browser()
        self._type_into(field, okcode)
        browser.press_keys(field, "Enter")

    def _require_webgui_transaction(self, okcode: str, wanted: str, before: str, budget: float) -> dict:
        """L'identité de la session une fois la transaction atteinte. Rien n'est jugé avant la
        réponse de SAP. Un message d'erreur ou une fenêtre arrête l'attente : la réponse est
        non. Quand la transaction demandée était déjà active, seule l'erreur le dit."""
        last: dict = {"identity": {}, "status": ("", ""), "window": 0, "answered": False}
        restarted = bool(wanted) and transaction_reached(before, wanted, "")

        def active() -> str:
            return str(last["identity"].get("transaction", ""))

        def settled() -> bool:
            try:
                last["answered"] = self._evaluate(OKCODE_LEFT_JS) == ""
                if not last["answered"]:
                    return False
                last["identity"] = self.get_webgui_session_identity()
                if not restarted and transaction_reached(active(), wanted, before):
                    return True
                last["window"] = self._top_window()["window"]
                last["status"] = self.get_webgui_status_message()
            except Exception:  # noqa: BLE001 (page en cours de rendu, ou fenêtre sans barre : relue)
                return bool(last["window"])
            return (last["status"][0] == "E" or bool(last["window"])
                    or (restarted and transaction_reached(active(), wanted, "")))

        poll_until(settled, budget, step=self.poll_interval)
        refused = restarted and last["status"][0] == "E"
        if not last["answered"] or refused or not transaction_reached(active(), wanted, before):
            raise AssertionError("%s n'a pas démarré%s : transaction active %s ; barre de statut : %s.%s" % (
                okcode, "" if last["answered"] else ", SAP n'a pas répondu dans le délai",
                active() or "illisible",
                "type %s, texte %r" % last["status"] if last["status"][0] else "aucun message",
                self._webgui_dialog_hint()))
        return last["identity"]
