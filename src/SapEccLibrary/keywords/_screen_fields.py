"""Remplir, lire et vérifier les champs d'un écran SAP GUI par leur libellé, plusieurs à la fois.

Le miroir de `Fill Ui5 Fields` : un écran se décrit comme une liste, ce champ, cette valeur. Le
champ dit lui-même comment il se remplit (texte, liste déroulante, case, date).
"""
from typing import TYPE_CHECKING, Any, Optional

from robot.api import logger

from sapfx_common._semantic_fields import ANY, BOX_TYPES, INPUT_TYPES, designated, named_fields
from sapfx_common.named_fields import (
    HIDDEN_VALUE,
    as_labels,
    as_named_values,
    by_unique_name,
    checked_state,
    is_iso_date,
    same_shown_value,
    without_secrets,
)
from sapfx_common.object_tree import ScreenElement
from sapfx_common.user_formats import format_date, parse_date, shown_date_key

_DATE_LENGTH = 10


class ScreenFieldKeywords:
    """Mixin composé dans :class:`SapEccLibrary` : les champs d'un écran, par leur libellé."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement.
        session: Any
        def _known_user_formats(self, keyword: str) -> dict: ...
        def _resolve_semantic_unique(self, *args: Any, **kwargs: Any) -> Any: ...
        def _screen_elements(self) -> list[ScreenElement]: ...
        def element_is_present(self, element_id: Any) -> bool: ...
        def get_value(self, element_id: Any) -> Any: ...
        def input_text(self, element_id: Any, text: Any) -> Any: ...
        def select_checkbox(self, element_id: Any) -> Any: ...
        def select_from_list_by_label(self, element_id: Any, value: Any) -> Any: ...
        def select_radio_button(self, element_id: Any) -> Any: ...
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...
        def unselect_checkbox(self, element_id: Any) -> Any: ...
        def wait_until_busy_done(self, *args: Any, **kwargs: Any) -> Any: ...

    def fill_screen_fields(self, values=None, **fields) -> dict[str, Any]:
        """Remplit plusieurs champs d'un écran SAP GUI, chacun désigné par le libellé qu'on lit à côté.

        Un appel décrit l'écran : ce champ, cette valeur. Le keyword choisit le geste selon le champ :
        saisie d'un texte, choix dans une liste déroulante, case ou bouton radio. Rien n'est envoyé à
        SAP : `Send Vkey` valide ensuite. Quand on connaît l'identifiant d'un champ, `Input Text` le
        remplit seul.

        Arguments :
        - ``fields`` : les champs, en arguments nommés : ``Job Name=ZSALES*``. Une case prend ``on`` ou
          ``off``, une liste déroulante le texte de l'entrée. Une date s'écrit ``AAAA-MM-JJ`` : son
          format vient des dates déjà affichées, ou de `Get User Formats` appelé avant. Une valeur
          vide efface le champ. ``CARRID @ 2`` est le deuxième champ de la ligne, la borne haute d'un
          intervalle ; `Désigner un élément par son libellé` donne les autres formes.
        - ``values`` : les mêmes champs dans un dictionnaire, quand un libellé contient ``=`` ou que
          les valeurs viennent d'un fichier.

        Quand un texte nomme à la fois un bouton radio et le champ qui le suit, comme « Database
        table » dans SE11, ``on`` va au bouton et une autre valeur au champ.

        Rend un dictionnaire : pour chaque libellé, ce que l'écran affiche après la saisie, ``True`` ou
        ``False`` pour une case, ``***`` pour un mot de passe.

        Échoue au premier champ introuvable, en donnant les libellés de l'écran, et quand un libellé
        en désigne plusieurs, quand le champ est protégé ou refuse la valeur. Les champs d'avant
        restent remplis. Pour plusieurs valeurs dans un même critère, prendre `Fill Multiple
        Selection`.

        Exemple :
        | ${shown}=    `Fill Screen Fields`    Job Name=SAPFX*    User Name=*    Finished=on    Canceled=off
        | Should Be Equal    ${shown}[Job Name]    SAPFX*
        """
        wanted = as_named_values(values, fields)
        filled: dict[str, ScreenElement] = {}
        for label, value in wanted.items():
            try:
                filled[label] = self._fill_named(label, value)
            except (AssertionError, ValueError) as error:
                raise AssertionError("Champ '%s' : %s" % (label, error)) from error
        gone = [label for label, element in filled.items() if not self.element_is_present(element.id)]
        if gone:
            self.take_screenshot()
            raise AssertionError("SAP a redessiné l'écran pendant la saisie, et ne montre plus : %s. Remplir "
                                 "d'abord ce qui change l'écran, le reste ensuite." % ", ".join(gone))
        return without_secrets({label: self._shown(element) for label, element in filled.items()}, wanted)

    def read_screen_fields(self, *labels) -> dict[str, Any]:
        """Lit les champs d'un écran SAP GUI par leur libellé : tous, ou ceux qu'on nomme.

        Sans argument, le keyword rend l'écran entier, ce qui aide à découvrir comment nommer chaque
        champ : les noms rendus se réutilisent tels quels dans `Fill Screen Fields` et `Fill Field By
        Label`. Pour vérifier des valeurs, `Screen Fields Should Be` dit tous les écarts d'un coup.

        Arguments :
        - ``labels`` : les libellés des champs à lire, un par argument ou dans une liste. Sans eux,
          tous les champs que l'écran montre.

        Rend un dictionnaire, dans l'ordre de l'écran : le libellé et la valeur affichée. Une case ou
        un bouton radio vaut ``True`` ou ``False``, une liste déroulante le texte de l'entrée choisie,
        un mot de passe demandé par son nom ``***``.

        Un champ se nomme par son libellé. Quand deux champs ont le même, la clé précise lequel :
        ``CARRID @ 2`` est le deuxième de sa ligne, ``From Date`` ajoute au libellé « From » l'icône
        « Date » qui le suit, ``Database table @ 1`` est le champ placé après le bouton radio « Database
        table ». Un champ que rien ne désigne seul n'est pas rendu ; le journal donne son identifiant,
        que `Get Value` accepte.

        Les tableaux ne sont pas lus ici : prendre `Read Grid` ou `Read Table Control`. Échoue quand
        l'écran n'a aucun champ avec un libellé, et quand un libellé demandé est introuvable ou en
        désigne plusieurs.

        Exemple :
        | ${fields}=    `Read Screen Fields`
        | Should Be Equal    ${fields}[User Name]    ${{ $fields['User Name'].upper() }}
        | ${two}=    `Read Screen Fields`    Job Name    Finished
        | Length Should Be    ${two}    2
        """
        self.wait_until_busy_done()
        names = as_labels(labels)
        if names:
            return {name: self._shown(self._field_named(name)) for name in names}
        found = named_fields(self._screen_elements())
        unnamed = [element.id for name, element in found if name is None]
        if unnamed:
            logger.info("%d champ(s) sans libellé qui les désigne seuls, non rendus. `Get Value` les lit par "
                        "leur identifiant : %s" % (len(unnamed), ", ".join(unnamed)))
        shown = by_unique_name((name, self._shown(element)) for name, element in found if name is not None)
        if not shown:
            self.take_screenshot()
            raise AssertionError("L'écran ne montre aucun champ avec un libellé.")
        return shown

    def screen_fields_should_be(self, values=None, **fields) -> None:
        """Vérifie la valeur de plusieurs champs d'un écran SAP GUI, désignés par leur libellé.

        L'échec donne tous les écarts à la fois, valeur affichée et valeur attendue : un seul run
        suffit pour les voir. Pour lire sans vérifier, prendre `Read Screen Fields`.

        Arguments :
        - ``fields`` : les champs et leur valeur attendue, en arguments nommés : ``Job Name=ZSALES*``.
          Une case se compare à ``on`` ou ``off``, une liste déroulante au texte de l'entrée, une date
          à ``AAAA-MM-JJ`` ou au texte affiché. Une valeur entre barres obliques est une expression
          régulière : ``/^DE/``.
        - ``values`` : les mêmes champs dans un dictionnaire.

        La comparaison porte sur le texte entier, majuscules comprises, aux espaces près. Les libellés
        s'écrivent comme dans `Fill Screen Fields` (voir `Désigner un élément par son libellé`).

        L'écran est lu une fois, après la réponse de SAP. Échoue quand une valeur diffère, quand un
        libellé est introuvable ou en désigne plusieurs, et prend alors une capture d'écran. La valeur
        d'un mot de passe ne se vérifie pas : SAP ne la rend pas.

        Exemple :
        | `Fill Screen Fields`    Job Name=SAPFX*    Finished=on    Canceled=off
        | `Screen Fields Should Be`    Job Name=/^SAPFX/    Finished=on    Canceled=off
        """
        wanted = as_named_values(values, fields)
        self.wait_until_busy_done()
        wrong = []
        for label, expected in wanted.items():
            try:
                shown = self._shown(self._field_named(label, expected))
            except AssertionError as missing:
                wrong.append("  '%s' : %s" % (label, str(missing).split("\n", 1)[0]))
                continue
            iso = self._iso_of(shown) if is_iso_date(expected) else ""
            if not same_shown_value(shown, expected, iso or ""):
                wrong.append("  '%s' : %r affiché, %r attendu%s" % (
                    label, shown, expected, "" if iso is not None else
                    " (Get User Formats, appelé avant, permet de comparer une date AAAA-MM-JJ)"))
        if wrong:
            self.take_screenshot()
            raise AssertionError("%d champ(s) sur %d ne montrent pas la valeur attendue :\n%s"
                                 % (len(wrong), len(wanted), "\n".join(wrong)))

    # -- internes -------------------------------------------------------------

    def _field_named(self, label: str, value: Any = ANY, changeable_only: bool = False) -> ScreenElement:
        """L'élément que ``label`` désigne seul ; l'échec dit les libellés de l'écran, les candidats,
        ou que le champ est protégé."""
        found = designated(self._screen_elements(), label, value, changeable_only)
        if len(found) == 1:
            return found[0].element
        return self._resolve_semantic_unique(label, INPUT_TYPES + BOX_TYPES, False, value_wanted=True,
                                             changeable_only=changeable_only).element

    def _fill_named(self, label: str, value: Any) -> ScreenElement:
        """Remplit le champ par le geste de son type, et rend l'élément rempli."""
        if isinstance(value, (list, tuple)):
            raise ValueError("un champ SAP GUI porte une seule valeur. Fill Multiple Selection en donne "
                             "plusieurs à un critère d'un écran de sélection.")
        field = self._field_named(label, value, changeable_only=True)
        if field.type in BOX_TYPES:
            state = checked_state(value)
            if state is None:
                raise ValueError("c'est une case : donner on ou off, reçu %r." % (value,))
            self._set_box(field, state)
        elif field.type == "GuiComboBox":
            self.select_from_list_by_label(field.id, value)
        elif is_iso_date(value) and self._holds_a_date(field.id):
            self.input_text(field.id, self._as_typed_date(str(value).strip()))
        else:
            self.input_text(field.id, value)
        return field

    def _set_box(self, box: ScreenElement, state: bool) -> None:
        if box.type == "GuiCheckBox":
            (self.select_checkbox if state else self.unselect_checkbox)(box.id)
        elif state:
            self.select_radio_button(box.id)
        elif self.get_value(box.id) == "checked":
            raise ValueError("un bouton radio ne se décoche pas : choisir l'autre bouton de son groupe.")

    def _shown(self, element: ScreenElement) -> Any:
        """La valeur affichée : vrai ou faux pour une case, un texte pour le reste."""
        if element.type == "GuiPasswordField":
            return HIDDEN_VALUE
        value = self.get_value(element.id)
        return value == "checked" if element.type in BOX_TYPES else str(value).strip()

    def _holds_a_date(self, field: str) -> bool:
        try:
            return int(self.session.findById(field).MaxLength) == _DATE_LENGTH
        except (AttributeError, TypeError, ValueError):
            return False

    def _date_format(self) -> Optional[str]:
        """Le format de date de l'utilisateur : celui qu'a lu `Get User Formats`, sinon celui des
        dates que l'écran montre déjà."""
        try:
            return str(self._known_user_formats("Fill Screen Fields")["date_format"])
        except AssertionError:
            return shown_date_key(element.text for element in self._screen_elements()
                                  if element.type in INPUT_TYPES and shown_date_key([element.text])
                                  and self._holds_a_date(element.id)) or None

    def _as_typed_date(self, iso: str) -> str:
        key = self._date_format()
        if key is None:
            raise AssertionError("%s se saisit dans le format de l'utilisateur, qui n'est pas connu : appeler Get "
                                 "User Formats avant, ou écrire la date comme SAP l'affiche." % iso)
        return format_date(iso, key)

    def _iso_of(self, shown: Any) -> Optional[str]:
        """La date affichée, écrite ``AAAA-MM-JJ`` ; vide si ce n'en est pas une, ``None`` si le
        format de l'utilisateur n'est pas connu."""
        key = self._date_format()
        if key is None:
            return None
        try:
            return parse_date(str(shown), key)
        except ValueError:
            return ""
