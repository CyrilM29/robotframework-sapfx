"""Où en est la session : l'écran attendu est là, une fenêtre modale est ouverte ou ne l'est plus.

Après un geste, un test pose toujours ces trois questions. Chaque suite y répondait en
relisant `Get Current Screen` et `Get Open Windows`, puis en comparant à la main : sept
versions du même contrôle comptées le 2026-12-28, dont aucune n'attendait l'écran.

L'échec dit où la session se trouve vraiment : l'écran, la fenêtre qui le recouvre avec ses
boutons, et le message de la barre de statut. C'est presque toujours la cause.
"""
from typing import TYPE_CHECKING, Any, Optional

from pythoncom import com_error

from sapfx_common.polling import poll_until

from ._perception import ScreenUnreadableError


def _same_code(actual: Any, wanted: Any) -> bool:
    """Un nom technique, sans égard à la casse ni à la barre d'un espace de noms, que SAP
    GUI omet parfois devant une transaction ; ``None`` ou vide : pas de contrôle."""
    text = "" if wanted is None else str(wanted).strip()
    return not text or str(actual or "").strip().upper().lstrip("/") == text.upper().lstrip("/")


def _same_screen_number(actual: Any, wanted: Any) -> bool:
    """``0100`` et ``100`` sont le même dynpro."""
    text = "" if wanted is None else str(wanted).strip()
    return not text or str(actual or "").strip().lstrip("0") == text.lstrip("0")


def describe_screen(screen: dict) -> str:
    return "%(program)s/%(screen_number)s (transaction %(transaction)s)" % screen


def _expected(program: Any, screen_number: Any, transaction: Any = None) -> str:
    parts = [("programme", program), ("dynpro", screen_number), ("transaction", transaction)]
    return ", ".join("%s %s" % (name, value) for name, value in parts if str(value or "").strip())


class ScreenCheckKeywords:
    """Mixin ajouté à :class:`SapEccLibrary` : vérifier l'écran courant et la pile de fenêtres."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement.
        poll_interval: Any
        session: Any
        def _timeout_secs(self, timeout: Any) -> float: ...
        def _read_status_identity(self) -> Any: ...
        def get_current_screen(self) -> Any: ...
        def get_modal_buttons(self, window: Any = None) -> Any: ...
        def get_open_windows(self) -> Any: ...
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...

    def current_screen_should_be(self, program, screen_number=None, transaction=None,
                                 timeout=None) -> dict:
        """Vérifie quel écran SAP est affiché, par ses noms techniques.

        Dans SAP, un écran se reconnaît à trois valeurs : le programme ABAP, le numéro d'écran et la
        transaction. Elles sont les mêmes dans toutes les langues, alors que le titre de la fenêtre
        est traduit. Pour les trouver, amener SAP sur l'écran voulu et appeler `Get Current Screen`,
        ou ouvrir le menu _System_ puis _Status_.

        Arguments :
        - ``program`` : le programme de l'écran, ``SAPLSETB`` par exemple.
        - ``screen_number`` : le numéro de l'écran, ``230`` par exemple. Sans lui, tous les écrans
          du programme conviennent.
        - ``transaction`` : le code de la transaction, ``SE16`` par exemple. Sans lui, elle n'est
          pas vérifiée.
        - ``timeout`` : combien de temps attendre l'écran au plus ; sans lui, le délai par défaut
          (voir `Attendre SAP`).

        Rend un dictionnaire avec les clés ``program``, ``transaction`` et ``screen_number``.

        Une fenêtre modale compte comme un écran : tant qu'elle est ouverte, c'est elle qui est lue.
        L'échec dit où SAP se trouve vraiment : l'écran affiché, la fenêtre qui le recouvre avec ses
        boutons, le message de la barre de statut.

        Exemple :
        | `Run Transaction`    SE16
        | `Current Screen Should Be`    SAPLSETB    230    SE16
        """
        if not str(program or "").strip():
            raise ValueError("Current Screen Should Be attend le programme ABAP de l'écran : vide, il "
                             "accepterait tous les écrans. Get Current Screen donne celui affiché.")
        found, screen = self._wait_for_screen(
            timeout, lambda screen: _same_code(screen["program"], program)
            and _same_screen_number(screen["screen_number"], screen_number)
            and _same_code(screen["transaction"], transaction))
        if not found:
            self._fail_with_position("L'écran attendu (%s) n'est pas affiché." % _expected(
                program, screen_number, transaction))
        return screen

    def modal_window_should_be_open(self, program=None, screen_number=None, timeout=None) -> dict:
        """Vérifie qu'une fenêtre modale est ouverte par-dessus l'écran.

        Une fenêtre modale bloque la fenêtre principale jusqu'à ce qu'on lui réponde : une
        confirmation, une liste de choix, un message d'erreur. Pour savoir sans faire échouer le
        test, appeler `Element Is Present` sur ``wnd[1]``. Pour la refermer, `Dismiss Modal Window`.

        Arguments :
        - ``program`` : le programme ABAP de la fenêtre attendue, le même dans toutes les langues.
          Sans lui, n'importe quelle fenêtre convient, y compris un message d'erreur inattendu : le
          donner dès qu'on le connaît. `Get Current Screen` le donne quand la fenêtre est ouverte.
        - ``screen_number`` : son numéro d'écran.
        - ``timeout`` : combien de temps attendre l'ouverture au plus ; sans lui, le délai par
          défaut (voir `Attendre SAP`).

        Rend la fenêtre la plus haute, un dictionnaire avec les clés ``id`` (``wnd[1]``), ``title``,
        ``program``, ``screen_number`` et ``transaction``. L'échec donne l'écran affiché, les
        fenêtres ouvertes et le message de la barre de statut.

        Exemple :
        | `Click Button By Label`    Number of Entries
        | ${window}=    `Modal Window Should Be Open`    SAPLSETB
        | Should Be Equal    ${window}[id]    wnd[1]
        | `Dismiss Modal Window`
        """
        windows: list = []

        def expected(screen: dict) -> bool:
            windows[:] = self._modal_windows()
            return (bool(windows) and _same_code(screen["program"], program)
                    and _same_screen_number(screen["screen_number"], screen_number))

        found, screen = self._wait_for_screen(timeout, expected)
        if not found:
            wanted = _expected(program, screen_number)
            self._fail_with_position("Aucune fenêtre modale%s n'est ouverte." % (
                " (%s)" % wanted if wanted else ""))
        return dict(screen, id=windows[-1]["id"], title=windows[-1]["title"])

    def modal_window_should_not_be_open(self, timeout=None) -> None:
        """Vérifie qu'aucune fenêtre modale ne recouvre l'écran.

        À placer après une saisie ou un enregistrement. Une fenêtre restée ouverte, un message
        d'erreur par exemple, bloque l'écran : sans cette vérification, c'est un geste suivant qui
        échoue, loin de la cause. Pour la refermer, prendre `Dismiss Modal Window`.

        Arguments :
        - ``timeout`` : combien de temps laisser à la fenêtre pour se fermer ; sans lui, le délai
          par défaut (voir `Attendre SAP`).

        Réussit aussitôt quand rien n'est ouvert. L'échec nomme la fenêtre, ses boutons et le
        message de la barre de statut.

        Exemple :
        | `Click Button By Label`    Number of Entries
        | `Modal Window Should Be Open`
        | `Dismiss Modal Window`
        | `Modal Window Should Not Be Open`
        """
        found, _ = self._wait_for_screen(timeout, lambda screen: not self._modal_windows())
        if not found:
            self._fail_with_position("Une fenêtre modale est restée ouverte.")

    def _modal_windows(self) -> list:
        """Les fenêtres modales, de bas en haut. `Get Open Windows` rend sans ``type`` une fenêtre
        qu'il ne peut pas lire : on ne peut alors dire ni qu'elle est modale, ni qu'elle ne
        l'est pas."""
        windows = self.get_open_windows()
        try:
            opened = int(self.session.Children.Count)
        except (AttributeError, com_error):
            opened = -1
        if opened != len(windows) or any(not one["type"] for one in windows):
            raise ScreenUnreadableError("Une fenêtre de la session SAP GUI ne se lit pas : elle s'ouvre "
                                        "ou se ferme.")
        return [window for window in windows if window["modal"]]

    def _wait_for_screen(self, timeout: Any, accept: Any) -> tuple:
        """``(trouvé, écran)`` : l'écran relu jusqu'à ce que ``accept`` l'admette. Une
        session qui ne se lit pas échoue : elle ne répond ni oui ni non."""
        screen: dict = {}
        unreadable: Optional[ScreenUnreadableError] = None

        def check() -> bool:
            nonlocal screen, unreadable
            try:
                screen = self.get_current_screen()
                accepted = bool(accept(screen))
            except ScreenUnreadableError as error:
                unreadable = error
                return False
            unreadable = None
            return accepted

        found = poll_until(check, self._timeout_secs(timeout), step=self.poll_interval)
        if unreadable is not None:
            raise unreadable
        return found, screen

    def _fail_with_position(self, message: str) -> None:
        """L'échec, avec l'état de la session ; chaque lecture qui échoue est omise."""
        lines = [message]
        try:
            lines.append("Écran courant : %s." % describe_screen(self.get_current_screen()))
            for window in self._modal_windows():
                lines.append("Fenêtre ouverte : %s « %s »." % (window["id"], window["title"]))
        except ScreenUnreadableError as error:
            lines.append("L'état de la session n'a pas pu être relu : %s" % error)
        try:
            buttons = self.get_modal_buttons()
            if buttons:
                lines.append("Ses boutons : %s." % ", ".join(
                    "%s « %s »" % (one["id"], one["text"] or one["tooltip"]) for one in buttons))
        except Exception:  # noqa: BLE001 (complément du message, jamais la cause)
            pass
        try:
            status = self._read_status_identity()
            if status["text"]:
                lines.append("Barre de statut : %s « %s »." % (
                    status["identity"] or status["type"], status["text"]))
        except Exception:  # noqa: BLE001 (complément du message, jamais la cause)
            pass
        self.take_screenshot()
        raise AssertionError("\n".join(lines))
