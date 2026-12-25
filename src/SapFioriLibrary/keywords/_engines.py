"""Mixin moteurs sid / wc / dom : les pages sans registre UI5 classique.

Le moteur *sid* (SAP GUI for HTML : le ``SID`` stable de ``lsdata``, plus
la perception du canal : `Webgui Is Present`, `Get Webgui Element Count`,
`List Webgui Menus` / `List Webgui Menu Items`), le
moteur *wc* (UI5 Web Components en light-DOM, tags scopes compris,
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
    WEBGUI_MENU_ITEMS_PROBE_JS,
    WEBGUI_MENUS_PROBE_JS,
    WEBGUI_SELECTION_PROBE_JS,
    sid_xpath,
)
from .._ui5_runtime import (
    build_dom_selector,
    build_wc_selector,
    selector_to_json,
)
from sapfx_common.gui_element_id import GuiElementIdInput

_MENU_BUTTON_SUFFIX = "-BtnChoiceMenu"      # le bouton rendu d'un menu de la barre WebGUI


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
        def _scoped_selector(self, *args: Any, **kwargs: Any) -> Any: ...
        def _type_into(self, *args: Any, **kwargs: Any) -> Any: ...
        def _wait_visible(self, *args: Any, **kwargs: Any) -> Any: ...

    # -- moteur 'sid' SAP WebGUI (SAP GUI for HTML) ---------------------------

    def resolve_sid(self, sid: GuiElementIdInput):
        """Résout un élément *SAP WebGUI* par son ``SID`` stable vers un sélecteur
        Browser. Le SID est l'identifiant de script SAP GUI (``wnd[0]/usr/ctxtVBAK-VBELN``)
        porté dans l'attribut ``lsdata`` de l'élément sur les pages WebGUI classiques /
        SAP GUI for HTML, *pas* Fiori/UI5. Retourne un sélecteur ``xpath=``.
        Respecte `Set Ui5 Frame` (page WebGUI embarquée dans un launchpad).

        Le sélecteur vise l'élément porteur le plus profond : dans une table
        control, le WebGUI pose le SID d'une cellule sur la cellule ``TD`` ET sur
        son contenu, et c'est le contenu qui est désigné (une seule correspondance,
        là où le mode strict de Browser en refusait deux). Deux éléments distincts
        non emboîtés portant le même SID restent une ambiguïté que Browser signale.

        Exemple :
        | ${selector}=    `Resolve Sid`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME
        | Should Start With    ${selector}    xpath=
        """
        return self._scoped_selector(sid_xpath(sid))

    def click_sid(self, sid: GuiElementIdInput):
        """Clique sur un élément SAP WebGUI par son SID.

        Exemple :
        | `Click Sid`    wnd[0]/tbar[1]/btn[7]
        """
        self._browser().click(self.resolve_sid(sid))

    def fill_sid_input(self, sid: GuiElementIdInput, text):
        """Remplit un champ de saisie SAP WebGUI (par SID) avec ``text``, qui
        accepte le type ``Secret`` : sa valeur n'est jamais journalisée.

        Exemple :
        | `Fill Sid Input`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    T000
        """
        base = self.resolve_sid(sid)
        self._type_into(base, text)

    def sid_should_be_visible(self, sid: GuiElementIdInput):
        """Vérifie qu'un élément SAP WebGUI avec le SID donné est visible.

        Exemple :
        | `Sid Should Be Visible`    wnd[0]/usr/ctxtDATABROWSE-TABLENAME
        """
        self._wait_visible(self.resolve_sid(sid))

    def webgui_is_present(self):
        """Y a-t-il une page *WebGUI* (SAP GUI for HTML) rendue dans la
        portée courante ? Retourne ``True`` / ``False``, jamais d'échec : une
        page injoignable répond ``False``. Le témoin est la présence
        d'éléments porteurs de ``lsdata`` (l'attribut où vit le SID) : le
        miroir sid de `Ui5 Runtime Is Present`, lecture pure sans injection.
        Zéro élément ``lsdata`` = la session WebGUI n'est pas (ou plus)
        rendue : c'est aussi l'assertion locale-indépendante de fin de
        session après un log off (avec `Get Webgui Element Count`).

        Exemple :
        | ${webgui}=    `Webgui Is Present`
        | Should Be True    ${webgui}
        """
        try:
            return int(self._evaluate(WEBGUI_COUNT_PROBE_JS) or 0) > 0
        except Exception:      # noqa: BLE001 (sonde : jamais d'échec)
            return False

    def get_webgui_element_count(self, window=None):
        """Nombre d'éléments WebGUI (porteurs de ``lsdata``) dans la portée
        courante (0+). Sans argument : TOUS les éléments ``lsdata`` (rendus
        ou non) : le témoin de fin de session après un log off (le compte
        doit tomber à 0, assertion 100 % locale-indépendante). Avec
        ``window=N`` : seuls les éléments VISIBLES de la fenêtre ``wnd[N]``
        (``window=1`` = le popup courant, dont on attend la disparition après
        fermeture). N'attend pas : c'est une mesure, à sonder dans un
        ``Wait Until Keyword Succeeds``.

        Exemple :
        | ${elements}=    `Get Webgui Element Count`
        | Should Be True    ${elements} > 0
        """
        arg = None if window is None or str(window).strip() == "" \
            else str(int(window))
        return int(self._evaluate(WEBGUI_COUNT_PROBE_JS, arg=arg) or 0)

    def get_webgui_session_identity(self, timeout=None):
        """L'identité du système derrière une session *WebGUI*.

        Le miroir WebGUI de `Get System Identity` (canal écran) et de
        `Get Rfc Connection Attributes` (canal RFC) : ``{system_id, client, user,
        transaction, program, screen}``, lu dans la zone info système du
        bandeau. Lecture PURE, sans injection ni navigation.

        La garde qu'il sert : deux conteneurs d'un même poste répondent sur
        deux ports en annonçant le même identifiant système, et l'ICF de l'un
        REDIRIGE vers le nom d'hôte virtuel que les deux partagent (relevé le
        2026-08-24). Viser le mauvais port ouvre donc une session parfaitement
        fonctionnelle sur l'autre système, et tout ce qu'on en extrait est
        lisible et faux.

        Le bandeau se rend APRÈS les premiers éléments de l'écran : juste après
        une connexion ou une navigation, donner ``timeout`` (``30s``). La
        lecture attend alors l'identifiant système et ÉCHOUE s'il ne vient pas.
        Sans ``timeout``, une seule lecture : un bandeau absent ou pas encore
        rendu donne des clés vides, sans erreur ni moyen de distinguer les deux
        cas (le journal le dit) ; une page illisible (navigation en cours, page
        fermée) échoue.

        Les valeurs se reconnaissent à leur FORME et non au libellé qui les
        précède, lequel est traduit (convention 3) ; rien n'est deviné.

        Exemple :
        | ${identity}=    `Get Webgui Session Identity`    timeout=30s
        | Should Be Equal    ${identity}[system_id]    A4H
        | Should Be Equal    ${identity}[client]    001
        """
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

    def list_webgui_menus(self, window: int = 0):
        """Ids DOM *visibles* des menus de la barre de menus WebGUI de la
        fenêtre ``window`` (``wnd[N]/mbar/menu[i]…-BtnChoiceMenu``), dans
        l'ordre du DOM. La structure d'ids et le suffixe de rendu sont un
        savoir du canal WebGUI (relevés live 2026-07-18), pas d'un site : la
        POSITION qui compte (System = avant-dernier, Help = dernier, la
        convention SAP) reste à l'appelant. Liste vide = aucun menu visible :
        le bandeau du WebGUI ne rend sa barre de menus qu'après son bouton
        « More » (``css=[id$="-moreButton"] >> visible=true``, relevé le
        2026-10-14 sur a4h, aucun nœud ``mbar`` avant), puis sonder dans un
        ``Wait Until Keyword Succeeds``.

        Exemple :
        | ${menus}=    `List Webgui Menus`
        | Should Not Be Empty    ${menus}
        """
        return list(self._evaluate(WEBGUI_MENUS_PROBE_JS,
                                   arg=str(int(window))) or [])

    def list_webgui_menu_items(self, menu_id, open_menu: bool = False):
        """Items *directs et visibles* d'un menu WebGUI ouvert : ``menu_id``
        est l'id rendu par `List Webgui Menus` (le suffixe ``-BtnChoiceMenu``
        est accepté et retiré). Un item direct n'a plus aucun ``/`` après le
        préfixe du menu (les sous-menus en ont) ; Log Off = dernier item du
        menu System (convention SAP, à la charge de l'appelant). Liste vide =
        menu pas (encore) ouvert.

        ``open_menu=True`` ouvre le menu s'il est fermé, attend ses items (au
        plus ``ui5_timeout``) et échoue s'ils ne viennent pas. Un menu déjà
        ouvert n'est pas recliqué, ce qui le refermerait : ne pas le cliquer
        soi-même juste avant. Le bandeau de la release 758 rassemble ces menus
        sous un seul bouton « Menu », sans ces ids : `List Webgui Menus` y rend
        une liste vide.

        Exemple :
        | ${menus}=    `List Webgui Menus`
        | ${items}=    `List Webgui Menu Items`    ${menus}[-2]    open_menu=True
        | Should Not Be Empty    ${items}
        """
        def read():
            return list(self._evaluate(WEBGUI_MENU_ITEMS_PROBE_JS, arg=str(menu_id)) or [])

        items = read()
        if items or not open_menu:
            return items
        button = str(menu_id)
        if not button.endswith(_MENU_BUTTON_SUFFIX):
            button += _MENU_BUTTON_SUFFIX
        self.click_dom_element(id=button)
        failure = ""

        def rendered():
            nonlocal failure
            try:
                return read()
            except Exception as error:  # noqa: BLE001 - page en cours de rendu, dite à l'échec
                failure = " Dernière erreur : %s" % error
                return []

        items = poll_until(rendered, timestr_to_secs(self.ui5_timeout), step=self.poll_interval)
        if not items:
            raise AssertionError(
                "Le menu WebGUI %s, cliqué, n'a montré aucun item en %s. Est-ce bien un id "
                "rendu par List Webgui Menus sur l'écran courant ? Un menu cliqué juste avant "
                "l'appel a pu être refermé par ce clic.%s" % (menu_id, self.ui5_timeout, failure))
        return items

    def get_webgui_selection_criteria(self):
        """Carte ``{CHAMP: SID}`` des critères de l'écran de sélection SE16
        COURANT, côté *WebGUI*.

        Le miroir web de `Get Se16 Selection Criteria` (canal écran), et il
        existe pour la même raison : les critères sont POSITIONNELS
        (``I1-LOW``, ``I2-LOW``...), leur ordre suit le choix des champs de
        sélection, qui persiste par utilisateur, et le préfixe de type varie
        d'un champ à l'autre (mesuré live le 2026-09-21 sur ``SNWD_PD`` :
        ``txtI1-LOW`` pour ``NODE_KEY`` mais ``ctxtI2-LOW`` pour
        ``PRODUCT_ID``). Un SID gravé dans une couche métier est donc faux de
        deux façons, et il le devient en SILENCE : l'écran répond, un AUTRE
        critère se remplit, et la lecture qui suit rend des lignes
        parfaitement lisibles qui ne sont pas celles qu'on a demandées.

        La carte est DÉRIVÉE de la page : SE16 affiche en libellé le nom
        TECHNIQUE du champ (``PRODUCT_ID``) et non son texte court traduit,
        donc l'appariement reste indépendant de la langue (convention 3).

        Lecture PURE : aucune injection, aucune saisie, rien de modifié.
        Retourne un dict JSON-safe, jamais vide : un écran sans aucun critère
        reconnaissable est un échec actionnable (l'écran de sélection n'est
        probablement pas ouvert, ou la grille de résultats est déjà là).

        Exemple :
        | ${criteria}=    `Get Webgui Selection Criteria`
        | Dictionary Should Contain Key    ${criteria}    MTEXT
        """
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
        """Résout un *UI5 Web Component* (custom element ``ui5-*``) en sélecteur Browser.

        Troisième moteur de résolution, pour les pages « pur Web Components »
        (ex. home SuccessFactors, apps ui5-webcomponents) où il n'y a PAS de
        runtime UI5 classique : le registre est vide, `Resolve Ui5 Control` et
        `Resolve Ui5 By Xpath` ne voient rien. Scanne les hôtes custom elements
        du light DOM ; leurs internals vivent dans des shadow roots ouverts, que
        le CSS de Playwright perce pour le clic/la saisie.

        Clés : ``tag`` (type court ``Button`` ou tag complet ``ui5-button``,
        matche aussi les tags *scopés* ``ui5-button-<suffixe>``), ``text``
        (sous-chaîne insensible à la casse ou ``/regex/`` sur le textContent),
        ``name`` (*nom accessible* de l'hôte, accname simplifié :
        ``aria-labelledby``, ``aria-label``, ``accessible-name`` /
        ``accessibleName`` (la convention UI5 Web Components), label,
        texte ; le localisateur au plus près de l'intention utilisateur),
        ``properties`` (attributs/propriétés de l'hôte, mêmes règles de matching
        que le moteur role), ``id`` / ``idSuffix``. Retourne un sélecteur
        ``css=`` : un chemin light-DOM ancré à l'ancêtre à id le plus proche,
        car les hôtes WC n'ont souvent pas d'id propre.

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
                "scans light-DOM custom elements (tag prefix ui5-). For a classic "
                "UI5 app, use Resolve Ui5 Control instead." % (selector,))
        return self._pick_wc(paths, int(index), description)

    def wc_control_should_be_visible(self, **selector_parts):
        """Vérifie qu'au moins un Web Component ``ui5-*`` correspond au sélecteur
        et est rendu (rect non nul). Pendant WC de `Ui5 Control Should Be Visible`.

        Exemple :
        | `Wc Control Should Be Visible`    tag=Button    text=Button Text
        """
        selector = build_wc_selector(**selector_parts)
        paths = self._resolve(RESOLVE_WC_JS, selector_to_json(selector), "wc %s" % selector)
        if not paths:
            raise AssertionError(
                "Expected a ui5-* web component matching %s, found none." % (selector,))

    def get_wc_match_count(self, **selector_parts):
        """Nombre de Web Components ``ui5-*`` rendus qui correspondent au sélecteur
        (0+). N'attend pas ; pendant WC de `Get Ui5 Match Count`.

        Exemple :
        | ${buttons}=    `Get Wc Match Count`    tag=Button
        | Should Be Equal As Integers    ${buttons}    1
        """
        selector = build_wc_selector(**selector_parts)
        paths = self._evaluate(RESOLVE_WC_JS, arg=selector_to_json(selector)) or []
        return len(paths)

    def click_wc_control(self, index: int = 0, **selector_parts):
        """Résout un Web Component ``ui5-*`` et clique dessus via Browser.
        Re-résout à chaque tentative (*stale element*, cf. `Click Ui5 Control`).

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
        """Résout un champ de saisie Web Component (``ui5-input`` …) et le remplit.

        Le champ ``<input>`` réel vit dans le *shadow root* (ouvert) de l'hôte : le
        sélecteur descend dedans via le CSS de Playwright, qui perce les shadow
        roots ouverts. Re-résout puis ré-essaie en cas d'échec transitoire.
        ``text`` accepte le type ``Secret`` : sa valeur n'est jamais journalisée.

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
        """Résout un Web Component ``ui5-*`` et retourne son texte visible.

        Exemple :
        | ${label}=    `Get Wc Text`    tag=Button
        | Should Be Equal    ${label}    Button Text
        """
        return self._browser().get_text(self.resolve_wc_control(index=index, **selector_parts))

    # -- moteur DOM générique (zones non-SAP d'une page hybride) ---------------

    def resolve_dom_element(self, index: int = 0, **selector_parts):
        """Résout un *élément DOM générique* en sélecteur Browser : le 5e
        moteur, pour les zones NON-SAP d'une page hybride.

        Un shell Fiori peut embarquer un widget React/Angular/vanilla (portlet
        Work Zone, aide custom, composant maison) qu'aucun moteur SAP ne voit :
        pas de registre UI5, pas d'hôte ``ui5-*``, pas de ``lsdata`` WebGUI.
        Ce moteur le fait entrer dans la même grammaire que les autres,
        polling jusqu'au rendu, chaîne de fallback (``dom=``) et télémétrie de
        healing comprises, au lieu de retomber sur des sélecteurs Browser
        bruts hors bibliothèque.

        Clés : ``css`` (sélecteur CSS de base restreignant le scan), ``tag``,
        ``text`` (sous-chaîne insensible à la casse ou ``/regex/``), ``role``
        (rôle ARIA *calculé* : attribut ``role`` explicite OU rôle implicite
        de la sémantique HTML : ``button``, ``a[href]`` -> ``link``,
        ``input[type=checkbox]`` -> ``checkbox``, ``h1`` à ``h6`` ->
        ``heading`` … ; insensible à la casse), ``name`` (*nom accessible*,
        accname simplifié : ``aria-labelledby``, ``aria-label``,
        ``label[for]`` ou label englobant, ``alt``, texte… ; le localisateur au plus
        près de l'intention utilisateur, comme le ``getByRole(name=…)`` de
        Playwright), ``id`` / ``idSuffix``, ``properties`` (attributs, mêmes
        règles de matching que les moteurs role/wc). Seuls les éléments RENDUS
        (rect non nul) sont retournés. Respecte `Set Ui5 Frame` /
        `Push Ui5 Frame`.

        Sur une zone SAP, préférer TOUJOURS le moteur dédié (`Resolve Ui5
        Control`, `Resolve Sid`, `Resolve Wc Control`), plus stable ; `Get
        Page Composition` dit lequel s'applique où.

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

    def dom_element_should_be_visible(self, **selector_parts):
        """Vérifie qu'au moins un élément DOM générique correspond au sélecteur
        et est rendu (rect non nul). Pendant DOM de `Ui5 Control Should Be Visible`.

        Exemple :
        | `Dom Element Should Be Visible`    role=button    name=Log On
        """
        selector = build_dom_selector(**selector_parts)
        paths = self._resolve(RESOLVE_DOM_JS, selector_to_json(selector),
                              "dom %s" % selector)
        if not paths:
            raise AssertionError(
                "Expected a DOM element matching %s, found none." % (selector,))

    def get_dom_match_count(self, **selector_parts):
        """Nombre d'éléments DOM rendus qui correspondent au sélecteur (0+).
        N'attend pas ; pendant DOM de `Get Ui5 Match Count`.

        Exemple :
        | ${fields}=    `Get Dom Match Count`    role=textbox
        | Should Be True    ${fields} >= 2
        """
        selector = build_dom_selector(**selector_parts)
        paths = self._evaluate(RESOLVE_DOM_JS, arg=selector_to_json(selector)) or []
        return len(paths)

    def click_dom_element(self, index: int = 0, **selector_parts):
        """Résout un élément DOM générique et clique dessus via Browser.
        Re-résout à chaque tentative (*stale element*, cf. `Click Ui5 Control`).

        Exemple :
        | `Click Dom Element`    role=button    name=Log On
        """
        self._act_with_retry(
            lambda: self._browser().click(
                self.resolve_dom_element(index=index, **selector_parts)),
            "click dom %s" % (selector_parts or "index %s" % index))

    def fill_dom_input(self, text, index: int = 0, **selector_parts):
        """Résout un champ de saisie DOM générique et le remplit avec ``text``.

        La cible peut être le champ ``<input>`` / ``<textarea>`` lui-même OU un
        conteneur : le sélecteur émis matche d'abord l'élément résolu s'il est
        saisissable, sinon descend vers son premier champ interne. Re-résout
        puis ré-essaie en cas d'échec transitoire.

        ``text`` accepte le type ``Secret`` de Robot Framework 7.4, dont la
        valeur n'est jamais journalisée : c'est par ce moteur que se remplit
        le mot de passe d'une page de connexion ICF, qui n'est pas du UI5. Une
        chaîne ordinaire est journalisée en clair par Browser.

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
        """Résout un élément DOM générique et retourne son texte visible.

        Exemple :
        | ${label}=    `Get Dom Text`    role=button    name=Log On
        | Should Start With    ${label}    Log On
        """
        return self._browser().get_text(self.resolve_dom_element(index=index, **selector_parts))
