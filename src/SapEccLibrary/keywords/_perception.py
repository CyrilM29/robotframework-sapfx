"""Mixin de perception d'écran : expose l'écran SAP GUI courant sous forme texte.

Sert deux usages :
* débogage de localisateurs (quels ids/champs existent à l'écran maintenant) ;
* alimentation d'un agent IA via le plugin rf-mcp (``integrations/robotmcp``), qui
  appelle ``Get Screen Signature`` pour *voir* l'écran avant d'agir.

La même idée de signature structurelle existe dans l'enregistreur desktop
(``tools/recorder/recorder_poll.py:screen_signature``) ; on la ré-implémente ici
en autonomie pour ne pas faire dépendre ``src/`` de ``tools/``. Les ids surfacés
sont *relatifs à la session* (``wnd[0]/usr/txt...``), donc directement collables
dans un test ou ``resources/``.
"""
import re
from dataclasses import replace as _dc_replace
from typing import TYPE_CHECKING, Any, Literal

from pythoncom import com_error

from sapfx_common.com_safety import describe_com_failure, is_wrong_thread_error
from sapfx_common.object_tree import (
    OBJECT_TREE_PROPERTIES,
    ScreenElement,
    flatten_object_tree,
    label_role,
)
from sapfx_common.perception_diff import diff_perception


class ScreenUnreadableError(RuntimeError):
    """La session SAP GUI ne peut pas être LUE (transport COM en panne :
    thread étranger, session fermée, proxy périmé). Distinct d'un écran vide :
    une perception qui ne sait pas lire ÉCHOUE, elle ne rend jamais une vue
    vide en PASS (relevé live sous rf-mcp le 2026-09-07 : ``# screen ?`` sans
    élément, ``Get Open Windows = []``, tous en succès, et un agent qui en
    déduit « aucune fenêtre ouverte »)."""

# Préfixe de session SAP GUI (``/app/con[0]/ses[0]/``) à retirer des ids absolus.
_SESSION_PREFIX = re.compile(r"^/app/con\[\d+\]/ses\[\d+\]/")

# Types de champ éditables qu'un agent voudra cibler en priorité.
_EDITABLE_TYPES = ("GuiTextField", "GuiCTextField", "GuiPasswordField",
                   "GuiCheckBox", "GuiRadioButton", "GuiComboBox")

_TRUTHY = ("1", "true", "yes", "on")

# Le keyword qui sait LIRE chaque sous-type de shell : la matière du refus
# actionnable de `Get Value` sur un shell.
# Une propriété que le contrôle n'a pas : la liaison dynamique de pywin32 lève aussi IndexError
# (``Tooltip`` du champ de commande, ``Changeable`` de la barre de titre, mesuré sur a4h).
_NO_PROPERTY = (AttributeError, IndexError, com_error)


def _safe(node, attr):
    try:
        return getattr(node, attr)
    except _NO_PROPERTY:
        return ""


# Les contrôles auxquels SAP attache un libellé.
_LABELLED_TYPES = ("GuiTextField", "GuiCTextField", "GuiPasswordField", "GuiComboBox",
                   "GuiCheckBox", "GuiRadioButton")


def _label_role(node):
    """Ce que SAP dit d'un champ texte verrouillé ; aucun aller-retour pour le reste."""
    if _safe(node, "Type") != "GuiTextField" or _safe(node, "Changeable"):
        return None
    return label_role("GuiTextField", False, _safe(node, "IsLeftLabel"),
                      _safe(node, "IsOField"), _safe(node, "LeftLabel"))


def _left_label_id(node):
    """L'identifiant du libellé que SAP attache à un champ. ``GetObjectTree`` rend cet
    identifiant, la marche COM l'objet lui-même."""
    if _safe(node, "Type") not in _LABELLED_TYPES:
        return ""
    label = _safe(node, "LeftLabel")
    if not label or isinstance(label, str):
        return _relative_id(label)
    return _relative_id(str(_safe(label, "Id") or ""))


def _safe_int(node, attr):
    try:
        value = getattr(node, attr)
    except _NO_PROPERTY:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _relative_id(full_id):
    """Retire le préfixe de session d'un id SAP GUI absolu (collable tel quel)."""
    return _SESSION_PREFIX.sub("", full_id or "")


def _replace_id(element, new_id, left_label=""):
    return _dc_replace(element, id=new_id, left_label=left_label)


def _walk(node):
    """Génère ``node`` puis tous ses descendants (parcours en profondeur)."""
    yield node
    try:
        children = getattr(node, "Children", None)
    except (AttributeError, com_error):
        return
    if children is None:
        return
    try:
        count = children.Count
    except (AttributeError, com_error):
        return
    for index in range(count):
        try:
            child = children.ElementAt(index)
        except com_error:
            continue
        yield from _walk(child)


class PerceptionKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Lecture seule : ne modifie aucun écran."""

    if TYPE_CHECKING:
        # Contrat du composite, pour mypy seulement : les
        # keywords annotés font vérifier leurs corps.
        def click_element(self, *args: Any, **kwargs: Any) -> Any: ...
        def input_text(self, *args: Any, **kwargs: Any) -> Any: ...
        session: Any

    def _screen_elements(self, window=None):
        """Contrôles de la fenêtre active (ou de ``wnd[window]``, pour lire un
        modal recouvert par un autre) en liste de :class:`ScreenElement`
        (ids *relatifs à la session*, ordre du document).

        Chemin rapide : ``session.GetObjectTree``, un seul appel COM pour tout
        le sous-arbre, avec texte, éditabilité et géométrie (voir
        ``sapfx_common.object_tree``). Repli : la marche COM historique nœud par
        nœud. Une ``AttributeError`` (API absente de cette version de SAP GUI)
        est mémorisée sur l'instance pour ne pas retenter à chaque perception ;
        une ``com_error``/JSON invalide (transitoire) replie ponctuellement et
        sera retentée à l'appel suivant. Une session ILLISIBLE (transport COM
        en panne : thread étranger, proxy périmé) lève
        :class:`ScreenUnreadableError` en nommant la cause : jamais une liste
        vide en guise de perception. Une fenêtre active absente (session sans
        fenêtre) rend une liste vide, c'est un écran vide légitime."""
        try:
            window = (self.session.ActiveWindow if window is None
                      else self.session.findById("wnd[%s]" % window, False))
        except (AttributeError, com_error) as exc:
            raise ScreenUnreadableError(
                "La session SAP GUI est illisible (ActiveWindow) : %s"
                % describe_com_failure(exc)) from exc
        if window is None:
            return []
        if not getattr(self, "_object_tree_unsupported", False):
            try:
                payload = self.session.GetObjectTree(
                    _safe(window, "Id"), list(OBJECT_TREE_PROPERTIES))
                elements = flatten_object_tree(payload)
            except AttributeError as exc:
                if is_wrong_thread_error(exc):
                    # Un proxy sur le mauvais thread lève EXACTEMENT cette
                    # AttributeError : ce n'est pas une API absente, et la
                    # mémoriser comme telle privait définitivement la session
                    # de sa géométrie (relevé live rf-mcp 2026-09-07).
                    raise ScreenUnreadableError(
                        "La session SAP GUI est illisible (GetObjectTree) : %s"
                        % describe_com_failure(exc)) from exc
                self._object_tree_unsupported = True
            except (com_error, ValueError, TypeError) as exc:
                if is_wrong_thread_error(exc):
                    raise ScreenUnreadableError(
                        "La session SAP GUI est illisible (GetObjectTree) : %s"
                        % describe_com_failure(exc)) from exc
                # transitoire : repli sur la marche, on retentera
            else:
                relative = [
                    _replace_id(el, _relative_id(el.id), _relative_id(el.left_label))
                    for el in elements if _relative_id(el.id)
                ]
                if relative:
                    return relative
        return [
            ScreenElement(
                id=eid,
                type=_safe(element, "Type"),
                text=_safe(element, "Text") or "",
                tooltip=_safe(element, "Tooltip") or "",
                changeable=bool(_safe(element, "Changeable")),
                left=_safe_int(element, "ScreenLeft"),
                top=_safe_int(element, "ScreenTop"),
                width=_safe_int(element, "Width"),
                height=_safe_int(element, "Height"),
                subtype=(str(_safe(element, "SubType") or "").strip()
                         if _safe(element, "Type") == "GuiShell" else ""),
                names_a_field=_label_role(element),
                left_label=_left_label_id(element),
            )
            for element in _walk(window)
            for eid in [_relative_id(_safe(element, "Id"))]
            if eid
        ]

    def _screen_info(self):
        """Programme, transaction et numéro de dynpro de l'écran actif, lus sur
        ``session.Info``. Une session illisible lève
        :class:`ScreenUnreadableError` ; une info partiellement absente rend des
        champs vides."""
        try:
            info = self.session.Info
        except (AttributeError, com_error) as exc:
            raise ScreenUnreadableError(
                "La session SAP GUI est illisible (Info) : %s"
                % describe_com_failure(exc)) from exc
        return {
            "program": str(_safe(info, "Program")),
            "transaction": str(_safe(info, "Transaction")),
            "screen_number": str(_safe(info, "ScreenNumber")),
        }

    def _screen_header(self):
        """Ligne d'identité de l'écran actif (``# screen P/T/N``), partagée
        par la signature, la carte numérotée et le contrôle de fraîcheur des
        références. Une session illisible lève :class:`ScreenUnreadableError`
        (jamais ``# screen ?`` en succès) ; une info partiellement absente
        rend des champs vides."""
        screen = self._screen_info()
        return "# screen %(program)s/%(transaction)s/%(screen_number)s" % screen

    def get_current_screen(self):
        """Dit quel écran SAP est affiché, par son programme, sa transaction et son numéro.

        Ces trois noms techniques sont les mêmes dans toutes les langues de connexion, alors que le
        titre de la fenêtre est traduit. C'est la bonne façon de reconnaître un écran dans un test.
        Pour attendre un écran et faire échouer le test s'il n'arrive pas, prendre `Current Screen
        Should Be` ; pour voir ce qu'il contient, `Get Screen Signature`.

        Rend un dictionnaire de textes :
        - ``program`` : le programme ABAP qui affiche l'écran, ``SAPLSETB`` par exemple ;
        - ``transaction`` : le code de la transaction, ``SE16`` ;
        - ``screen_number`` : le numéro de l'écran dans ce programme, ``230``.

        Quand une fenêtre est ouverte par-dessus l'écran principal, c'est elle que décrit la
        réponse. Le keyword lit l'écran à l'instant même : après un geste, attendre d'abord avec
        `Wait Until Busy Done`. Échoue quand aucune session n'est ouverte ou qu'elle ne répond plus.

        Exemple :
        | ${screen}=    `Get Current Screen`
        | Should Be Equal    ${screen}[program]    SAPLSETB
        | Should Be Equal    ${screen}[screen_number]    230
        """
        # découper en texte la première ligne de la signature casse sur un programme d'espace de
        # noms (``/IWFND/...`` porte des barres obliques).
        return self._screen_info()

    def get_screen_signature(self, mode: Literal["full", "diff", "semantic"] = "full", include_geometry: bool = False,
                             pair_renames: bool = False):
        """Liste les éléments de l'écran SAP affiché, avec l'identifiant, le type et le texte de
        chacun.

        C'est par lui qu'on trouve l'identifiant d'un champ ou d'un bouton : amener SAP sur l'écran
        voulu, au besoin à la main avec `Attach To Open Session`, passer le résultat à ``Log``,
        chercher dans le journal le texte qu'on lit à l'écran, et recopier l'identifiant de sa ligne
        dans `Click Element` ou `Input Text`. La vue sert aussi à comprendre pourquoi un élément
        reste introuvable.

        Arguments :
        - ``mode`` : ``full``, par défaut, donne tout. ``semantic`` ne garde que les champs
          modifiables, les boutons et les onglets, avec le libellé à donner aux keywords ``By
          Label`` (``?`` s'il n'y en a pas de sûr). ``diff`` donne ce qui a changé dans cette
          session depuis l'appel précédent.
        - ``include_geometry`` : ``True`` ajoute la position et la taille, ``@gauche,haut LxH``, en
          pixels.
        - ``pair_renames`` : avec ``diff``, ``True`` réunit sur une ligne ``~ ancien -> nouveau`` un
          élément dont seul l'identifiant a changé.

        Rend un texte. La première ligne nomme l'écran : ``# screen SAPLSETB/SE16/230``, soit
        programme, transaction et numéro. Puis une ligne par élément, colonnes séparées par des
        tabulations. Une étoile signale un champ qu'on peut remplir ; un champ protégé n'en a pas.
        En ``diff``, ``-`` marque ce qui a disparu et ``+`` ce qui est arrivé.

        Une grille ou un arbre tient sur une ligne : `Read Grid` et `Read Tree Nodes` lisent leur
        contenu. Seule la fenêtre active est décrite ; un dialogue ouvert cache donc l'écran
        principal. Échoue quand la session ne répond pas.

        Exemple :
        | ${screen}=    `Get Screen Signature`
        | Should Contain    ${screen}    SAPLSETB/SE16/230
        | Should Contain    ${screen}    wnd[0]/usr/ctxtDATABROWSE-TABLENAME
        """
        # le format par défaut à trois colonnes est un contrat, le filtrage du plugin rf-mcp le lit
        # ; la vue ``semantic`` n'entre pas dans la mémoire de ``diff``.
        header = self._screen_header()

        mode_normalized = str(mode).strip().lower()
        elements = self._screen_elements()
        if mode_normalized == "semantic":
            from sapfx_common.semantic import screen_affordances
            return "\n".join([header] + screen_affordances(elements))

        with_geometry = str(include_geometry).strip().lower() in _TRUTHY
        lines = [header]
        for element in elements:
            mark = "* " if element.type in _EDITABLE_TYPES and element.changeable else "  "
            line = "%s%s\t%s\t%s" % (mark, element.id, element.display_type,
                                     (element.text or "").strip())
            if with_geometry and element.left is not None and element.top is not None:
                line += "\t@%d,%d %sx%s" % (
                    element.left, element.top,
                    element.width if element.width is not None else "?",
                    element.height if element.height is not None else "?")
            lines.append(line)
        signature = "\n".join(lines)

        previous = getattr(self, "_last_screen_signature", None)
        self._last_screen_signature = signature
        if mode_normalized == "diff":
            return diff_perception(
                previous, signature,
                pair_renames=str(pair_renames).strip().lower() in _TRUTHY)
        return signature

    # -- carte numérotée + action par référence (@N) ---------------------------
    # Boucle perception -> action resserrée pour un agent, dans l'esprit du
    # ``map`` / ``@e1`` de Vibium : la carte numérote les cibles actionnables,
    # l'agent agit ensuite par le numéro, plus court et moins sujet aux
    # erreurs de recopie qu'un id SAP complet. Les références sont éphémères
    # (dernière perception de l'instance) et re-vérifiées avant chaque action.

    def get_open_windows(self):
        """Liste les fenêtres ouvertes dans la session SAP, de l'écran principal à celle du dessus.

        Une fenêtre modale est ouverte par-dessus l'écran principal, qu'elle bloque : tant qu'elle
        est là, le reste du test agit dans le vide. À prendre quand une étape échoue sans raison
        visible, pour voir ce qui recouvre l'écran. Pour en faire une vérification, `Modal Window
        Should Be Open` et `Modal Window Should Not Be Open` attendent et font échouer le test.

        Rend une liste de dictionnaires, l'écran principal d'abord :
        - ``id`` : l'identifiant de la fenêtre, ``wnd[0]`` pour l'écran principal, ``wnd[1]`` pour
          la première ouverte par-dessus ;
        - ``type`` : ``GuiMainWindow`` ou ``GuiModalWindow`` ;
        - ``title`` : son titre, dans la langue de connexion ;
        - ``modal`` : vrai pour une fenêtre modale ;
        - ``error`` : vide, ou la raison pour laquelle la fenêtre n'a pas pu être lue. Elle figure
          quand même dans la liste, avec ce qu'on en sait.

        Pour la refermer, `Dismiss Modal Window` ; pour voir ses boutons, `Get Modal Buttons`.
        Échoue quand la session ne répond pas, plutôt que de rendre une liste vide.

        Exemple :
        | ${windows}=    `Get Open Windows`
        | Should Be Equal    ${windows}[0][id]    wnd[0]
        | Should Not Be True    ${windows}[0][modal]
        """
        # une transaction peut être rapportée active alors qu'une fenêtre d'erreur reste ouverte et
        # neutralise le champ de commande ; l'état applicatif rf-mcp appelle ce keyword pour
        # ``modal_open``.
        windows = []
        children, count = self._session_windows()
        for rank in range(count):
            window = self._window_entry(children, rank)
            if window["error"]:
                # partie pendant la lecture, elle n'est plus ouverte ; sinon elle est relue une
                # fois, puis montrée telle quelle : la taire cachait ce qui bloque l'écran
                children, now_open = self._session_windows()
                if rank >= now_open:
                    break
                window = self._window_entry(children, rank)
            windows.append(window)
        return windows

    def _session_windows(self):
        """La collection des fenêtres de la session et leur nombre."""
        try:
            children = self.session.Children
            return children, children.Count
        except (AttributeError, com_error) as exc:
            raise ScreenUnreadableError(
                "La session SAP GUI est illisible (Children) : %s"
                % describe_com_failure(exc)) from exc

    @staticmethod
    def _window_entry(children, rank):
        """Ce qui se lit de la fenêtre de rang ``rank`` ; le rang seul dit déjà son
        id et qu'elle recouvre l'écran principal."""
        entry = {"id": "wnd[%d]" % rank, "type": "", "title": "", "modal": rank > 0, "error": ""}
        try:
            window = children.ElementAt(rank)
            entry["id"] = _relative_id(window.Id) or entry["id"]
            entry["type"] = str(window.Type or "")
            entry["modal"] = entry["type"] == "GuiModalWindow"
            entry["title"] = (window.Text or "").strip()
        except (AttributeError, com_error) as exc:
            entry["error"] = describe_com_failure(exc)
        return entry
