"""La déconnexion d'un launchpad Fiori, et la preuve que la session est finie.

Le geste à la main traverse la zone utilisateur, son menu et une boîte de confirmation : trois
écrans dont les identifiants changent d'une release à l'autre. Le launchpad offre le même
départ d'un seul appel, celui que son bouton déclenche. Ce qui compte vient après : quitter la
page n'est pas fermer la session, et une session laissée ouverte occupe le serveur jusqu'à son
expiration. La fin se prouve donc sur le navigateur, qui ne porte plus le cookie de session.
"""
from typing import TYPE_CHECKING, Any

from robot.utils import timestr_to_secs

from sapfx_common.polling import error_headline, poll_until

from .._ui5_js import FLP_CONTAINER_PROBE_JS

FLP_LOGOUT_JS = (
    "() => { const C = window.sap && sap.ushell && sap.ushell.Container; "
    "if (!C || typeof C.logout !== 'function') return false; "
    "setTimeout(() => { C.logout(); }, 0); return true; }")

# Le cookie d'une session ABAP (`SAP_SESSIONID_<SID>_<mandant>`) et le ticket d'authentification
# unique : l'un ou l'autre rouvre le launchpad sans mot de passe.
SESSION_COOKIES = ("SAP_SESSIONID_", "MYSAPSSO2")

_NO_LAUNCHPAD = ("La page n'est pas un launchpad Fiori (sap.ushell.Container absent) : aucune session à "
                 "fermer ici.")


def session_cookies(cookies: Any, host: str) -> list:
    """Les NOMS des cookies qui portent une session de ``host``, jamais leurs valeurs : le
    navigateur peut en garder d'autres, ouverts sur un autre système."""
    names = set()
    for cookie in cookies or []:
        domain = str(cookie.get("domain") or "").lstrip(".").lower()
        if (str(cookie["name"]).startswith(SESSION_COOKIES)
                and (host.lower() == domain or host.lower().endswith("." + domain))):
            names.add(str(cookie["name"]))
    return sorted(names)


def of_this_session(names: list, system: str, client: str) -> list:
    """Parmi les cookies de session de l'hôte, ceux du launchpad quitté. Un navigateur ignore le
    port : deux systèmes d'un même hôte y rangent chacun leur cookie, nommé par système et mandant."""
    if not (system and client):
        return names
    own = "SAP_SESSIONID_%s_%s" % (system, client)
    return [name for name in names if not name.startswith("SAP_SESSIONID_") or name == own]


class FlpLogoffKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : quitter un launchpad Fiori."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        ui5_timeout: Any
        def _browser(self, *args: Any, **kwargs: Any) -> Any: ...
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def get_flp_user(self) -> Any: ...

    def log_off_flp_session(self, timeout=None) -> None:
        """Déconnecte l'utilisateur du launchpad, et vérifie que la session est bien fermée.

        À placer dans le teardown d'une suite qui s'est connectée, ou entre deux utilisateurs : sans
        déconnexion, la session reste ouverte sur le serveur jusqu'à son expiration. Le départ est
        celui du bouton de déconnexion, sans la question de confirmation : une saisie non
        enregistrée est perdue.

        Arguments :
        - ``timeout`` : combien de temps laisser à la déconnexion ; sans lui, le délai par défaut
          (voir `Attendre la page`).

        Le keyword réussit quand le launchpad a quitté la page et que le navigateur n'a plus le
        cookie de sa session.

        Il vaut pour un launchpad servi par un système ABAP. Sur un autre, SAP Build Work Zone par
        exemple, il échoue avant de toucher à quoi que ce soit, parce que rien ne prouverait la fin
        de la session. Échoue aussi quand la page n'est pas un launchpad, ou quand on est entré dans
        le cadre d'une application : en sortir d'abord avec `Pop Ui5 Frame`.

        Pour une transaction ouverte dans le navigateur (SAP GUI for HTML), prendre `Log Off Webgui
        Session`.

        Exemple :
        | `Flp Container Should Be Present`
        | `Log Off Flp Session`
        | ${present}=    `Ui5 Runtime Is Present`
        | Should Not Be True    ${present}
        """
        host = str(self._evaluate("() => location.hostname") or "")
        if not self._evaluate(FLP_CONTAINER_PROBE_JS):
            raise AssertionError(_NO_LAUNCHPAD)
        opened = self._session_cookies_of(host)
        if not opened:
            raise AssertionError(
                "Le navigateur ne porte aucun cookie de session ABAP pour '%s' (%s*) : la fin de cette session ne "
                "pourrait pas être prouvée, rien n'a été quitté. Ce keyword vaut pour un launchpad servi par un "
                "système ABAP." % (host, "*, ".join(SESSION_COOKIES)))
        if not self._evaluate(FLP_LOGOUT_JS):
            raise AssertionError(_NO_LAUNCHPAD)
        left: list = []
        error = ""
        present = True

        def closed() -> bool:
            nonlocal left, error, present
            try:
                present = bool(self._evaluate(FLP_CONTAINER_PROBE_JS))
                left = [name for name in session_cookies(self._browser().get_cookies(), host) if name in opened]
            except Exception as failure:  # noqa: BLE001 (page qui part : relue)
                error = error_headline(failure)
                return False
            return not present and not left

        budget = timestr_to_secs(timeout if timeout is not None else self.ui5_timeout)
        if not poll_until(closed, budget, step=self.poll_interval):
            raise AssertionError("La session du launchpad n'est pas fermée après %g s : %s." % (
                budget, "le launchpad est encore dans la page" if present else
                "cookie(s) de session encore présents (%s)" % ", ".join(left) if left else error))

    def _session_cookies_of(self, host: str) -> list:
        """Les cookies de la session ouverte, reconnus au système et au mandant que le launchpad
        déclare ; tous ceux de l'hôte quand il ne les dit pas."""
        names = session_cookies(self._browser().get_cookies(), host)
        try:
            user = self.get_flp_user()
        except Exception:  # noqa: BLE001 (précision facultative : tous les cookies de l'hôte comptent)
            return names
        return of_this_session(names, str(user.get("system") or ""), str(user.get("client") or ""))
