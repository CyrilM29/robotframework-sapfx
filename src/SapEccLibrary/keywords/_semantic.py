"""Mixin de localisateurs « humains » : cibler par libellé visible, pas par id.

Complète les ids techniques (qui restent le chemin nominal dans ``resources/``)
avec l'adressage qu'un utilisateur fonctionnel emploie spontanément : « le champ
à droite du libellé Table », « le bouton Exécuter ». Résolution géométrique pure
dans ``sapfx_common.semantic`` (portée de RoboSAPiens, Apache-2.0, NOTICE) sur
la perception structurée ``_screen_elements`` (chemin rapide ``GetObjectTree``).

Deux garanties de la maison : l'ambiguïté n'est *jamais* tranchée en silence
(échec avec la liste des candidats), et les keywords retournent des *chaînes*
id (jamais l'objet COM : sûr à travers la frontière rf-mcp).
"""
from typing import TYPE_CHECKING, Any

from robot.api import logger

from sapfx_common.semantic import (
    nearby_labels,
    nearby_own_texts,
    resolve_semantic,
    scope_hint,
)
from sapfx_common.vocabulary import lookup_as_dict

_CHECK_TYPES = ("GuiCheckBox",)
_RADIO_TYPES = ("GuiRadioButton",)

# Cibles par défaut de chaque keyword (adressage par famille fonctionnelle).
_INPUT_TYPES = ("GuiTextField", "GuiCTextField", "GuiPasswordField", "GuiComboBox")
# Pas de GuiLabel dans les cibles de lecture : un libellé empilé sous un autre
# serait candidat « dessous » à tort (les valeurs affichées d'un dynpro sont des
# champs non modifiables, déjà couverts). Pour lire un GuiLabel précis :
# `Find Element By Label ... control_types=GuiLabel` puis `Get Value`.
_READ_TYPES = ("GuiTextField", "GuiCTextField", "GuiComboBox",
               "GuiCheckBox", "GuiRadioButton")
# Pas de GuiMenu : SAP duplique les boutons de toolbar dans les menus (même
# texte) : l'inclure rendrait la plupart des boutons ambigus (constaté live sur
# A4H : « Number of Entries » = btn[31] ET menu[1]/menu[10]). Pour un menu :
# `Find Element By Label ... control_types=GuiMenu` puis `Click Element`.
_CLICK_TYPES = ("GuiButton", "GuiTab")

_TRUTHY = ("1", "true", "yes", "on")
_FALSY = ("0", "false", "no", "off")

# Échantillon de libellés montré par un échec de résolution. Coupé EN LE
# DISANT : une liste tronquée en silence passe pour l'écran entier (relevé le
# 2026-09-28 sur l'adresse d'une organisation BP : la 12e entrée affichée était
# « Street/House number », et l'exploration en a conclu à tort que la suite
# de l'adresse n'était pas perçue).
_HINT_SAMPLE = 20


def _sample_note(texts):
    extra = len(texts) - _HINT_SAMPLE
    return " (%d premiers sur %d)" % (_HINT_SAMPLE, len(texts)) if extra > 0 else ""


def _as_bool(value):
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in _TRUTHY


def _is_static_text(match):
    """Un libellé trouvé par son propre texte : un dynpro écrit ses libellés dans des champs
    verrouillés, et les champs qui montrent une valeur ne répondent pas à leur texte."""
    return match.via == "text" and match.element.type in ("GuiTextField", "GuiCTextField")


def _as_checked_state(expected):
    """L'état attendu d'une case. Un mot inconnu (``cochée``, une faute de frappe) est une erreur
    d'usage : comparé tel quel, il passait pour un écart à l'écran."""
    text = str(expected).strip().lower()
    if text in ("checked",) + _TRUTHY:
        return "checked"
    if text in ("unchecked",) + _FALSY:
        return "unchecked"
    raise ValueError("État de case inconnu : %r. Donner checked ou unchecked (True et False "
                     "conviennent aussi)." % (expected,))


def _as_types(control_types):
    """``control_types`` Robot : None, liste, ou chaîne ``"GuiButton, GuiTab"``."""
    if control_types in (None, "", "None"):
        return None
    if isinstance(control_types, str):
        return tuple(part.strip() for part in control_types.split(",") if part.strip())
    return tuple(control_types)


def _as_radius(scope_radius):
    """``scope_radius`` Robot : None (défaut du moteur) ou entier en pixels."""
    if scope_radius in (None, "", "None"):
        return None
    return int(scope_radius)


class SemanticKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Suppose ``self.session`` connectée."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        def click_element(self, *args: Any, **kwargs: Any) -> Any: ...
        def get_value(self, *args: Any, **kwargs: Any) -> Any: ...
        def input_text(self, *args: Any, **kwargs: Any) -> Any: ...
        def select_checkbox(self, *args: Any, **kwargs: Any) -> Any: ...
        def select_radio_button(self, *args: Any, **kwargs: Any) -> Any: ...
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...
        def unselect_checkbox(self, *args: Any, **kwargs: Any) -> Any: ...

    def find_element_by_label(self, locator, control_types=None, exact: bool = False,
                              scope_radius=None):
        """Trouve un élément de l'écran par le texte qu'on y lit, et rend son identifiant.

        Cet identifiant se passe aux keywords qui demandent un ``element_id``. Pour remplir, lire ou
        cliquer tout de suite, `Fill Field By Label`, `Read Field By Label` et `Click Button By
        Label` acceptent les mêmes formes.

        Arguments :
        - ``locator`` : le texte affiché, sous une des formes ci-dessous.
        - ``control_types`` : les types d'éléments voulus, en liste ou en texte
          (``GuiButton, GuiTab``). Sans lui, tout élément convient sauf un libellé ; ``GuiLabel``
          rend le libellé lui-même. ``GuiButton`` départage un bouton d'une entrée de menu de même
          texte.
        - ``exact`` : par défaut, le début du texte suffit. ``True`` exige le texte entier.
        - ``scope_radius`` : pour ``Cadre >> Libellé`` seulement, quand ``Cadre`` est un libellé :
          jusqu'où chercher autour de lui, en pixels (100 par défaut).

        Les formes, avec une espace de chaque côté de ``@`` et de ``>>`` :
        - ``Table`` : l'élément à droite de ce libellé ou juste dessous ; sinon le bouton, l'onglet
          ou la case de ce texte ou de cette info-bulle ; sinon le champ seul dans un cadre de ce
          titre.
        - ``@ Table`` : sous le libellé seulement.
        - ``Gauche @ Haut`` : à droite de ``Gauche`` et sous ``Haut``.
        - ``Table @ 2`` : le deuxième champ à droite de ``Table``, sur la même ligne.
        - ``2 @ Table`` : le deuxième champ sous ``Table``, dans la même colonne.
        - ``= Contenu`` : l'élément dont le texte est exactement celui-ci. Seule forme qui cherche
          aussi la valeur d'un champ.
        - ``Cadre >> Table`` : une de ces formes, cherchée dans le cadre de ce titre, ou autour du
          libellé, de la case ou du bouton radio de ce texte, affiché une seule fois.

        Échoue quand rien ne correspond, en listant les textes de l'écran, et quand plusieurs
        éléments correspondent, en listant les candidats.

        Exemple :
        | `Run Transaction`    SE16
        | ${id}=    `Find Element By Label`    Table Name
        | Should Be Equal    ${id}    wnd[0]/usr/ctxtDATABROWSE-TABLENAME
        """
        # un champ texte non modifiable peut être un libellé (c'est ainsi qu'un dynpro affiche du
        # texte statique), il n'est donc pas une cible par défaut ; d'où le repli sur les champs
        # en lecture seule quand aucune cible ne correspond, sans lequel leur valeur resterait
        # introuvable.
        types = _as_types(control_types)
        return self._resolve_semantic_unique(locator, types, _as_bool(exact),
                                             scope_radius=_as_radius(scope_radius),
                                             fallback_types=None if types else _READ_TYPES
                                             ).element.id

    def fill_field_by_label(self, label, value, exact: bool = False, scope_radius=None):
        """Remplit un champ, désigné par le libellé affiché à côté.

        C'est la façon la plus directe de remplir un écran quand on ne connaît pas l'identifiant du
        champ. Quand on l'a, `Input Text` fait le même geste sans dépendre de la langue de
        connexion. Seuls les champs modifiables sont cherchés.

        Arguments :
        - ``label`` : le libellé du champ. S'il revient ailleurs à l'écran, `Désigner un élément par
          son libellé` donne les formes qui le précisent. ``Libellé @ 2`` vise le deuxième champ de
          la ligne, la borne haute d'un intervalle par exemple. Quand c'est une case ou un bouton
          radio qui nomme le champ (« Database table » dans SE11), son texte convient aussi.
        - ``value`` : le texte à saisir. Un ``Secret`` n'est pas écrit dans le journal.
        - ``exact`` : par défaut, le début du texte suffit. ``True`` exige le texte entier.
        - ``scope_radius`` : avec la forme ``Cadre >> Libellé`` seulement, quand ``Cadre`` est un
          libellé et non un cadre dessiné : jusqu'où chercher autour de lui, en pixels (100 par
          défaut).

        Rend l'identifiant du champ, à garder pour la suite du test. Échoue quand aucun champ
        modifiable ne correspond, quand le champ de ce libellé est protégé, quand plusieurs
        correspondent, et quand SAP n'a pas gardé la valeur telle quelle (trop longue pour le champ,
        par exemple).

        Une liste déroulante est refusée avant toute saisie. L'échec donne son identifiant : choisir
        son entrée avec `Select Combo Box Entry By Key`.

        Exemple :
        | `Run Transaction`    SE16
        | ${id}=    `Fill Field By Label`    Table Name    SCARR
        | ${value}=    `Get Value`    ${id}
        | Should Be Equal    ${value}    SCARR
        """
        element = self._resolve_semantic_unique(label, _INPUT_TYPES,
                                                _as_bool(exact),
                                                changeable_only=True,
                                                scope_radius=_as_radius(scope_radius)
                                                ).element
        eid = element.id
        if element.type == "GuiComboBox":
            self.take_screenshot()
            raise ValueError(
                "'%s' désigne une liste déroulante (%s) : elle ne se remplit pas par un texte. "
                "Choisir son entrée avec Select Combo Box Entry By Key et cet identifiant ; Get "
                "Combo Box Entries liste les clés." % (label, eid))
        self.input_text(eid, value)
        return eid

    def read_field_by_label(self, label, exact: bool = False, scope_radius=None):
        """Lit la valeur d'un champ, désigné par le libellé affiché à côté.

        Marche sur un écran de saisie comme sur un écran d'affichage : un champ modifiable est
        cherché d'abord, puis un champ en lecture seule. Quand on connaît l'identifiant du champ,
        prendre `Get Value`.

        Arguments :
        - ``label`` : le libellé du champ. S'il revient ailleurs à l'écran, `Désigner un élément par
          son libellé` donne les formes qui le précisent.
        - ``exact`` : par défaut, le début du texte suffit. ``True`` exige le texte entier.
        - ``scope_radius`` : avec la forme ``Cadre >> Libellé`` seulement, quand ``Cadre`` est un
          libellé et non un cadre dessiné : jusqu'où chercher autour de lui, en pixels (100 par
          défaut).

        Rend un texte : le contenu d'un champ, ``checked`` ou ``unchecked`` pour une case ou un
        bouton radio, l'entrée affichée d'une liste déroulante. Une date et un nombre arrivent au
        format de l'utilisateur SAP, ``01.09.2026`` par exemple.

        Quand un bouton radio porte ce texte et qu'un champ le suit (« Database table » dans SE11),
        c'est l'état du bouton qui est rendu. Pour le champ, garder l'identifiant que rend `Fill
        Field By Label` et le lire par `Get Value`.

        Échoue quand aucun libellé ne correspond, en donnant ceux que l'écran affiche, et quand
        plusieurs correspondent. Un champ de mot de passe n'est jamais lu.

        Exemple :
        | `Run Transaction`    SM37
        | ${user}=    `Read Field By Label`    User Name
        | Should Be Equal    ${user}    DEVELOPER
        """
        eid = self._resolve_semantic_unique(label, _READ_TYPES,
                                            _as_bool(exact),
                                            prefer_changeable=True,
                                            scope_radius=_as_radius(scope_radius),
                                            value_wanted=True).element.id
        return self.get_value(eid)

    def click_button_by_label(self, label, exact: bool = False, scope_radius=None):
        """Clique un bouton ou un onglet, désigné par son texte ou par son info-bulle.

        Un bouton qui ne montre qu'une icône se trouve par son info-bulle, le texte affiché quand la
        souris passe dessus. Une entrée de menu n'est jamais cliquée : pour elle, prendre `Select
        Menu Item`. Quand on connaît l'identifiant du bouton, prendre `Click Element`.

        Arguments :
        - ``label`` : le texte ou l'info-bulle du bouton. Le début suffit : ``Save`` trouve ``Save
          (Ctrl+S)``.
        - ``exact`` : par défaut, le début du texte suffit. ``True`` exige le texte entier.
        - ``scope_radius`` : avec la forme ``Cadre >> Libellé`` seulement, quand ``Cadre`` est un
          libellé et non un cadre dessiné : jusqu'où chercher autour de lui, en pixels (100 par
          défaut).

        Rend l'identifiant du bouton. Le keyword n'attend pas la réponse de SAP : appeler `Wait
        Until Busy Done` ensuite. Échoue quand aucun texte ne correspond, en donnant ceux que
        l'écran affiche, et quand plusieurs boutons correspondent, en les listant.

        Exemple :
        | `Click Button By Label`    Number of Entries
        | ${windows}=    `Get Open Windows`
        | Should Be True    ${windows}[-1][modal]
        | `Dismiss Modal Window`
        """
        eid = self._resolve_semantic_unique(label, _CLICK_TYPES,
                                            _as_bool(exact),
                                            scope_radius=_as_radius(scope_radius)
                                            ).element.id
        self.click_element(eid)
        return eid

    def select_checkbox_by_label(self, label, exact: bool = False, scope_radius=None):
        """Coche une case, désignée par le texte qu'on lit à l'écran.

        Utile quand on ne connaît pas l'identifiant technique de la case. Quand on l'a, `Select
        Checkbox` fait le même geste. Une case déjà cochée reste telle quelle.

        Arguments :
        - ``label`` : le texte de la case, ou le libellé affiché à côté. Quand ce texte revient
          ailleurs à l'écran, `Désigner un élément par son libellé` donne les formes qui le
          précisent.
        - ``exact`` : par défaut, le début du texte suffit. ``True`` exige le texte entier.
        - ``scope_radius`` : avec la forme ``Cadre >> Libellé`` seulement, quand ``Cadre`` est un
          libellé et non un cadre dessiné : jusqu'où chercher autour de lui, en pixels (100 par
          défaut).

        Rend l'identifiant de la case, à garder pour la suite du test. Échoue quand aucun texte ne
        correspond, en donnant ceux que l'écran affiche, quand plusieurs correspondent, et quand la
        case est protégée.

        Exemple :
        | `Select Checkbox By Label`    Sched.
        | `Checkbox By Label Should Be`    Sched.    checked
        """
        eid = self._resolve_semantic_unique(label, _CHECK_TYPES, _as_bool(exact),
                                            scope_radius=_as_radius(scope_radius)
                                            ).element.id
        self.select_checkbox(eid)
        return eid

    def unselect_checkbox_by_label(self, label, exact: bool = False, scope_radius=None):
        """Décoche une case, désignée par le texte qu'on lit à l'écran.

        Utile quand on ne connaît pas l'identifiant technique de la case. Quand on l'a, `Unselect
        Checkbox` fait le même geste. Une case déjà décochée reste telle quelle.

        Arguments :
        - ``label`` : le texte de la case, ou le libellé affiché à côté. Quand ce texte revient
          ailleurs à l'écran, `Désigner un élément par son libellé` donne les formes qui le
          précisent.
        - ``exact`` : par défaut, le début du texte suffit. ``True`` exige le texte entier.
        - ``scope_radius`` : avec la forme ``Cadre >> Libellé`` seulement, quand ``Cadre`` est un
          libellé et non un cadre dessiné : jusqu'où chercher autour de lui, en pixels (100 par
          défaut).

        Rend l'identifiant de la case, à garder pour la suite du test. Échoue quand aucun texte ne
        correspond, en donnant ceux que l'écran affiche, quand plusieurs correspondent, et quand la
        case est protégée.

        Exemple :
        | `Unselect Checkbox By Label`    Canceled
        | `Checkbox By Label Should Be`    Canceled    unchecked
        """
        eid = self._resolve_semantic_unique(label, _CHECK_TYPES, _as_bool(exact),
                                            scope_radius=_as_radius(scope_radius)
                                            ).element.id
        self.unselect_checkbox(eid)
        return eid

    def select_radio_button_by_label(self, label, exact: bool = False, scope_radius=None):
        """Sélectionne un bouton radio, désigné par le texte qu'on lit à l'écran.

        Un bouton radio est un choix parmi plusieurs : en sélectionner un désélectionne les autres
        du groupe. Quand on connaît son identifiant, `Select Radio Button` fait le même geste.

        Arguments :
        - ``label`` : le texte du bouton radio, ou le libellé affiché à côté. Quand ce texte revient
          ailleurs à l'écran, `Désigner un élément par son libellé` donne les formes qui le
          précisent.
        - ``exact`` : par défaut, le début du texte suffit. ``True`` exige le texte entier.
        - ``scope_radius`` : avec la forme ``Cadre >> Libellé`` seulement, quand ``Cadre`` est un
          libellé et non un cadre dessiné : jusqu'où chercher autour de lui, en pixels (100 par
          défaut).

        Rend l'identifiant du bouton radio. Échoue quand aucun texte ne correspond, en donnant ceux
        que l'écran affiche, quand plusieurs correspondent, et quand le bouton est protégé.

        Exemple :
        | `Run Transaction`    SE38
        | ${id}=    `Select Radio Button By Label`    Attributes
        | Should Be Equal    ${id}    wnd[0]/usr/radRS38M-FUNC_HEAD
        """
        eid = self._resolve_semantic_unique(label, _RADIO_TYPES, _as_bool(exact),
                                            scope_radius=_as_radius(scope_radius)
                                            ).element.id
        self.select_radio_button(eid)
        return eid

    def checkbox_by_label_should_be(self, label, expected, exact: bool = False,
                                    scope_radius=None):
        """Vérifie qu'une case est cochée ou décochée, en la désignant par le texte qu'on lit à
        l'écran.

        Vaut aussi pour un bouton radio. Quand on connaît l'identifiant de la case, `Element Value
        Should Be` fait la même vérification.

        Arguments :
        - ``label`` : le texte de la case, ou le libellé affiché à côté. Quand ce texte revient
          ailleurs à l'écran, `Désigner un élément par son libellé` donne les formes qui le
          précisent.
        - ``expected`` : l'état attendu, ``checked`` (cochée) ou ``unchecked`` (décochée). ``True``
          et ``False`` conviennent aussi ; un autre mot est refusé.
        - ``exact`` : par défaut, le début du texte suffit. ``True`` exige le texte entier.
        - ``scope_radius`` : avec la forme ``Cadre >> Libellé`` seulement, quand ``Cadre`` est un
          libellé et non un cadre dessiné : jusqu'où chercher autour de lui, en pixels (100 par
          défaut).

        Rend l'identifiant de la case. Échoue quand l'état est différent, en donnant les deux, et
        quand aucun texte ou plusieurs correspondent. L'état est lu une seule fois : après un geste
        qui interroge SAP, appeler d'abord `Wait Until Busy Done`.

        Exemple :
        | `Select Checkbox By Label`    Finished
        | `Checkbox By Label Should Be`    Finished    checked
        """
        wanted = _as_checked_state(expected)
        eid = self._resolve_semantic_unique(label, _CHECK_TYPES + _RADIO_TYPES,
                                            _as_bool(exact),
                                            scope_radius=_as_radius(scope_radius)
                                            ).element.id
        actual = self.get_value(eid)
        if actual != wanted:
            self.take_screenshot()
            raise AssertionError(
                "La case '%s' (%s) est %s, attendu %s." % (label, eid, actual, wanted))
        return eid

    # -- helpers (méthodes internes) ------------------------------------------

    def _resolve_semantic_unique(self, locator, types, exact,
                                 changeable_only=False, scope_radius=None,
                                 prefer_changeable=False, fallback_types=None,
                                 value_wanted=False):
        """Résolution + exigence d'unicité, avec erreurs auto-corrigibles.

        ``value_wanted`` : un texte statique ne répond pas pour lui-même (``Read Field By
        Label    Valid`` rendait « Valid », le libellé demandé).

        ``prefer_changeable`` : cascade en deux passes, cibles modifiables
        d'abord (positions de grille alignées sur Find/Fill), repli sur toutes
        les cibles si la première passe ne produit rien (dynpro d'affichage).
        ``fallback_types`` : seconde passe sur ces types quand la première ne
        produit RIEN (champs en lecture seule derrière un libellé).
        L'ambiguïté de la passe gagnante est remontée, jamais tranchée."""
        elements = self._screen_elements()
        if prefer_changeable and not changeable_only:
            matches = resolve_semantic(elements, locator, types=types,
                                       exact=exact, changeable_only=True,
                                       scope_radius=scope_radius)
            if not matches:
                matches = resolve_semantic(elements, locator, types=types,
                                           exact=exact,
                                           scope_radius=scope_radius)
        else:
            matches = resolve_semantic(elements, locator, types=types,
                                       exact=exact,
                                       changeable_only=changeable_only,
                                       scope_radius=scope_radius)
        fallback_won = False
        if not matches and fallback_types:
            matches = resolve_semantic(elements, locator, types=fallback_types,
                                       exact=exact,
                                       changeable_only=changeable_only,
                                       scope_radius=scope_radius)
            fallback_won = bool(matches)
        if value_wanted:
            matches = [match for match in matches if not _is_static_text(match)]
        if len(matches) == 1:
            if fallback_won:
                # La NATURE de la cible change : la dire (contre-revue du
                # 2026-10-01), un `Input Text` sur elle serait refusé.
                logger.info("'%s' résolu par le repli sur un champ en LECTURE "
                            "SEULE : %s (aucune cible modifiable ne correspondait)."
                            % (locator, matches[0].element.id))
            return matches[0]
        if not matches and changeable_only:
            locked = resolve_semantic(elements, locator, types=types, exact=exact,
                                      scope_radius=scope_radius)
            if len(locked) == 1 and not _is_static_text(locked[0]):
                self.take_screenshot()
                raise AssertionError(
                    "Le libellé '%s' désigne %s, un champ protégé sur cet écran : rien n'a été saisi. "
                    "Passer d'abord en modification ; Read Field By Label lit sa valeur."
                    % (locator, locked[0].element.id))
        if not matches:
            scoped = scope_hint(elements, locator, exact=exact,
                                scope_radius=scope_radius)
            hint = "\nPortée '>>' : %s." % scoped if scoped else ""
            labels = nearby_labels(elements, limit=None)
            if labels:
                hint += "\nLibellés visibles à l'écran%s :\n%s" % (
                    _sample_note(labels), "\n".join(
                        "  - %s" % text for text in labels[:_HINT_SAMPLE]))
            own_texts = nearby_own_texts(elements, limit=None)
            if own_texts:
                hint += ("\nTextes propres des cases, radios, boutons et "
                         "onglets%s :\n%s" % (_sample_note(own_texts), "\n".join(
                             "  - %s" % t for t in own_texts[:_HINT_SAMPLE])))
            if not labels and not any(el.left is not None for el in elements):
                hint += ("\n(Aucune géométrie disponible sur cette session, "
                         "GetObjectTree absent et coordonnées illisibles : seuls "
                         "le texte propre et le tooltip peuvent matcher.)")
            self.take_screenshot()
            raise AssertionError(
                "Aucun élément ne correspond au libellé '%s'.%s" % (locator, hint))
        self.take_screenshot()
        candidates = "\n".join(
            "  - %s  (%s, via %s)" % (m.element.id, m.element.type, m.via)
            for m in matches)
        raise AssertionError(
            "Libellé '%s' ambigu : %d éléments correspondent. Préciser "
            "avec 'Cadre >> Libellé', 'Gauche @ Haut' ou exact=True.\nCandidats :\n%s"
            % (locator, len(matches), candidates))

    def lookup_business_term(self, term, domain=None, threshold: float = 0.8):
        """*DEPRECATED* : employer le keyword du même nom de la bibliothèque
        ``sapfx_common.vocabulary``.

        Même résultat, mêmes arguments. L'importer par une ligne ``Library`` ; tant que la suite
        importe aussi cette bibliothèque-ci, écrire le nom complet :
        ``sapfx_common.vocabulary.Lookup Business Term``. Cette copie sera retirée dans une
        prochaine version.

        Le keyword donne le champ et la table SAP qui se cachent derrière un mot du métier :
        ``fournisseur`` mène au champ ``LIFNR``. Il consulte un petit dictionnaire livré avec la
        bibliothèque et ne touche pas à SAP.

        Arguments :
        - ``term`` : le mot, en français ou en anglais, synonymes compris.
        - ``domain`` : le module SAP où chercher, ``MM``, ``SD``, ``FI`` ou ``FLIGHT``. Sans lui,
          tous.
        - ``threshold`` : la ressemblance exigée, de 0 à 1 ; 0.8 par défaut.

        Rend un dictionnaire : ``canonical``, ``abap_field``, ``table``, ``domain``, ``synonyms``,
        ``description``, ``score`` et ``matched_via``. Échoue quand aucun terme n'est assez proche
        ou quand deux se valent, en donnant les candidats.

        Exemple :
        | ${entry}=    `Lookup Business Term`    compagnie aérienne
        | Should Be Equal    ${entry}[abap_field]    CARRID
        | Should Be Equal    ${entry}[table]    SCARR
        """
        return lookup_as_dict(term, domain=domain, threshold=float(threshold))
