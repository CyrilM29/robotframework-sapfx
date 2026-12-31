"""Mixin *connexion d'un utilisateur* : l'écran de logon rempli, validé, et la connexion PROUVÉE.

Une suite qui remplit elle-même les champs ``RSYST-*`` et envoie Entrée ne sait pas si SAP
l'a laissée entrer : elle échoue plus loin, sur « This function is not possible » à la première
transaction. Mesuré le 2026-12-29 : vingt-huit tests rouges sur cette cause lointaine, un
utilisateur vide. `Open Sap Session` portait déjà la preuve pour ses seuls alias.
"""
from typing import TYPE_CHECKING, Any

from pythoncom import com_error
from robot.api import logger
from robot.api.types import Secret

from sapfx_common.polling import poll_until
from sapfx_common.secrets import reveal_secret

from ._multiple_logon_dialog import OtherLogons, answer_multiple_logon

_USER = "wnd[0]/usr/txtRSYST-BNAME"
_PASSWORD = "wnd[0]/usr/pwdRSYST-BCODE"
_CLIENT = "wnd[0]/usr/txtRSYST-MANDT"
_LANGUAGE = "wnd[0]/usr/txtRSYST-LANGU"


class LoginKeywords:
    """Mixin composé dans :class:`SapEccLibrary` : se connecter sur l'écran de logon ouvert."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement.
        session: Any
        default_timeout: float
        def dismiss_information_dialogs(self, max_dialogs: int = 5) -> list: ...
        def get_open_windows(self) -> Any: ...
        def _read_status_identity(self) -> dict: ...
        def send_vkey(self, vkey_id: Any, window: int = 0) -> None: ...
        def take_screenshot(self, screenshot_name: str = "sap-screenshot") -> None: ...
        def wait_until_busy_done(self, timeout: Any = None) -> None: ...

    def log_in_to_sap(self, user, password: "str | Secret | None" = None, client=None, language=None,
                      other_logons: OtherLogons = "keep") -> None:
        """Remplit l'écran de logon SAP, le valide et vérifie que l'utilisateur est bien connecté.

        L'écran de logon est celui qu'affichent `Open Connection` et `Open Connection By String`.
        Pour ouvrir et connecter plusieurs sessions dans un même test, `Open Sap Session` fait les
        deux en un appel.

        Arguments :
        - ``user`` : le nom de l'utilisateur SAP.
        - ``password`` : son mot de passe. Le déclarer en ``Secret`` sur la ligne de commande pour
          qu'il n'apparaisse dans aucun journal (voir `Premiers pas`).
        - ``client`` : le mandant, ``001`` par exemple : un jeu de données séparé des autres dans un
          même système SAP, désigné par trois chiffres. Sans lui, celui que l'écran propose.
        - ``language`` : la langue de connexion, ``EN`` ou ``FR``. Sans elle, celle que l'écran
          propose. Une langue fixe rend stables les textes lus à l'écran.
        - ``other_logons`` : ce qu'on répond quand SAP signale que l'utilisateur est déjà connecté
          ailleurs. ``keep``, par défaut, garde ses autres connexions. ``end`` les termine, et leurs
          saisies non enregistrées sont perdues, y compris celles d'un collègue qui travaille avec
          le même compte.

        Les messages d'information affichés après la connexion sont refermés et leur texte va dans
        le journal. Un autre dialogue reste ouvert, avec un avertissement qui le nomme.

        Échoue quand l'écran de logon n'est pas affiché, et quand SAP refuse la connexion, en
        donnant son message : mot de passe faux ou expiré, utilisateur verrouillé, connexions
        multiples interdites. Dans ce dernier cas, `Create Gui Session` ouvre une seconde fenêtre
        sans nouvelle connexion.

        Exemple :
        | `Open Sap Logon`
        | `Connect To Session With Retry`
        | `Open Connection By String`    /H/vhcala4hci/S/3200
        | `Log In To Sap`    DEVELOPER    ${SAP_PASSWORD}    client=001    language=EN
        | ${transaction}=    `Get Current Transaction`
        | Should Be Equal    ${transaction}    SESSION_MANAGER
        """
        self._fill_logon_screen(user, password, client, language)
        self.send_vkey(0)
        self.wait_until_busy_done()
        answer_multiple_logon(self, other_logons)
        if not self._logged_user(user):
            self.take_screenshot()
            raise AssertionError(
                "Login as '%s' did not complete.%s Usual causes: wrong credentials, a locked user, an "
                "expired password, a system that forbids multiple logons (for a second session of the "
                "SAME user, use Create Gui Session)." % (user, self._what_blocks_the_login()))
        closed = self.dismiss_information_dialogs()
        if closed:
            logger.info("Information dialog(s) closed after login: %s"
                        % "; ".join(dialog["text"] for dialog in closed))
        waiting = self._waiting_dialog()
        if waiting:
            logger.warn("'%s' is logged in, but a dialog is still open and waits for an answer: « %s »."
                        % (user, waiting))

    def _logged_user(self, user) -> str:
        """L'utilisateur que la session déclare, vide quand SAP ne l'a pas laissé entrer. Une
        session qui ne répond pas n'est jamais une connexion réussie."""
        answer: list[str] = []

        def read() -> bool:
            try:
                answer.append(str(self.session.Info.User))
            except (AttributeError, com_error):
                return False
            return True

        if not poll_until(read, self.default_timeout, step=0.5):
            raise AssertionError("Nobody can tell whether '%s' is logged in: the SAP GUI session stopped "
                                 "answering after the logon screen was sent." % user)
        return answer[0]

    def _fill_logon_screen(self, user, password, client, language) -> None:
        fields = [(_CLIENT, client), (_USER, user), (_LANGUAGE, language)]
        if self.session.findById(_USER, False) is None:
            self.take_screenshot()
            raise AssertionError(
                "The logon screen is not displayed: nobody was logged in. Open a connection first "
                "(Open Connection, Open Connection By String); a session already logged in needs no login.")
        for field, value in fields:
            if field == _USER or value:
                self.session.findById(field).text = str(value or "")
        if password is not None:
            self.session.findById(_PASSWORD).text = reveal_secret(password)

    def _what_blocks_the_login(self) -> str:
        """Le message de SAP et le dialogue resté ouvert, ou une chaîne vide."""
        said = ""
        try:
            message = self._read_status_identity()
            if message["text"]:
                said = " SAP answered %s « %s »." % (message["identity"], message["text"])
        except Exception:  # noqa: BLE001 (complément d'un échec, jamais sa cause)
            said = ""
        waiting = self._waiting_dialog()
        return said + (" A dialog is waiting: « %s »." % waiting if waiting else "")

    def _waiting_dialog(self) -> str:
        """Le titre du dialogue ouvert le plus haut, vide sans dialogue ou s'il ne se lit pas."""
        try:
            return next((str(window["title"]).strip() or "(no title)" for window in reversed(self.get_open_windows())
                         if window["modal"]), "")
        except Exception:  # noqa: BLE001 (complément d'un message, jamais sa cause)
            return ""
