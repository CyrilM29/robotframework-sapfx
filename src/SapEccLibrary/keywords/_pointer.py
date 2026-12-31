"""Effecteur *coordonnées* : agir là où l'API Scripting est aveugle.

Certaines zones de SAP GUI sont officiellement hors de portée du scripting :
l'intérieur des GuiShell opaques (listes modernes sans mode accessibilité),
GuiChart/GuiMap (record-only), le drag & drop (jamais scriptable, position
officielle SAP). La stratégie du projet y est *hybride, déterministe
d'abord* : l'API pour tout ce qu'elle voit (rapide, fiable), et en repli un
*clic matériel* aux coordonnées écran, le geste qu'un humain ferait.

Le partage des rôles avec un agent (rf-mcp) : l'agent obtient l'image
(`Get Screenshot As Base64`) et la géométrie de la zone aveugle
(`Get Element Screen Region`), décide *où* cliquer (c'est lui la « vision »),
puis appelle `Click Element At Offset` : l'effecteur reste déterministe,
journalisé, et exprimé relativement à un élément SAP (les offsets survivent à
un déplacement de fenêtre, contrairement à des coordonnées absolues).

Contraintes assumées d'un clic matériel : la fenêtre SAP doit être visible à
l'écran (l'effecteur la met au premier plan, best-effort) et le curseur bouge
réellement ; c'est un outil de dernier recours, pas le chemin nominal (les
ids et libellés de ``resources/`` restent la règle, convention 1).
"""
from typing import TYPE_CHECKING, Any

from pythoncom import com_error
from robot.api import logger
from sapfx_common.gui_element_id import GuiElementIdInput
from typing import Literal

_TRUTHY = ("1", "true", "yes", "on")

_BUTTON_EVENTS = {
    "left": (0x0002, 0x0004),     # MOUSEEVENTF_LEFTDOWN / LEFTUP
    "right": (0x0008, 0x0010),    # MOUSEEVENTF_RIGHTDOWN / RIGHTUP
    "double": (0x0002, 0x0004),   # double = deux séquences left
}


class PointerKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Suppose ``self.session`` connectée."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        session: Any

    def get_element_screen_region(self, element_id: GuiElementIdInput):
        """Donne la position et la taille d'un élément SAP GUI, en pixels de l'écran du poste.

        Sert à situer une zone sur une image du bureau, ou à calculer un point pour un outil qui
        travaille en coordonnées. Pour cliquer à un endroit précis d'un élément, `Click Element At
        Offset` fait le calcul lui-même. Un test ordinaire n'en a pas besoin : `Click Element`
        s'adresse à l'élément par son identifiant.

        Arguments :
        - ``element_id`` : l'identifiant de l'élément (voir `Trouver l'identifiant d'un élément`).

        Rend un dictionnaire de nombres : ``left`` et ``top``, le coin en haut à gauche, compté
        depuis le bord de l'écran du poste et non de la fenêtre SAP ; ``width`` et ``height``, la
        largeur et la hauteur.

        Ces nombres changent dès que la fenêtre bouge ou change de taille : les lire juste avant de
        s'en servir. Échoue quand l'élément n'est pas à l'écran.

        Exemple :
        | ${region}=    `Get Element Screen Region`    wnd[0]/usr/cntlGRID1/shellcont/shell
        | Should Be True    ${region}[width] > 0 and ${region}[height] > 0
        """
        try:
            element = self.session.findById(element_id)
            region = {"left": int(element.ScreenLeft),
                      "top": int(element.ScreenTop),
                      "width": int(element.Width),
                      "height": int(element.Height)}
        except (AttributeError, com_error) as err:
            raise AssertionError(
                "Impossible de lire la région écran de '%s' : %s"
                % (element_id, err))
        return region

    def click_element_at_offset(self, element_id: GuiElementIdInput, x_pct: float = 0.5, y_pct: float = 0.5,
                                button: Literal["left", "right", "double"] = "left", focus: bool = True):
        """Clique avec la vraie souris du poste, à un endroit précis d'un élément SAP GUI.

        C'est le dernier recours, pour les zones que SAP GUI ne laisse pas conduire autrement :
        l'intérieur d'un graphique, un dessin. Partout ailleurs, `Click Element`, ou `Click Grid
        Cell` dans une grille, sont plus sûrs, car ils ne dépendent pas de ce qui est visible.

        Arguments :
        - ``element_id`` : l'identifiant de l'élément (voir `Trouver l'identifiant d'un élément`).
        - ``x_pct``, ``y_pct`` : où cliquer dans l'élément, de ``0`` (à gauche, en haut) à ``1`` (à
          droite, en bas). ``0.5`` par défaut, donc le centre.
        - ``button`` : ``left`` par défaut, ``right`` pour un clic droit, ``double`` pour un
          double-clic.
        - ``focus`` : par défaut, la fenêtre SAP passe d'abord au premier plan. ``False`` la laisse
          où elle est.

        Rend le point cliqué, un dictionnaire ``x`` et ``y`` en pixels de l'écran.

        La souris clique sur ce qui se voit à cet endroit. Si une autre fenêtre couvre SAP, c'est
        elle qui reçoit le clic, et le keyword passe quand même : vérifier l'effet juste après, avec
        `Current Screen Should Be` par exemple. La session du poste doit être ouverte et
        déverrouillée, et personne ne doit toucher la souris. Échoue quand l'élément est absent, ou
        quand une position sort de l'intervalle de 0 à 1.

        Exemple :
        | ${point}=    `Click Element At Offset`    wnd[0]/usr/cntlGRID1/shellcont/shell    0.1    0.15
        | ${region}=    `Get Element Screen Region`    wnd[0]/usr/cntlGRID1/shellcont/shell
        | Should Be True    ${region}[left] <= ${point}[x] <= ${region}[left] + ${region}[width]
        """
        x_pct = float(x_pct)
        y_pct = float(y_pct)
        if not (0.0 <= x_pct <= 1.0 and 0.0 <= y_pct <= 1.0):
            raise ValueError(
                "Offsets hors de l'élément : x_pct=%s, y_pct=%s (attendu 0.0-1.0)."
                % (x_pct, y_pct))
        # La conversion Robot (Literal) a déjà normalisé ; un appel Python
        # direct ne passe pas par elle, d'où la normalisation gardée ici.
        pressed = str(button).strip().lower()
        if pressed not in _BUTTON_EVENTS:
            raise ValueError("Bouton inconnu '%s' (left / right / double)." % pressed)
        region = self.get_element_screen_region(element_id)
        x = region["left"] + int(region["width"] * x_pct)
        y = region["top"] + int(region["height"] * y_pct)
        if str(focus).strip().lower() in _TRUTHY:
            self._focus_sap_window()
        self._send_hardware_click(x, y, pressed)
        logger.info("Clic matériel %s à (%d, %d) : %s @ (%.0f%%, %.0f%%)."
                    % (button, x, y, element_id, x_pct * 100, y_pct * 100))
        return {"x": x, "y": y}

    # -- plomberie (stubbable en test) -----------------------------------------

    def _focus_sap_window(self):
        """Fenêtre SAP active au premier plan, best-effort : un refus Windows
        (règles de focus) ne doit pas faire échouer le clic, l'utilisateur peut
        avoir mis la fenêtre devant lui-même."""
        try:
            import win32gui
            handle = int(self.session.ActiveWindow.Handle)
            win32gui.SetForegroundWindow(handle)
        except Exception as err:
            logger.info("Mise au premier plan impossible (%s) : le clic part "
                        "sur la fenêtre actuellement visible." % err)

    @staticmethod
    def _send_hardware_click(x, y, button):
        """Le geste : positionner le curseur puis émettre l'événement souris
        (win32api). Isolé pour rester stubbable hors Windows/CI."""
        import win32api
        down, up = _BUTTON_EVENTS[button]
        repeat = 2 if button == "double" else 1
        win32api.SetCursorPos((x, y))
        for _ in range(repeat):
            win32api.mouse_event(down, 0, 0, 0, 0)
            win32api.mouse_event(up, 0, 0, 0, 0)
