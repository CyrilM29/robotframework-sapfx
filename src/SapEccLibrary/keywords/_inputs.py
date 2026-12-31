"""Mixin saisies : clic, texte, mot de passe, cases, boutons radio, touches.

Une partie de ce module dérive de robotframework-sapguilibrary 1.2.1
(Copyright Frank van der Kuur, Apache License 2.0, voir NOTICE), absorbée et
réécrite pour SAPFX le 2026-10-06 : `Click Element`, `Input Text`, `Input
Password`, `Select Checkbox`, `Unselect Checkbox`, `Select Radio Button` et
`Send Vkey` gardent leur nom et leur signature
(``tests/unit/test_upstream_compatibility.py``). Ce qui a changé :

* une écriture est RELUE (texte, case, radio) et l'écart échoue en nommant
  la valeur obtenue : l'amont écrivait sans relire, donc une saisie tronquée
  par la longueur du champ ou une case protégée passaient pour faites ;
* aucun mot de passe n'est journalisé, ni par `Input Password` ni par `Input
  Text` sur un champ masqué (l'amont écrivait la valeur en clair au niveau
  INFO), et les deux acceptent le type ``Secret`` de Robot Framework 7.4 ;
* un ``GuiShell`` n'est accepté que s'il porte vraiment du texte (sous-type
  ``TextEdit``) : sur un arbre ou une grille, l'affectation de ``.text`` ne
  faisait rien d'utile ;
* `Send Vkey` résout ses combinaisons par ``sapfx_common.vkeys`` (même
  table), et une combinaison inconnue propose les plus proches.

Aucune attente ``Busy`` n'est ajoutée à `Click Element` ni à `Send Vkey` :
la synchronisation reste à l'appelant (`Wait Until Busy Done`), c'est le
contrat connu de ces deux keywords.
"""
from typing import TYPE_CHECKING, Any

from pythoncom import com_error
from robot.api import logger
from robot.api.types import Secret

from sapfx_common.com_safety import raise_if_session_is_lost
from sapfx_common.secrets import reveal_secret
from sapfx_common.vkeys import VirtualKey, resolve_vkey, vkey_name

from ._write_gate import check_save_gesture
from sapfx_common.gui_element_id import GuiElementIdInput

_TEXT_FIELDS = ("GuiTextField", "GuiCTextField", "GuiPasswordField", "GuiOkCodeField")
_TEXT_SHELL_SUBTYPES = ("TextEdit",)


class InputKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Chaque keyword agit sur l'écran ;
    les écritures sont relues avant de rendre la main."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), déclaré pour mypy seulement :
        # `Input Password` est annoté (type Secret), `Send Vkey` aussi (type
        # VirtualKey), donc leurs corps sont vérifiés.
        session: Any
        def _explicit_pause(self) -> None: ...
        def take_screenshot(self, screenshot_name: str = ...) -> Any: ...
        def get_element_type(self, *args: Any, **kwargs: Any) -> Any: ...

    def click_element(self, element_id: GuiElementIdInput):
        """Clique un bouton, un onglet ou une entrée de menu, désigné par son identifiant.

        Quand on ne connaît que le texte du bouton, prendre `Click Button By Label`. Pour les autres
        éléments, chaque geste a son keyword : `Select Checkbox`, `Select Radio Button`, `Select
        Combo Box Entry By Key`, `Double Click Grid Cell`.

        Arguments :
        - ``element_id`` : l'identifiant du bouton, de l'onglet ou de l'entrée de menu (voir
          `Trouver l'identifiant d'un élément`).

        Le keyword n'attend pas la réponse de SAP : appeler `Wait Until Busy Done` ensuite. Échoue
        quand l'élément est absent, en nommant l'écran affiché, et quand il est d'un autre type.
        Pour un bouton qui tarde à apparaître, `Click Element With Retry` fait plusieurs essais.

        Exemple :
        | `Input Text`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    T000
        | `Click Element`    wnd[0]/tbar[0]/btn[0]
        | `Wait Until Busy Done`
        | `Element Should Be Present`    wnd[0]/usr/txtMAX_SEL
        """
        element_type = self.get_element_type(element_id)
        element = self.session.findById(element_id)
        if element_type in ("GuiTab", "GuiMenu"):
            element.select()
        elif element_type == "GuiButton":
            check_save_gesture(self, element_id=element_id)
            element.press()
        else:
            self.take_screenshot()
            raise ValueError(
                "You cannot use 'click_element' on element type '%s', maybe use "
                "'select checkbox' instead?" % element_type)
        self._explicit_pause()

    def input_text(self, element_id: GuiElementIdInput, text):
        """Saisit un texte dans un champ, désigné par son identifiant, et vérifie que le champ l'a
        gardé.

        Le texte remplace le contenu du champ. Convient aussi au champ de commande (en haut à
        gauche, où l'on tape le code d'une transaction) et à la zone de texte libre d'un éditeur.
        Quand on ne connaît que le libellé, prendre `Fill Field By Label`. Une date et un nombre se
        saisissent au format de l'utilisateur SAP : `Input Date` et `Input Number` font la
        conversion.

        Arguments :
        - ``element_id`` : l'identifiant du champ (voir `Trouver l'identifiant d'un élément`).
        - ``text`` : le texte à saisir. Il est écrit dans le journal, sauf quand c'est un ``Secret``
          ou que le champ est un champ de mot de passe ; dans ces deux cas, il n'est pas relu non
          plus.

        Échoue quand le champ contient autre chose après la saisie, en donnant la valeur obtenue. La
        cause est en général un texte trop long, coupé par SAP, ou un champ protégé. Le texte n'est
        envoyé au serveur qu'avec la touche Entrée ou un bouton : `Send Vkey` avec ``Enter``.

        Exemple :
        | `Input Text`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    T000
        | ${table}=    `Get Value`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME
        | Should Be Equal    ${table}    T000
        """
        element_type = self._writable_text_type(element_id, "input text")
        secret = isinstance(text, Secret) or element_type == "GuiPasswordField"
        value = reveal_secret(text)
        self.session.findById(element_id).text = value
        if secret:
            logger.info("Typing hidden text into field '%s'." % element_id)
        else:
            logger.info("Typing text '%s' into text field '%s'." % (value, element_id))
            self._text_should_have_been_written(element_id, value)
        self._explicit_pause()

    def input_password(self, element_id: GuiElementIdInput, password: str | Secret):
        """Saisit un mot de passe dans un champ, sans l'écrire dans le journal.

        Pour se connecter à SAP, `Log In To Sap` remplit tout l'écran de connexion et vérifie que la
        connexion a réussi. Ce keyword-ci sert aux autres écrans qui demandent un mot de passe, par
        exemple pour en changer.

        Arguments :
        - ``element_id`` : l'identifiant du champ (voir `Trouver l'identifiant d'un élément`).
        - ``password`` : le mot de passe, de préférence dans une variable de type ``Secret``, donnée
          sur la ligne de commande (``-v "SAP_PASSWORD: Secret:..."``). Robot Framework la masque
          alors dans tous ses journaux. Un texte ordinaire est accepté, mais Robot Framework
          l'affiche au niveau de journal ``TRACE``.

        Le champ n'est pas relu, car SAP ne rend pas un mot de passe : une saisie incomplète ne se
        voit pas ici. Échoue quand l'élément est absent ou n'est pas un champ de saisie.

        Exemple :
        | `Input Text`    wnd[0]/usr/txtRSYST-MANDT    001
        | `Input Text`    wnd[0]/usr/txtRSYST-BNAME    DEVELOPER
        | `Input Password`    wnd[0]/usr/pwdRSYST-BCODE    ${SAP_PASSWORD}
        | `Send Vkey`    0
        | ${transaction}=    `Get Current Transaction`
        | Should Be Equal    ${transaction}    SESSION_MANAGER
        """
        self._writable_text_type(element_id, "input password")
        self.session.findById(element_id).text = reveal_secret(password)
        logger.info("Typing password into text field '%s'." % element_id)
        self._explicit_pause()

    def select_checkbox(self, element_id: GuiElementIdInput):
        """Coche une case, désignée par son identifiant.

        Quand on ne connaît que le texte de la case, prendre `Select Checkbox By Label`. Une case
        déjà cochée reste telle quelle.

        Arguments :
        - ``element_id`` : l'identifiant de la case (voir `Trouver l'identifiant d'un élément`).

        Le keyword attend la réponse de SAP, puis vérifie que la case est cochée. Échoue quand
        l'élément n'est pas une case, quand la case est protégée, et quand elle a disparu après le
        geste parce que l'écran a changé.

        Exemple :
        | `Run Transaction`    SM37
        | `Select Checkbox`    wnd[0]/usr/chkBTCH2170-PRELIM
        | ${state}=    `Get Value`    wnd[0]/usr/chkBTCH2170-PRELIM
        | Should Be Equal    ${state}    checked
        """
        self._set_selected(element_id, "GuiCheckBox", "select checkbox", True)

    def unselect_checkbox(self, element_id: GuiElementIdInput):
        """Décoche une case, désignée par son identifiant.

        Quand on ne connaît que le texte de la case, prendre `Unselect Checkbox By Label`. Une case
        déjà décochée reste telle quelle.

        Arguments :
        - ``element_id`` : l'identifiant de la case (voir `Trouver l'identifiant d'un élément`).

        Le keyword attend la réponse de SAP, puis vérifie que la case est décochée. Échoue quand
        l'élément n'est pas une case, quand la case est protégée, et quand elle a disparu après le
        geste parce que l'écran a changé.

        Exemple :
        | `Run Transaction`    SM37
        | `Unselect Checkbox`    wnd[0]/usr/chkBTCH2170-ABORTED
        | ${state}=    `Get Value`    wnd[0]/usr/chkBTCH2170-ABORTED
        | Should Be Equal    ${state}    unchecked
        | `Select Checkbox`    wnd[0]/usr/chkBTCH2170-ABORTED
        """
        self._set_selected(element_id, "GuiCheckBox", "unselect checkbox", False)

    def select_radio_button(self, element_id: GuiElementIdInput):
        """Sélectionne un bouton radio, désigné par son identifiant.

        Un bouton radio est un choix parmi plusieurs : en sélectionner un désélectionne les autres
        du groupe. Quand on ne connaît que son texte, prendre `Select Radio Button By Label`.

        Arguments :
        - ``element_id`` : l'identifiant du bouton radio (voir `Trouver l'identifiant d'un
          élément`).

        Le keyword attend la réponse de SAP, puis vérifie que le bouton est sélectionné. Échoue
        quand l'élément n'est pas un bouton radio, quand il est protégé, et quand il a disparu après
        le geste parce que l'écran a changé.

        Exemple :
        | `Run Transaction`    SE38
        | `Select Radio Button`    wnd[0]/usr/radRS38M-FUNC_HEAD
        | ${state}=    `Get Value`    wnd[0]/usr/radRS38M-FUNC_HEAD
        | Should Be Equal    ${state}    checked
        """
        self._set_selected(element_id, "GuiRadioButton", "select radio button", True)

    def send_vkey(self, vkey_id: VirtualKey, window: int = 0) -> None:
        """Envoie une touche du clavier à une fenêtre SAP : Entrée, F3, F8, Ctrl+S...

        La touche va à la fenêtre, pas à un champ : pour saisir un texte, prendre `Input Text`. Pour
        une touche qui agit sur un champ précis, F4 par exemple, placer d'abord le curseur avec `Set
        Focus`.

        Arguments :
        - ``vkey_id`` : la touche, écrite comme une combinaison (``Enter``, ``Esc``, ``F8``,
          ``Ctrl+S``, ``Shift+F3``) ou par son numéro SAP : ``0`` pour Entrée, ``3`` pour F3
          (retour), ``4`` pour F4, ``8`` pour F8 (exécuter), ``11`` pour Ctrl+S (enregistrer),
          ``12`` pour F12 (annuler). Majuscules et espaces n'ont pas d'importance.
        - ``window`` : le numéro de la fenêtre, ``0`` pour la principale (par défaut), ``1`` pour
          une fenêtre modale ouverte par-dessus.

        Le keyword n'attend pas la réponse de SAP : appeler `Wait Until Busy Done` ensuite.

        Échoue quand la combinaison est inconnue, en proposant les plus proches, quand la fenêtre
        n'est pas ouverte, et quand l'écran refuse la touche parce que sa fonction n'y est pas
        active. L'échec nomme alors l'écran affiché.

        Exemple :
        | `Input Text`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    SCARR
        | `Send Vkey`    Enter
        | `Wait Until Busy Done`
        | `Send Vkey`    F8
        | `Wait Until Busy Done`
        | `Element Should Be Present`    wnd[0]/usr/cntlGRID1/shellcont/shell
        """
        number = resolve_vkey(vkey_id)
        check_save_gesture(self, vkey=number, window=window)
        try:
            target = self.session.findById("wnd[%s]" % window)
        except (AttributeError, com_error) as exc:
            raise_if_session_is_lost(exc, "la touche n'est pas partie")
            self.take_screenshot()
            raise ValueError("Cannot send Vkey to given window, is window wnd[%s] "
                             "actually open?" % window) from None
        try:
            target.sendVKey(number)
        except (AttributeError, com_error) as exc:
            raise_if_session_is_lost(exc, "rien ne dit ce que SAP a fait de la touche")
            # La fenêtre existe : c'est l'ÉCRAN qui refuse la touche, la
            # fonction n'y étant pas active (mesuré le 2026-10-08 : Ctrl+S sur
            # l'écran initial de SE16, l'accueil ou SM37). L'ancien message
            # accusait une fenêtre fermée.
            self.take_screenshot()
            identity = getattr(self, "_screen_identity_or_none", lambda: None)()
            where = (" (écran %s/%s, transaction %s)" % identity) if identity else ""
            raise ValueError(
                "L'écran a refusé la touche virtuelle %s (%s) sur wnd[%s] : la "
                "fonction n'y est pas active%s." % (
                    number, vkey_name(number) or vkey_id, window, where)) from None
        self._explicit_pause()

    # -- relecture --------------------------------------------------------------

    def _writable_text_type(self, element_id, keyword_name):
        """Le type de ``element_id`` s'il accepte une saisie de texte, sinon
        ``ValueError`` (un shell qui n'est pas un éditeur de texte nomme son
        sous-type)."""
        element_type = self.get_element_type(element_id)
        if element_type in _TEXT_FIELDS:
            return element_type
        if element_type == "GuiShell":
            subtype = self._shell_subtype(element_id)
            if subtype in _TEXT_SHELL_SUBTYPES:
                return element_type
            self.take_screenshot()
            raise ValueError(
                "Cannot use keyword '%s' on GuiShell/%s '%s' : seul un éditeur de "
                "texte (TextEdit) reçoit une saisie." % (keyword_name, subtype or "?", element_id))
        self.take_screenshot()
        raise ValueError("Cannot use keyword '%s' for element type '%s'"
                         % (keyword_name, element_type))

    def _text_should_have_been_written(self, element_id, expected):
        """Relit ``element_id`` après une saisie ; un écart lève en nommant la
        valeur obtenue et, quand l'API la donne, la longueur maximale du
        champ. Les fins de ligne et les blancs de fin ne comptent pas (un
        éditeur normalise ses retours à la ligne)."""
        element = self.session.findById(element_id)
        actual = str(element.text or "")

        def normalized(text):
            return str(text).replace("\r\n", "\n").rstrip()

        if normalized(actual) == normalized(expected):
            return
        try:
            limit = " (longueur maximale du champ : %s)" % int(element.MaxLength)
        except (AttributeError, com_error, TypeError, ValueError):
            limit = ""
        self.take_screenshot()
        raise AssertionError(
            "Le champ '%s' porte '%s' après la saisie de '%s'%s : la valeur n'a pas "
            "été écrite telle quelle." % (element_id, actual, expected, limit))

    def _set_selected(self, element_id, expected_type, keyword_name, target):
        """Pose l'état ``selected`` d'une case ou d'un radio puis le RELIT sur
        l'élément ré-acquis (une case à code fonction peut reconstruire
        l'écran)."""
        element_type = self.get_element_type(element_id)
        if element_type != expected_type:
            self.take_screenshot()
            raise ValueError("Cannot use keyword '%s' for element type '%s'"
                             % (keyword_name, element_type))
        self.session.findById(element_id).selected = target
        self.wait_until_busy_done()
        try:
            reached = bool(self.session.findById(element_id).selected)
        except com_error:
            self.take_screenshot()
            raise AssertionError(
                "'%s' a disparu après '%s' : l'écran a changé, l'état atteint n'est "
                "plus vérifiable." % (element_id, keyword_name)) from None
        if reached != target:
            self.take_screenshot()
            raise AssertionError(
                "'%s' est resté %s après '%s' : élément protégé ou écran en affichage "
                "(voir Element Is Changeable)."
                % (element_id, "coché" if reached else "décoché", keyword_name))
        self._explicit_pause()
