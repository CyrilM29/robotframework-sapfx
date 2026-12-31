"""Mixin *barres d'outils de la fenêtre* : inventorier la barre d'application
(``wnd[0]/tbar[1]``) et la barre système (``tbar[0]``), et y cliquer un bouton
en échouant avec l'inventaire.

Trois messages d'échec de la bibliothèque renvoyaient déjà vers « la barre
d'application » (`Click Toolbar Button`, `Sort Grid By Column`, le contexte
d'une grille SE16 sans barre propre) sans pouvoir la LISTER : `List Grid
Toolbar Buttons` est réservé aux grilles et le dit. Mesuré le 2026-09-08 sur
ABAP 2023 : la barre d'application de l'écran de sélection SE16 porte cinq
boutons que la perception voit (``btn[8]``, ``btn[2]``, ``btn[14]``,
``btn[18]``, ``btn[31]`` « Number of Entries »). L'inventaire vient du même
parcours structuré que la perception ; l'icône (``IconName``, locale-safe) est
lue par contrôle, best-effort.
"""
from typing import TYPE_CHECKING, Any

from pythoncom import com_error
from sapfx_common.gui_element_id import GuiElementIdInput

APPLICATION_TOOLBAR = "wnd[0]/tbar[1]"
SYSTEM_TOOLBAR = "wnd[0]/tbar[0]"


def _describe_buttons(buttons):
    return ", ".join("%s (%s%s)" % (b["id"].rsplit("/", 1)[-1], b["icon"] or "sans icône",
                                    ", " + (b["tooltip"] or b["text"])
                                    if b["tooltip"] or b["text"] else "") for b in buttons)


class ToolbarKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Suppose ``self.session`` connectée."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        def _fail_if_a_modal_covers(self, *args: Any, **kwargs: Any) -> None: ...
        def _screen_elements(self, *args: Any, **kwargs: Any) -> Any: ...
        def click_element(self, *args: Any, **kwargs: Any) -> Any: ...
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...
        def wait_until_busy_done(self, *args: Any, **kwargs: Any) -> Any: ...

    def _toolbar_icon(self, button_id):
        try:
            return str(getattr(self.session.findById(button_id, False), "IconName", "") or "")
        except (AttributeError, com_error):
            return ""

    def list_toolbar_buttons(self, toolbar_id: GuiElementIdInput = APPLICATION_TOOLBAR):
        """Liste les boutons d'une barre d'outils de la fenêtre SAP.

        Une fenêtre SAP a deux barres : la barre système, tout en haut (enregistrer, retour,
        annuler), et la barre d'application, juste sous le titre, propre à chaque transaction. Sert
        à trouver comment désigner un bouton pour `Click Application Toolbar Button`.

        Arguments :
        - ``toolbar_id`` : la barre : ``wnd[0]/tbar[1]`` par défaut, la barre d'application ;
          ``wnd[0]/tbar[0]`` pour la barre système.

        Rend une liste de dictionnaires, un par bouton, avec les clés ``id``, ``text``, ``tooltip``
        (l'info-bulle) et ``icon``. Cette dernière est le nom de l'icône dans SAP, le même dans
        toutes les langues, vide pour un bouton sans icône.

        Échoue quand une fenêtre modale recouvre la fenêtre principale, dont SAP cache alors les
        boutons : la refermer d'abord avec `Dismiss Modal Window`. Une liste vide veut donc dire que
        l'écran n'a pas de bouton à cet endroit. Les boutons posés sur une grille se lisent avec
        `List Grid Toolbar Buttons`.

        Exemple :
        | ${buttons}=    `List Toolbar Buttons`
        | Should Be Equal    ${buttons}[0][icon]    B_LIST
        """
        prefix = toolbar_id.rstrip("/") + "/"
        buttons = []
        for element in self._screen_elements():
            if element.type == "GuiButton" and element.id.startswith(prefix):
                buttons.append({"id": element.id, "text": (element.text or "").strip(),
                                "tooltip": (element.tooltip or "").strip(),
                                "icon": self._toolbar_icon(element.id)})
        if not buttons:
            self._fail_if_a_modal_covers(toolbar_id, "La barre d'outils")
        return buttons

    def click_application_toolbar_button(self, button, toolbar_id: GuiElementIdInput = APPLICATION_TOOLBAR):
        """Clique un bouton de la barre d'application, celle qui se trouve juste sous le titre de la
        fenêtre.

        L'intérêt est de désigner le bouton par le nom de son icône, le même dans toutes les
        langues. Pour le désigner par son texte ou son info-bulle, prendre `Click Button By Label`.
        Pour un bouton posé sur une grille, prendre `Click Toolbar Button`.

        Arguments :
        - ``button`` : le nom de l'icône (``B_LIST``), la fin de l'identifiant (``btn[31]``) ou
          l'identifiant entier. `List Toolbar Buttons` les donne. Une icône que deux boutons
          partagent est refusée, en les nommant : prendre alors l'identifiant.
        - ``toolbar_id`` : la barre : ``wnd[0]/tbar[1]`` par défaut, la barre d'application ;
          ``wnd[0]/tbar[0]`` pour la barre système.

        Le keyword attend la réponse de SAP. Rend l'identifiant du bouton cliqué. Échoue quand la
        barre n'a pas ce bouton, en listant ceux qu'elle a, et quand une fenêtre modale recouvre
        l'écran : la refermer avec `Dismiss Modal Window`.

        Exemple :
        | ${clicked}=    `Click Application Toolbar Button`    B_LIST
        | Should Be Equal    ${clicked}    wnd[0]/tbar[1]/btn[7]
        """
        buttons = self.list_toolbar_buttons(toolbar_id)
        wanted = str(button).strip()
        matches = [b for b in buttons if wanted in (b["id"], b["id"].rsplit("/", 1)[-1])
                   or (wanted and wanted.upper() == b["icon"].upper())]
        if len(matches) == 1:
            self.click_element(matches[0]["id"])
            self.wait_until_busy_done()
            return matches[0]["id"]
        self.take_screenshot()
        if matches:
            raise ValueError(
                "%d boutons de la barre '%s' ont l'icône %r : donner l'identifiant du bon. "
                "Boutons : %s" % (len(matches), toolbar_id, button, _describe_buttons(matches)))
        raise ValueError(
            "Aucun bouton %r dans la barre '%s'. Boutons : %s"
            % (button, toolbar_id, _describe_buttons(buttons) or "aucun bouton perçu"))
