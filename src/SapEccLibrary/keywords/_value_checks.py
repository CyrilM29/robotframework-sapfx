"""Mixin vérifications de valeur : `Element Value Should Be` et `Contain`.

Ces deux keywords dérivent de robotframework-sapguilibrary 1.2.1 (Copyright
Frank van der Kuur, Apache License 2.0, voir NOTICE), absorbée et réécrite
pour SAPFX le 2026-10-06, nom et signature inchangés
(``tests/unit/test_upstream_compatibility.py``). Le recorder bureau les
génère (Ctrl+Alt+A). Ce qui a changé :

* une vérification ne modifie rien : l'amont posait le focus sur l'élément
  avant de le lire ;
* les erreurs disent leur nature : ``AssertionError`` pour un écart (avec
  la valeur attendue ET la valeur lue, y compris pour une case),
  ``ValueError`` pour une erreur d'usage (type d'élément non pris en charge,
  état de case autre que ``checked`` / ``unchecked``), là où l'amont mêlait
  ``Warning``, ``ValueError`` et ``AssertionError``.
"""
from typing import TYPE_CHECKING, Any

from robot.api import logger

from sapfx_common.gui_element_id import GuiElementIdInput

_TEXT_TYPES = ("GuiTextField", "GuiCTextField", "GuiComboBox", "GuiTitlebar",
               "GuiButton", "GuiLabel", "GuiStatusPane", "GuiStatusbar", "GuiTab")
_TOGGLE_TYPES = ("GuiCheckBox", "GuiRadioButton")
_TOGGLE_STATES = ("checked", "unchecked")


class ValueCheckKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Lecture seule."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        def _explicit_pause(self, *args: Any, **kwargs: Any) -> Any: ...
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...

    def element_value_should_be(self, element_id: GuiElementIdInput, expected_value, message=None):
        """Vérifie que la valeur d'un élément est exactement celle qu'on attend.

        La valeur est lue une seule fois. Quand elle change après une réponse de SAP, prendre `Wait
        Until Element Value Is`. Pour ne vérifier qu'une partie du texte, prendre `Element Value
        Should Contain`.

        Arguments :
        - ``element_id`` : l'identifiant de l'élément (voir `Trouver l'identifiant d'un élément`).
        - ``expected_value`` : la valeur attendue, majuscules et espaces compris. Pour une case ou
          un bouton radio, ``checked`` ou ``unchecked``. Pour une liste déroulante, le libellé de
          l'entrée choisie.
        - ``message`` : le texte de l'échec, à la place du texte habituel.

        L'échec donne la valeur attendue et la valeur lue. Une date ou un nombre s'attend au format
        de l'utilisateur SAP : ``1.234,50`` chez l'un, ``1,234.50`` chez l'autre. `Read Date Field`
        lit une date sans dépendre de ce format. Une grille, un arbre et un champ de mot de passe ne
        se vérifient pas ainsi : le keyword échoue en donnant leur type.

        Exemple :
        | `Input Text`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    T000
        | `Element Value Should Be`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    T000
        """
        element_type, actual = self._checkable_value(
            element_id, "element value should be", _TEXT_TYPES + _TOGGLE_TYPES)
        expected = str(expected_value)
        if element_type in _TOGGLE_TYPES:
            expected = expected.lower()
            if expected not in _TOGGLE_STATES:
                raise ValueError(
                    "Incorrect value '%s' for element type '%s', provide checked or "
                    "unchecked" % (expected_value, element_type))
        if actual != expected:
            self.take_screenshot()
            raise AssertionError(message or (
                "Element value of '%s' should be '%s', but was '%s'"
                % (element_id, expected, actual)))
        self._explicit_pause()

    def element_value_should_contain(self, element_id: GuiElementIdInput, expected_value, message=None):
        """Vérifie qu'un texte attendu se trouve dans la valeur d'un élément.

        Pratique sur un texte long ou variable, un message ou un titre par exemple. Pour une valeur
        entière, `Element Value Should Be` vérifie davantage.

        Arguments :
        - ``element_id`` : l'identifiant d'un élément qui affiche du texte : champ, libellé, bouton,
          onglet, liste déroulante, titre, barre de statut (voir `Trouver l'identifiant d'un
          élément`).
        - ``expected_value`` : le texte à trouver, avec les mêmes majuscules.
        - ``message`` : le texte de l'échec, à la place du texte habituel.

        Échoue quand le texte n'y est pas, en donnant la valeur lue, et sur une case ou un bouton
        radio, qui n'ont pas de texte à chercher. Un texte attendu vide ne vérifie rien : le keyword
        passe, avec un avertissement dans le journal. Pour vérifier qu'une valeur est vide, prendre
        `Element Value Should Be` avec ``${EMPTY}``.

        Un message de la barre de statut est traduit. `Status Message Should Be` le reconnaît à son
        numéro, dans toutes les langues.

        Exemple :
        | `Input Text`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    SCARR
        | `Element Value Should Contain`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    CARR
        """
        _type, actual = self._checkable_value(
            element_id, "element value should contain", _TEXT_TYPES)
        if not str(expected_value):
            # le contrat repris de robotframework-sapguilibrary laisse passer ce cas : le dire
            logger.warn(
                "Element Value Should Contain n'a rien vérifié sur '%s' : le texte attendu est "
                "vide, et toute valeur contient un texte vide. Donner un texte, ou prendre Element "
                "Value Should Be pour vérifier que l'élément est vide." % element_id)
        if str(expected_value) not in actual:
            self.take_screenshot()
            raise AssertionError(message or (
                "Element value '%s' does not contain '%s', (but was '%s')"
                % (element_id, expected_value, actual)))
        self._explicit_pause()

    def _checkable_value(self, element_id, keyword_name, supported):
        """``(type, valeur)`` de ``element_id``, ou ``ValueError`` si le
        keyword ne sait pas vérifier ce type d'élément."""
        element_type = self.get_element_type(element_id)
        if element_type not in supported:
            self.take_screenshot()
            raise ValueError("Cannot use keyword '%s' for element type '%s'"
                             % (keyword_name, element_type))
        return element_type, str(self.get_value(element_id))
