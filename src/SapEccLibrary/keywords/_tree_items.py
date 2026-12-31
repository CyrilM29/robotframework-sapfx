"""Mixin *items d'un arbre SAP GUI* : replier un nœud, cocher une case, cliquer un lien ou
un bouton d'une colonne.

Mesuré le 2026-12-29 (SAP GUI 8.00, arbre à colonnes) : ``ClickLink`` sur un simple texte
envoie au programme un événement LINK_CLICK qu'aucun utilisateur ne peut produire, donc le
type de l'item est vérifié avant le geste. ``IsFolderExpandable`` se trompe (faux sur une
racine qui se déplie) : l'état se lit par ``IsFolderExpanded``, après le geste.
"""
from typing import TYPE_CHECKING, Any

from pythoncom import com_error

from sapfx_common.gui_element_id import GuiElementIdInput
from sapfx_common.robot_args import as_checked

_CHECKBOX, _BUTTON, _LINK = 3, 4, 5
_ITEM_TYPES = {0: "hiérarchie", 1: "image", 2: "texte", _CHECKBOX: "case", _BUTTON: "bouton", _LINK: "lien"}


class TreeItemKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement.
        def _explicit_pause(self, *args: Any, **kwargs: Any) -> Any: ...
        def _tree(self, tree_id: Any) -> Any: ...
        def _tree_columns(self, tree: Any) -> list[str]: ...
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...
        def wait_until_busy_done(self, *args: Any, **kwargs: Any) -> Any: ...

    def collapse_tree_node(self, tree_id: GuiElementIdInput, key):
        """Referme un dossier d'un arbre SAP GUI, puis vérifie qu'il est fermé.

        Le geste inverse d'`Expand Tree Node`. Utile pour remettre un arbre dans l'état où on l'a
        trouvé, ou avant de lire l'arbre sans ce dossier. Un dossier déjà fermé reste tel quel.

        Arguments :
        - ``tree_id`` : l'identifiant de l'arbre (voir `Trouver l'identifiant d'un élément`).
        - ``key`` : la clé du dossier, telle que la rend `Get Tree Node Key By Text` ou `Read Tree
          Nodes`, espaces compris.

        Échoue quand SAP GUI refuse le geste, le plus souvent parce que la clé n'existe pas dans
        l'arbre, et quand le dossier est resté ouvert.

        Exemple :
        | `Expand Tree Node`    wnd[0]/usr/cntlTREE_CONTAINER/shellcont/shell    Root
        | `Collapse Tree Node`    wnd[0]/usr/cntlTREE_CONTAINER/shellcont/shell    Root
        | ${nodes}=    `Read Tree Nodes`    wnd[0]/usr/cntlTREE_CONTAINER/shellcont/shell
        | Should Be Equal    ${nodes}[0][expanded]    ${False}
        """
        tree, node = self._tree(tree_id), str(key)
        try:
            tree.CollapseNode(node)
        except com_error as exc:
            self.take_screenshot()
            raise ValueError("Impossible de replier le nœud %r de '%s' (%s). Lire les clés par "
                             "Read Tree Nodes." % (node, tree_id, exc)) from None
        self.wait_until_busy_done()
        if self._tree(tree_id).IsFolderExpanded(node):
            self.take_screenshot()
            raise AssertionError("Le nœud %r de '%s' est resté déplié." % (node, tree_id))

    def set_tree_checkbox_state(self, tree_id: GuiElementIdInput, key, column, checked):
        """Coche ou décoche une case d'un arbre à colonnes, puis relit son état.

        Un arbre à colonnes montre plusieurs valeurs par nœud, dont parfois des cases à cocher. Pour
        une case dans une grille ALV, prendre `Set Grid Checkbox State` ; pour une case posée sur
        l'écran, `Select Checkbox`.

        Arguments :
        - ``tree_id`` : l'identifiant de l'arbre (voir `Trouver l'identifiant d'un élément`).
        - ``key`` : la clé du nœud, telle que la rend `Read Tree Nodes`, espaces compris. Un nœud
          rangé dans un dossier encore fermé n'est pas toujours chargé : `Expand Tree Node` d'abord.
        - ``column`` : le nom technique de la colonne, ``Column3`` par exemple. `Read Tree Nodes`
          les donne sous ``columns``.
        - ``checked`` : l'état voulu, ``True`` ou ``False``, ``on`` ou ``off``. Une valeur vide est
          refusée, pour qu'une variable oubliée ne décoche rien.

        Une case déjà dans l'état voulu n'est pas touchée. Sinon, le keyword attend la réponse de
        SAP.

        Échoue quand le nœud ou la colonne n'existe pas, quand l'endroit visé n'est pas une case (le
        message dit ce que porte le nœud, colonne par colonne), ou quand la case ne change pas
        d'état parce qu'elle est protégée.

        Exemple :
        | `Expand Tree Node`    wnd[0]/usr/cntlTREE_CONTAINER/shellcont/shell    Root
        | `Set Tree Checkbox State`    wnd[0]/usr/cntlTREE_CONTAINER/shellcont/shell    Child1    Column3    True
        | `Element Value Should Be`    wnd[0]/usr/txtG_EVENT    CHECKBOX_CHANGE
        """
        wanted = as_checked(checked)
        tree, node = self._tree(tree_id), str(key)
        self._expect_item(tree, tree_id, node, column, (_CHECKBOX,), "n'est pas une case à cocher")
        if bool(tree.GetCheckBoxState(node, column)) is wanted:
            return
        tree.ChangeCheckbox(node, column, wanted)
        self.wait_until_busy_done()
        if bool(self._tree(tree_id).GetCheckBoxState(node, column)) is not wanted:
            self.take_screenshot()
            raise AssertionError("La case (%r, %r) de '%s' est restée %s : case protégée ?"
                                 % (node, column, tree_id, "décochée" if wanted else "cochée"))

    def click_tree_item(self, tree_id: GuiElementIdInput, key, column):
        """Clique le lien ou le bouton affiché dans une colonne d'un arbre à colonnes.

        Un arbre à colonnes montre plusieurs valeurs par nœud, dont parfois un lien ou un bouton.
        Pour ouvrir le nœud lui-même, prendre `Double Click Tree Node` ; pour cocher une case, `Set
        Tree Checkbox State`.

        Arguments :
        - ``tree_id`` : l'identifiant de l'arbre (voir `Trouver l'identifiant d'un élément`).
        - ``key`` : la clé du nœud, telle que la rend `Read Tree Nodes`, espaces compris. Un nœud
          rangé dans un dossier encore fermé n'est pas toujours chargé : `Expand Tree Node` d'abord.
        - ``column`` : le nom technique de la colonne, ``Column2`` par exemple. `Read Tree Nodes`
          les donne sous ``columns``.

        Le keyword attend la réponse de SAP, sans vérifier ce que le clic a ouvert.

        Échoue avant tout clic quand l'endroit visé est un texte, une image ou une case. Le message
        dit alors ce que porte le nœud, colonne par colonne, ce qui montre où se trouve le lien.
        Échoue aussi quand le nœud ou la colonne n'existe pas.

        Exemple :
        | `Expand Tree Node`    wnd[0]/usr/cntlTREE_CONTAINER/shellcont/shell    Root
        | `Click Tree Item`    wnd[0]/usr/cntlTREE_CONTAINER/shellcont/shell    Child1    Column2
        | `Element Value Should Be`    wnd[0]/usr/txtG_EVENT    BUTTON_CLICK
        """
        tree, node = self._tree(tree_id), str(key)
        kind = self._expect_item(tree, tree_id, node, column, (_LINK, _BUTTON), "n'est ni un lien ni un bouton")
        if kind == _BUTTON:
            tree.PressButton(node, column)
        else:
            tree.ClickLink(node, column)
        self.wait_until_busy_done()

    def select_node_link(self, tree_id: GuiElementIdInput, link_id1, link_id2):
        """Clique le lien affiché dans une colonne d'un arbre à colonnes.

        Un arbre à colonnes montre plusieurs valeurs par nœud, comme celui de SPRO avec ses liens
        vers la documentation. Ce nom vient de robotframework-sapguilibrary et reste là pour les
        suites déjà écrites. Dans une suite neuve, `Click Tree Item` fait le même geste et accepte
        aussi les boutons. Le keyword attend la réponse de SAP, sans vérifier ce que le lien a
        ouvert.

        Arguments :
        - ``tree_id`` : l'identifiant de l'arbre (voir `Trouver l'identifiant d'un élément`).
        - ``link_id1`` : la clé du nœud, telle que la rend `Get Tree Node Key By Text`, espaces
          compris.
        - ``link_id2`` : le nom technique de la colonne, tel qu'il figure sous ``columns`` dans
          `Read Tree Nodes`.

        Échoue quand l'endroit visé n'est pas un lien, en disant ce qu'il est, et quand le nœud ou
        la colonne n'existe pas.

        Exemple :
        | ${key}=    `Get Tree Node Key By Text`    wnd[0]/usr/cntlTREE_CONTROL_CONTAINER/shellcont/shell    SAP Customizing Implementation Guide
        | `Select Node Link`    wnd[0]/usr/cntlTREE_CONTROL_CONTAINER/shellcont/shell    ${key}    1
        | `Wait Until Element Present`    wnd[0]/shellcont/shell/shellcont[1]/shell
        """
        # sur un item texte, ``ClickLink`` ne fait rien et ne lève rien ; sans le contrôle du type,
        # le keyword passerait sans effet.
        tree = self._tree(tree_id)
        try:
            kind = tree.GetItemType(link_id1, link_id2)
        except (AttributeError, com_error):
            kind = None
        if kind != _LINK:
            self.take_screenshot()
            raise ValueError(
                "L'item (%r, %r) de '%s' n'est pas un lien (%s) : Select Node Link "
                "n'aurait rien fait. Pour un nœud : Select Tree Node ou Double Click "
                "Tree Node." % (link_id1, link_id2, tree_id,
                                "type d'item %s, %s" % (kind, _ITEM_TYPES.get(kind, "inconnu"))
                                if kind is not None else
                                "nœud ou colonne introuvable, ou arbre sans colonnes"))
        tree.selectItem(link_id1, link_id2)
        tree.clickLink(link_id1, link_id2)
        self.wait_until_busy_done()
        self._explicit_pause()

    @staticmethod
    def _item_type(tree: Any, node: str, column: Any) -> "int | None":
        try:
            return int(tree.GetItemType(node, column))
        except (AttributeError, TypeError, ValueError, com_error):
            return None

    def _expect_item(self, tree: Any, tree_id: Any, node: str, column: Any,
                     accepted: tuple, wording: str) -> int:
        """Le type de l'item, s'il est de ceux attendus ; sinon l'échec dit ce qu'il est et
        ce que porte le nœud."""
        kind = self._item_type(tree, node, column)
        if kind in accepted and kind is not None:
            return kind
        self.take_screenshot()
        try:
            str(tree.Id)                   # tout contrôle vivant le rend
        except AttributeError:
            pass
        except com_error as failure:
            raise AssertionError("L'arbre '%s' ne répond plus (écran quitté, session fermée ?) : %s"
                                 % (tree_id, failure)) from None
        items = {c: _ITEM_TYPES.get(t, str(t)) for c in self._tree_columns(tree)
                 if (t := self._item_type(tree, node, c)) is not None}
        if kind is None:
            raise ValueError("Nœud ou colonne introuvable dans '%s' : (%r, %r). Items de ce nœud : "
                             "%s. Lire les clés par Read Tree Nodes ; un nœud replié n'a pas chargé "
                             "ses enfants." % (tree_id, node, column, items or "aucun"))
        raise ValueError("L'item (%r, %r) de '%s' %s, mais : %s. Items de ce nœud : %s."
                         % (node, column, tree_id, wording, _ITEM_TYPES.get(kind, kind), items))
