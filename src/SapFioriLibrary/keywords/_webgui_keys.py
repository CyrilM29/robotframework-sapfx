"""Envoyer une touche SAP (Entrée, F8, Maj+F3) à une transaction affichée dans le navigateur.

Le miroir WebGUI de `Send Vkey`. Mesuré le 2026-12-30 (S/4HANA 1909) : la page écrit dans sa requête
la touche qu'elle transmet (``"post":"vkey/8/wnd[0]"``), et ne transmet pas celle dont la fonction
n'est pas active sur l'écran (Ctrl+S sur l'écran initial de SE16) ; elle envoie alors tout au plus la
valeur que le champ vient de recevoir, donc « une requête est partie » ne prouve rien. F12 est ignorée
dans une fenêtre, où Échap, la même fonction pour SAP, est transmise.
"""
from typing import TYPE_CHECKING, Any

from robot.utils import timestr_to_secs

from sapfx_common.polling import poll_until
from sapfx_common.vkeys import VirtualKey, resolve_vkey, vkey_name

# Le nom de chaque touche pour le navigateur, quand il diffère de celui de SAP GUI.
_BROWSER_KEYS = {"ENTER": "Enter", "CTRL": "Control", "SHIFT": "Shift", "ALT": "Alt", "DEL": "Delete",
                 "INS": "Insert", "BACKSPACE": "Backspace", "PAGEUP": "PageUp", "PAGEDOWN": "PageDown"}
# La seconde touche d'une même fonction, quand la première a un autre rôle dans un navigateur.
_BROWSER_ALIASES = {11: "Control+s", 12: "Escape"}
# Le temps que la page met à transmettre une touche : 40 ms mesurées.
_LEAVES_WITHIN = 3.0

# Où presser la touche : le champ qui a le curseur (F4 agit sur lui) s'il est dans la fenêtre la plus
# haute, sinon la page elle-même. `list` : sa liste ou ses suggestions sont ouvertes, et avaleraient la touche.
_KEY_TARGET_JS = (
    "() => { const level = e => Number((/wnd\\[(\\d+)\\]/.exec((e && e.getAttribute && e.getAttribute('lsdata')) || '') "
    "|| [])[1]); "
    "const top = Array.from(document.querySelectorAll('[lsdata*=\"wnd[\"]')).filter(e => e.offsetParent !== null)"
    ".reduce((high, e) => Math.max(high, level(e) || 0), -1); "
    "const active = document.activeElement; "
    "const target = active && active.id && level(active) === top ? active : null; "
    "return {session: top >= 0, target: target ? target.id : '', "
    "list: !!target && target.getAttribute('aria-expanded') === 'true'}; }")
# Les touches transmises à SAP, comptées à l'envoi ; du corps de la requête, rien n'est gardé.
_WATCH_KEYS_JS = (
    "() => { if (!window.__sapfxVkeys) { const seen = window.__sapfxVkeys = {count: 0}; "
    "const send = XMLHttpRequest.prototype.send; "
    "XMLHttpRequest.prototype.send = function (body) { "
    "if (typeof body === 'string' && /\"post\":\"vkey\\/\\d+\\//.test(body)) seen.count += 1; "
    "return send.apply(this, arguments); }; } "
    "return window.__sapfxVkeys.count; }")
# `null` quand la page vient de changer : SAP a donc répondu.
_KEYS_SENT_JS = "() => window.__sapfxVkeys ? window.__sapfxVkeys.count : null"


def browser_key(vkey: Any) -> str:
    """La touche telle que le navigateur la nomme : ``Shift+F3``, ``Control+s``."""
    number = resolve_vkey(vkey)
    if number in _BROWSER_ALIASES:
        return _BROWSER_ALIASES[number]
    name = vkey_name(number)
    if not name:
        raise ValueError("La touche numéro %d n'a pas de combinaison connue : donner une combinaison comme F8 ou "
                         "Shift+F3." % number)
    return "+".join(_BROWSER_KEYS.get(part, part.lower() if len(part) == 1 else part) for part in name.split("+"))


class WebguiKeyKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : le clavier d'une transaction WebGUI."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        ui5_timeout: Any
        poll_interval: Any
        def _browser(self) -> Any: ...
        def _evaluate(self, js: str, arg: Any = None) -> Any: ...
        def _scoped_selector(self, selector: str) -> str: ...
        def _settle(self, budget: float) -> None: ...
        def _webgui_dialog_hint(self) -> str: ...

    def send_webgui_vkey(self, vkey: VirtualKey, timeout=None) -> None:
        """Envoie une touche du clavier à une transaction SAP GUI for HTML, et attend la réponse de SAP.

        Entrée valide l'écran, F8 l'exécute, F3 revient en arrière, F4 ouvre l'aide à la saisie du
        champ qui a le curseur, celui qu'on vient de remplir par exemple. Quand la fonction a un bouton
        dont on connaît l'identifiant, `Click Sid` le presse. Pour saisir un texte, prendre `Fill Webgui
        Fields`.

        Arguments :
        - ``vkey`` : la touche, écrite comme une combinaison (``Enter``, ``F8``, ``Ctrl+S``,
          ``Shift+F3``) ou par son numéro SAP : ``0`` pour Entrée, ``3`` pour F3, ``8`` pour F8,
          ``11`` pour Ctrl+S (enregistrer), ``12`` pour F12 (annuler). Majuscules et espaces n'ont pas
          d'importance.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).

        La touche va à la fenêtre du dessus : ``F12`` referme donc le dialogue ouvert. Une liste de
        suggestions restée ouverte sous un champ est refermée d'abord, car elle avalerait la touche.

        Échoue quand la combinaison est inconnue, en proposant les plus proches, et quand la touche n'a
        aucun effet : sa fonction n'est pas active sur cet écran. Le keyword ne juge pas la réponse :
        `Webgui Status Message Should Be` vérifie le message de SAP.

        Exemple :
        | `Run Webgui Transaction`    SE16
        | `Fill Webgui Fields`    Table Name=T000
        | `Send Webgui Vkey`    Enter
        | `Fill Webgui Fields`    Maximum No. of Hits=5
        | `Send Webgui Vkey`    F8
        | ${grid}=    `Read Webgui Grid`
        | Should Not Be Empty    ${grid}[rows]
        """
        key = browser_key(vkey)
        budget = float(timestr_to_secs(timeout if timeout is not None else self.ui5_timeout))
        self._settle(budget)
        place = self._evaluate(_KEY_TARGET_JS)
        if not isinstance(place, dict) or not place.get("session"):
            raise AssertionError("La page n'affiche pas de transaction SAP. Si SAP GUI for HTML est dans un cadre de la "
                                 "page, y entrer d'abord avec Push Ui5 App Frame.")
        selector = self._scoped_selector('css=[id="%s"]' % place["target"] if place["target"] else "css=body")
        if place["list"]:
            self._browser().press_keys(selector, "Escape")
        before = self._evaluate(_WATCH_KEYS_JS)
        self._browser().press_keys(selector, key)
        if not poll_until(lambda: self._keys_sent() != before, min(budget, _LEAVES_WITHIN), step=0.05):
            raise AssertionError("SAP n'a pas reçu la touche %s : sa fonction n'est pas active sur cet écran.%s"
                                 % (vkey_name(resolve_vkey(vkey)), self._webgui_dialog_hint()))
        self._settle(budget)

    def _keys_sent(self) -> Any:
        """Le nombre de touches transmises ; rien quand la page change."""
        try:
            return self._evaluate(_KEYS_SENT_JS)
        except Exception:  # noqa: BLE001 (la page navigue : SAP a donc répondu)
            return None
