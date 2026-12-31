> [🇬🇧 English](fiori-architecture.md) · **🇫🇷 Français**

# Fiori / côté web (phase 2)

> Les dossiers `tests/`, `resources/`, `scripts/` et `tools/` cités ici
> appartiennent à l'atelier du mainteneur et ne font pas partie du dépôt public.

La partie web du projet. Elle automatise les applications SAP Fiori / S/4HANA (SAPUI5) et
s'intègre au **même** vocabulaire métier Robot Framework que le côté ECC, de sorte que
les tests se lisent de manière identique selon les canaux (voir [architecture.fr.md](architecture.fr.md)).

## Le problème central : les ids UI5 dynamiques

SAPUI5 génère des ids DOM comme `__xmlview0--__button12` qui changent entre les builds,
les vues, et même les rendus. Les sélecteurs CSS/XPath basés sur ces ids sont fragiles. La solution consiste à
ne plus adresser le **DOM** mais à adresser directement le **contrôle UI5**.

## Fonctionnement

```text
  test  ──▶  fiori_keywords.resource  ──▶  Browser library (Playwright)  ──▶  page
                       │                              ▲
                       └──▶ SapFioriLibrary ──────────┘
                              injects the __SAPFX bundle (_ui5_js.py) which
                              resolves a control selector → stable control DOM id
```

- **Browser library** (Playwright) gère la page, les clics et la saisie.
- **`SapFioriLibrary`** transforme un *sélecteur de contrôle UI5* en un sélecteur utilisable par
  Browser, via un bundle JS injecté (`src/SapFioriLibrary/_ui5_js.py`) proposant quatre moteurs (un
  cinquième, `sid`, adresse les pages SAP GUI for HTML, voir plus bas). Le bundle est idempotent
  **par version** (empreinte dérivée de son contenu, exposée en `window.__SAPFX.__v`) : une page
  déjà à la version courante ne réinstalle rien, et une version plus récente remplace l'ancienne au
  prochain appel de keyword sans recharger la page, en préservant les hooks posés à l'injection
  (instrumentation réseau, capture des MessageToast) au lieu de les empiler ou de les perdre. Les
  moteurs :
  - **role** : parcourt le registre des contrôles en faisant correspondre `controlType` (nom court *ou* complet),
    `properties` (sous-chaîne insensible à la casse, ou `/regex/`), `id`,
    `bindingPath`, `viewId`. → `Resolve Ui5 Control`. Retourne
    `css=[id="<controlId>"]` (l'id du *contrôle*, par ex.
    `sdk---app--searchControl-searchField`, stable, et non l'id DOM généré qui change).
  - **xpath** : construit un arbre XML reproduisant la **hiérarchie des contrôles** (balise = type court du contrôle,
    attributs = ses propriétés) et évalue un XPath sur cet arbre, ce qui permet
    d'exprimer des relations d'ascendance et des prédicats. → `Resolve Ui5 By Xpath`.
    Même forme de retour.
  - **wc** : scan des custom elements `ui5-*`, light DOM **et shadow roots
    ouverts**, pour les pages **UI5 Web Components** sans runtime UI5
    classique (voir plus bas). → `Resolve Wc Control`.
  - **dom** : scan générique (CSS, texte, rôle ARIA calculé, nom
    accessible, attributs) pour
    les **régions non-SAP** d'une page hybride (voir plus bas).
    → `Resolve Dom Element`.
- Les applications rendent les vues de manière asynchrone ; la résolution
  **interroge en boucle** jusqu'à ce qu'un contrôle apparaisse ou que
  `ui5_timeout` soit dépassé, jamais une attente fixe (l'équivalent web du
  `Wait Until Element Present` côté ECC). Juste après un chargement,
  `Wait For Ui5 Idle    load_state=networkidle` attend aussi les requêtes parties
  avant l'injection du bundle ; un repos qui ne vient pas nomme les requêtes
  encore en vol.
- **Attendre un état** ne demande aucune boucle `Wait Until Keyword Succeeds`
  dans la suite :

  | Ce que le test attend | Keyword |
  | --- | --- |
  | la page chargée, au repos et dessinée ; son thème appliqué | `Wait For Ui5 Ready`, `Wait For Ui5 Theme` |
  | un dialogue ou un popover, ouvert puis fermé | `Wait For Ui5 Popup`, `Wait For Ui5 Popup To Close` |
  | un toast, qui dure trois secondes | `Wait For Ui5 Toast` |
  | une propriété, un nombre de contrôles, des lignes de table | `Ui5 Property Should Be`, `Wait For Ui5 Match Count`, `Wait For Ui5 Table Rows` |
  | un élément parti, par moteur | `Ui5 Control Should Not Be Visible`, `Sid ...`, `Wc Control ...`, `Dom Element Should Not Be Visible` |
  | une adresse atteinte | `Wait For Page Location` |

  Une seule règle les tient : une page illisible (encore en chargement, sans le
  moteur attendu, session perdue) n'est ni une absence ni un compte de zéro.
  L'attente continue, puis échoue en le disant.
- **Choisir une valeur** passe par la clé ou la valeur, jamais par la position :
  `Select Ui5 Dropdown Entry By Key` pour une liste, `Pick Ui5 Value Help` pour
  une aide à la saisie (`F4`), qui cherche la valeur quand le dialogue ne dessine
  qu'une partie de ses lignes, puis relit le champ. `Find Ui5 Table Row`, `Click
  Ui5 Table Row` et `Select Ui5 Table Row` désignent une ligne de table par la
  valeur d'une colonne, en descendant une longue table jusqu'à elle, et `Select
  Ui5 Tab By Key` ouvre un onglet.
- **Remplir un formulaire** passe par les noms de l'écran : `Fill Ui5 Fields` prend
  des couples `Libellé=valeur` et choisit le geste de chaque champ (texte, date,
  case, liste, plusieurs valeurs), `Read Ui5 Fields` les rend tous et `Ui5 Fields
  Should Be` les attend. Le même nom sert dans tout autre keyword, avec `label=` :
  UI5 dit lui-même quel libellé appartient à quel champ.
- **Lire une liste entière** : une page n'a chargé que ses premières lignes, trente
  par exemple sur 4 133. `Read Full Ui5 Table` descend, attend chaque page de lignes,
  la lit deux fois à l'identique et confronte le compte final au total annoncé. Une
  table `sap.ui.table` recycle ses lignes : chacune est rangée à sa place, jamais
  dans l'ordre où elle est vue.
- **Saisir dans une table** passe par l'en-tête des colonnes : `Add Ui5 Table Rows`
  clique le bouton d'ajout, reconnaît la ligne qui vient de naître à sa donnée, où
  que l'application la pose, et la remplit ; `Fill Ui5 Table Row` corrige une ligne
  existante. Une table redessine et recycle ses lignes : la ligne est cherchée de
  nouveau avant chaque cellule.
- **Poser un état** dit ce que l'écran doit montrer, pas combien de clics :
  `Set Ui5 Checked State` coche ou décoche une case, un interrupteur, un bouton
  radio ou à bascule, ne fait rien quand c'est déjà le cas, et attend que
  l'écran le montre.
- **La réponse de l'application à un geste** : `Wait For Ui5 Message` attend le
  message qui n'était pas là avant, par type, champ ou code. Une page SAP Fiori
  elements retient ses messages tant que son dialogue d'erreur est ouvert : le
  fermer d'abord.

```robotframework
Click Ui5 Control    controlType=Button    properties={'text': 'Create'}
Resolve Ui5 By Xpath    //Table//ColumnListItem//Button[@text='Edit']
Resolve Ui5 By Xpath    //*[@controlType='sap.m.SearchField']
${xpath}=    Get Ui5 Xpath    controlType=SearchField    # -> shortest unique //SearchField
```

### XPath unique le plus court (`Get Ui5 Xpath`)

Porté depuis playwright-sap `getShortestXPath` : étant donné un contrôle résolu, retourne le
``//suffixe`` le plus court de son chemin positionnel dans l'arbre qui résout encore exactement vers ce
contrôle. Utile pour la génération de code et pour transformer un contrôle trouvé en un localisateur
hiérarchique stable et lisible.

### SAP WebGUI / SAP GUI for HTML : le moteur `sid`

Les pages WebGUI ABAP classiques (SAP GUI for HTML) ne sont **pas** en UI5. Leurs éléments portent
un attribut ``lsdata`` dont le JSON contient un ``"SID"`` stable : le même espace d'id que le
scripting SAP GUI (``wnd[0]/usr/ctxtVBAK-VBELN``). `Resolve Sid` le fait correspondre via un XPath
``contains()`` sur ``@lsdata`` et retourne un sélecteur ``xpath=`` ; `Click Sid` / `Fill Sid Input`
/ `Sid Should Be Visible` s'appuient dessus. Le Spy capture également les SIDs (en analysant
``lsdata``). Ceci complète les moteurs UI5 pour les environnements hybrides. L'OpenUI5 Demo Kit n'a
pas de WebGUI : ce moteur est donc prouvé en live sur un système ABAP ; le constructeur SID-XPath et
la logique de capture ont aussi leurs tests unitaires.

**Se déplacer et juger** : `Run Webgui Transaction` change de transaction dans la session ouverte
(l'adresse `~transaction=` en ouvre une nouvelle sur le serveur à chaque fois) et juge la transaction
réellement active. `Get Webgui Status Message` et `Webgui Status Message Should Be` lisent le type du
message, le même dans toutes les langues. `Dismiss Webgui Windows` referme les fenêtres posées sur
l'écran sans rien accepter, et `Log Off Webgui Session` termine la session. Après un geste, l'écran
d'avant reste affiché jusqu'à la réponse de SAP : ces keywords, et `Sid Should Not Be Visible`,
attendent cette réponse avant de juger.

**Remplir un écran par ses libellés** : `Fill Webgui Fields`, `Read Webgui Fields` et `Webgui
Fields Should Be` nomment chaque champ comme `Fill Screen Fields` sur SAP GUI, avec les mêmes
noms : la page publie le type SAP GUI de chaque élément et le libellé que SAP lui attache, donc
une seule résolution sert aux deux canaux. `Send Webgui Vkey` envoie une touche et échoue quand
la page ne la transmet pas à SAP : le navigateur, lui, ne dit rien d'une fonction inactive.
`Pick Webgui F4 Value` choisit dans l'aide à la saisie d'un champ : l'aide montre dix ou vingt lignes
et la page reçoit la suite pendant qu'on descend, donc elle est lue jusqu'au bout avant le choix.

Le canal sait aussi **lire des tableaux** : `Read Webgui Grid` / `Get Webgui Grid Info` transforment
une ALV rendue en HTML en lignes clées par les identifiants TECHNIQUES des colonnes, et
`Get Webgui Session Identity` lit le système derrière la session (le miroir WebGUI de
`Get System Identity` et `Get Rfc Connection Attributes`) ; juste après une connexion ou une
navigation, lui donner un `timeout=`, parce que le bandeau se rend après les premiers éléments de la
page. Deux faits de rendu commandent le lecteur de grille. Le DOM ÉCLATE une grille à colonnes
figées en deux tables HTML (`<id>-mrss-cont-left-content` et `-none-content`) alors que le SID de
chaque cellule la ré-unifie (`.../row[N]/cell[M]`, M étant l'index dans les ``ColumnIDs`` que la
grille publie), donc le lecteur adresse par SID et jamais par la structure du DOM. Et la grille
PUBLIE son contrat dans son ``lsdata`` : identifiants de colonnes, ``totalRows``, ``visibleRows``,
``scrolling``, ``clientCellThreshold``. Ce dernier point compte plus qu'il n'y paraît : le serveur
n'envoie que les PREMIÈRES lignes (43 à 200 mesurées pour 2000 déclarées), donc une lecture de
grille est souvent partielle et rien dans les lignes ne le montre. `Read Full Webgui Grid` descend
par la barre de défilement et range chaque ligne par son numéro, qui est absolu : la page jette les
plus anciennes en chemin. `Find Webgui Grid Row`, `Double Click Webgui Grid Row` et `Select Webgui Grid
Row` prennent une ligne par la valeur d'une colonne, et descendent jusqu'à elle quand elle n'est pas à
l'écran. `declared_rows` est rendu pour le cas partiel, et `Table Extract Should Be Complete`
(`sapfx_common.table_extract`) est la règle de refus que les trois canaux partagent.

### UI5 Web Components : le moteur `wc`

Les pages bâties sur les **UI5 Web Components** (page d'accueil SuccessFactors,
apps ui5-webcomponents) n'ont **aucun runtime UI5 classique** : pas de
`window.sap`, registre d'éléments vide : les moteurs role et xpath y sont
structurellement aveugles. Le moteur `wc` cherche les custom elements `ui5-*`
dans le **light DOM et dans chaque shadow root ouvert** (les shadow roots
fermés restent hors de portée, comme pour Playwright). Ce parcours profond
date du 2026-08-26 : la description d'avant, « le contenu applicatif reste
dans le light DOM via les slots, seuls les internals vivent dans les shadow
roots », a été démentie par un shell SAP Build Work Zone, qui imbrique des
composants DANS le shadow root d'autres composants (6 hôtes en light DOM, 16
en profondeur, dont trois `ui5-button` que le moteur ne voyait pas) :

- `tag=Button` (type court) matche `ui5-button` **et les tags scopés**
  `ui5-button-<suffixe>` (scoping UI5 WC) ; un tag complet (`tag=ui5-button`)
  fonctionne aussi. Il désigne ce composant seul, jamais un voisin de sa famille
  (`ui5-button-badge`) : chaque UI5 Web Component porte son nom pur en attribut,
  et c'est ce nom que le moteur compare. Un hôte sans cet attribut se compare par
  son tag, suffixe de scoping admis ;
- `properties=` matche les attributs/propriétés de l'hôte avec le *même*
  comparateur que le moteur role (sous-chaîne insensible à la casse, `/regex/`
  borné ; implémentation `valueMatches` partagée) ; `text=` matche le
  `textContent` épuré ;
- `name=` matche le **nom accessible** de l'hôte, c'est-à-dire ce qu'un lecteur d'écran
  annoncerait : `aria-labelledby`/`aria-label`, puis la convention UI5 Web
  Components `accessible-name` (attribut) / `accessibleName` (propriété JS
  non reflétée), puis label/texte visible. Le localisateur « intention
  utilisateur » pour un `ui5-button` à icône seule ou un `ui5-input` sans
  label ;
- les hôtes WC n'ont souvent pas d'id : les correspondances reviennent en
  **chemins CSS** ancrés à l'ancêtre à id le plus proche, une frontière de
  shadow root s'y traduisant par un combinateur DESCENDANT (l'espace), la
  seule forme que le CSS de Playwright sait percer pour le clic et la saisie
  réels (`Click Wc Control`, `Fill Wc Input` cible l'`<input>` interne).

Le recorder web capture/enregistre aussi les hôtes WC sur les pages sans
registre (`Click Wc Control`, assertions Alt+clic). Prouvé en live
(`tests/robot/fiori_wc_smoke.robot`) sur le shell du Demo Kit OpenUI5, bâti en
UI5 Web Components avec de vrais tags scopés, et sur une page de story UI5 Web
Components for React sans registre.

### Iframes de launchpad : `Set Ui5 Frame` (Work Zone / cFLP)

SAP Build Work Zone et le cFLP classique embarquent chaque application dans une
**iframe**, souvent cross-origin : le runtime UI5 dont le bundle a besoin vit
*dans* la frame, pas dans le shell. `Set Ui5 Frame    iframe#application-...`
bascule la bibliothèque : le bundle est injecté et évalué **dans le contexte de la
frame**, et chaque sélecteur retourné est préfixé par la frame + le combinateur de
perçage `>>>` de Playwright (qui traverse les origines). `Set Ui5 Frame` sans
argument revient à la page principale. Prouvé en live sur l'iframe d'échantillon
du Demo Kit OpenUI5, qui porte son propre runtime UI5
(`tests/robot/fiori_frame_smoke.robot` : portée, actions, rechargement et
navigation de la frame) ; éprouvé aussi sur un vrai cFLP SAP Build Work Zone le
2026-08-23. Non revérifié en live : deux applications en frames à la fois.

### Pages hybrides : sonde de composition, pile de frames, moteur `dom`

Un vrai écran composite (shell Work Zone + une app UI5 dans une iframe + une
transaction WebGUI dans une autre + un widget React/vanilla dans un portlet)
mélange les technologies **par région d'une même page**. Trois keywords en font
des citoyens de première classe :

- **`Get Page Composition`**, la sonde de perception hybride : rapporte, par
  région, quelles technologies sont présentes (runtime UI5 classique / hôtes WC
  `ui5-*` / éléments `lsdata` WebGUI / indices React-Angular-Vue), les
  **moteurs recommandés** dans l'ordre de repli, et chaque iframe avec un
  sélecteur Browser réutilisable plus SA composition sondée (un niveau de
  profondeur, best-effort : une frame injoignable porte un champ `error`,
  jamais une perception en échec). À appeler en premier sur un écran inconnu
  pour savoir *quel moteur viser où*.
- **`Push Ui5 Frame` / `Pop Ui5 Frame` / `Get Ui5 Frame Stack`**, la portée de
  frames imbriquées au-dessus de `Set Ui5 Frame` (qui remplace toute la pile) :
  chaque niveau s'empile, la portée effective est le chaînage
  `niveau1 >>> niveau2` de Browser. Un `Pop` de trop échoue bruyamment :
  jamais une portée silencieusement fausse.
- **le moteur `dom`** (`Resolve/Click/Fill Dom …`, `Get Dom Text`,
  `Get Dom Match Count`, `Dom Element Should Be Visible`) : correspondance
  générique sur CSS, texte, rôle ARIA et attributs (mêmes règles
  `valueMatches` que role/wc, mêmes chemins CSS que wc, shadow roots ouverts
  compris : un chemin qui franchit une frontière est résolu segment par
  segment, à la façon dont le CSS de Playwright perce) : les régions
  non-SAP entrent dans la *même grammaire* (polling, chaîne de repli et
  télémétrie de healing compris) au lieu de retomber sur des sélecteurs
  Browser bruts hors bibliothèque. `role=` est le rôle ARIA **calculé**,
  c'est-à-dire l'attribut `role` explicite *ou* la sémantique HTML implicite (un
  `<button>` nu, `a[href]` → `link`, `input[type=checkbox]` → `checkbox`,
  `h1`-`h6` → `heading`…, sous-ensemble pragmatique de HTML-AAM), et
  `name=` est le **nom accessible** (accname simplifié, dans l'ordre de
  précédence W3C : `aria-labelledby`, `aria-label`, `label[for]`/label
  englobant, `alt`, `value` de bouton, texte visible, `title`,
  `placeholder`). Ensemble ils donnent des **localisateurs d'intention
  utilisateur** à la Playwright `getByRole(name=…)` : `role=button
  name=Fermer la notification` survit à tout refactoring DOM/CSS qui
  préserve l'accessibilité du widget. Sur une région SAP, le moteur dédié
  gagne toujours ; `dom` est le dernier recours par conception.

Prouvé en live sur la page d'échantillon du Demo Kit OpenUI5 (runtime UI5,
shell en UI5 Web Components, bannière de consentement non SAP, iframe
d'échantillon portant son propre runtime ; voir
`tests/robot/fiori_hybrid_smoke.robot`). Non vérifié en live : un élément
WebGUI `lsdata` dans la même page et deux niveaux de frames imbriqués, qu'aucune
cible publique ne porte.

### Chaîne de repli de sélecteurs : `Resolve Ui5 With Fallback`

Un keyword, cinq moteurs : essaie **role**, puis **xpath**, puis **sid**, puis
**wc** (`wc={'tag': 'Button', 'text': '…'}`, par ex. une app re-plateformée en
UI5 Web Components dont le registre a disparu), puis **dom**
(`dom={'role': 'button', 'text': '…'}` : le dernier recours, une région
re-plateformée hors de tout cadre SAP), chacun
avec son propre timeout court, et journalise un WARNING dès qu'il réussit sur un
autre moteur que le premier : un localisateur réparé n'est jamais silencieux (le
log dit quel sélecteur corriger, et la réparation est ajoutée au journal
cumulatif `SAPFX_HEALING_LOG` s'il est configuré ; voir
`sapfx_common.healing_telemetry`). Les échecs listent ce que *chaque* moteur a
tenté ; les échecs role ajoutent un indice au niveau du type (« N contrôle(s) de
ce type SONT rendus » vs « aucun ») pour distinguer une mauvaise propriété d'un
mauvais type de contrôle. Depuis la 0.8.7, une forme de repli qui désigne
PLUSIEURS contrôles est refusée (« ambiguous repair ») et la forme suivante est
essayée : `//Button` « réparait » le bouton Go d'une liste Fiori Elements vers
le sélecteur de variante, le premier de neuf boutons. La ligne du journal nomme
le contrôle retenu (`resolved`).

### Fiori Elements : `idSuffix` stable

Fiori Elements v4 génère des ids de contrôles stables et sémantiques se terminant
par des motifs comme `fe::table::Travel::LineItem-innerTable`. La clé de sélecteur
`idSuffix` matche sur ce suffixe (moteur role + capture) ; le recorder l'émet
automatiquement quand un id de contrôle porte un marqueur `fe::` : le localisateur
le plus robuste pour les applications FE.

### Porté depuis playwright-sap

L'arbre de contrôles et le moteur XPath, l'extraction des propriétés propres et héritées, le
comparateur de propriétés, le forage vers les éléments interactables, et la liste de propriétés
prioritaires du Spy sont dérivés de **playwright-sap** (Apache-2.0 ; voir le fichier NOTICE du projet),
ré-implémentés sous la forme d'un bundle injecté unique (sans fork de Playwright) pour Robot Framework.

> **Pourquoi pas `RecordReplay.findDOMElementByControlSelector` ?** L'API `sap.ui.test.RecordReplay`
> de SAP fonctionne, et wdi5 repose sur elle. Cette page disait qu'elle levait une erreur interne
> (`reading 'ancestor'`) en dehors du pipeline OPA5 : c'était notre erreur. Notre première conception
> passait le sélecteur nu, là où l'API l'attend enveloppé, `{selector: {...}}`. Mesuré le 2026-12-27
> sur UI5 1.71, 1.149 et 1.154 : enveloppé, il est résolu ; nu, la même erreur revient. Nous gardons
> nos moteurs parce qu'ils comptent aussi les correspondances, résolvent le XPath et la contenance
> dans le DOM, et ne chargent aucun module de test dans l'application
> (`findAllDOMElementsByControlSelector`, par exemple, n'existe pas en 1.71).
>
> **Champs de saisie composites.** `sap.m.Input` / `SearchField` rendent un `<input>`/`<textarea>`
> interne à l'intérieur du `<div>` racine du contrôle ; il est impossible de saisir dans le
> div. `Fill Ui5 Input` fore automatiquement vers le champ interne.

## Validation

`tests/robot/fiori_smoke.robot` passe de bout en bout contre l'OpenUI5 Demo Kit en ligne
(Robot Framework 7.4.2, Browser 20.0.0) : résoudre un contrôle par type vers son id stable,
remplir son champ de saisie interne, et confirmer qu'un contrôle manquant échoue avec un message clair.

Couverture de versions au-delà du runtime courant :

- **UI5 < 1.67** (avant `Element.registry`) : le repli DOM `registryForEach`
  reste dans le bundle et verrouillé par `tests/unit/test_ui5_compat.py`, mais
  il **n'est plus prouvé en live** : son smoke faisait tourner un runtime 1.60
  dans une page synthétique et a été retiré le 2026-10-13 (validation live
  seulement, et aucune cible live ne sert plus de runtime antérieur à 1.67).
- **UI5 2.0 nightly** : `fiori_ui5v2_smoke.robot` prouve la branche module
  `ElementRegistry` et l'absence de dépendance aux APIs supprimées en 2.x
  (`sap.ui.getCore()`, `Element.registry`, `sap.ui.version`). NB : à UI5con
  (juillet 2026), SAP a annoncé qu'aucune release UI5 2.0 n'est prévue : la
  voie officielle de modernisation est la ligne 1.x legacy-free. Ce smoke
  reste donc une sentinelle non bloquante tant que le CDN nightly/2 est servi
  (il peut disparaître) ; le smoke 1.136-legacy-free est la cible d'avenir.
- **Iframes cross-origin** : `fiori_frame_smoke.robot` (voir `Set Ui5 Frame` ci-dessus).
- **Fiori Elements v4** : `fiori_sflight_smoke.robot` vs un cap-sflight local.

## Pourquoi pas Selenium / CSS brut / wdi5

- **CSS/XPath brut** : cassé par le changement d'ids. C'est exactement le problème que l'on évite.
- **wdi5** : excellent et natif UI5, mais basé sur WebdriverIO et extérieur à Robot Framework.
  Notre stack est Robot, donc la bibliothèque Browser et le bundle injecté `__SAPFX` gardent tout
  dans un seul runner et un seul rapport aux côtés des suites ECC.

## Tests sans SAP

Aucun accès requis : pointez `FIORI_BASE_URL` vers l'**OpenUI5 Demo Kit**
(`https://sdk.openui5.org/`). Ses contrôles sont les mêmes contrôles SAPUI5 qu'un vrai
S/4HANA, de sorte que la stratégie de localisation, `SapFioriLibrary`, et le Spy web peuvent tous être
construits et testés sur des pages de démonstration publiques. Voir
[testing-without-sap.fr.md](testing-without-sap.fr.md).

## Outillage de capture

Le Recorder web capture des localisateurs depuis une page en direct : le **survol** met en évidence le contrôle sous
le curseur (encadré bleu + étiquette) ; le **clic** le capture dans un **panneau flottant**
avec des boutons **copier** par ligne `role` / `xpath` / `sid` / `all` (et copie le dernier
dans le presse-papiers). Il sélectionne la meilleure propriété depuis la liste de priorité et émet
des lignes `Resolve Ui5 Control` + `Resolve Ui5 By Xpath` (XPath unique le plus court), avec
`idSuffix` pour les contrôles Fiori Elements, plus `Resolve Sid` sur les pages WebGUI classiques.
Le **mode record** (`rec`) transcrit un flux complet : clics → `Click Ui5 Control`, champs
saisis → `Fill Ui5 Input`, Alt+clic → assertion de visibilité, **Shift+Alt+clic →
assertion de valeur `Ui5 Text Should Be`** ; `export` télécharge un fichier `.robot`
exécutable. Fonctionne aussi dans les iframes de launchpad (les titres du panneau
affichent `[iframe]` ; l'extension s'injecte dans toutes les frames).
Deux interfaces, un seul programme :

- `tools/recorder_web/recorder_snippet.js` : à coller dans la console DevTools.
- `tools/recorder_web/extension/` : extension navigateur MV3 ; cliquer sur l'icône → Start. Elle
  injecte `recorder.js` dans le monde MAIN de la page (pour accéder à `window.sap`) via
  `chrome.scripting` + `activeTab` (sans permissions d'hôte étendues). Icônes générées
  (`gen_icons.py`) et un constructeur de zip prêt pour le store (`package.py` + `PUBLISHING.md`).

Les deux fichiers JS sont **générés depuis le bundle**
(`python -m SapFioriLibrary.regen_recorder`) afin que la capture ne diverge jamais de la résolution ; un test
unitaire garantit la synchronisation. Le **UI5 Test Recorder** intégré de SAP (Ctrl+Shift+Alt+T) est une
option complémentaire plus lourde.

## État d'avancement

- [x] Moteurs `SapFioriLibrary` role + **XPath**, mots-clés de commodité pour les interactions.
- [x] Moteur de localisation playwright-sap porté (arbre/XPath/comparateur/forage/liste de priorité).
- [x] Génération du **XPath unique le plus court** (`Get Ui5 Xpath`).
- [x] **Moteur WebGUI `sid`** (`Resolve/Click/Fill Sid…`) pour SAP GUI for HTML.
- [x] `fiori_keywords.resource` reflétant le vocabulaire ECC.
- [x] Tests unitaires hors navigateur pour le sélecteur, le bundle, le sid et la logique de synchronisation du recorder.
- [x] **Suite smoke validée de bout en bout** vs l'OpenUI5 Demo Kit en ligne (RF 7.4.2 /
      Browser 20.0.0) : role court/complet, arbre XPath + prédicat `@controlType`, remplissage
      du champ interne, comptage des correspondances, aller-retour xpath-le-plus-court, les deux moteurs échouent clairement.
- [x] Recorder web : mise en évidence au survol, panneau in-app, mode record + export
      `.robot`, généré depuis le bundle (snippet + extension MV3).
- [x] **Multi-versions** : UI5 1.71 → 2.0 nightly prouvé en live (chaîne de repli du
      registre ; le repli DOM < 1.67 reste dans le bundle, verrouillé hors ligne, plus prouvé en live), `Get Ui5 Page Tree mode=diff`, perception pour rf-mcp.
- [x] **0.2.0** : `Set Ui5 Frame` (iframes Work Zone/cFLP), `Resolve Ui5 With
      Fallback` (role→xpath→sid, réparation journalisée), `idSuffix` Fiori Elements,
      `Ui5 Text Should Be` (+ capture d'assertion au recorder).
- [x] **0.2.5** : **moteur `wc`** pour les pages UI5 Web Components sans runtime
      classique (scan light-DOM `ui5-*`, tags scopés, clic/saisie à travers les
      shadow roots, capture recorder ; smoke hors ligne 6/6), chaîne de repli
      étendue à role→xpath→sid→wc, journal de télémétrie de healing
      (`SAPFX_HEALING_LOG`).
- [x] **Canal visuel** (baselines par empreinte perceptuelle sur une capture
      de page, pour ce que l'arbre UI5 ne dit pas) : passé dans les outils de
      l'atelier avec la version 0.8.6.

## Marques

SAP, SAP ECC, SAP S/4HANA, SAP Fiori, SAP BTP, SAP Business AI Platform, SAP HANA, SAP NetWeaver, SAP
GUI, SAPUI5, ABAP et les autres produits et services SAP cités sont des marques
commerciales ou des marques déposées de SAP SE ou de ses sociétés affiliées en
Allemagne et dans d'autres pays. SAPFX est un projet open source indépendant,
sans affiliation, parrainage ni approbation de SAP SE.
