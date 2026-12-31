"""Mixin moteurs sid / wc / dom : les pages sans registre UI5 classique.

Le moteur *sid* (SAP GUI for HTML : le ``SID`` stable de ``lsdata``, plus
la perception du canal : `Webgui Is Present`, `Get Webgui Element Count`,
`List Webgui Menus` / `List Webgui Menu Items`), le
moteur *wc* (UI5 Web Components, tags scopes et shadow roots ouverts compris,
``name=`` lisant ``accessible-name`` / ``accessibleName``) et le moteur *dom*
generique (zones NON-SAP d'une page hybride : CSS + texte + role ARIA calcule
+ nom accessible + attributs).

Extrait de ``SapFioriLibrary.py`` (convention #13).
"""



from typing import TYPE_CHECKING, Any

from robot.api import logger
from robot.utils import timestr_to_secs

from sapfx_common.polling import poll_until
from sapfx_common.system_identity import webgui_identity
from sapfx_common.webgui_selection import selection_criteria

from .._ui5_js import (
    RESOLVE_DOM_JS,
    RESOLVE_WC_JS,
    WEBGUI_COUNT_PROBE_JS,
    WEBGUI_IDENTITY_PROBE_JS,
    WEBGUI_SELECTION_PROBE_JS,
    sid_xpath,
)
from .._ui5_runtime import (
    build_dom_selector,
    build_wc_selector,
    selector_to_json,
)
from ._base import accepted
from sapfx_common.gui_element_id import GuiElementIdInput


class EngineKeywords:
    """Mixin compose dans :class:`SapFioriLibrary` (voir ce module).
    Suppose la page active de Browser accessible via ``self._browser()``
    et la plomberie de ``_base.py`` disponible par composition."""

    if TYPE_CHECKING:
        # Contrat du composite, pour mypy seulement : les
        # keywords annotés font vérifier leurs corps.
        def _act_with_retry(self, *args: Any, **kwargs: Any) -> Any: ...
        def _browser(self, *args: Any, **kwargs: Any) -> Any: ...
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        poll_interval: float
        ui5_timeout: Any
        def _pick_wc(self, *args: Any, **kwargs: Any) -> Any: ...
        def _resolve(self, *args: Any, **kwargs: Any) -> Any: ...
        def _observe_requests(self) -> None: ...
        def _scoped_selector(self, *args: Any, **kwargs: Any) -> Any: ...
        def _type_into(self, *args: Any, **kwargs: Any) -> Any: ...
        def _wait_visible(self, *args: Any, **kwargs: Any) -> Any: ...

    # -- moteur 'sid' SAP WebGUI (SAP GUI for HTML) ---------------------------

    def resolve_sid(self, sid: GuiElementIdInput):
        """Rend le sélecteur d'un élément du WebGUI, à donner à un keyword de la bibliothèque Browser.

        Le WebGUI est une transaction SAP GUI classique affichée dans le navigateur. Pour cliquer,
        remplir, lire ou vérifier, `Click Sid`, `Fill Sid Input`, `Get Sid Value` et `Sid Should Be
        Visible` sont plus directs. Celui-ci sert aux gestes qu'ils ne couvrent pas : survoler
        (``Hover``), capturer un seul élément (``Take Screenshot``).

        Arguments :
        - ``sid`` : l'identifiant que l'élément porte dans SAP GUI, ``wnd[0]/tbar[1]/btn[8]`` par
          exemple.

        Rend un texte, ``xpath=...``. L'écran n'est pas consulté : un identifiant absent de la page
        donne quand même un sélecteur, et c'est le keyword de Browser qui échoue ensuite. Seul un
        identifiant mal formé échoue ici. Il commence par ``wnd[0]/``, ou par ``/app/`` quand il est
        complet.

        Exemple :
        | ${selector}=    `Resolve Sid`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME
        | Should Start With    ${selector}    xpath=
        """
        return self._scoped_selector(sid_xpath(sid))

    def click_sid(self, sid: GuiElementIdInput):
        """Clique sur un élément du WebGUI, désigné par l'identifiant qu'il porte dans SAP GUI.

        Pour une transaction SAP GUI classique affichée dans le navigateur (voir `Choisir le bon
        moteur`). Le keyword rend la main dès le clic, avant la réponse de SAP. Lire l'écran
        aussitôt, c'est lire celui d'avant : enchaîner avec `Wait For Ui5 Idle`, ou avec `Webgui
        Status Message Should Be` quand SAP répond par un message.

        Arguments :
        - ``sid`` : l'identifiant que l'élément porte dans SAP GUI, ``wnd[0]/tbar[1]/btn[8]`` par
          exemple.

        Attend l'élément le temps que la bibliothèque Browser accorde, puis échoue s'il est absent,
        masqué ou couvert. Une fenêtre modale ouverte couvre tout l'écran : `Dismiss Webgui Windows`
        la referme.

        Exemple :
        | `Click Sid`    wnd[0]/tbar[1]/btn[7]
        """
        self._observe_requests()
        self._browser().click(self.resolve_sid(sid))

    def fill_sid_input(self, sid: GuiElementIdInput, text):
        """Remplit un champ du WebGUI, désigné par l'identifiant qu'il porte dans SAP GUI.

        Pour une transaction SAP GUI classique affichée dans le navigateur (voir `Choisir le bon
        moteur`). Aucune touche n'est pressée après la saisie : un bouton cliqué par `Click Sid`
        envoie le champ à SAP. Pour lancer une transaction, `Run Webgui Transaction` remplit
        lui-même le champ de commande.

        Arguments :
        - ``sid`` : l'identifiant du champ dans SAP GUI, ``wnd[0]/usr/ctxtDATABROWSE-TABLENAME`` par
          exemple.
        - ``text`` : le texte à saisir. Il remplace le contenu du champ ; ``${EMPTY}`` le vide. Un
          mot de passe se donne avec le type ``Secret`` de Robot Framework, qui le garde hors du
          journal.

        Échoue quand le champ est absent ou n'accepte pas de saisie. Sur l'écran de sélection de
        SE16, les identifiants changent d'un utilisateur à l'autre : les lire d'abord avec `Get
        Webgui Selection Criteria`.

        Exemple :
        | `Fill Sid Input`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    T000
        """
        base = self.resolve_sid(sid)
        self._type_into(base, text)

    def sid_should_be_visible(self, sid: GuiElementIdInput, timeout=None):
        """Attend qu'un élément du WebGUI soit visible à l'écran, et échoue s'il ne l'est pas à temps.

        C'est la façon de vérifier que la bonne transaction ou le bon écran est affiché : prendre un
        élément que lui seul possède. ``wnd[1]`` désigne la première fenêtre modale, ce qui vérifie
        qu'elle s'est ouverte. Le contraire se vérifie avec `Sid Should Not Be Visible`.

        Arguments :
        - ``sid`` : l'identifiant que l'élément porte dans SAP GUI, ``wnd[0]/tbar[1]/btn[8]`` par
          exemple.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai de la bibliothèque
          Browser, et non celui de cette bibliothèque.

        L'élément est cherché dans la page affichée. Si le WebGUI est dans un cadre, y entrer
        d'abord (voir `Une application dans un cadre`).

        Exemple :
        | `Sid Should Be Visible`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME
        """
        self._wait_visible(self.resolve_sid(sid), timeout)

    def webgui_is_present(self):
        """Dit si une page WebGUI est affichée, sans jamais échouer.

        Le WebGUI est une transaction SAP GUI classique affichée dans le navigateur. Le keyword sert
        à choisir la suite d'un test selon la page obtenue, ou à constater la fin d'une session. Il
        n'a pas d'argument et lit la page tout de suite.

        Rend ``True`` ou ``False``. Un ``False`` a plusieurs causes possibles : la session est
        terminée, la page n'est pas encore chargée, elle ne répond pas, ou le WebGUI est dans un
        cadre où l'on n'est pas entré (voir `Une application dans un cadre`). Juste après une
        navigation, attendre plutôt un élément avec `Sid Should Be Visible`. Pour une application
        UI5, prendre `Ui5 Runtime Is Present`.

        Exemple :
        | ${webgui}=    `Webgui Is Present`
        | Should Be True    ${webgui}
        """
        try:
            return int(self._evaluate(WEBGUI_COUNT_PROBE_JS) or 0) > 0
        except Exception:      # noqa: BLE001 (sonde : jamais d'échec)
            return False

    def get_webgui_element_count(self, window=None):
        """Compte les éléments SAP d'une page WebGUI, ou ceux d'une de ses fenêtres.

        Sert surtout à constater un vide : 0 sur toute la page veut dire que la session SAP n'est
        plus affichée. La page est lue telle qu'elle est à cet instant, sans attente. Pour attendre
        qu'une fenêtre se ferme, prendre `Sid Should Not Be Visible` avec ``wnd[1]``.

        Arguments :
        - ``window`` : le numéro d'une fenêtre, ``1`` pour la première fenêtre modale. Seuls ses
          éléments visibles sont alors comptés. Sans lui, tous les éléments SAP de la page le sont,
          visibles ou non.

        Rend un nombre, 0 compris. Un 0 ne prouve pas que la session est finie : une page qui charge
        encore en rend un aussi. `Log Off Webgui Session` ferme la session et vérifie qu'elle l'est.

        Exemple :
        | ${elements}=    `Get Webgui Element Count`
        | Should Be True    ${elements} > 0
        """
        arg = None if window is None or str(window).strip() == "" \
            else str(int(window))
        return int(self._evaluate(WEBGUI_COUNT_PROBE_JS, arg=arg) or 0)

    def get_webgui_session_identity(self, timeout=None):
        """Lit le système, le mandant et l'utilisateur de la session WebGUI affichée.

        À appeler en début de test, avant toute écriture, pour prouver qu'on est sur le bon système.
        L'adresse ouverte ne le prouve pas : un serveur peut renvoyer le navigateur vers un autre.
        Le mandant (client) est la partie du système où la session travaille.

        Arguments :
        - ``timeout`` : combien de temps attendre que le bandeau de la page porte ces informations.
          Sans lui, une seule lecture a lieu, tout de suite.

        Rend un dictionnaire de textes : ``system_id``, ``client``, ``user``, ``transaction``,
        ``program`` et ``screen``. Sans ``timeout``, les valeurs sont vides tant que le bandeau
        n'est pas dessiné : donner ``20s`` par exemple juste après la connexion. Avec ``timeout``,
        le keyword échoue si le système n'est toujours pas lisible au bout du délai, ce qui arrive
        aussi quand la connexion n'a pas abouti.

        Exemple :
        | ${identity}=    `Get Webgui Session Identity`    timeout=30s
        | Should Be Equal    ${identity}[system_id]    A4H
        | Should Be Equal    ${identity}[client]    001
        """
        # deux systèmes d'un même hôte peuvent annoncer le même identifiant, et le service web de
        # l'un redirige vers le nom d'hôte virtuel que les deux partagent : viser le mauvais port
        # ouvre une session qui marche, sur l'autre système. D'où la lecture du bandeau plutôt que
        # de l'adresse.
        def read():
            brut = self._evaluate(WEBGUI_IDENTITY_PROBE_JS)
            return webgui_identity(brut if isinstance(brut, dict) else {})

        if timeout is None:
            identity = read()
            if not identity["system_id"]:
                logger.info("Aucun identifiant système dans le bandeau WebGUI : page sans session, "
                            "ou bandeau pas encore rendu. Pour l'attendre : timeout=30s.")
            return identity
        last: dict = {"identity": {}, "error": None}

        def rendered():
            try:
                last.update(identity=read(), error=None)
            except Exception as exc:    # noqa: BLE001 (page qui navigue : on re-sonde)
                last["error"] = exc
                return False
            return bool(last["identity"]["system_id"])

        if not poll_until(rendered, timestr_to_secs(timeout), step=self.poll_interval):
            raise AssertionError(
                "Aucun identifiant système dans le bandeau WebGUI après %s (lu : %s ; "
                "dernière erreur : %s). La connexion est-elle passée ? Si le WebGUI est "
                "dans une iframe, Set Ui5 Frame d'abord."
                % (timeout, last["identity"], last["error"]))
        return last["identity"]

    def get_webgui_selection_criteria(self):
        """Donne l'identifiant de chaque critère de l'écran de sélection de SE16, rangé par nom de
        champ.

        SE16 est la transaction qui affiche le contenu d'une table. Sur son écran de sélection, les
        champs de saisie sont numérotés (``I1-LOW``, ``I2-LOW``), et leur ordre dépend des critères
        que chaque utilisateur a choisis. Un identifiant écrit en dur dans un test peut donc remplir
        un autre critère sans aucune erreur. Lire d'abord les identifiants avec ce keyword, puis
        donner celui du champ voulu à `Fill Sid Input`.

        Le keyword n'a pas d'argument, lit la page tout de suite et ne modifie rien.

        Rend un dictionnaire : le nom technique du champ (``PRODUCT_ID``) donne l'identifiant de sa
        valeur basse (``wnd[0]/usr/ctxtI2-LOW``). Échoue quand aucun critère n'est reconnu, parce
        que l'écran de sélection n'est pas ouvert ou que les résultats sont déjà affichés, et quand
        deux libellés se disputent le même champ. L'écran doit afficher les noms techniques des
        champs, pas leurs libellés traduits.

        Exemple :
        | ${criteria}=    `Get Webgui Selection Criteria`
        | Dictionary Should Contain Key    ${criteria}    MTEXT
        """
        # l'ordre des critères suit le choix de champs, persistant par utilisateur, et le préfixe de
        # type varie d'un champ à l'autre (``txtI1-LOW`` pour NODE_KEY, ``ctxtI2-LOW`` pour
        # PRODUCT_ID). La carte est donc dérivée de la page, jamais gravée.
        brut = self._evaluate(WEBGUI_SELECTION_PROBE_JS)
        perception = brut if isinstance(brut, dict) else {}
        criteres = selection_criteria(perception.get("labels") or [],
                                      perception.get("fields") or [])
        if not criteres:
            raise AssertionError(
                "get_webgui_selection_criteria : aucun critère de sélection "
                "technique sur la page courante (%d champ(s) et %d libellé(s) "
                "perçus). Ouvrir l'écran de sélection SE16 d'abord (Display "
                "WebGui Table Contents s'arrête, lui, sur la grille de "
                "résultats), et vérifier la portée de frame courante avec "
                "Get Page Composition."
                % (len(perception.get("fields") or []),
                   len(perception.get("labels") or [])))
        return criteres

    # -- moteur Web Components (pages UI5 Web Components, hors registre UI5) ---

    def resolve_wc_control(self, index: int = 0, **selector_parts):
        """Attend un composant UI5 Web Components et rend son sélecteur, à donner à un keyword de la
        bibliothèque Browser.

        Les UI5 Web Components sont les balises HTML qui commencent par ``ui5-``. Une application
        SAP Fiori classique n'en est pas faite : pour elle, prendre `Resolve Ui5 Control` (voir
        `Choisir le bon moteur`). Pour cliquer, remplir ou lire, `Click Wc Control`, `Fill Wc Input`
        et `Get Wc Text` sont plus directs. Celui-ci sert aux autres gestes : survoler (``Hover``),
        lire un état (``Get Element States``), déposer un fichier.

        Arguments :
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``selector_parts`` : ce qui désigne le composant, en arguments nommés : ``tag=Button``,
          ``text=``, ``name=``, ``properties=``, ``id=`` ou ``idSuffix=`` (voir `Choisir le bon
          moteur`).

        Rend un texte, ``css=...``. Seuls les composants visibles sont vus. ``tag=Button`` ne prend
        que ce composant-là, jamais ``ButtonBadge``. Échoue quand rien ne correspond à la fin du
        délai, ou quand ``index`` dépasse le nombre trouvé. Ne pas garder le sélecteur après un
        changement de page : il décrit une place, qu'un autre composant peut occuper.

        Exemple :
        | ${selector}=    `Resolve Wc Control`    tag=Button    name=Settings
        | Should Start With    ${selector}    css=[id="sdk---app--aboutMenuButton"]
        """
        selector = build_wc_selector(**selector_parts)
        description = "wc %s" % selector
        paths = self._resolve(RESOLVE_WC_JS, selector_to_json(selector), description)
        if not paths:
            raise AssertionError(
                "No ui5-* web component matched %s on the current page. This engine "
                "scans custom elements (tag prefix ui5-), open shadow roots included, "
                "and tag= designates one component (Button is not ButtonBadge). For a classic "
                "UI5 app, use Resolve Ui5 Control instead." % (selector,))
        return self._pick_wc(paths, int(index), description)

    def wc_control_should_be_visible(self, *, timeout=None, **selector_parts):
        """Attend qu'un composant UI5 Web Components soit visible, et échoue s'il ne l'est pas à temps.

        Ces composants sont les balises HTML qui commencent par ``ui5-``. Pour un contrôle UI5
        classique, prendre `Ui5 Control Should Be Visible` ; pour vérifier une disparition, `Wc
        Control Should Not Be Visible`.

        Arguments :
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).
        - ``selector_parts`` : ce qui désigne le composant, en arguments nommés : ``tag=Button``,
          ``text=``, ``name=``, ``properties=``, ``id=`` ou ``idSuffix=`` (voir `Choisir le bon
          moteur`).

        Un seul composant visible qui correspond suffit : pour en exiger un nombre précis, lire `Get
        Wc Match Count`.

        Exemple :
        | `Wc Control Should Be Visible`    tag=Button    text=Button Text
        """
        selector = build_wc_selector(**selector_parts)
        paths = self._resolve(RESOLVE_WC_JS, selector_to_json(selector), "wc %s" % selector, timeout)
        if not paths:
            raise AssertionError(
                "Expected a ui5-* web component matching %s, found none." % (selector,))

    def get_wc_match_count(self, **selector_parts):
        """Compte les composants UI5 Web Components visibles qui correspondent à une description.

        Ces composants sont les balises HTML qui commencent par ``ui5-``. La page est lue telle
        qu'elle est à cet instant : le keyword n'attend pas. Pour attendre qu'un composant
        apparaisse ou parte, prendre `Wc Control Should Be Visible` ou `Wc Control Should Not Be
        Visible`.

        Arguments :
        - ``selector_parts`` : ce qui désigne les composants, en arguments nommés : ``tag=Button``,
          ``text=``, ``name=``, ``properties=``, ``id=`` ou ``idSuffix=`` (voir `Choisir le bon
          moteur`).

        Rend un nombre, 0 compris. Un 0 ne prouve pas une absence : une page qui charge encore en
        rend un aussi, et un composant présent mais masqué n'est pas compté.

        Exemple :
        | ${buttons}=    `Get Wc Match Count`    tag=Button
        | Should Be Equal As Integers    ${buttons}    1
        """
        selector = build_wc_selector(**selector_parts)
        paths = self._evaluate(RESOLVE_WC_JS, arg=selector_to_json(selector)) or []
        return len(paths)

    def click_wc_control(self, index: int = 0, **selector_parts):
        """Clique sur un composant UI5 Web Components.

        Ces composants sont les balises HTML qui commencent par ``ui5-``. Sur une application SAP
        Fiori classique, prendre `Click Ui5 Control`. Le composant est attendu, puis cliqué ; si la
        page se redessine à ce moment, il est cherché de nouveau. Le keyword n'attend pas l'effet du
        clic : enchaîner avec `Wait For Ui5 Idle`.

        Arguments :
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``selector_parts`` : ce qui désigne le composant, en arguments nommés : ``tag=Button``,
          ``text=``, ``name=``, ``properties=``, ``id=`` ou ``idSuffix=`` (voir `Choisir le bon
          moteur`).

        Échoue quand rien ne correspond, ou quand le clic n'aboutit pas : le message porte la
        dernière erreur. Quand plusieurs composants correspondent, leur nombre est écrit dans le
        journal.

        Exemple :
        | `Click Wc Control`    tag=Button    name=Settings
        | ${popups}=    `Get Ui5 Open Popups`
        | Should Be Equal    ${popups}[0][technology]    wc
        """
        self._act_with_retry(
            lambda: self._browser().click(
                self.resolve_wc_control(index=index, **selector_parts)),
            "click wc %s" % (selector_parts or "index %s" % index))

    def fill_wc_input(self, text, index: int = 0, **selector_parts):
        """Remplit un champ de saisie UI5 Web Components.

        Ces composants sont les balises HTML qui commencent par ``ui5-`` : ``ui5-input``,
        ``ui5-textarea``... Pour un champ d'application SAP Fiori classique, prendre `Fill Ui5
        Input`. Le keyword attend le composant et tape dans le champ qu'il contient.

        Arguments :
        - ``text`` : le texte à saisir. Il remplace le contenu du champ ; ``${EMPTY}`` le vide. Un
          mot de passe se donne avec le type ``Secret`` de Robot Framework, qui le garde hors du
          journal.
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``selector_parts`` : ce qui désigne le composant, en arguments nommés : ``tag=Input``,
          ``text=``, ``name=``, ``properties=``, ``id=`` ou ``idSuffix=`` (voir `Choisir le bon
          moteur`).

        Aucune touche n'est pressée ensuite : une application qui réagit à Entrée attend encore, et
        ``Keyboard Key`` de la bibliothèque Browser presse la touche. Échoue quand le composant ne
        contient pas de champ de saisie, et tout de suite quand il en contient plusieurs : le
        message donne leurs identifiants, à passer à `Fill Dom Input`.

        Exemple :
        | `Fill Wc Input`    ElementRegistry    tag=ShellBarSearch
        | `Fill Wc Input`    ${EMPTY}    tag=ShellBarSearch
        """
        def _fill():
            selector = build_wc_selector(**selector_parts)
            paths = self._resolve(RESOLVE_WC_JS, selector_to_json(selector),
                                  "wc %s" % selector)
            path = self._pick_id(paths, int(index), "wc %s" % selector,
                                 noun="web component")
            self._type_into(self._scoped_selector("css=%s input, %s textarea" % (path, path)), text)
        self._act_with_retry(_fill, "fill wc %s" % (selector_parts or "index %s" % index))

    def get_wc_text(self, index: int = 0, **selector_parts):
        """Lit le texte affiché par un composant UI5 Web Components.

        Ces composants sont les balises HTML qui commencent par ``ui5-``. Pour un contrôle UI5
        classique, prendre `Get Ui5 Text`. Le composant est attendu avant la lecture, mais son texte
        est lu une seule fois : s'il doit changer après un geste, enchaîner d'abord avec `Wait For
        Ui5 Idle`.

        Arguments :
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``selector_parts`` : ce qui désigne le composant, en arguments nommés : ``tag=Button``,
          ``text=``, ``name=``, ``properties=``, ``id=`` ou ``idSuffix=`` (voir `Choisir le bon
          moteur`).

        Rend un texte, vide quand le composant n'en affiche pas. Le contenu tapé dans un champ de
        saisie n'en fait pas partie.

        Exemple :
        | ${label}=    `Get Wc Text`    tag=Button
        | Should Be Equal    ${label}    Button Text
        """
        return self._browser().get_text(self.resolve_wc_control(index=index, **selector_parts))

    # -- moteur DOM générique (zones non-SAP d'une page hybride) ---------------

    def resolve_dom_element(self, index: int = 0, **selector_parts):
        """Attend un élément HTML ordinaire et rend son sélecteur, à donner à un keyword de la
        bibliothèque Browser.

        Pour les zones qui ne sont pas faites de contrôles SAP : une page de connexion, un composant
        maison dans une application. Pour le reste, les autres familles de keywords décrivent mieux
        la page ; `Get Page Composition` dit laquelle prendre. Pour cliquer, remplir ou lire, `Click
        Dom Element`, `Fill Dom Input` et `Get Dom Text` sont plus directs.

        Arguments :
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``selector_parts`` : ce qui désigne l'élément, en arguments nommés : ``role=``, ``name=``,
          ``text=``, ``tag=``, ``css=``, ``properties=``, ``id=`` ou ``idSuffix=`` (voir `Choisir le
          bon moteur`).

        Le couple ``role=button`` et ``name=Enregistrer`` désigne l'élément comme un lecteur d'écran
        l'annonce, sans rien dire du HTML. Un ``text=`` donné seul désigne l'élément le plus profond
        qui porte ce texte, jamais les blocs autour. Une partie du texte suffit : ajouter ``role=``
        ou ``tag=`` quand plusieurs éléments la portent.

        Rend un texte, ``css=...``. Seuls les éléments visibles sont vus. Échoue quand rien ne
        correspond à la fin du délai. Un ``css=`` mal écrit échoue tout de suite, avec la raison du
        navigateur.

        Exemple :
        | ${selector}=    `Resolve Dom Element`    role=textbox    name=User
        | Should Be Equal    ${selector}    css=[id="sap-user"]
        """
        selector = build_dom_selector(**selector_parts)
        description = "dom %s" % selector
        paths = self._resolve(RESOLVE_DOM_JS, selector_to_json(selector), description)
        if not paths:
            raise AssertionError(
                "No DOM element matched %s on the current page (an invalid css= "
                "value also yields zero matches). For a SAP region, use the "
                "dedicated engine instead. Call Get Page Composition to see "
                "which technologies this page hosts." % (selector,))
        return self._pick_wc(paths, int(index), description, noun="DOM element")

    def dom_element_should_be_visible(self, *, timeout=None, **selector_parts):
        """Attend qu'un élément HTML ordinaire soit visible, et échoue s'il ne l'est pas à temps.

        Pour les zones qui ne sont pas faites de contrôles SAP, une page de connexion par exemple.
        Pour un contrôle UI5, prendre `Ui5 Control Should Be Visible` ; pour vérifier une
        disparition, `Dom Element Should Not Be Visible`.

        Arguments :
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).
        - ``selector_parts`` : ce qui désigne l'élément, en arguments nommés : ``role=``, ``name=``,
          ``text=``, ``tag=``, ``css=``, ``properties=``, ``id=`` ou ``idSuffix=`` (voir `Choisir le
          bon moteur`).

        ``text=`` donné seul est satisfait dès que le texte est affiché quelque part dans la page.
        Pour vérifier un bouton ou un titre, ajouter ``role=`` ou ``tag=``. Un ``css=`` mal écrit
        échoue tout de suite.

        Exemple :
        | `Dom Element Should Be Visible`    role=button    name=Log On
        """
        selector = build_dom_selector(**selector_parts)
        paths = self._resolve(RESOLVE_DOM_JS, selector_to_json(selector),
                              "dom %s" % selector, timeout)
        if not paths:
            raise AssertionError(
                "Expected a DOM element matching %s, found none." % (selector,))

    def get_dom_match_count(self, **selector_parts):
        """Compte les éléments HTML visibles qui correspondent à une description.

        Pour les zones qui ne sont pas faites de contrôles SAP ; pour des contrôles UI5, prendre
        `Get Ui5 Match Count`. La page est lue telle qu'elle est à cet instant : le keyword n'attend
        pas. Pour attendre une apparition ou une disparition, prendre `Dom Element Should Be
        Visible` ou `Dom Element Should Not Be Visible`.

        Arguments :
        - ``selector_parts`` : ce qui désigne les éléments, en arguments nommés : ``role=``,
          ``name=``, ``text=``, ``tag=``, ``css=``, ``properties=``, ``id=`` ou ``idSuffix=`` (voir
          `Choisir le bon moteur`).

        Rend un nombre, 0 compris. Un 0 ne prouve pas une absence : une page qui charge encore en
        rend un aussi. ``text=`` donné seul compte les éléments les plus profonds qui portent ce
        texte ; avec un autre critère, les blocs qui le contiennent comptent aussi. Échoue sur un
        ``css=`` mal écrit.

        Exemple :
        | ${fields}=    `Get Dom Match Count`    role=textbox
        | Should Be True    ${fields} >= 2
        """
        selector = build_dom_selector(**selector_parts)
        paths = accepted(self._evaluate(RESOLVE_DOM_JS, arg=selector_to_json(selector))) or []
        return len(paths)

    def click_dom_element(self, index: int = 0, **selector_parts):
        """Clique sur un élément HTML ordinaire, qui n'est pas un contrôle SAP.

        Le bouton d'une page de connexion en est l'exemple courant. Sur une application SAP Fiori,
        prendre `Click Ui5 Control`. L'élément est attendu, puis cliqué ; si la page se redessine à
        ce moment, il est cherché de nouveau. Le keyword n'attend pas l'effet du clic : enchaîner
        avec `Wait For Ui5 Idle`.

        Arguments :
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``selector_parts`` : ce qui désigne l'élément, en arguments nommés : ``role=``, ``name=``,
          ``text=``, ``tag=``, ``css=``, ``properties=``, ``id=`` ou ``idSuffix=`` (voir `Choisir le
          bon moteur`).

        Préférer ``role=button`` avec ``name=`` à ``text=`` seul, qu'un titre ou un paragraphe peut
        porter avant le bouton. Échoue quand rien ne correspond, ou quand le clic n'aboutit pas : le
        message porte la dernière erreur.

        Exemple :
        | `Click Dom Element`    role=button    name=Log On
        """
        self._act_with_retry(
            lambda: self._browser().click(
                self.resolve_dom_element(index=index, **selector_parts)),
            "click dom %s" % (selector_parts or "index %s" % index))

    def fill_dom_input(self, text, index: int = 0, **selector_parts):
        """Remplit un champ de saisie HTML ordinaire, celui d'une page de connexion par exemple.

        La page de connexion d'un système ABAP est du HTML, pas une application UI5 : c'est ici que
        se remplissent son utilisateur et son mot de passe. Pour un champ d'application SAP Fiori,
        prendre `Fill Ui5 Input`. Pour la page d'un fournisseur d'identité (SAP Cloud Identity,
        Microsoft Entra ID), `Log In Via Identity Provider` fait toute la connexion.

        Arguments :
        - ``text`` : le texte à saisir. Il remplace le contenu du champ ; ``${EMPTY}`` le vide. Un
          mot de passe se donne avec le type ``Secret`` de Robot Framework, qui le garde hors du
          journal.
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``selector_parts`` : ce qui désigne le champ, en arguments nommés : ``role=``, ``name=``,
          ``text=``, ``tag=``, ``css=``, ``properties=``, ``id=`` ou ``idSuffix=`` (voir `Choisir le
          bon moteur`). Désigner le champ lui-même, ou un bloc qui n'en contient qu'un.

        Si la page reprend le curseur pendant la frappe, la saisie est recommencée dans le bon
        champ. Aucune touche n'est pressée ensuite : le formulaire part au clic sur son bouton,
        `Click Dom Element`. Échoue quand le champ est introuvable ou refuse la saisie, et tout de
        suite quand le bloc désigné porte plusieurs champs : le message donne leurs identifiants.

        Exemple :
        | `Fill Dom Input`    DEVELOPER    role=textbox    name=User
        | `Fill Dom Input`    ${SAP_PASSWORD}    role=textbox    name=Password
        """
        def _fill():
            selector = build_dom_selector(**selector_parts)
            paths = self._resolve(RESOLVE_DOM_JS, selector_to_json(selector),
                                  "dom %s" % selector)
            path = self._pick_id(paths, int(index), "dom %s" % selector,
                                 noun="DOM element")
            self._type_into(
                self._scoped_selector(
                    "css=%s:is(input, textarea), %s input, %s textarea"
                    % (path, path, path)), text)
        self._act_with_retry(_fill, "fill dom %s" % (selector_parts or "index %s" % index))

    def get_dom_text(self, index: int = 0, **selector_parts):
        """Lit le texte affiché par un élément HTML ordinaire, qui n'est pas un contrôle SAP.

        Pour un contrôle UI5, prendre `Get Ui5 Text`. L'élément est attendu avant la lecture, mais
        son texte est lu une seule fois : s'il doit changer après un geste, enchaîner d'abord avec
        `Wait For Ui5 Idle`.

        Arguments :
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``selector_parts`` : ce qui désigne l'élément, en arguments nommés : ``role=``, ``name=``,
          ``text=``, ``tag=``, ``css=``, ``properties=``, ``id=`` ou ``idSuffix=`` (voir `Choisir le
          bon moteur`).

        Rend un texte, qui réunit tout ce que l'élément affiche : pour un titre seul, désigner le
        titre et non son cadre. Sur un champ de saisie, c'est son contenu. Échoue quand rien ne
        correspond à la fin du délai.

        Exemple :
        | ${label}=    `Get Dom Text`    role=button    name=Log On
        | Should Start With    ${label}    Log On
        """
        return self._browser().get_text(self.resolve_dom_element(index=index, **selector_parts))
