"""SapFioriLibrary : automatisation SAP Fiori / S/4HANA web avec support UI5.

Phase 2 du projet. Une bibliothèque Robot Framework légère qui s'utilise *aux côtés* de
la bibliothèque Browser (Playwright) : Browser gère la page et effectue les clics/saisies ;
cette bibliothèque convertit un *sélecteur de contrôle UI5* stable (par type de contrôle
+ propriétés, ou par un *UI5 XPath* hiérarchique) en cible DOM utilisable par Browser.

La résolution s'appuie sur un bundle JS injecté (`_ui5_js.py`) qui construit un arbre
reflétant la hiérarchie des contrôles UI5 et y effectue les correspondances. Les techniques
d'arbre, de XPath et de correspondance de propriétés sont portées depuis playwright-sap
(Apache-2.0) ; voir le fichier NOTICE du projet.

Validé de bout en bout contre le OpenUI5 Demo Kit public avec Robot Framework 7.4
et Browser 20 (voir `tests/robot/fiori_smoke.robot`).

Utilisation dans une suite::

    Library    Browser
    Library    SapFioriLibrary

    New Browser    chromium    headless=False
    New Page       https://sdk.openui5.org/
    ${sel}=    Resolve Ui5 Control     controlType=sap.m.Button    properties={'text': 'Download'}
    ${sel}=    Resolve Ui5 By Xpath    //Page//Button[@text='Download']
    Click      ${sel}

La couche métier (`resources/fiori_keywords.resource`) encapsule ceci afin que les tests
se lisent de la même façon que du côté ECC : voir `docs/fiori-architecture.md`.
"""

from typing import TYPE_CHECKING, Any, ClassVar

from robot.utils import timestr_to_secs

from sapfx_common.argument_types import CONVERTERS as ARGUMENT_TYPES
from sapfx_common.gui_element_id import GuiElementId
from sapfx_common.library_extension import extend_library
from sapfx_common.robot_args import NameList
from sapfx_common.session_context import current_execution_namespace
from sapfx_common.vkeys import VirtualKey

from .keywords import (
    AbsenceKeywords,
    ActionKeywords,
    CheckedStateKeywords,
    CompositionKeywords,
    ControlWaitKeywords,
    DropdownKeywords,
    EngineKeywords,
    FieldKeywords,
    FioriBase,
    FlpKeywords,
    FlpLogoffKeywords,
    FlpServiceKeywords,
    FlpSpacesKeywords,
    FlpTileKeywords,
    FlpTileRefreshKeywords,
    FrameKeywords,
    LocatorKeywords,
    MessageWaitKeywords,
    PageHeaderMixin,
    PageWaitKeywords,
    PerceptionKeywords,
    PopupKeywords,
    StateKeywords,
    TabBarKeywords,
    TableFullReadKeywords,
    TableKeywords,
    TableRowFieldKeywords,
    TableRowKeywords,
    ToastKeywords,
    ValueHelpKeywords,
    WebguiFieldKeywords,
    WebguiGridFullReadKeywords,
    WebguiGridRowKeywords,
    WebguiValueHelpKeywords,
    WebguiGridScrollMixin,
    WebguiKeyKeywords,
    WebguiLogoffKeywords,
    WebguiMenuKeywords,
    WebguiStatusKeywords,
    WebguiTransactionKeywords,
    WebguiValueKeywords,
)


class SapFioriLibrary(FrameKeywords, LocatorKeywords, PageHeaderMixin, PageWaitKeywords, ControlWaitKeywords,
                      AbsenceKeywords, PopupKeywords, ToastKeywords, MessageWaitKeywords, EngineKeywords,
                      CompositionKeywords, FieldKeywords, ActionKeywords, CheckedStateKeywords,
                      DropdownKeywords, ValueHelpKeywords, TabBarKeywords,
                      TableFullReadKeywords, TableRowFieldKeywords, TableRowKeywords, TableKeywords,
                      StateKeywords, PerceptionKeywords, FlpKeywords,
                      FlpServiceKeywords, FlpSpacesKeywords, FlpTileKeywords,
                      FlpTileRefreshKeywords, FlpLogoffKeywords,
                      WebguiMenuKeywords, WebguiFieldKeywords, WebguiKeyKeywords, WebguiLogoffKeywords,
                      WebguiGridFullReadKeywords, WebguiGridRowKeywords, WebguiGridScrollMixin, WebguiValueHelpKeywords,
                      WebguiStatusKeywords, WebguiTransactionKeywords, WebguiValueKeywords, FioriBase):
    """Teste SAP dans un navigateur : les applications SAP Fiori, leur launchpad et SAP GUI for HTML (WebGUI).

    Elle travaille avec la bibliothèque Browser (Playwright). Browser ouvre la page et fait les gestes ; celle-ci trouve les
    contrôles SAP dans la page et les attend. Les deux s'importent dans la même suite.

    == Premiers pas ==
    | Library    Browser
    | Library    SapFioriLibrary

    | New Browser    chromium    headless=False
    | New Page    https://sdk.openui5.org/test-resources/sap/m/demokit/cart/webapp/index.html
    | `Wait For Ui5 Ready`
    | `Click Ui5 Control`    controlType=sap.m.StandardListItem    properties={'title': 'Accessories'}
    | `Wait For Ui5 Idle`
    | ${count}=    `Get Ui5 Match Count`    controlType=sap.m.ObjectListItem
    | Should Be True    ${count} > 0

    Cette boutique est une démonstration publique d'OpenUI5 : l'exemple se joue sans système SAP. Il ouvre la catégorie
    _Accessories_ et vérifie que des produits s'affichent.

    == Désigner un contrôle UI5 ==
    Une page SAP Fiori est faite de contrôles UI5 : un bouton, un champ, une table. Chacun a un type (``sap.m.Button``) et
    des propriétés (``text``). Les keywords dont le nom porte ``Ui5`` trouvent un contrôle par ce qu'il est, jamais par le
    HTML qui le dessine et qui change d'une version à l'autre. Là où un keyword prend ``selector_parts``, donner un ou
    plusieurs de ces arguments nommés :
    - ``label`` : le nom qu'on lit à l'écran : le libellé d'un champ, le texte d'un bouton, l'infobulle d'une icône.
      ``label=Country`` désigne le champ dont le libellé est « Country: », et pas ce libellé. Le nom entier, sans tenir
      compte des majuscules, des deux-points ni de l'astérisque ; ``/^Country/`` se lit comme une expression régulière.
      Il doit désigner un seul contrôle visible : l'échec donne les candidats, ou le nom le plus proche.
    - ``controlType`` : le type, en entier (``sap.m.Button``) ou en court (``Button``).
    - ``properties`` : les propriétés et les valeurs attendues, ``{'text': 'Save'}``. Une partie du texte suffit, sans tenir
      compte des majuscules ; ``/^Save$/`` se lit comme une expression régulière.
    - ``id`` : l'identifiant exact du contrôle.
    - ``idSuffix`` : la fin de l'identifiant. Dans une application SAP Fiori elements, c'est la partie stable,
      ``fe::FilterBar::Travel-btnSearch`` par exemple.
    - ``bindingPath`` : la donnée que le contrôle affiche,
      ``{'path': '/ProductCategories', 'propertyPath': 'CategoryName'}`` pour les catégories de cette boutique. ``path``
      est le chemin dans le modèle, ou une partie ; ``propertyPath`` est la propriété, celle du modèle ou celle du
      contrôle (``title``). L'un des deux suffit.
    - ``viewId`` : seulement les contrôles de cette vue.
    - ``containedIn`` : seulement les contrôles dessinés à l'intérieur du contrôle qui porte cet identifiant.

    Quand plusieurs contrôles correspondent, ``index`` dit lequel prendre, à partir de 0 ; le nombre trouvé est écrit dans
    le journal. Les textes sont traduits dans la langue du navigateur : une clé, une fin d'identifiant ou une propriété du
    modèle survit à un changement de langue, le texte d'un bouton non. `Get Ui5 Page Tree` liste les contrôles de la page
    avec leur type, leur identifiant et leurs textes, et `Get Ui5 Ids` ceux qui correspondent à une description.

    == Choisir le bon moteur ==
    Des pages qui se ressemblent peuvent être faites de technologies différentes, et chacune a ses keywords. `Get Page
    Composition` dit lesquelles sont présentes dans la page et quoi prendre pour chaque zone.
    - *Contrôles UI5*, la plupart des applications SAP Fiori : les keywords avec ``Ui5``. `Resolve Ui5 By Xpath` et `Click
      Ui5 By Xpath` prennent un chemin dans l'arbre des contrôles à la place d'une description.
    - *WebGUI*, une transaction classique dans le navigateur : `Fill Webgui Fields` et `Read Webgui Fields` prennent
      le libellé des champs, les keywords avec ``Sid`` l'identifiant que le même élément porte dans SAP GUI,
      ``wnd[0]/usr/ctxtDATABROWSE-TABLENAME``.
    - *UI5 Web Components*, des balises HTML qui commencent par ``ui5-`` : les keywords avec ``Wc``. Leurs
      ``selector_parts`` sont ``tag`` (``Button``), ``text``, ``name`` (le nom qu'annonce un lecteur d'écran),
      ``properties``, ``id`` et ``idSuffix``.
    - *Tout autre HTML* : les keywords avec ``Dom``. Leurs ``selector_parts`` sont ``role`` (``button``, ``textbox``...),
      ``name``, ``text``, ``tag``, ``css``, ``properties``, ``id`` et ``idSuffix``.

    == Attendre la page ==
    Une page SAP Fiori se dessine en plusieurs fois, avec des allers-retours vers le serveur. Les keywords qui cherchent un
    contrôle l'attendent, 15 secondes au plus par défaut : ``ui5_timeout`` à l'import de la bibliothèque, ou `Set Ui5
    Timeout`. Quelques-uns lisent la page à l'instant, et le disent. Après un geste, `Wait For Ui5 Idle` attend que les
    requêtes soient finies et que plus rien ne charge. Un délai s'écrit comme partout dans Robot Framework : ``10s``,
    ``500 ms``, ``2 min``.

    == Une barre de filtres repliée ==
    Une page SAP Fiori replie son en-tête, donc la barre de filtres d'une liste, quand on descend dans la liste. Un clic,
    une saisie ou `Get Ui5 Text` sur ce qu'elle porte la déplient d'abord, comme on le ferait à la main. `Read Ui5 Fields`
    lit ses champs sans la déplier. `Ui5 Control Should Be Visible` échoue sur ce qu'elle cache, et le dit.

    == Une application dans un cadre ==
    SAP Build Work Zone ouvre chaque application dans un cadre (``iframe``), une page dans la page. Les keywords n'y trouvent
    rien tant qu'on ne leur dit pas d'y chercher : `Push Ui5 App Frame` entre dans le cadre de l'application affichée, `Pop
    Ui5 Frame` en ressort.
    """

    __version__ = "0.8.9"
    ROBOT_LIBRARY_SCOPE = "SUITE"
    ROBOT_LIBRARY_DOC_FORMAT = "ROBOT"
    # Types métier d'arguments (backlog 2.75) : Robot convertit, Libdoc publie
    # le type avec sa documentation et les formes d'entrée acceptées.
    ROBOT_LIBRARY_CONVERTERS: ClassVar[dict[Any, Any]] = {
        NameList: NameList.from_value, GuiElementId: GuiElementId.from_value,
        VirtualKey: VirtualKey.from_value, **ARGUMENT_TYPES}

    def _context_state(self):
        namespace = current_execution_namespace()
        return self._state_by_namespace.setdefault(namespace, {})

    @property
    def _frame_stack(self):
        return self._context_state().setdefault("frame_stack", [])

    @property
    def _ui5_frame(self):
        """Portée de frame courante : chaîne ``a >>> b`` (frames imbriquées,
        pile `Push Ui5 Frame`) ou ``None`` (page principale)."""
        stack = self._frame_stack
        return " >>> ".join(stack) if stack else None

    @_ui5_frame.setter
    def _ui5_frame(self, value):
        # compat : assigner une valeur remplace TOUTE la pile (Set Ui5 Frame).
        self._context_state()["frame_stack"] = [value] if value else []

    @property
    def _last_page_tree(self):
        return self._context_state().get("last_page_tree")

    @_last_page_tree.setter
    def _last_page_tree(self, value):
        self._context_state()["last_page_tree"] = value

    def __init__(self, ui5_timeout="15s", poll_interval="0.25s"):
        """``ui5_timeout`` définit la durée pendant laquelle la résolution sonde la présence
        d'un contrôle (rendu de manière asynchrone) avant d'abandonner.

        ``poll_interval`` est le délai entre deux sondages (résolution de contrôle,
        arbre UI5, retry anti *stale element*) : la valeur par défaut convient à un
        navigateur local, mais un environnement distant/plus lent (CI partagée,
        Fiori sur un serveur éloigné) peut bénéficier d'un intervalle plus large
        pour réduire le nombre d'aller-retours JS inutiles."""
        self.ui5_timeout = ui5_timeout
        self.poll_interval = timestr_to_secs(poll_interval)
        self._state_by_namespace = {}
        self._ui5_frame = None
        self._last_page_tree = None


if not TYPE_CHECKING:
    # Les keywords de l'atelier s'ajoutent ici quand ``_extension`` existe (dépôt
    # privé) ; la distribution publique n'a pas ce module et garde la classe telle
    # quelle.
    SapFioriLibrary = extend_library(SapFioriLibrary, __package__)
