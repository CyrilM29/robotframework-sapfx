"""Mixin *arbres SAP GUI* (``GuiShell`` de sous-type ``Tree``) : lire, développer,
sélectionner par clé, par texte ou par chemin.

Le menu SAP Easy Access, l'IMG de SPRO, l'Object Navigator (SE80), SM59 et
SICF sont des arbres ; la bibliothèque n'avait qu'un `Select Node` hérité qui
exige la clé opaque (et échouait par intermittence) et aucune lecture. Les
chemins API vérifiés live le 2026-09-07 (A4H, SAP GUI 8.00) : ``GetAllNodeKeys``,
``GetNodeTextByKey``, ``SelectNode``, ``ExpandNode``, ``IsFolder``,
``GetNodeChildrenCount``, ``GetSubNodesCol``, ``SelectedNode``, et pour un
arbre à colonnes (``GetTreeType() = 2``, l'IMG) ``GetColumnNames`` +
``GetItemText(clé, colonne)`` là où ``GetNodeTextByKey`` rend une chaîne vide.
Les clés sont rendues TELLES QUELLES (complétées à gauche sur un arbre à
colonnes : ``'01  1      1'``). Logique pure dans ``sapfx_common.tree_nodes``.
Tous les retours sont JSON-safe (rf-mcp).
"""
from typing import TYPE_CHECKING, Any

from pythoncom import com_error
from robot.api import logger

from sapfx_common.com_safety import shell_subtype
from sapfx_common.object_tree import LEAF_SHELL_SUBTYPES
from sapfx_common.tree_nodes import (
    TreeNode,
    find_nodes_by_column,
    find_nodes_by_text,
    format_candidates,
    split_path,
    unique_match,
)
from sapfx_common.gui_element_id import GuiElementIdInput

_TRUTHY = ("1", "true", "yes", "on")

# Une recherche lit le texte et les colonnes de CHAQUE nœud, un appel COM par valeur : au-delà,
# elle prend des minutes.
_SEARCH_LIMIT = 2000


def _as_bool(value):
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in _TRUTHY


def _collection(obj):
    """Une collection COM (``Count`` + ``Item`` / ``ElementAt``/appel) en liste."""
    if obj is None:
        return []
    try:
        count = int(obj.Count)
    except (AttributeError, TypeError, ValueError):
        return list(obj)
    items = []
    for index in range(count):
        for accessor in ("Item", "ElementAt"):
            method = getattr(obj, accessor, None)
            if method is not None:
                items.append(method(index))
                break
        else:
            items.append(obj(index))
    return items


class TreeKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Suppose ``self.session`` connectée."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        def element_should_be_present(self, *args: Any, **kwargs: Any) -> Any: ...
        session: Any
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...
        def wait_until_busy_done(self, *args: Any, **kwargs: Any) -> Any: ...

    # Même profondeur de descente que le résolveur de grille : les releases
    # récentes enveloppent les contrôles dans des GuiSplitterShell.
    _MAX_CONTAINER_DEPTH = 6

    @staticmethod
    def _is_tree(obj):
        """Vrai pour un arbre réel : ``GuiShell`` de sous-type ``Tree`` ; sans
        sous-type exposé (doublure), la présence de ``GetAllNodeKeys`` décide."""
        subtype = shell_subtype(obj)
        if subtype:
            return subtype == "Tree"
        return hasattr(obj, "GetAllNodeKeys")

    def _tree(self, tree_id):
        """Le contrôle-arbre derrière ``tree_id``, ou un échec ACTIONNABLE.

        Même contrat que le résolveur de grille (mesuré le 2026-09-08 sur SPRO :
        visé sur le conteneur de l'arbre, ce lecteur laissait fuir un
        ``AttributeError: <unknown>.GetAllNodeKeys`` qui ne disait ni ce qui
        était visé ni quoi faire) : un shell d'un autre sous-type est refusé
        en nommant son lecteur ; un conteneur est DESCENDU jusqu'au premier
        arbre, en WARNING jamais silencieux ; rien en dessous = échec nommant
        la profondeur explorée et `Get Screen Signature`."""
        self.element_should_be_present(tree_id)
        element = self.session.findById(tree_id)
        if self._is_tree(element):
            return element
        subtype = shell_subtype(element)
        if subtype in LEAF_SHELL_SUBTYPES:
            self.take_screenshot()
            raise ValueError(
                "Element '%s' n'est pas un arbre (GuiShell/%s) : %s. Percevoir avec "
                "Get Screen Signature (colonne type GuiShell/<SubType>)."
                % (tree_id, subtype,
                   {"GridView": "une grille ALV, lire par Read Grid",
                    "Calendar": "un calendrier, Pick Calendar Date"}.get(
                       subtype, "un contrôle sans lecteur d'arbre")))
        found, found_id = self._tree_below(element, tree_id)
        if found is not None:
            logger.warn(
                "Tree '%s' n'est pas l'arbre lui-même mais un conteneur : arbre "
                "trouvé à '%s' et utilisé. Mettre le localisateur à jour si ce "
                "système devient la cible principale." % (tree_id, found_id))
            return found
        self.take_screenshot()
        raise ValueError(
            "Element '%s' n'est pas un arbre (GuiShell/Tree) et aucun arbre n'a été "
            "trouvé en dessous (%d niveaux explorés). Vérifier le localisateur avec "
            "Get Screen Signature : l'écran rend-il bien un arbre ?"
            % (tree_id, self._MAX_CONTAINER_DEPTH))

    def _tree_below(self, node, base_id):
        """Premier descendant qui est un arbre, en parcours en largeur borné."""
        queue = [(node, 0)]
        while queue:
            current, depth = queue.pop(0)
            if depth >= self._MAX_CONTAINER_DEPTH:
                continue
            for child in self._children_of(current):
                if self._is_tree(child):
                    return child, str(getattr(child, "Id", "") or base_id)
                queue.append((child, depth + 1))
        return None, None

    def _tree_columns(self, tree):
        try:
            return [str(c) for c in _collection(tree.GetColumnNames())]
        except (AttributeError, com_error, TypeError):
            return []

    def _node(self, tree, key, columns):
        text = ""
        try:
            text = str(tree.GetNodeTextByKey(key) or "")
        except (AttributeError, com_error):
            pass
        values = {}
        for column in columns:
            try:
                values[column] = str(tree.GetItemText(key, column) or "")
            except (AttributeError, com_error):
                values[column] = ""
        if not text and columns:
            # arbre à colonnes : le texte vit dans la colonne TEXT (IMG) ou
            # dans la première colonne non vide.
            text = values.get("TEXT") or next((v for v in values.values() if v), "")
        folder = False
        try:
            folder = bool(tree.IsFolder(key))
        except (AttributeError, com_error):
            pass
        children = None
        try:
            children = int(tree.GetNodeChildrenCount(key))
        except (AttributeError, com_error, TypeError, ValueError):
            pass
        expanded = None
        if folder:
            try:
                expanded = bool(tree.IsFolderExpanded(key))
            except (AttributeError, com_error):
                pass
        return TreeNode(key=str(key), text=text.strip(), level=self._level(tree, key),
                        folder=folder, children=children, columns=values, expanded=expanded)

    @staticmethod
    def _level(tree, key):
        """La profondeur du nœud, 0 pour une racine ; ``None`` sans réponse de SAP GUI."""
        try:
            return int(tree.GetHierarchyLevel(key))
        except (AttributeError, com_error, TypeError, ValueError):
            return None

    def _all_nodes(self, tree, max_nodes=None):
        """Tous les nœuds chargés. Sans ``max_nodes`` (une recherche), le plafond est fixe et le
        remède ne nomme pas un argument que l'appelant n'a pas."""
        keys = _collection(tree.GetAllNodeKeys())
        if max_nodes is not None and len(keys) > int(max_nodes):
            raise AssertionError(
                "L'arbre porte %d nœuds rendus, plafond max_nodes=%d atteint : "
                "relever le plafond ou lire par nœud (Read Tree Children)."
                % (len(keys), int(max_nodes)))
        if max_nodes is None and len(keys) > _SEARCH_LIMIT:
            raise AssertionError(
                "L'arbre porte %d nœuds chargés, trop pour y chercher un texte (%d au plus) : "
                "descendre dossier par dossier avec Select Tree Node By Path, ou lire un seul "
                "dossier avec Read Tree Children." % (len(keys), _SEARCH_LIMIT))
        columns = self._tree_columns(tree)
        return [self._node(tree, key, columns) for key in keys]

    def _first_nodes(self, tree):
        """Les premiers nœuds de l'arbre et leur nombre total, pour un message d'échec."""
        keys, columns = _collection(tree.GetAllNodeKeys()), self._tree_columns(tree)
        return format_candidates([self._node(tree, key, columns) for key in keys[:15]],
                                 total=len(keys))

    def _root_nodes(self, tree, tree_id):
        """Les racines : elles seules peuvent porter le premier nom d'un chemin. Un arbre qui ne
        dit pas ses profondeurs rend tous ses nœuds, avec un WARNING."""
        levels = {key: self._level(tree, key) for key in _collection(tree.GetAllNodeKeys())}
        known = [level for level in levels.values() if level is not None]
        if not known:
            logger.warn("L'arbre '%s' ne donne pas la profondeur de ses nœuds : le premier nom du "
                        "chemin est cherché dans tout l'arbre, pas seulement à la racine." % tree_id)
            return self._all_nodes(tree)
        columns = self._tree_columns(tree)
        return [self._node(tree, key, columns) for key, level in levels.items()
                if level == min(known)]

    def read_tree_nodes(self, tree_id: GuiElementIdInput, max_nodes: int = 500):
        """Lit les nœuds d'un arbre SAP GUI : leur clé, leur texte et leur état.

        Le menu de l'accueil SAP, le paramétrage de SPRO ou le navigateur de SE80 sont des arbres.
        C'est la lecture à faire en premier, parce qu'elle donne les clés que les autres keywords
        d'arbre attendent (voir `Lire une grille ou un arbre`). SAP charge souvent le contenu d'un
        dossier à sa première ouverture : un nœud rangé dans un dossier encore fermé peut manquer au
        relevé. `Expand Tree Node` ouvre le dossier d'abord.

        Arguments :
        - ``tree_id`` : l'identifiant de l'arbre (voir `Trouver l'identifiant d'un élément`). Celui
          d'un conteneur qui enveloppe l'arbre est accepté, avec un avertissement dans le journal.
        - ``max_nodes`` : le nombre de nœuds accepté au plus, 500 par défaut. Au-delà, le keyword
          échoue plutôt que de rendre une liste coupée.

        Rend une liste de dictionnaires, dans l'ordre de l'arbre, avec ces clés :
        - ``key`` : la clé du nœud, à redonner telle quelle, espaces compris ;
        - ``text`` : le texte affiché ;
        - ``folder`` : vrai pour un dossier ;
        - ``children`` : le nombre d'enfants chargés. Un 0 sur un dossier fermé ne prouve pas qu'il
          est vide ;
        - ``expanded`` : vrai pour un dossier ouvert, faux pour un dossier fermé, ``None`` pour le
          reste ;
        - ``columns`` : la valeur de chaque colonne dans un arbre à colonnes, un dictionnaire vide
          sinon ;
        - ``level`` : la profondeur du nœud, 0 pour une racine, ``None`` quand SAP GUI ne la donne
          pas.

        Échoue quand l'élément n'est pas un arbre, en disant ce qu'il est.

        Exemple :
        | ${nodes}=    `Read Tree Nodes`    wnd[0]/usr/cntlIMAGE_CONTAINER/shellcont/shell/shellcont[0]/shell
        | Should Be Equal    ${nodes}[0][text]    Favorites
        """
        # l'arbre de SBGRFCMON ne charge ses nœuds qu'à l'expansion ; c'est pourquoi ``expanded``
        # accompagne ``children``.
        tree = self._tree(tree_id)
        return [node.as_dict() for node in self._all_nodes(tree, max_nodes)]

    def read_tree_children(self, tree_id: GuiElementIdInput, key):
        """Lit les enfants directs d'un nœud d'arbre, sans descendre plus bas.

        Pratique dans un arbre trop grand pour `Read Tree Nodes` : on avance dossier par dossier. Le
        keyword n'ouvre rien. Un dossier que personne n'a encore ouvert peut rendre une liste vide,
        parce que SAP n'a pas chargé son contenu ; `Expand Tree Node` l'ouvre et rend ses enfants du
        même coup.

        Arguments :
        - ``tree_id`` : l'identifiant de l'arbre.
        - ``key`` : la clé du nœud, telle que la rend `Get Tree Node Key By Text` ou `Read Tree
          Nodes`, espaces compris.

        Rend une liste de dictionnaires, avec les mêmes clés que `Read Tree Nodes`. La liste est
        vide pour un nœud sans enfant. Échoue quand la clé n'existe pas dans l'arbre.

        Exemple :
        | ${key}=    `Get Tree Node Key By Text`    wnd[0]/usr/cntlIMAGE_CONTAINER/shellcont/shell/shellcont[0]/shell    Custom Code Analysis
        | ${children}=    `Read Tree Children`    wnd[0]/usr/cntlIMAGE_CONTAINER/shellcont/shell/shellcont[0]/shell    ${key}
        | Should Be Equal    ${children}[0][text]    SYCM - Custom Code Management
        """
        tree = self._tree(tree_id)
        try:
            keys = _collection(tree.GetSubNodesCol(key))
        except (AttributeError, com_error) as exc:
            raise ValueError("Nœud %r introuvable dans '%s' (%s)." % (key, tree_id, exc))
        columns = self._tree_columns(tree)
        return [self._node(tree, k, columns).as_dict() for k in keys]

    def get_selected_tree_node(self, tree_id: GuiElementIdInput):
        """Donne la clé du nœud sélectionné dans un arbre SAP GUI.

        Sert à vérifier où en est l'écran, par exemple après un geste qui a pu déplacer la
        sélection. Après `Select Tree Node`, la vérification est déjà faite.

        Arguments :
        - ``tree_id`` : l'identifiant de l'arbre (voir `Trouver l'identifiant d'un élément`).

        Rend la clé, ou un texte vide quand aucun nœud n'est sélectionné. Une clé est rarement
        parlante : `Read Tree Nodes` donne le texte qui va avec.

        Exemple :
        | ${key}=    `Select Tree Node By Text`    wnd[0]/usr/cntlIMAGE_CONTAINER/shellcont/shell/shellcont[0]/shell    SE38 - ABAP Editor
        | ${selected}=    `Get Selected Tree Node`    wnd[0]/usr/cntlIMAGE_CONTAINER/shellcont/shell/shellcont[0]/shell
        | Should Be Equal    ${selected}    ${key}
        """
        return str(self._tree(tree_id).SelectedNode or "")

    def select_tree_node(self, tree_id: GuiElementIdInput, key, expand: bool = False):
        """Sélectionne un nœud d'arbre par sa clé, puis vérifie que la sélection a pris.

        Sélectionner n'est pas ouvrir : pour lancer une transaction du menu SAP ou afficher un
        détail, `Double Click Tree Node`. Quand on connaît le texte du nœud et non sa clé, prendre
        `Select Tree Node By Text`, ou `Select Tree Node By Path` si ce texte se répète dans
        l'arbre.

        Arguments :
        - ``tree_id`` : l'identifiant de l'arbre (voir `Trouver l'identifiant d'un élément`).
        - ``key`` : la clé du nœud, telle que la rend `Get Tree Node Key By Text` ou `Read Tree
          Nodes`, espaces compris.
        - ``expand`` : ``True`` ouvre aussi le nœud, pour charger ses enfants. Par défaut, il reste
          comme il est.

        Rend la clé du nœud sélectionné. SAP GUI ignore parfois la sélection sur un arbre que rien
        n'a encore touché, celui de l'accueil par exemple. Le keyword ouvre alors le dossier parent
        et recommence, si bien que ce dossier peut se trouver ouvert ensuite.

        Échoue quand la clé n'existe pas, en listant les premiers nœuds de l'arbre, quand un autre
        nœud reste sélectionné, ou quand le nœud ne s'ouvre pas alors que ``expand`` le demande.

        Exemple :
        | `Select Tree Node`    wnd[0]/usr/cntlIMAGE_CONTAINER/shellcont/shell/shellcont[0]/shell    0000000050
        | ${selected}=    `Get Selected Tree Node`    wnd[0]/usr/cntlIMAGE_CONTAINER/shellcont/shell/shellcont[0]/shell
        | Should Be Equal    ${selected}    0000000050
        """
        # passer par ``SelectNode``, jamais par l'affectation de ``selectedNode``, qui échoue par
        # intermittence avec une ``AttributeError`` COM.
        # sur un arbre fraîchement affiché, ``SelectNode`` reste sans effet tant qu'aucun
        # ``ExpandNode`` n'a eu lieu ; le répéter, ou le précéder d'un ``SetFocus`` ou d'un
        # ``TopNode``, n'y change rien. L'éveil vaut pour l'instance du contrôle : un retour à
        # l'accueil par ``SESSION_MANAGER`` en recrée une endormie.
        tree = self._tree(tree_id)
        wanted = str(key)
        try:
            selected = self._select_and_read(tree, wanted)
            if selected != wanted and self._wake_tree(tree, wanted):
                selected = self._select_and_read(tree, wanted)
        except com_error as exc:
            self.take_screenshot()
            raise ValueError(
                "Impossible de sélectionner le nœud %r de '%s' (%s). Nœuds "
                "rendus :\n%s" % (wanted, tree_id, exc, self._first_nodes(tree)))
        if selected != wanted:
            self.take_screenshot()
            raise AssertionError(
                "Le nœud %r de '%s' n'est pas sélectionné après SelectNode "
                "(sélection relue : %r)." % (wanted, tree_id, selected))
        if _as_bool(expand):
            try:
                tree.ExpandNode(wanted)
            except com_error as exc:
                self.take_screenshot()
                raise ValueError(
                    "Le nœud %r de '%s' est sélectionné, mais SAP GUI refuse de l'ouvrir (%s). Un "
                    "nœud sans enfant ne s'ouvre pas : le sélectionner sans expand."
                    % (wanted, tree_id, exc)) from None
            self.wait_until_busy_done()
        return selected

    def _select_and_read(self, tree, key):
        tree.SelectNode(key)
        self.wait_until_busy_done()
        return str(tree.SelectedNode or "")

    def _wake_tree(self, tree, key):
        """Développe le parent de ``key`` (``key`` lui-même pour une
        racine) : le geste qui rend ``SelectNode`` effectif sur un arbre que
        rien n'a encore touché. Faux si le développement est refusé (une
        racine sans enfant : rien à réessayer)."""
        try:
            parent = str(tree.GetParent(key) or "")
        except (AttributeError, com_error):
            parent = ""
        try:
            tree.ExpandNode(parent or key)
        except (AttributeError, com_error):
            return False
        self.wait_until_busy_done()
        return True

    def expand_tree_node(self, tree_id: GuiElementIdInput, key):
        """Ouvre un dossier d'un arbre SAP GUI et rend ce qu'il contient.

        SAP charge souvent le contenu d'un dossier à ce moment-là : ouvrir d'abord, puis chercher le
        nœud voulu. Pour descendre plusieurs niveaux d'un coup, `Select Tree Node By Path` ouvre
        lui-même les dossiers traversés. `Collapse Tree Node` fait le geste inverse.

        Arguments :
        - ``tree_id`` : l'identifiant de l'arbre (voir `Trouver l'identifiant d'un élément`).
        - ``key`` : la clé du dossier, telle que la rend `Get Tree Node Key By Text` ou `Read Tree
          Nodes`, espaces compris.

        Rend la liste des enfants directs, avec les mêmes clés que `Read Tree Nodes` (``key``,
        ``text``, ``folder``...). Échoue quand le nœud n'est pas un dossier, ou quand la clé
        n'existe pas dans l'arbre : le message dit lequel des deux.

        Exemple :
        | ${children}=    `Expand Tree Node`    wnd[0]/usr/cntlIMAGE_CONTAINER/shellcont/shell/shellcont[0]/shell    Favo
        | Should Not Be Empty    ${children}
        """
        tree = self._tree(tree_id)
        try:
            tree.ExpandNode(str(key))
        except com_error as exc:
            raise ValueError(self._why_not_opened(tree, tree_id, str(key), exc)) from exc
        self.wait_until_busy_done()
        return self.read_tree_children(tree_id, key)

    def _why_not_opened(self, tree, tree_id, key, exc):
        """SAP GUI rend la même panne pour une clé absente et pour un nœud qui n'est pas un dossier."""
        try:
            text = self._node(tree, key, self._tree_columns(tree)).text
        except (AttributeError, com_error):
            text = ""
        if not text:
            return ("Aucun nœud de clé %r dans l'arbre '%s'. Get Tree Node Key By Text trouve la clé à "
                    "partir du texte affiché. Cause : %s" % (key, tree_id, exc))
        return ("Le nœud %r (%r) de '%s' n'est pas un dossier : il n'y a rien à ouvrir. Double Click "
                "Tree Node l'exécute. Cause : %s" % (key, text, tree_id, exc))

    def get_tree_node_key_by_text(self, tree_id: GuiElementIdInput, text, exact: bool = False):
        """Trouve la clé d'un nœud d'arbre à partir du texte qu'on lit à l'écran.

        C'est le passage entre ce que voit l'utilisateur et ce qu'attendent les autres keywords
        d'arbre. La clé ne se voit nulle part à l'écran : la chercher à chaque exécution évite de la
        figer dans le test. Le texte, lui, dépend de la langue de connexion.

        Arguments :
        - ``tree_id`` : l'identifiant de l'arbre (voir `Trouver l'identifiant d'un élément`).
        - ``text`` : le texte du nœud. Les majuscules ne comptent pas.
        - ``exact`` : par défaut, le début du texte suffit. ``True`` exige le texte entier.

        Rend la clé, à redonner telle quelle, espaces compris.

        Échoue quand aucun nœud ne correspond, ce qui arrive aussi quand le nœud est dans un dossier
        encore jamais ouvert (`Expand Tree Node` d'abord). Échoue aussi quand plusieurs
        correspondent, en les listant : donner un texte plus long, ou passer par `Select Tree Node
        By Path`. Au-delà de 2000 nœuds, le keyword renonce : `Select Tree Node By Path` descend
        alors dossier par dossier.

        Exemple :
        | ${key}=    `Get Tree Node Key By Text`    wnd[0]/usr/cntlIMAGE_CONTAINER/shellcont/shell/shellcont[0]/shell    Administrator Tools
        | Should Be Equal    ${key}    0000000048
        """
        tree = self._tree(tree_id)
        node = unique_match(self._all_nodes(tree), str(text), _as_bool(exact),
                            "dans l'arbre '%s'" % tree_id)
        return node.key

    def select_tree_node_by_text(self, tree_id: GuiElementIdInput, text, exact: bool = False, expand: bool = False):
        """Sélectionne un nœud d'arbre par le texte qu'on lit à l'écran.

        Réunit `Get Tree Node Key By Text` et `Select Tree Node` en un geste. La sélection n'ouvre
        pas le nœud : `Double Click Tree Node` lance ce qu'il représente, avec la clé rendue ici.

        Arguments :
        - ``tree_id`` : l'identifiant de l'arbre (voir `Trouver l'identifiant d'un élément`).
        - ``text`` : le texte du nœud. Les majuscules ne comptent pas.
        - ``exact`` : par défaut, le début du texte suffit. ``True`` exige le texte entier.
        - ``expand`` : ``True`` ouvre aussi le nœud, pour charger ses enfants. Par défaut, il reste
          comme il est.

        Rend la clé du nœud sélectionné. Échoue quand aucun nœud ne porte ce texte, ou quand
        plusieurs le portent, en les listant. Un nœud rangé dans un dossier jamais ouvert n'est
        souvent pas chargé : `Select Tree Node By Path` ouvre les dossiers en chemin.

        Exemple :
        | ${key}=    `Select Tree Node By Text`    wnd[0]/usr/cntlIMAGE_CONTAINER/shellcont/shell/shellcont[0]/shell    SE80
        | Should Be Equal    ${key}    0000000049
        """
        key = self.get_tree_node_key_by_text(tree_id, text, exact)
        return self.select_tree_node(tree_id, key, expand)

    def select_tree_node_by_path(self, tree_id: GuiElementIdInput, path, exact: bool = False, expand: bool = True):
        """Sélectionne un nœud d'arbre en suivant un chemin de textes, dossier après dossier.

        À prendre quand le texte du nœud se répète dans l'arbre, quand ses dossiers sont encore
        fermés (le keyword les ouvre en descendant), ou quand l'arbre est trop grand pour `Select
        Tree Node By Text`. Seul le dernier nœud est sélectionné, et il n'est pas ouvert.

        Arguments :
        - ``tree_id`` : l'identifiant de l'arbre (voir `Trouver l'identifiant d'un élément`).
        - ``path`` : les textes séparés par ``>``, en partant d'une racine de l'arbre, comme ``User
          Menu > Administrator Tools > SE38``. Les majuscules ne comptent pas.
        - ``exact`` : par défaut, le début de chaque texte suffit. ``True`` exige les textes
          entiers.
        - ``expand`` : ``True`` par défaut, ouvre chaque dossier traversé. ``False`` les laisse
          fermés, et la descente échoue si leur contenu n'est pas déjà chargé.

        Rend la clé du dernier nœud.

        Échoue au premier texte introuvable ou porté par plusieurs nœuds, en disant à quel niveau et
        ce qui s'y trouve.

        Exemple :
        | ${key}=    `Select Tree Node By Path`    wnd[0]/usr/cntlIMAGE_CONTAINER/shellcont/shell/shellcont[0]/shell    User Menu > Administrator Tools > SE38
        | Should Be Equal    ${key}    0000000050
        """
        tree = self._tree(tree_id)
        segments = split_path(path)
        if not segments:
            raise ValueError("Chemin d'arbre vide : attendu 'Racine > Dossier > Nœud'.")
        columns = self._tree_columns(tree)
        candidates = self._root_nodes(tree, tree_id)
        current = None
        for depth, segment in enumerate(segments, start=1):
            node = unique_match(candidates, segment, _as_bool(exact),
                                "au niveau %d du chemin %r dans '%s'"
                                % (depth, path, tree_id))
            current = node
            if depth < len(segments):
                if _as_bool(expand):
                    try:
                        tree.ExpandNode(node.key)
                    except com_error:
                        pass
                    self.wait_until_busy_done()
                try:
                    keys = _collection(tree.GetSubNodesCol(node.key))
                except (AttributeError, com_error):
                    keys = []
                candidates = [self._node(tree, k, columns) for k in keys]
        assert current is not None
        return self.select_tree_node(tree_id, current.key)

    def double_click_tree_node(self, tree_id: GuiElementIdInput, key):
        """Double-clique un nœud d'arbre, le geste qui ouvre ce qu'il représente.

        Dans le menu de l'accueil SAP, le double-clic lance la transaction. Ailleurs, il affiche le
        plus souvent le détail du nœud. Pour seulement déplier un dossier, `Expand Tree Node` est
        plus sûr, et pour cliquer un lien ou un bouton dans une colonne, `Click Tree Item`.

        Arguments :
        - ``tree_id`` : l'identifiant de l'arbre (voir `Trouver l'identifiant d'un élément`).
        - ``key`` : la clé du nœud, telle que la rend `Get Tree Node Key By Text` ou `Read Tree
          Nodes`, espaces compris.

        Le keyword attend la réponse de SAP, sans vérifier ce qui s'est ouvert : poursuivre par `Get
        Current Transaction` ou `Wait Until Element Present`. Échoue quand SAP GUI refuse le geste,
        le plus souvent parce que la clé n'existe pas dans l'arbre.

        Exemple :
        | `Double Click Tree Node`    wnd[0]/usr/cntlIMAGE_CONTAINER/shellcont/shell/shellcont[0]/shell    0000000050
        | ${transaction}=    `Get Current Transaction`
        | Should Be Equal    ${transaction}    SE38
        """
        tree = self._tree(tree_id)
        try:
            tree.DoubleClickNode(str(key))
        except com_error as exc:
            raise ValueError("Impossible de double-cliquer le nœud %r de '%s' (%s)."
                             % (key, tree_id, exc))
        self.wait_until_busy_done()

    def select_node(self, tree_id: GuiElementIdInput, node_id, expand: bool = False):
        """Sélectionne un nœud d'arbre par sa clé, comme `Select Tree Node`.

        Ce nom vient de robotframework-sapguilibrary et reste là pour les suites déjà écrites. Dans
        une suite neuve, prendre `Select Tree Node`, qui fait le même geste et rend la clé, ou
        `Select Tree Node By Text` quand on connaît le texte affiché.

        Arguments :
        - ``tree_id`` : l'identifiant de l'arbre (voir `Trouver l'identifiant d'un élément`).
        - ``node_id`` : la clé du nœud, telle que la rend `Read Tree Nodes`, espaces compris.
        - ``expand`` : ``True`` ouvre aussi le nœud, pour charger ses enfants. Par défaut, il reste
          comme il est.

        La sélection est vérifiée. Échoue quand la clé n'existe pas dans l'arbre, en listant ses
        premiers nœuds.

        Exemple :
        | `Select Node`    wnd[0]/usr/cntlIMAGE_CONTAINER/shellcont/shell/shellcont[0]/shell    0000000049
        | ${selected}=    `Get Selected Tree Node`    wnd[0]/usr/cntlIMAGE_CONTAINER/shellcont/shell/shellcont[0]/shell
        | Should Be Equal    ${selected}    0000000049
        """
        self.select_tree_node(tree_id, node_id, expand)

    def find_tree_nodes_by_column(self, tree_id: GuiElementIdInput, column, value, exact: bool = True):
        """Cherche dans un arbre à colonnes tous les nœuds dont une colonne porte une valeur.

        Un arbre à colonnes affiche plusieurs valeurs par nœud. Certains moniteurs, BD87 par
        exemple, y rangent un code de statut : ce code est le même dans toutes les langues, alors
        que le texte du nœud est traduit et que sa clé change avec sa position. Pour chercher sur le
        texte, `Find Tree Nodes`.

        Arguments :
        - ``tree_id`` : l'identifiant de l'arbre (voir `Trouver l'identifiant d'un élément`).
        - ``column`` : le nom technique de la colonne, ``Column2`` par exemple. `Read Tree Nodes`
          les donne sous ``columns``.
        - ``value`` : la valeur cherchée, ``53`` par exemple. Les majuscules ne comptent pas.
        - ``exact`` : ``True`` par défaut, la valeur entière est exigée. ``False`` accepte le début
          de la valeur.

        Rend la liste des nœuds trouvés, avec les mêmes clés que `Read Tree Nodes`, vide quand aucun
        ne correspond. Un nœud rangé dans un dossier jamais ouvert peut manquer. Échoue quand la
        colonne n'existe pas, en listant celles de l'arbre, et au-delà de 2000 nœuds.

        Exemple :
        | ${posted}=    `Find Tree Nodes By Column`    wnd[0]/usr/cntlTREE_CONTAINER/shellcont/shell    Column2    53
        | Length Should Be    ${posted}    1
        | `Select Tree Node`    wnd[0]/usr/cntlTREE_CONTAINER/shellcont/shell    ${posted}[0][key]
        | ${selected}=    `Get Selected Tree Node`    wnd[0]/usr/cntlTREE_CONTAINER/shellcont/shell
        | Should Be Equal    ${selected}    ${posted}[0][key]
        """
        tree = self._tree(tree_id)
        try:
            found = find_nodes_by_column(
                self._all_nodes(tree), column, str(value), _as_bool(exact))
        except ValueError as err:
            raise AssertionError(str(err)) from err
        return [n.as_dict() for n in found]

    def find_tree_nodes(self, tree_id: GuiElementIdInput, text, exact: bool = False):
        """Cherche dans un arbre tous les nœuds dont le texte correspond.

        Là où `Get Tree Node Key By Text` exige un seul résultat, celui-ci les rend tous : pour
        compter, choisir entre deux nœuds du même nom, ou vérifier qu'une entrée est absente. Avant
        de conclure à une absence, ouvrir le dossier concerné par `Expand Tree Node`, car SAP charge
        souvent son contenu à ce moment-là.

        Arguments :
        - ``tree_id`` : l'identifiant de l'arbre (voir `Trouver l'identifiant d'un élément`).
        - ``text`` : le texte cherché. Les majuscules ne comptent pas.
        - ``exact`` : par défaut, le début du texte suffit. ``True`` exige le texte entier.

        Rend une liste de dictionnaires avec les mêmes clés que `Read Tree Nodes`, vide quand rien
        ne correspond. Échoue au-delà de 2000 nœuds chargés : `Select Tree Node By Path` et `Read
        Tree Children` avancent alors dossier par dossier.

        Exemple :
        | ${nodes}=    `Find Tree Nodes`    wnd[0]/usr/cntlIMAGE_CONTAINER/shellcont/shell/shellcont[0]/shell    SEPM_REF_APPS_DG
        | Length Should Be    ${nodes}    2
        """
        tree = self._tree(tree_id)
        return [n.as_dict() for n in find_nodes_by_text(
            self._all_nodes(tree), str(text), _as_bool(exact))]
