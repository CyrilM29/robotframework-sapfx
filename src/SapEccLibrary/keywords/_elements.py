"""Mixin éléments : présence, type, valeur et focus d'un élément d'écran.

Une partie de ce module dérive de robotframework-sapguilibrary 1.2.1
(Copyright Frank van der Kuur, Apache License 2.0, voir NOTICE), absorbée et
réécrite pour SAPFX le 2026-10-06 : `Get Element Type`, `Element Should Be
Present`, `Get Value`, `Set Focus`, `Get Element Location`, `Get Window
Title` et `Maximize Window` gardent leur nom et leur signature (promesse de
compatibilité, ``tests/unit/test_upstream_compatibility.py``). Ce qui a
changé, et pourquoi :

* une absence nomme l'écran RÉEL (`# screen ...`), parce qu'un id manquant
  ne distingue pas un localisateur périmé d'un écran qui n'est pas celui
  qu'on croit ;
* `Get Value` ne prend plus le focus : une lecture ne modifie rien. Elle
  refuse le ProgID d'un shell, valeur plausible qui n'a rien lu ;
* un type d'élément non pris en charge lève ``ValueError`` (erreur
  d'usage) au lieu d'un ``Warning``.

`Element Is Changeable` et ses deux assertions vivent ici aussi : ce sont
des lectures d'état d'un élément, au même titre que sa valeur.
"""
from typing import TYPE_CHECKING, Any

from pythoncom import com_error

from sapfx_common.com_safety import raise_if_session_is_lost
from sapfx_common.gui_element_id import GuiElementIdInput
from sapfx_common.tree_nodes import is_progid

# Le keyword qui sait lire un shell, nommé quand `Get Value` refuse son ProgID.
_SHELL_READERS = {
    "GridView": "Lire la grille avec Read Grid / Get Cell Value.",
    "Tree": "Lire l'arbre avec Read Tree Nodes / Get Selected Tree Node.",
    "Calendar": "Choisir une date avec Pick Calendar Date.",
    "AbapEditor": "Le source d'un éditeur ABAP est hors de l'API Scripting : "
                  "aucune lecture possible (Click Element At Offset pour agir).",
    "HTMLViewer": "Le contenu d'un HTMLViewer est hors de l'API Scripting.",
    "Picture": "Une image n'a pas de valeur lisible.",
    "Toolbar": "Lister les boutons avec List Grid Toolbar Buttons sur la grille "
               "porteuse, ou Get Screen Signature.",
}
_SHELL_READERS_DEFAULT = ("Percevoir le contrôle avec Get Screen Signature "
                          "(colonne type GuiShell/<SubType>).")

# Types dont la valeur est le texte affiché.
_TEXT_TYPES = ("GuiTextField", "GuiCTextField", "GuiLabel", "GuiTitlebar",
               "GuiStatusbar", "GuiStatusPane", "GuiButton", "GuiTab", "GuiShell")


class ElementKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Lectures d'élément ; seuls
    `Set Focus` et `Maximize Window` agissent sur l'écran."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        def _explicit_pause(self, *args: Any, **kwargs: Any) -> Any: ...
        session: Any
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...

    def get_element_type(self, element_id: GuiElementIdInput):
        """Donne le type SAP d'un élément de l'écran : champ, bouton, onglet, grille...

        Sert à savoir à quoi on a affaire avant de choisir un keyword : une case se coche avec
        `Select Checkbox`, une liste déroulante se règle avec `Select Combo Box Entry By Key`. `Get
        Screen Signature` donne le type de tous les éléments de l'écran d'un coup.

        Arguments :
        - ``element_id`` : l'identifiant de l'élément (voir `Trouver l'identifiant d'un élément`).

        Rend un nom de type, ``GuiButton``, ``GuiCheckBox`` ou ``GuiCTextField`` (un champ qui a une
        aide F4) par exemple. Échoue quand l'élément est absent, en nommant l'écran réellement
        affiché : le test est peut-être resté sur l'écran d'avant. Une session SAP qui ne répond
        plus est annoncée comme telle, jamais comme un élément absent.

        Exemple :
        | ${type}=    `Get Element Type`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME
        | Should Be Equal    ${type}    GuiCTextField
        """
        try:
            return self.session.findById(element_id).type
        except (AttributeError, com_error) as exc:
            self._fail_when_the_session_is_lost(element_id, exc)
            self.take_screenshot()
            raise ValueError(self._absence_message(
                "Cannot find element with id '%s'" % element_id)) from None

    def element_should_be_present(self, element_id: GuiElementIdInput, message=None):
        """Vérifie qu'un élément est à l'écran.

        L'écran est lu une seule fois, sans attendre. Quand l'élément apparaît après une réponse de
        SAP, prendre `Wait Until Element Present`. Pour poser la question sans faire échouer le
        test, `Element Is Present` répond par vrai ou faux ; pour vérifier le contraire, prendre
        `Element Should Not Be Present`.

        Arguments :
        - ``element_id`` : l'identifiant de l'élément (voir `Trouver l'identifiant d'un élément`).
        - ``message`` : le texte de l'échec, à la place du texte habituel.

        L'échec habituel nomme l'écran affiché : programme, transaction et numéro. C'est la première
        chose à regarder, car un élément manque souvent parce que SAP est resté sur un autre écran.
        Un ``message`` personnel remplace aussi cette information. Une session SAP qui ne répond
        plus est annoncée comme telle, même avec un ``message``.

        Exemple :
        | `Element Should Be Present`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME
        """
        try:
            self.session.findById(element_id)
        except (AttributeError, com_error) as exc:
            self._fail_when_the_session_is_lost(element_id, exc)
            self.take_screenshot()
            if message is not None:
                raise ValueError(message) from None
            raise ValueError(self._absence_message(
                "Cannot find Element '%s'." % element_id)) from None

    def _fail_when_the_session_is_lost(self, element_id, exc):
        """Une session fermée lève la même ``com_error`` qu'un élément absent, au code près : la
        dire introuvable envoyait chercher un identifiant faux. Une ``AttributeError`` qui n'est
        pas celle d'un proxy mort est une erreur de programmation, relevée telle quelle."""
        raise_if_session_is_lost(exc, "rien ne dit si l'élément '%s' est à l'écran" % element_id)
        if isinstance(exc, AttributeError):
            raise exc

    def get_value(self, element_id: GuiElementIdInput):
        """Lit la valeur d'un élément de l'écran.

        Quand on ne connaît que le libellé d'un champ, prendre `Read Field By Label`. Pour vérifier
        la valeur en une ligne, `Element Value Should Be`.

        Arguments :
        - ``element_id`` : l'identifiant de l'élément (voir `Trouver l'identifiant d'un élément`).

        Rend un texte, qui dépend de l'élément :
        - un champ, un libellé, un bouton, un onglet, un titre de fenêtre, la barre de statut : le
          texte affiché ;
        - une case ou un bouton radio : ``checked`` ou ``unchecked`` ;
        - une liste déroulante : le libellé de l'entrée choisie. `Get Combo Box Key` donne sa clé,
          qui ne change pas avec la langue.

        Une date et un nombre arrivent au format de l'utilisateur SAP. `Read Date Field` et `Read
        Time Field` les rendent dans un format fixe.

        Échoue sur une grille, un arbre ou un calendrier, en nommant le keyword qui sait les lire
        (`Read Grid`, `Read Tree Nodes`...), et sur un champ de mot de passe.

        Exemple :
        | `Input Text`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    T000
        | ${table}=    `Get Value`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME
        | Should Be Equal    ${table}    T000
        """
        element_type = self.get_element_type(element_id)
        element = self.session.findById(element_id)
        if element_type in ("GuiCheckBox", "GuiRadioButton"):
            return "checked" if element.selected else "unchecked"
        if element_type == "GuiComboBox":
            return str(element.text or "").strip()
        if element_type not in _TEXT_TYPES:
            self.take_screenshot()
            raise ValueError("Cannot get value for element type '%s'" % element_type)
        value = element.text
        if element_type == "GuiShell" and isinstance(value, str) and is_progid(value):
            subtype = self._shell_subtype(element_id)
            raise ValueError(
                "Get Value sur '%s' rendrait le ProgID '%s' du contrôle, pas une "
                "donnée d'écran (GuiShell%s). %s"
                % (element_id, value.strip(), "/%s" % subtype if subtype else "",
                   _SHELL_READERS.get(subtype, _SHELL_READERS_DEFAULT)))
        return value

    def _shell_subtype(self, element_id):
        """Sous-type d'un shell (``Tree``, ``GridView``...), ou ``""``."""
        try:
            return str(self.session.findById(element_id).SubType or "").strip()
        except (AttributeError, com_error):
            return ""

    def set_focus(self, element_id: GuiElementIdInput):
        """Place le curseur dans un élément de l'écran.

        SAP applique certaines touches au champ où se trouve le curseur : F4 ouvre l'aide de ce
        champ, F2 choisit la ligne d'une liste. Placer le curseur, puis appeler `Send Vkey`. Aucun
        autre keyword ne demande de le faire d'abord : `Input Text` et `Get Value` atteignent leur
        champ tout seuls.

        Arguments :
        - ``element_id`` : l'identifiant de l'élément (voir `Trouver l'identifiant d'un élément`).

        Échoue quand l'élément est absent, en nommant l'écran affiché. Sur une zone de la barre de
        statut, qui ne reçoit pas le curseur, le keyword ne fait rien.

        Exemple :
        | `Set Focus`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME
        | ${type}=    `Get Element Type`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME
        | Should Be Equal    ${type}    GuiCTextField
        """
        if self.get_element_type(element_id) != "GuiStatusPane":
            self.session.findById(element_id).setFocus()
        self._explicit_pause()

    def get_element_location(self, element_id: GuiElementIdInput):
        """Donne la position d'un élément sur l'écran du poste, en pixels.

        Rarement utile dans un test : les keywords de cette bibliothèque atteignent un élément par
        son identifiant, où qu'il soit. `Get Element Screen Region` donne aussi la largeur et la
        hauteur, et sert mieux dans une suite neuve.

        Arguments :
        - ``element_id`` : l'identifiant de l'élément (voir `Trouver l'identifiant d'un élément`).

        Rend deux nombres : la distance depuis le bord gauche de l'écran, puis depuis le haut. Ils
        se reçoivent dans deux variables. La position change dès que la fenêtre bouge. Échoue quand
        l'élément est absent.

        Exemple :
        | ${left}    ${top}=    `Get Element Location`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME
        | Should Be True    ${left} > 0 and ${top} > 0
        """
        self.element_should_be_present(element_id)
        element = self.session.findById(element_id)
        return element.screenLeft, element.screenTop

    def get_window_title(self, locator):
        """Lit le titre d'une fenêtre SAP.

        Le titre est traduit : il convient à un journal, mal à une vérification. Pour vérifier où
        l'on se trouve, prendre `Current Screen Should Be` ou `Get Current Transaction`.

        Arguments :
        - ``locator`` : la fenêtre : ``wnd[0]`` pour la principale, ``wnd[1]`` pour la première
          fenêtre ouverte par-dessus.

        Rend le titre, un texte. Échoue quand cette fenêtre n'est pas ouverte. `Get Open Windows`
        liste celles qui le sont, avec leur titre.

        Exemple :
        | `Open System Status`
        | ${title}=    `Get Window Title`    wnd[1]
        | Should Not Be Empty    ${title}
        | `Dismiss Modal Window`
        """
        try:
            return self.session.findById(locator).text
        except (AttributeError, com_error) as exc:
            self._fail_when_the_session_is_lost(locator, exc)
            self.take_screenshot()
            raise ValueError("Cannot find window with locator '%s'" % locator) from None

    def maximize_window(self, window: int = 0):
        """Agrandit une fenêtre SAP à la taille de l'écran.

        À appeler une fois au début de la suite : une grande fenêtre affiche plus de lignes d'une
        grille ou d'une table, et les captures d'écran montrent l'écran entier.

        Arguments :
        - ``window`` : le numéro de la fenêtre, ``0`` pour la principale (par défaut).

        Échoue quand cette fenêtre n'est pas ouverte.

        Exemple :
        | `Maximize Window`
        | `Element Should Be Present`    wnd[0]/usr
        """
        try:
            self.session.findById("wnd[%s]" % window).maximize()
        except (AttributeError, com_error) as exc:
            self._fail_when_the_session_is_lost("wnd[%s]" % window, exc)
            self.take_screenshot()
            raise ValueError("Cannot maximize window wnd[%s], is the window actually "
                             "open?" % window) from None
        self._explicit_pause()

    def element_is_changeable(self, element_id: GuiElementIdInput):
        """Dit si un champ peut être modifié, sans faire échouer le test.

        Sert à savoir si une transaction est en affichage ou en modification. Le titre de la fenêtre
        le dit aussi, mais il est traduit. Et la touche qui passe d'un mode à l'autre inverse le
        mode en cours : pressée sans regarder, elle peut ramener en affichage. Lire donc un champ de
        l'écran, puis décider. Pour une vérification, prendre `Element Should Be Changeable` ou
        `Element Should Not Be Changeable`.

        Arguments :
        - ``element_id`` : l'identifiant du champ (voir `Trouver l'identifiant d'un élément`).

        Rend ``True`` ou ``False``. Sur un bouton, ``True`` veut dire qu'il est actif. Échoue quand
        l'élément est absent, en nommant l'écran affiché, et quand SAP ne donne pas l'information
        pour ce type d'élément.

        Exemple :
        | ${editable}=    `Element Is Changeable`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME
        | Should Be True    ${editable}
        """
        # une propriété illisible n'est jamais lue comme « non modifiable ». Le mode ne se devine
        # pas : BP rouvre le dernier partenaire dans son dernier mode, et F6 est une bascule.
        self.element_should_be_present(element_id)
        element = self.session.findById(element_id)
        try:
            changeable = element.Changeable
        except Exception as exc:   # noqa: BLE001 : re-levé en nommant l'élément
            raise AssertionError(
                "La modifiabilité de '%s' (%s) est illisible : %s. Rien ne peut "
                "en être conclu, ni affichage ni modification."
                % (element_id, getattr(element, "Type", "type inconnu"), exc)) from exc
        return bool(changeable)

    def element_should_be_changeable(self, element_id: GuiElementIdInput, message=None):
        """Vérifie qu'un champ peut être modifié.

        À placer avant une saisie, pour échouer tout de suite avec la vraie cause : l'écran est en
        affichage, ou le champ est protégé. Sur un bouton, vérifie qu'il est actif. Pour choisir
        quoi faire selon la réponse, prendre `Element Is Changeable`.

        Arguments :
        - ``element_id`` : l'identifiant du champ (voir `Trouver l'identifiant d'un élément`).
        - ``message`` : le texte de l'échec, à la place du texte habituel.

        Échoue aussi quand l'élément est absent, en nommant l'écran affiché. Le remède est souvent
        de passer la transaction en modification avant de saisir.

        Exemple :
        | `Element Should Be Changeable`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME
        """
        if not self.element_is_changeable(element_id):
            self.take_screenshot()
            raise AssertionError(message or (
                "L'élément '%s' n'est pas modifiable (Changeable=False) : écran en "
                "affichage, ou champ protégé.\n%s"
                % (element_id, self._absence_message("").strip())))

    def element_should_not_be_changeable(self, element_id: GuiElementIdInput, message=None):
        """Vérifie qu'un champ est protégé contre la saisie.

        Sert à prouver qu'une transaction s'est ouverte en affichage, ou qu'un champ est verrouillé
        pour cet utilisateur. Sur un bouton, vérifie qu'il est inactif. Le contraire se vérifie avec
        `Element Should Be Changeable`.

        Arguments :
        - ``element_id`` : l'identifiant du champ (voir `Trouver l'identifiant d'un élément`).
        - ``message`` : le texte de l'échec, à la place du texte habituel.

        Échoue quand le champ peut être modifié. Échoue aussi quand il est absent : un champ que
        l'écran ne montre pas n'est pas un champ protégé.

        Exemple :
        | `Open System Status`
        | `Element Should Not Be Changeable`    wnd[1]/usr/txtSYST-MANDT
        | `Dismiss Modal Window`
        """
        if self.element_is_changeable(element_id):
            self.take_screenshot()
            raise AssertionError(message or (
                "L'élément '%s' est modifiable (Changeable=True) alors qu'il ne "
                "devait pas l'être : l'écran est en modification ou en création.\n%s"
                % (element_id, self._absence_message("").strip())))

    def _absence_message(self, message):
        """Suffixe un message d'élément absent par l'IDENTITÉ de l'écran actif.

        « Cannot find element with id 'wnd[0]/tbar[1]/btn[31]' » ne
        distingue pas les trois causes possibles : localisateur périmé,
        élément pas encore matérialisé, ou écran qui n'est pas celui
        qu'on croit. La troisième est la plus fréquente en ECC (une
        transaction qui refuse une saisie reste sur l'écran précédent) et
        c'est la seule que l'id seul ne peut pas révéler. Une ligne
        ``# screen <Programme>/<Transaction>/<Numéro>`` tranche
        immédiatement, pour un humain comme pour un agent.

        Mesuré le 2026-08-17 : le même `Click Element` avait réussi
        vingt étapes plus tôt dans la session, puis échoué sur la table
        suivante ; sans l'écran, le diagnostic généré a conclu à un
        problème de synchronisation et a été rejeté par le juge.

        Best-effort : le calcul ne masque jamais l'erreur d'origine, et le
        mixin de perception peut être absent (usage isolé en tests
        unitaires).
        """
        header = getattr(self, "_screen_header", None)
        if header is None:
            return message
        try:
            return "%s\n%s" % (message, header())
        except Exception:                       # noqa: BLE001 (best-effort)
            return message
