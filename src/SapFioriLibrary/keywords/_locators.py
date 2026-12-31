"""Mixin resolution UI5 : moteurs role et xpath, chaine de repli.

`Resolve Ui5 Control` (controlType/properties/bindingPath/viewId/idSuffix/
containedIn), `Resolve Ui5 By Xpath` (arbre de controles), `Get Ui5 Xpath`
(le plus court unique), `Get Ui5 Ids` et `Resolve Ui5 With Fallback` (chaine
role->xpath->sid->wc->dom, reparation journalisee + telemetrie).

Extrait de ``SapFioriLibrary.py`` (convention #13).
"""
import re
from typing import TYPE_CHECKING, Any

from robot.api import logger

from sapfx_common.healing_telemetry import record_healing

from .._ui5_js import (
    ALLOWED_PROPERTY_PRIORITY,
    BEST_XPATH_JS,
    RESOLVE_DOM_JS,
    RESOLVE_ROLE_JS,
    RESOLVE_VISIBLE_ROLE_JS,
    RESOLVE_WC_JS,
    RESOLVE_XPATH_JS,
)
from .._ui5_runtime import (
    _coerce_dict,
    build_control_selector,
    build_dom_selector,
    build_wc_selector,
    selector_to_json,
)
from ._base import PermanentFailure
from sapfx_common.argument_types import Ui5XpathInput

#: Ce que l'arbre des contrôles porte en attributs (`buildTree`).
XPATH_ATTRIBUTES = ("id", "controlType", *ALLOWED_PROPERTY_PRIORITY)


def known_attributes_only(xpath: str) -> str:
    """Le chemin, ou l'échec immédiat d'un attribut que l'arbre ne porte jamais : il ne
    correspondrait à aucun contrôle, quel que soit le délai. Un ``@`` dans un texte cité n'en
    est pas un."""
    unquoted = re.sub(r"'[^']*'|\"[^\"]*\"", "''", str(xpath))
    unknown = [name for name in re.findall(r"(?:@|attribute::)\s*([\w.:-]+)(?![\w.:-]|\s*\()", unquoted)
               if name not in XPATH_ATTRIBUTES]
    if unknown:
        raise PermanentFailure(
            "L'arbre des contrôles ne porte pas %s : %s ne désignera jamais rien. Attributs connus : %s. "
            "Pour une autre propriété, `Resolve Ui5 Control` avec properties=." % (
                ", ".join("@" + name for name in unknown), xpath,
                ", ".join("@" + name for name in XPATH_ATTRIBUTES)))
    return str(xpath)


class LocatorKeywords:
    """Mixin compose dans :class:`SapFioriLibrary` (voir ce module).
    Suppose la page active de Browser accessible via ``self._browser()``
    et la plomberie de ``_base.py`` disponible par composition."""

    if TYPE_CHECKING:
        # Contrat du composite, pour mypy seulement : les
        # keywords annotés font vérifier leurs corps.
        def _act_with_retry(self, *args: Any, **kwargs: Any) -> Any: ...
        def _browser(self, *args: Any, **kwargs: Any) -> Any: ...
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _pick(self, *args: Any, **kwargs: Any) -> Any: ...
        def _pick_id(self, *args: Any, **kwargs: Any) -> Any: ...
        def _relaxed_hint(self, *args: Any, **kwargs: Any) -> Any: ...
        def _resolve_one(self, *args: Any, **kwargs: Any) -> str: ...
        def _resolve(self, *args: Any, **kwargs: Any) -> Any: ...
        def _scoped_selector(self, *args: Any, **kwargs: Any) -> Any: ...

    # -- mots-clés de résolution ----------------------------------------------

    def resolve_ui5_control(self, index: int = 0, **selector_parts):
        """Attend un contrôle UI5 et rend son sélecteur, à donner à un keyword de la bibliothèque
        Browser.

        Pour cliquer, remplir ou lire, `Click Ui5 Control`, `Fill Ui5 Input` et `Get Ui5 Text` sont
        plus directs. Celui-ci sert aux gestes qu'ils ne couvrent pas : survoler (``Hover``),
        capturer un seul contrôle (``Take Screenshot``), lire un état (``Get Element States``),
        cliquer du bouton droit.

        Arguments :
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``selector_parts`` : ce qui désigne le contrôle, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend un texte, ``css=[id="..."]``. Le contrôle est dessiné dans la page, mais pas forcément
        visible : `Ui5 Control Should Be Visible` le vérifie. Ne pas garder le sélecteur d'un écran
        à l'autre, l'identifiant change souvent quand la page se redessine : le redemander avant
        chaque geste.

        Échoue quand rien ne correspond à la fin du délai. Le message dit si des contrôles de ce
        type existent sur la page : si oui, c'est une propriété ou un identifiant qui ne correspond
        pas ; si non, c'est le mauvais écran, ou un écran qui charge encore. Un nom d'argument mal
        écrit échoue tout de suite, en listant ceux qui existent.

        Exemple :
        | ${selector}=    `Resolve Ui5 Control`    idSuffix=fe::FilterBar::Travel-btnSearch
        | Should Start With    ${selector}    css=
        """
        return self._scoped_selector('css=[id="%s"]' % self._resolve_one(selector_parts, index))

    def resolve_ui5_by_xpath(self, xpath: Ui5XpathInput, index: int = 0):
        """Attend un contrôle UI5 désigné par un chemin XPath, et rend son sélecteur pour la
        bibliothèque Browser.

        XPath est un langage de chemins. Ici il parcourt l'arbre des contrôles UI5, pas le HTML :
        ``//Dialog//Button[@text='OK']`` désigne le bouton OK contenu dans un dialogue. Il sert
        quand c'est la place du contrôle qui le distingue ; sinon `Resolve Ui5 Control` est plus
        lisible. Pour cliquer directement, prendre `Click Ui5 By Xpath`.

        Arguments :
        - ``xpath`` : le chemin, qui commence par ``/``, ``(`` ou ``.``. Les noms sont les types
          courts (``Button``, ``Dialog``).
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).

        Le chemin peut porter sur ``@id``, ``@controlType`` (le type en entier) et les propriétés de
        texte ou d'état les plus courantes : ``@text``, ``@title``, ``@value``, ``@label``,
        ``@placeholder``, ``@icon``, ``@state``... Les autres, ``@enabled`` par exemple, échouent
        tout de suite : passer par ``properties=`` de `Resolve Ui5 Control`. La comparaison est
        exacte, majuscules comprises ; ``contains(@text, 'Ord')`` cherche une partie du texte.

        Rend un texte, ``css=[id="..."]``. Échoue quand rien ne correspond à la fin du délai. Une
        faute de syntaxe échoue tout de suite, avec la raison du navigateur. `Get Ui5 Xpath` donne
        un chemin correct pour un contrôle connu.

        Exemple :
        | ${selector}=    `Resolve Ui5 By Xpath`    //SearchField[1]
        | Should Start With    ${selector}    css=
        """
        ids = self._resolve(RESOLVE_XPATH_JS, known_attributes_only(xpath), xpath)
        return self._pick(ids, int(index), "xpath %s" % xpath)

    def ui5_control_should_be_visible(self, *, timeout=None, **selector_parts):
        """Attend qu'un contrôle UI5 soit visible, et échoue s'il ne l'est pas à temps.

        C'est la vérification de base d'une page SAP Fiori, et la bonne façon d'attendre un écran
        après une navigation : prendre un contrôle que lui seul possède. Pour vérifier une
        disparition, prendre `Ui5 Control Should Not Be Visible` ; pour un texte, `Ui5 Text Should
        Be`.

        Arguments :
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).
        - ``selector_parts`` : ce qui désigne le contrôle, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Un seul contrôle visible qui correspond suffit. Visible veut dire qu'il occupe une place à
        l'écran : UI5 garde parfois dans la page un contrôle masqué, qui n'en occupe aucune. L'échec
        distingue les deux cas : rien ne correspond, ou des contrôles correspondent sans être
        visibles, et il donne alors leurs identifiants.

        Une page SAP Fiori replie son en-tête, donc la barre de filtres, quand on descend dans la
        liste. Ce qu'il contient n'est alors plus visible, et l'échec le dit. Un clic ou une saisie
        n'ont pas besoin de cette vérification : ils déplient l'en-tête d'eux-mêmes.

        Exemple :
        | `Ui5 Control Should Be Visible`    idSuffix=SEPMRA_C_PD_Product--responsiveTable    timeout=30s
        """
        selector = build_control_selector(**selector_parts)
        payload = selector_to_json(selector)
        if self._resolve(RESOLVE_VISIBLE_ROLE_JS, payload, str(selector), timeout=timeout):
            return
        ids = self._evaluate(RESOLVE_ROLE_JS, arg=payload) or []
        if not ids:
            raise AssertionError("Expected a UI5 control matching %s, found none.%s"
                                 % (selector, self._relaxed_hint(selector_parts)))
        button = self._folded_header_button(str(ids[0]))
        if button:
            raise AssertionError(
                "%s n'est pas visible : il est dans l'en-tête de la page, replié. Un geste sur lui déplie "
                "l'en-tête ; pour le déplier seul : Click Ui5 Control    id=%s" % (ids[0], button))
        raise AssertionError(
            "%d contrôle(s) UI5 correspondent à %s mais AUCUN n'occupe un "
            "rectangle non nul (rendus, invisibles à l'écran : %s). Un "
            "contrôle peut rester rendu à 0x0 quand son implémentation "
            "est désactivée par la configuration ou sa zone repliée : "
            "vérifier avec `Get Ui5 Property` / `Get Ushell Config`."
            % (len(ids), selector, ", ".join(str(i) for i in ids[:5])))

    def get_ui5_match_count(self, **selector_parts):
        """Compte les contrôles UI5 de la page qui correspondent à une description.

        La page est lue telle qu'elle est à cet instant : le keyword n'attend pas. Sur une page SAP
        Fiori, les lignes arrivent souvent après un aller-retour vers le serveur, et un compte lu
        trop tôt est faux. Pour attendre un nombre de contrôles, prendre `Wait For Ui5 Match Count`
        ; pour les lignes d'une table, `Wait For Ui5 Table Rows`.

        Arguments :
        - ``selector_parts`` : ce qui désigne les contrôles, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend un nombre, 0 compris. Un 0 ne prouve pas une absence : une page qui charge encore en
        rend un aussi, tout comme une page sans UI5. Un nombre positif ne prouve pas non plus que
        l'œil voit quelque chose : un contrôle masqué, un dialogue refermé par exemple, est compté
        tant qu'il reste dans la page. Pour vérifier qu'un contrôle est parti, prendre `Ui5 Control
        Should Not Be Visible`. Un nom d'argument mal écrit échoue, en listant ceux qui existent.

        Exemple :
        | ${rows}=    `Get Ui5 Match Count`    controlType=sap.m.ColumnListItem
        | Should Be Equal As Integers    ${rows}    25
        """
        selector = build_control_selector(**selector_parts)
        ids = self._evaluate(RESOLVE_ROLE_JS, arg=selector_to_json(selector)) or []
        return len(ids)

    def get_ui5_ids(self, **selector_parts):
        """Donne les identifiants des contrôles UI5 qui correspondent à une description.

        Un identifiant sert surtout à chercher ensuite dans une zone : l'identifiant d'une carte ou
        d'un dialogue, donné à ``containedIn=``, limite la recherche à ce qu'il contient. La page
        est lue telle qu'elle est à cet instant : attendre d'abord le contrôle avec `Ui5 Control
        Should Be Visible`.

        Arguments :
        - ``selector_parts`` : ce qui désigne les contrôles, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend une liste de textes, vide quand rien ne correspond ou que la page n'a pas UI5. Les
        contrôles masqués en font partie. Un identifiant comme ``__button3`` est numéroté par UI5 et
        change d'une ouverture à l'autre : s'en servir dans le même test, ne jamais l'écrire en dur.

        Exemple :
        | ${ids}=    `Get Ui5 Ids`    controlType=sap.m.Button    idSuffix=listReportFilter-btnGo
        | Length Should Be    ${ids}    1
        """
        selector = build_control_selector(**selector_parts)
        ids = self._evaluate(RESOLVE_ROLE_JS, arg=selector_to_json(selector)) or []
        return [str(i) for i in ids]

    def get_ui5_xpath(self, index: int = 0, **selector_parts):
        """Donne le chemin XPath le plus court qui désigne un contrôle UI5, et lui seul, sur la page
        affichée.

        Sert à mettre un test au point : on décrit le contrôle comme on peut, et on obtient un
        chemin à donner à `Resolve Ui5 By Xpath` ou `Click Ui5 By Xpath`.

        Arguments :
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``selector_parts`` : ce qui désigne le contrôle, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend un texte, ``//SearchField[1]`` par exemple. Le chemin n'est garanti que pour la page du
        moment. Quand il se termine par un rang, il désigne un autre contrôle dès qu'il s'en ajoute
        un devant : avant de l'écrire dans un test, le remplacer si possible par une propriété
        stable. Échoue quand rien ne correspond à la fin du délai.

        Exemple :
        | ${xpath}=    `Get Ui5 Xpath`    idSuffix=fe::FilterBar::Travel::BasicSearchField-inner
        | Should Be Equal    ${xpath}    //SearchField[1]
        """
        dom_id = self._resolve_one(selector_parts, index)
        xpath = self._evaluate(BEST_XPATH_JS, arg=dom_id)
        if not xpath:
            raise AssertionError("Could not compute a UI5 XPath for control '%s'." % dom_id)
        return xpath

    def resolve_ui5_with_fallback(self, xpath=None, sid=None, wc=None, dom=None,
                                  attempt_timeout="3s", **selector_parts):
        """Cherche un contrôle de plusieurs façons, dans l'ordre, et rend le sélecteur de la première
        qui réussit.

        Sert à garder un test utilisable quand une mise à jour de l'application change la
        description d'un contrôle. La première forme donnée est la principale ; les autres sont des
        secours. Quand un secours a servi, le journal porte un avertissement qui nomme la forme
        principale à corriger : le test reste vert, la correction reste à faire. Les formes sont
        essayées dans l'ordre de la liste.

        Arguments :
        - ``selector_parts`` : la description habituelle, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).
        - ``xpath`` : un chemin dans l'arbre des contrôles, comme pour `Resolve Ui5 By Xpath`.
        - ``sid`` : un identifiant SAP GUI, pour le WebGUI, comme pour `Click Sid`.
        - ``wc`` : un dictionnaire de critères UI5 Web Components, ``{'tag': 'Button', 'text':
          'Commander'}``.
        - ``dom`` : un dictionnaire de critères HTML, ``{'role': 'button', 'name': 'Commander'}``.
        - ``attempt_timeout`` : combien de temps essayer chaque forme, ``3s`` par défaut.

        Rend un texte, à donner à un keyword de la bibliothèque Browser, ``Click`` par exemple. Un
        secours qui désigne plusieurs contrôles est refusé, faute de savoir lequel est le bon ; la
        forme principale, elle, prend le premier. Échoue quand aucune forme n'aboutit, en donnant la
        raison de chacune, et quand aucune n'est donnée.

        Exemple :
        | ${selector}=    `Resolve Ui5 With Fallback`    idSuffix=listReportFilter-btnBasicSearch
        | ...    xpath=//SearchField[1]    attempt_timeout=10s
        | Should Start With    ${selector}    css=
        """
        # une forme de secours qui désigne plusieurs contrôles est refusée, parce que retenir le
        # premier avait « réparé » un bouton Go vers un autre bouton, en silence (``//Button``).
        # Chaque tentative : (description, résolution -> liste des correspondances,
        # choix -> sélecteur). Une REPARATION (tentative de repli) qui trouve plusieurs
        # contrôles est refusée : retenir le premier cliquerait peut-être ailleurs.
        attempts: list[tuple[str, Any, Any]] = []
        if selector_parts:
            selector = build_control_selector(**selector_parts)
            attempts.append(("role %s" % selector,
                             lambda: self._resolve(RESOLVE_ROLE_JS, selector_to_json(selector),
                                                   str(selector), timeout=attempt_timeout),
                             lambda ids: self._pick(ids, 0, str(selector))))
        if xpath:
            attempts.append(("xpath %s" % xpath,
                             lambda: self._resolve(RESOLVE_XPATH_JS, known_attributes_only(xpath), xpath,
                                                   timeout=attempt_timeout),
                             lambda ids: self._pick(ids, 0, "xpath %s" % xpath)))
        if sid:
            def _try_sid():
                found = self.resolve_sid(sid)
                self._wait_visible(found, timeout=attempt_timeout)
                return [found]
            attempts.append(("sid %s" % sid, _try_sid, lambda ids: ids[0]))
        if wc:
            wc_selector = build_wc_selector(**_coerce_dict(wc, "wc"))
            attempts.append(("wc %s" % wc_selector,
                             lambda: self._resolve(RESOLVE_WC_JS, selector_to_json(wc_selector),
                                                   "wc %s" % wc_selector, timeout=attempt_timeout),
                             lambda ids: self._pick_wc(ids, 0, "wc %s" % wc_selector)))
        if dom:
            dom_selector = build_dom_selector(**_coerce_dict(dom, "dom"))
            attempts.append(("dom %s" % dom_selector,
                             lambda: self._resolve(RESOLVE_DOM_JS, selector_to_json(dom_selector),
                                                   "dom %s" % dom_selector, timeout=attempt_timeout),
                             lambda ids: self._pick_wc(ids, 0, "dom %s" % dom_selector,
                                                       noun="DOM element")))
        if not attempts:
            raise ValueError("Resolve Ui5 With Fallback needs at least one of: "
                             "role selector parts, xpath=, sid=, wc=, dom=.")
        failures = []
        for position, (description, resolve, choose) in enumerate(attempts):
            try:
                found = resolve()
                if position > 0 and len(found) > 1:
                    raise AssertionError(
                        "ambiguous repair: %s controls match (%s%s), none is retained"
                        % (len(found), ", ".join(str(f) for f in found[:5]),
                           ", ..." if len(found) > 5 else ""))
                resolved = choose(found)
            except Exception as err:
                failures.append("%s -> %s" % (description, err))
                continue
            if position > 0:
                logger.warn(
                    "Localisateur réparé par fallback (%s) ; contrôle retenu : %s ; le "
                    "localisateur primaire a dérivé : %s. Mettre à jour resources/."
                    % (description, resolved, " ; ".join(failures)))
                record_healing("fiori", original=attempts[0][0], healed=description,
                               engine=description.split(" ", 1)[0], resolved=resolved)
            return resolved
        raise AssertionError(
            "No fallback resolved the control. Attempts: %s\n"
            "Every engine failed. Call Get Page Composition to see which "
            "technologies the page hosts and which engines or frames to "
            "try." % " ; ".join(failures))
