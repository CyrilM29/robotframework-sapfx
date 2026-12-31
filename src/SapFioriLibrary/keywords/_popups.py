"""Les popups d'une page Fiori : dialogues, popovers, toasts.

`Get Ui5 Open Popups` dit ce qui est réellement OUVERT, `Wait For Ui5 Popup` et `Wait
For Ui5 Popup To Close` attendent une ouverture et une fermeture, `Click Ui5 Dialog
Button` acquitte par POSITION (le texte d'un bouton est traduit, son identifiant est
généré). Un popup fermé reste souvent rendu : ni un comptage ni une résolution de
contrôle ne distinguent ouvert de fermé.
"""
import ast
import json
from typing import TYPE_CHECKING, Any, Optional

from robot.api import logger
from robot.utils import timestr_to_secs

from sapfx_common.polling import poll_until

from .._ui5_js import DIALOG_BUTTON_JS, OPEN_POPUPS_JS

_KINDS = ("dialog", "popover", "toast")
_TECHNOLOGIES = ("ui5", "wc")


def _choice(name: str, value: Any, allowed: tuple) -> str:
    text = "" if value is None else str(value).strip().lower()
    if text and text not in allowed:
        raise ValueError("%s=%r est inconnu : attendu %s." % (name, value, " ou ".join(allowed)))
    return text


def as_popups(value: Any, argument: str) -> list:
    """Des entrées de `Get Ui5 Open Popups` : une liste, une entrée seule, ou leur forme
    écrite en texte (ce qu'envoie un agent). Prise pour un identifiant, une entrée
    illisible ne serait jamais ouverte, donc toujours « fermée » : elle est refusée."""
    if isinstance(value, str) and value.strip():
        try:
            value = ast.literal_eval(value.strip())
        except (ValueError, SyntaxError):
            value = [value]
    entries = [value] if isinstance(value, dict) else list(value or [])
    if not all(isinstance(entry, dict) for entry in entries):
        raise ValueError("%s attend une entrée de `Get Ui5 Open Popups` (ou leur liste), reçu : %r."
                         % (argument, value))
    return entries


def popup_identity(popup: Any) -> tuple:
    """Ce qui reconnaît un popup d'une lecture à l'autre : son identifiant, à défaut le
    chemin de l'hôte (l'``id`` d'un popup Web Components est souvent vide)."""
    return (str(popup.get("technology") or ""), str(popup.get("id") or popup.get("css") or ""))


def describe_popups(popups: Any) -> str:
    """Les popups ouverts, en une ligne, pour un message d'échec."""
    if not popups:
        return "aucun popup ouvert"
    return "ouverts : " + ", ".join(
        "%s %s '%s'%s" % (p.get("technology"), p.get("kind"), p.get("id") or p.get("css") or "",
                          " state=%s" % p["state"] if p.get("state") else "") for p in popups)


class PopupFilter:
    """Les critères d'un popup attendu, et leur énoncé dans un message."""

    def __init__(self, kind: Any = None, technology: Any = None, state: Any = None,
                 id_suffix: Any = None):
        self.kind = _choice("kind", kind, _KINDS)
        self.technology = _choice("technology", technology, _TECHNOLOGIES)
        self.state = "" if state is None else str(state).strip()
        self.id_suffix = "" if id_suffix is None else str(id_suffix)

    def matches(self, popup: Any) -> bool:
        return ((not self.kind or popup.get("kind") == self.kind)
                and (not self.technology or popup.get("technology") == self.technology)
                and (not self.state or str(popup.get("state") or "") == self.state)
                and str(popup.get("id") or "").endswith(self.id_suffix))

    def __str__(self) -> str:
        parts = [("kind", self.kind), ("technology", self.technology), ("state", self.state),
                 ("idSuffix", self.id_suffix)]
        return ", ".join("%s=%s" % (n, v) for n, v in parts if v)


def choose_open_popup(popups: Any, wanted: PopupFilter, known: Any) -> tuple:
    """``(popup, candidats)`` : le popup attendu, ou ``None`` tant que rien ne le désigne.

    Plusieurs popups UI5 de la même sorte se suivent dans l'ordre d'ouverture : le
    dernier est le plus récent. Entre sortes différentes, ou entre popups Web
    Components, la page ne dit pas l'ordre : aucun n'est choisi, et le menu qui se
    referme pendant qu'un dialogue s'ouvre a le temps de partir."""
    candidates = [p for p in popups if wanted.matches(p) and popup_identity(p) not in known]
    sorts = {(p.get("kind"), p.get("technology")) for p in candidates}
    ordered = len(candidates) == 1 or (len(sorts) == 1 and candidates[-1].get("technology") == "ui5")
    return (candidates[-1] if ordered else None), candidates


class PopupKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : lire, attendre et acquitter les
    popups d'une page."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        ui5_timeout: Any
        def _act_with_retry(self, *args: Any, **kwargs: Any) -> Any: ...
        def _browser(self, *args: Any, **kwargs: Any) -> Any: ...
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _page_errors(self) -> str: ...
        def _scoped_selector(self, *args: Any, **kwargs: Any) -> Any: ...

    def get_ui5_open_popups(self):
        """Liste les fenêtres surgissantes ouvertes sur la page : dialogues, bulles et menus.

        Une application UI5 garde souvent dans la page un dialogue déjà refermé : compter les
        contrôles de ce type ne dit donc pas s'il est ouvert. Ce keyword le dit. La page est lue
        telle qu'elle est à cet instant : pour attendre une ouverture ou une fermeture, prendre
        `Wait For Ui5 Popup` ou `Wait For Ui5 Popup To Close`. Il n'a pas d'argument.

        Rend une liste, vide quand rien n'est ouvert, d'un dictionnaire par fenêtre :
        - ``kind`` : ``dialog``, ``popover`` (une bulle ou un menu attaché à un bouton) ou
          ``toast``.
        - ``state`` : l'état d'un dialogue, ``Error`` ou ``Warning`` par exemple, le même dans
          toutes les langues.
        - ``id`` et ``controlType`` : l'identifiant et le type.
        - ``buttons`` : le nombre de boutons affichés, toujours 0 pour un composant UI5 Web
          Components.
        - ``technology`` : ``ui5``, ou ``wc`` pour un composant UI5 Web Components, qui a aussi son
          sélecteur ``css``.

        Quand plusieurs dialogues sont ouverts, le plus récent est le dernier d'entre eux. Les
        messages brefs d'UI5, qui disparaissent seuls, n'y figurent pas : prendre `Wait For Ui5
        Toast`. Échoue quand la page n'a ni UI5 ni fenêtre ouverte, ce qui arrive dans un cadre où
        l'on n'est pas entré (voir `Une application dans un cadre`).

        Exemple :
        | `Click Ui5 Control`    id=meAreaHeaderButton
        | `Ui5 Control Should Be Visible`    controlType=sap.m.Popover    timeout=20s
        | ${popups}=    `Get Ui5 Open Popups`
        | Length Should Be    ${popups}    1
        | Should Be Equal    ${popups}[0][kind]    popover
        """
        # le menu utilisateur d'un site Work Zone est un popover Web Components dont l'identifiant
        # lu est celui de l'hôte interne (``user-menu-rp``) et le type porte un suffixe propre au
        # site : filtrer ces entrées par ``kind`` et ``technology``, jamais par ``id``.
        result = self._evaluate(OPEN_POPUPS_JS, arg=None)
        if result is None:
            raise AssertionError(
                "Ni runtime UI5 ni popup Web Components ouvert sur la portée "
                "courante : impossible de lister les popups. Sonder d'abord "
                "avec `Ui5 Runtime Is Present`, et vérifier la portée de "
                "frame avec `Get Ui5 Frame Stack`.")
        return [dict(entry) for entry in result]

    def wait_for_ui5_popup(self, kind=None, technology=None, state=None, idSuffix=None,
                           already_open=None, timeout=None) -> dict:
        """Attend qu'une fenêtre surgissante soit ouverte (un dialogue, une bulle, un menu) et la rend.

        À placer juste après le geste qui l'ouvre. Sans argument, n'importe laquelle convient. La
        fenêtre rendue est complète, ses boutons compris : `Click Ui5 Dialog Button` peut suivre.

        Arguments :
        - ``kind`` : la sorte attendue, ``dialog``, ``popover`` (bulle ou menu attaché à un bouton)
          ou ``toast``.
        - ``technology`` : ``ui5``, ou ``wc`` pour un composant UI5 Web Components.
        - ``state`` : l'état d'un dialogue, ``Error``, ``Warning``, ``Success``..., écrit exactement
          ainsi.
        - ``idSuffix`` : la fin de son identifiant.
        - ``already_open`` : la liste rendue par `Get Ui5 Open Popups` avant le geste. Le keyword
          attend alors une fenêtre qui n'y était pas. Sans elle, une fenêtre déjà ouverte répond
          tout de suite à la place de la nouvelle.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).

        Rend un dictionnaire, celui de `Get Ui5 Open Popups` : ``id``, ``kind``, ``state``,
        ``buttons``... Le garder pour `Wait For Ui5 Popup To Close`. Échoue quand rien ne s'ouvre,
        en listant ce qui est ouvert. Échoue aussi quand plusieurs fenêtres correspondent sans qu'on
        sache laquelle est la plus récente : ajouter un critère.

        Exemple :
        | `Click Ui5 Control`    controlType=sap.m.Button    properties={'text': '/^Dialog$/'}
        | ${dialog}=    `Wait For Ui5 Popup`    kind=dialog
        | `Click Ui5 Dialog Button`    0    id=${dialog}[id]
        | `Wait For Ui5 Popup To Close`    ${dialog}
        """
        wanted = PopupFilter(kind, technology, state, idSuffix)
        known = {popup_identity(p) for p in as_popups(already_open, "already_open")}
        popup: Any = None
        candidates: list = []

        def check() -> bool:
            # Un dialogue est ouvert quelques millisecondes avant que ses boutons soient
            # dessinés, et seuls les boutons dessinés se comptent (launchpad 1.120 : un
            # bouton lu sur deux, trois refus sur trois, 2026-12-27).
            nonlocal popup, candidates
            previous = popup
            popup, candidates = choose_open_popup(self._read_popups() or [], wanted, known)
            return popup is not None and popup == previous

        budget = timestr_to_secs(timeout if timeout is not None else self.ui5_timeout)
        if poll_until(check, budget, step=self.poll_interval) or popup is not None:
            if len(candidates) > 1:
                logger.info("%d popups correspondent, le dernier ouvert est rendu (%s)."
                            % (len(candidates), describe_popups(candidates)))
            return popup
        if candidates:
            raise AssertionError(
                "Plusieurs popups correspondent et rien ne dit lequel est attendu (%s) : préciser kind=, "
                "technology=, idSuffix= ou already_open=." % describe_popups(candidates))
        raise AssertionError("Aucun %spopup%s ne s'est ouvert en %g s (%s).%s" % (
            "nouveau " if known else "", " (%s)" % wanted if str(wanted) else "", budget,
            describe_popups(self.get_ui5_open_popups()), self._page_errors()))

    def wait_for_ui5_popup_to_close(self, popup=None, kind=None, technology=None, timeout=None) -> None:
        """Attend qu'une fenêtre surgissante soit fermée : un dialogue, une bulle, un menu.

        À placer après le bouton qui la ferme : tant qu'un dialogue est ouvert, il couvre la page et
        le clic suivant échoue. Compter les contrôles ne prouve pas la fermeture, un dialogue
        refermé restant souvent dans la page.

        Arguments :
        - ``popup`` : la fenêtre à attendre, telle que rendue par `Wait For Ui5 Popup`, ou son
          identifiant. Sans lui, le keyword attend que toutes soient fermées.
        - ``kind`` : ne regarder que cette sorte, ``dialog``, ``popover`` ou ``toast``.
        - ``technology`` : ne regarder que ``ui5``, ou ``wc`` pour UI5 Web Components.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).

        Réussit tout de suite si la fenêtre est déjà fermée. Un identifiant mal écrit n'est jamais
        ouvert, donc passe pour fermé : donner plutôt le dictionnaire rendu par `Wait For Ui5
        Popup`. Échoue en nommant ce qui est resté ouvert. Un dialogue qui ne se ferme pas a souvent
        refusé la saisie : lire son contenu, ou `Get Ui5 Messages`.

        Exemple :
        | `Click Ui5 Control`    controlType=sap.m.Button    properties={'text': '/^Dialog$/'}
        | ${dialog}=    `Wait For Ui5 Popup`    kind=dialog
        | `Click Ui5 Dialog Button`    0    id=${dialog}[id]
        | `Wait For Ui5 Popup To Close`    ${dialog}
        """
        wanted = PopupFilter(kind, technology)
        text = "" if popup is None or isinstance(popup, dict) else str(popup).strip()
        target = popup if isinstance(popup, dict) else None
        if text.startswith("{"):
            text, target = "", as_popups(text, "popup")[0]
        # Sans runtime UI5, la page ne répond rien une fois son dernier popup Web Components
        # fermé : cette absence de réponse ne vaut fermeture que pour un popup de cette sorte.
        web_component = "wc" in (wanted.technology, str((target or {}).get("technology") or ""))
        left: Optional[list] = None

        def check() -> bool:
            nonlocal left, web_component
            popups = self._read_popups()
            if popups is None:
                left = [] if web_component else None
                return web_component
            left = [p for p in popups if wanted.matches(p)
                    and (target is None or popup_identity(p) == popup_identity(target))
                    and (not text or str(p.get("id") or "") == text)]
            web_component = web_component or any(p.get("technology") == "wc" for p in left)
            return not left

        budget = timestr_to_secs(timeout if timeout is not None else self.ui5_timeout)
        if poll_until(check, budget, step=self.poll_interval):
            return
        if left is None:
            self.get_ui5_open_popups()     # échoue en disant pourquoi la page ne se lit pas
        raise AssertionError("Popup encore ouvert après %g s (%s).%s"
                             % (budget, describe_popups(left), self._page_errors()))

    def _read_popups(self) -> Optional[list]:
        """Les popups ouverts, ``None`` quand la page ne se lit pas (navigation en cours,
        ou ni runtime UI5 ni popup Web Components)."""
        try:
            result = self._evaluate(OPEN_POPUPS_JS, arg=None)
        except Exception:  # noqa: BLE001 (rendu en cours : la lecture suivante tranche)
            return None
        return None if result is None else [dict(entry) for entry in result]

    def click_ui5_dialog_button(self, position: int = 0, id=None):
        """Clique un bouton du dialogue ouvert, désigné par sa place.

        Le texte d'un bouton de dialogue est traduit et son identifiant est fabriqué à chaque
        ouverture : sa place, elle, ne change pas. Le dialogue le plus récent est visé. S'il n'y en
        a pas, c'est la bulle ouverte la plus récente, comme celle qui demande de confirmer
        l'abandon d'une saisie.

        Arguments :
        - ``position`` : la place du bouton, à partir de 0 (le premier par défaut), dans l'ordre du
          dialogue.
        - ``id`` : l'identifiant d'une fenêtre ouverte précise, la clé ``id`` rendue par `Wait For
          Ui5 Popup`.

        Le premier bouton n'est pas toujours OK : un message d'erreur peut porter Copier avant
        Fermer. Vérifier l'ordre une fois sur l'écran réel. Le keyword n'attend ni l'ouverture ni la
        fermeture : l'encadrer par `Wait For Ui5 Popup` et `Wait For Ui5 Popup To Close`. Échoue
        quand rien n'est ouvert, quand ``id`` n'est pas celui d'une fenêtre ouverte, et quand la
        place dépasse le nombre de boutons, qu'il donne. Pour un dialogue UI5 Web Components,
        prendre `Click Wc Control`.

        Exemple :
        | `Click Ui5 Control`    controlType=sap.m.Button    properties={'text': '/^Dialog$/'}
        | ${dialog}=    `Wait For Ui5 Popup`    kind=dialog
        | `Click Ui5 Dialog Button`    0    id=${dialog}[id]
        """
        # le refus de navigation d'un launchpad 1.120 porte Copier en 0 et Fermer en 1 ; la position
        # suit l'ordre du dialogue, jamais une convention.
        request: dict[str, Any] = {"position": int(position)}
        if id not in (None, "", "None"):
            request["id"] = str(id)
        payload = json.dumps(request)
        result = self._evaluate(DIALOG_BUTTON_JS, arg=payload)
        if result is None:
            raise AssertionError(
                "Aucun runtime UI5 sur la portée courante : impossible de cliquer "
                "un bouton de dialogue. Sonder d'abord avec `Ui5 Runtime Is Present`.")
        result = dict(result)
        error = result.get("error")
        if error == "no_dialog":
            raise AssertionError(
                "Aucun dialogue ni popover UI5 ouvert : rien à cliquer en position "
                "%s. `Get Ui5 Open Popups` dit ce qui est réellement ouvert."
                % position)
        if error == "not_open":
            raise AssertionError(
                "Le popup '%s' n'est pas ouvert (ouverts : %s) : rien à cliquer en "
                "position %s." % (result.get("dialog"),
                                  ", ".join(result.get("open") or []) or "aucun",
                                  position))
        noun = "popover" if result.get("kind") == "popover" else "dialogue"
        if error == "out_of_range":
            raise AssertionError(
                "Le %s ouvert '%s' porte %s bouton(s) rendu(s) : la position "
                "%s est hors bornes." % (noun, result.get("dialog"),
                                         result.get("count"), position))
        if error:
            raise AssertionError(
                "Impossible de désigner le bouton en position %s du %s ouvert "
                "(%s)." % (position, noun, error))
        dom_id = result.get("id")
        self._act_with_retry(
            lambda: self._browser().click(self._scoped_selector('css=[id="%s"]' % dom_id)),
            "click dialog button at position %s" % position)
