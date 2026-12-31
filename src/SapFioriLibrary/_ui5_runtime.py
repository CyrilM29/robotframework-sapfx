"""Modèle de sélecteur de contrôle UI5 (données pures : sans navigateur, sans Playwright).

Tout l'enjeu du côté Fiori est de ne plus combattre les identifiants DOM dynamiques de
SAPUI5 (``__xmlview0--__button12``). On s'adresse aux *contrôles UI5* par leurs attributs
stables et sémantiques ; la résolution en page se trouve dans `_ui5_js.py`, l'exécution
en page dans `SapFioriLibrary`.

Ce module se contente de construire et de valider le dictionnaire de sélecteur de rôle,
de sorte que sa logique est entièrement testable hors ligne.
"""
from __future__ import annotations

import ast
import json
import re
from typing import Any
from urllib.parse import quote, unquote, urlsplit

# Sélecteurs dont la valeur est un dict (propriété -> attendu). Robot Framework passe
# un argument nommé `properties={'text': 'X'}` comme une *chaîne* ; on l'accepte aussi
# bien sous forme de chaîne littérale que de vrai dict (appel Python direct / tests).
_DICT_KEYS = ("properties", "bindingPath")

# Clés de sélecteur comprises par le résolveur de registre. Limitées à ce que l'on peut
# réellement et fiablement faire correspondre : une faute de frappe ou une clé non prise
# en charge échoue rapidement au lieu de correspondre silencieusement au mauvais contrôle.
_ALLOWED_KEYS = {
    "id",            # identifiant exact du contrôle, p. ex. "sdk---app--searchField"
    "idSuffix",      # FIN de l'identifiant : le motif des ids stables Fiori Elements
                     # ("fe::table::<Entity>::LineItem::Table" ; le préfixe app/route varie)
    "label",         # le NOM AFFICHÉ, entier, sans tenir compte des majuscules, ou /regex/ :
                     # le libellé du champ, le texte d'un bouton ou d'un lien, à défaut
                     # l'info-bulle ou le texte d'invite. Contrôles visibles seulement
    "controlType",   # p. ex. "sap.m.Button"
    "properties",    # dict propriété -> valeur attendue, p. ex. {"text": "Create"}
    "bindingPath",   # dict, p. ex. {"path": "/Orders", "propertyPath": "Status"}
    "viewId",        # restreint aux contrôles de cette VUE (ou dont l'id la contient)
    "containedIn",   # restreint aux contrôles dont le NŒUD DOM descend de celui du
                     # contrôle désigné (id exact ou suffixe d'id) : le containment
                     # DOM, relation distincte de `viewId` (propriété/agrégation)
}


def build_control_selector(**kwargs: Any) -> dict[str, Any]:
    """Construit un dictionnaire de sélecteur de contrôle UI5 à partir des arguments nommés.

    Rejette les clés inconnues immédiatement (avec la liste des clés valides) afin qu'une
    faute de frappe échoue rapidement devant l'auteur du test plutôt que de ne rien
    correspondre silencieusement dans le navigateur.

    Exemple::

        build_control_selector(controlType="sap.m.Button", properties={"text": "Go"})
    """
    unknown = set(kwargs) - _ALLOWED_KEYS
    if unknown:
        raise ValueError(
            "Unknown UI5 selector key(s): %s. Allowed: %s"
            % (sorted(unknown), sorted(_ALLOWED_KEYS))
        )
    selector = {k: v for k, v in kwargs.items() if v is not None}
    if not selector:
        raise ValueError("Empty UI5 selector. Provide at least one of: %s"
                         % sorted(_ALLOWED_KEYS))
    if "label" in selector and not str(selector["label"]).strip(" \t:*"):
        raise ValueError("label= est vide : donner le nom affiché du contrôle. Sans nom, tout "
                         "contrôle de la page conviendrait.")
    for key in _DICT_KEYS:
        if key in selector:
            selector[key] = _coerce_dict(selector[key], key)
    return selector


def _coerce_dict(value: Any, key: str) -> dict[str, Any]:
    """Accepte un dict tel quel, ou parse une chaîne littérale de dict.

    Robot transmet ``properties={'text': 'X'}`` comme la chaîne ``"{'text': 'X'}"`` ;
    on la convertit via ``ast.literal_eval`` (sûr, littéraux uniquement). Un appel
    Python direct (et les tests) passe déjà un dict, laissé intact."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = ast.literal_eval(value)
        except (ValueError, SyntaxError):
            raise ValueError(
                "UI5 selector '%s' must be a dict or a dict literal string, got: %r"
                % (key, value))
        if not isinstance(parsed, dict):
            raise ValueError(
                "UI5 selector '%s' must be a dict, got %s"
                % (key, type(parsed).__name__))
        return parsed
    raise ValueError(
        "UI5 selector '%s' must be a dict or a dict literal string, got %s"
        % (key, type(value).__name__))


def selector_to_json(selector: dict[str, Any]) -> str:
    """Sérialise un dictionnaire de sélecteur en JSON compact et déterministe pour l'intégration en JS."""
    return json.dumps(selector, sort_keys=True, separators=(",", ":"))


# Clés du sélecteur du moteur **Web Components** (`Resolve Wc Control`) : les pages
# « pur UI5 Web Components » (ex. home SuccessFactors) rendent des custom elements
# <ui5-button>… SANS runtime UI5 classique : registre vide, moteurs role/xpath
# aveugles. Ce moteur scanne les hôtes custom elements, shadow roots ouverts compris.
_WC_ALLOWED_KEYS = {
    "tag",         # 'Button' (type court) ou 'ui5-button' (tag complet) ; matche
                   # aussi les tags SCOPÉS ui5-button-<suffixe> (scoping UI5 WC),
                   # jamais un autre composant de la famille (ui5-button-badge)
    "text",        # sous-chaîne insensible à la casse (ou /regex/flags) sur le textContent
    "name",        # NOM ACCESSIBLE de l'hôte (accname simplifié : aria-labelledby,
                   # aria-label, accessible-name/accessibleName (la convention
                   # UI5 Web Components), label, texte…) ; mêmes règles de matching
    "id",          # id exact de l'élément hôte
    "idSuffix",    # FIN de l'id de l'hôte (même sémantique que le moteur role)
    "properties",  # dict attribut/propriété -> attendu (mêmes règles de matching
                   # que le moteur role : sous-chaîne insensible à la casse, /regex/)
}


def build_wc_selector(**kwargs: Any) -> dict[str, Any]:
    """Construit et valide le sélecteur du moteur Web Components.

    Mêmes garanties que :func:`build_control_selector` : une clé inconnue échoue
    immédiatement (avec la liste des clés valides), ``properties`` accepte un dict
    ou sa forme littérale chaîne (passage Robot Framework)."""
    unknown = set(kwargs) - _WC_ALLOWED_KEYS
    if unknown:
        raise ValueError(
            "Unknown WC selector key(s): %s. Allowed: %s"
            % (sorted(unknown), sorted(_WC_ALLOWED_KEYS))
        )
    selector = {k: v for k, v in kwargs.items() if v is not None}
    if not selector:
        raise ValueError("Empty WC selector. Provide at least one of: %s"
                         % sorted(_WC_ALLOWED_KEYS))
    if "properties" in selector:
        selector["properties"] = _coerce_dict(selector["properties"], "properties")
    return selector


# Clés du sélecteur du moteur **DOM générique** (`Resolve Dom Element`) : le 5e
# moteur, pour les zones NON-SAP d'une page hybride (widget React/Angular/
# vanilla dans un shell Fiori, portlet Work Zone…) qu'aucun moteur SAP ne voit.
_DOM_ALLOWED_KEYS = {
    "css",         # sélecteur CSS de base (querySelectorAll) restreignant le scan
    "tag",         # nom de balise exact (button, a, input…)
    "text",        # sous-chaîne insensible à la casse ou /regex/ sur le textContent
    "role",        # rôle ARIA CALCULÉ : attribut role explicite OU rôle implicite
                   # de la sémantique HTML (button, a[href] -> link, input[type] ->
                   # textbox/checkbox/…, h1-h6 -> heading…), insensible à la casse
    "name",        # NOM ACCESSIBLE (accname simplifié : aria-labelledby, aria-label,
                   # label[for]/englobant, alt, value de bouton, texte, title,
                   # placeholder) ; mêmes règles de matching que text
    "id",          # id exact de l'élément
    "idSuffix",    # FIN de l'id (même sémantique que les moteurs role/wc)
    "properties",  # dict attribut -> attendu (mêmes règles de matching que role/wc)
}


def build_dom_selector(**kwargs: Any) -> dict[str, Any]:
    """Construit et valide le sélecteur du moteur DOM générique.

    Mêmes garanties que :func:`build_control_selector` : une clé inconnue échoue
    immédiatement (avec la liste des clés valides), ``properties`` accepte un
    dict ou sa forme littérale chaîne (passage Robot Framework)."""
    unknown = set(kwargs) - _DOM_ALLOWED_KEYS
    if unknown:
        raise ValueError(
            "Unknown DOM selector key(s): %s. Allowed: %s"
            % (sorted(unknown), sorted(_DOM_ALLOWED_KEYS))
        )
    selector = {k: v for k, v in kwargs.items() if v is not None}
    if not selector:
        raise ValueError("Empty DOM selector. Provide at least one of: %s"
                         % sorted(_DOM_ALLOWED_KEYS))
    if "properties" in selector:
        selector["properties"] = _coerce_dict(selector["properties"], "properties")
    return selector


def recommended_engines(composition: dict[str, Any]) -> list[str]:
    """Ordre d'essai des moteurs de résolution pour une composition sondée.

    Fonction pure (testable hors navigateur) derrière la clé ``engines`` de
    `Get Page Composition` : traduit les technologies détectées dans une
    région en moteurs concrets, du plus stable au plus générique, le même
    ordre que la chaîne de `Resolve Ui5 With Fallback`. ``dom`` ferme toujours
    la liste : une page a toujours un DOM."""
    engines: list[str] = []
    if composition.get("ui5_runtime"):
        engines += ["role", "xpath"]
    if composition.get("webgui_elements"):
        engines.append("sid")
    if composition.get("wc_hosts"):
        engines.append("wc")
    engines.append("dom")
    return engines


# --- Carte numérotée de page (@N) --------------------------------------------
# Pendant Fiori de la carte ECC (patron « map / @e1 » agent-first, cf. Vibium) :
# l'arbre de contrôles UI5 est réduit aux cibles ACTIONNABLES, numérotées, pour
# qu'un agent agisse par référence sans recopier un id.

# Types courts SAISISSABLES (marqués ``*`` : la valeur courante est affichée).
# ``FieldInput`` / ``FieldMultiInput`` : la saisie INTERNE d'un
# ``sap.ui.mdc.Field``, le champ des applications Fiori Elements v4 (agence,
# client, montant ET son unité sont deux ``FieldInput`` distincts du même
# champ). La racine ``Field`` n'est pas numérotée : elle n'a pas de valeur
# saisissable à elle, et ses saisies internes le sont déjà. Absentes de la
# carte jusqu'au 2026-09-24, relevé sur un aperçu Fiori Elements RAP où trois
# des six champs d'un voyage étaient invisibles à la perception.
UI5_EDITABLE_TYPES = frozenset({
    "Input", "MultiInput", "MaskInput", "TextArea", "SearchField",
    "ComboBox", "MultiComboBox", "DatePicker", "DateRangeSelection",
    "TimePicker", "DateTimePicker", "StepInput",
    "FieldInput", "FieldMultiInput",
})

# Types courts actionnables PAR CLIC (boutons, liens, cases, onglets…). Les
# lignes de liste/table (ColumnListItem…) sont volontairement exclues du
# défaut : elles noieraient la carte ; les viser via ``include_types``.
UI5_CLICKABLE_TYPES = frozenset({
    "Button", "ToggleButton", "OverflowToolbarButton", "Link", "CheckBox",
    "RadioButton", "Switch", "Select", "MenuItem", "IconTabFilter", "Tab",
    "SegmentedButtonItem", "FileUploader",
})

UI5_ACTIONABLE_TYPES = UI5_EDITABLE_TYPES | UI5_CLICKABLE_TYPES

# Attributs de l'arbre portant le libellé humain d'une cible, par priorité.
_MAP_LABEL_ATTRIBUTES = ("text", "title", "placeholder", "tooltip")


def ui5_page_map(tree_xml: str,
                 include_types: Any = None) -> tuple[list[str], dict[str, str]]:
    """Réduit l'arbre XML des contrôles (``Get Ui5 Page Tree``) à la *carte
    numérotée* des cibles actionnables : ``(lignes, refs)``.

    Chaque ligne : ``@N\\t<marque><libellé ou ?>\\t<id>\\t<TypeCourt>``, avec la
    marque ``* `` pour un champ saisissable (suivi de ``= <valeur>``) et deux
    espaces pour une cible cliquable. ``refs`` mappe ``"N" -> id de contrôle``
    (l'id DOM stable rendu par le registre UI5), l'ordre est celui du
    document. ``include_types`` (chaîne ``"A,B"`` ou itérable de types courts)
    remplace la sélection par défaut, p. ex. ``ColumnListItem`` pour
    numéroter les lignes d'une table. Pure (aucun navigateur) ; lève
    ``ValueError`` si le XML est invalide."""
    import xml.etree.ElementTree as ElementTree
    try:
        root = ElementTree.fromstring(tree_xml)
    except ElementTree.ParseError as exc:
        raise ValueError("Arbre UI5 illisible (XML invalide) : %s" % exc)
    if include_types:
        if isinstance(include_types, str):
            wanted = {part.strip() for part in include_types.split(",")
                      if part.strip()}
        else:
            wanted = {str(part).strip() for part in include_types}
    else:
        wanted = set(UI5_ACTIONABLE_TYPES)
    lines: list[str] = []
    refs: dict[str, str] = {}
    for element in root.iter():
        if element.tag not in wanted:
            continue
        control_id = element.get("id") or ""
        if not control_id:
            continue
        editable = element.tag in UI5_EDITABLE_TYPES
        label = next((element.get(attr) for attr in _MAP_LABEL_ATTRIBUTES
                      if element.get(attr)), None)
        number = str(len(refs) + 1)
        line = "@%s\t%s%s\t%s\t%s" % (number, "* " if editable else "  ",
                                      label if label is not None else "?",
                                      control_id, element.tag)
        if editable:
            line += "\t= %s" % (element.get("value") or "")
        refs[number] = control_id
        lines.append(line)
    return lines, refs


# --- Navigation launchpad (FLP) : intent sémantique -> hash -------------------
# Concept issu de l'analyse de playwright-praman (Apache-2.0, voir NOTICE) : on
# navigue un launchpad par son INTENT « SemanticObject-action » (le hash
# stable, cross-thème, cross-catalogue), jamais en cliquant des tuiles par
# position. La partie pure (validation + construction du hash) vit ici.

_INTENT_RE = re.compile(r"^[A-Za-z_][\w]*-[A-Za-z_][\w]*$")


# Le thème appliqué (classe de <html>, feuilles chargées) vit dans `_ui5_theme`,
# sorti d'ici le 2026-11-16 quand ce module atteignait la marge des 500 lignes ;
# réexporté pour les importeurs historiques.
from ._ui5_theme import (  # noqa: E402,F401  (réexport de compatibilité)
    THEME_CLASS_PREFIX,
    applied_theme,
    applied_theme_from,
)


def without_rows(payload: dict[str, Any], description: str) -> str:
    """Le contrôle désigné n'est pas une table : ni ``items``, ni ``rows``."""
    return ("%s a résolu un %s, qui n'expose ni l'agrégation items ni l'agrégation rows : ce "
            "n'est pas une table. " % (description, payload.get("type") or "contrôle de type inconnu"))


def table_read_verdict(payload: Any, description: str) -> list[dict[str, Any]]:
    """Tranche le constat de lecture de table rendu par le bundle : les lignes,
    ou un échec ACTIONNABLE. Le cœur de `Read Ui5 Table`.

    Une table vide et un contrôle dont on ne sait pas lire les lignes rendent la
    même liste vide, et c'est le pire des deux mondes : le test passe et
    n'affirme rien. Mesuré live sur la ``sap.ui.documentation.LightTable`` du
    Demo Kit OpenUI5 (2026-08-30) : le sélecteur résout exactement 1 contrôle,
    ce contrôle porte bien ses lignes, et la lecture rendait ``[]`` sans un mot.
    Quatre issues sont donc distinguées ici, et une seule est un succès :

    * le contrôle n'expose ni ``items`` ni ``rows`` : sa structure ne se lit pas
      par cette voie, l'échec nomme le type et renvoie vers la lecture au
      registre (`Get Ui5 Aggregation Info` / `Get Ui5 Properties`) ;
    * il porte des lignes mais AUCUNE n'expose de cellules : même remède, et le
      compte des lignes écartées est dit, parce que c'est lui qui prouve que la
      table n'est pas vide ;
    * il annonce des lignes et n'en affiche aucune : elles ne sont pas arrivées,
      et rendre ``[]`` ferait passer un « la table est vide » (2026-12-29) ;
    * il porte des lignes lisibles, ou n'en annonce aucune : la liste est rendue
      telle quelle, une table vraiment vide restant un résultat légitime.

    ``payload`` absent (``None``) signifie que la page n'a pas de runtime UI5 ou
    que le contrôle a disparu entre sa résolution et sa lecture.
    """
    if not isinstance(payload, dict):
        raise AssertionError(
            "Lecture de table impossible pour %s : pas de runtime UI5 sur la "
            "portée courante, ou contrôle disparu entre sa résolution et sa "
            "lecture. Sonder avec Ui5 Runtime Is Present, et vérifier la portée "
            "de frame (Set/Push Ui5 Frame)." % description)

    type_name = str(payload.get("type") or "contrôle de type inconnu")
    rows = payload.get("rows")
    rows = rows if isinstance(rows, list) else []
    candidates = int(payload.get("candidates") or 0)
    remedy = (
        "Get Ui5 Control Info donne son type plein et ses agrégations, "
        "Get Ui5 Aggregation Info les enfants d'une agrégation (rendus ou non) "
        "et Get Ui5 Properties lit une propriété : c'est par là que se lisent "
        "les tables qui ne suivent pas le contrat sap.m.Table / "
        "sap.ui.table.Table.")

    if not payload.get("source"):
        raise AssertionError(without_rows(payload, description) + remedy)

    if candidates and not rows:
        raise AssertionError(
            "%s a résolu un %s qui porte %d ligne(s), dont aucune n'expose de "
            "cellules (getCells) : Read Ui5 Table ne sait pas la lire et rendre "
            "une liste vide la ferait passer pour une table vide. %s"
            % (description, type_name, candidates, remedy))

    declared = payload.get("declared")
    if not rows and isinstance(declared, (int, float)) and declared > 0:
        raise AssertionError(
            "%s a résolu un %s qui annonce %d ligne(s) et n'en affiche aucune : ses données ne sont pas "
            "encore arrivées (Wait For Ui5 Table Rows les attend), la table n'est pas dessinée, ou ses "
            "groupes sont tous repliés." % (description, type_name, declared))

    # Des lignes écartées alors qu'il en reste de lisibles est le cas légitime
    # et fréquent des en-têtes de groupe d'une sap.m.Table : rien à signaler.
    return rows


def build_intent_hash(intent: str, params: dict[str, Any] | None = None) -> str:
    """Construit le hash de navigation FLP d'un intent ``SemanticObject-action``.

    ``build_intent_hash("SalesOrder-manage", {"SalesOrder": "1234"})`` →
    ``#SalesOrder-manage?SalesOrder=1234``. Valide la forme de l'intent
    (échec immédiat avec la forme attendue, pas de hash silencieusement
    cassé) ; les paramètres sont encodés URL et émis en ordre déterministe.
    Ceux que l'intent porte déjà (``SalesOrder-manage?SalesOrder=1234``) viennent
    d'une adresse : gardés tels quels, jamais encodés une seconde fois."""
    given = parse_location("#" + str(intent).strip().lstrip("#"))
    if given["intent"] is None or given["app_route"]:
        raise ValueError(
            "Intent FLP invalide : %r. Forme attendue 'SemanticObject-action' "
            "(ex. 'Shell-home', 'SalesOrder-manage'), suivie au besoin de ses "
            "paramètres ('SalesOrder-manage?SalesOrder=1234')." % intent)
    own = given["intent_params"]
    named = {str(name): str(value) for name, value in (params or {}).items()}
    clash = sorted(name for name, value in named.items() if own.get(name, value) != value)
    if clash:
        raise ValueError(
            "Paramètre donné deux fois avec deux valeurs, dans l'intent %r et en "
            "argument nommé : %s. N'en garder qu'une." % (intent, ", ".join(clash)))
    pairs = [pair for pair in given["fragment"].partition("?")[2].split("&") if pair]
    pairs += ["%s=%s" % (quote(name, safe=""), quote(value, safe=""))
              for name, value in sorted(named.items()) if name not in own]
    return "#" + given["intent"] + ("?" + "&".join(pairs) if pairs else "")


def parse_location(url: str) -> dict[str, Any]:
    """Décompose une adresse en dict JSON-safe ``{url, scheme, host, path,
    query, fragment, intent, intent_params, app_route}``.

    L'inverse de `build_intent_hash` : ce qu'une page a réellement ATTEINT.
    ``intent`` n'est renseigné que si le fragment porte la forme
    ``SemanticObject-action`` (même validation que la construction) ; un
    fragment d'ancre ordinaire (``#section1``) laisse ``intent`` à ``None``
    plutôt que d'inventer une navigation FLP. ``host`` est ce qui distingue
    un fournisseur d'identité du site lui-même : sans ce constat, une page de
    connexion servie par le site rendrait vert un test censé prouver la
    redirection (leçon live 2026-08-26, campagnes Work Zone).

    Le hash du shell sépare la route PROPRE à l'application par ``&/``
    (``#EPMPurchaseOrder-approve&/PurchaseOrder/300001997``, relevé live le
    2026-10-06 sur A4H) : elle est rendue telle quelle dans ``app_route`` et
    n'entre ni dans l'intent ni dans ses paramètres. Avant, toute application
    maître-détail rendait ``intent`` à ``None``. ``app_route`` reste vide sans
    intent reconnu.
    """
    parsed = urlsplit(str(url or ""))
    fragment = parsed.fragment or ""
    intent: str | None = None
    params: dict[str, str] = {}
    app_route = ""
    shell, has_route, route = fragment.lstrip("#").partition("&/")
    head, _, tail = shell.partition("?")
    if _INTENT_RE.match(head):
        intent = head
        app_route = "/" + route if has_route else ""
        for pair in tail.split("&"):
            if not pair:
                continue
            key, _, value = pair.partition("=")
            params[unquote(key)] = unquote(value)
    return {"url": str(url or ""), "scheme": parsed.scheme,
            "host": parsed.netloc, "path": parsed.path,
            "query": parsed.query, "fragment": fragment,
            "intent": intent, "intent_params": params,
            "app_route": app_route}


def choose_app_frame(frames: list[dict[str, Any]]) -> int | None:
    """Index de l'iframe qui porte l'APPLICATION dans un launchpad, ou ``None``.

    Un cFLP (SAP Build Work Zone, FLP classique) ouvre chaque application dans
    une iframe dont l'identifiant est *généré* par UI5 : mesuré live le
    2026-08-23, la même application reçoit ``__container1`` à une exécution et
    ``__container4`` à la suivante, le compteur dépendant du nombre de
    composants instanciés depuis le chargement. Aucun identifiant, aucune
    classe et aucun attribut de nommage ne survit donc d'un run à l'autre, et
    l'exemple ``iframe[id*="application"]`` que la documentation donnait ne
    correspond à rien sur le launchpad actuel.

    On désigne donc l'iframe par ce qu'elle EST plutôt que par son nom : celle
    qui est visible, qui charge un document (``src`` non vide), et qui occupe
    la plus grande surface. Le shell y place l'application en pleine zone de
    contenu, alors que ses iframes techniques (suivi, notifications) sont
    invisibles ou minuscules.

    ``frames`` est la liste relevée dans le DOM, chaque entrée portant au moins
    ``src``, ``width`` et ``height``. L'ordre de la liste est celui du document,
    et l'index rendu s'y rapporte : il alimente un sélecteur positionnel
    ``iframe >> nth=N``, stable pour l'état de page observé.
    """
    meilleur_index: int | None = None
    meilleure_surface = 0
    for index, frame in enumerate(frames or []):
        if not str(frame.get("src") or "").strip():
            continue
        try:
            largeur = int(frame.get("width") or 0)
            hauteur = int(frame.get("height") or 0)
        except (TypeError, ValueError):
            continue
        surface = largeur * hauteur
        # Une iframe technique est invisible ou réduite à quelques pixels : le
        # seuil écarte les pixels de suivi sans jamais écarter une application,
        # qui occupe la zone de contenu du shell.
        if largeur < 50 or hauteur < 50:
            continue
        if surface > meilleure_surface:
            meilleure_surface = surface
            meilleur_index = index
    return meilleur_index
