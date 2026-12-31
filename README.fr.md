> [🇬🇧 English](README.md) · **🇫🇷 Français**

<p align="center">
  <img src="https://raw.githubusercontent.com/CyrilM29/robotframework-sapfx/main/assets/logo-library.png" alt="SAPFX : ECC UI5 API Library" width="240">
</p>

# SAPFX : bibliothèques Robot Framework pour tester SAP

[![PyPI](https://img.shields.io/pypi/v/robotframework-sapfx)](https://pypi.org/project/robotframework-sapfx/)
[![Python](https://img.shields.io/pypi/pyversions/robotframework-sapfx)](https://pypi.org/project/robotframework-sapfx/)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue)](https://github.com/CyrilM29/robotframework-sapfx/blob/main/LICENSE)

```bash
pip install robotframework-sapfx
```

SAPFX automatise les tests SAP dans Robot Framework avec **trois bibliothèques,
une par canal** : le client lourd SAP GUI, les applications SAP Fiori et SAPUI5
dans le navigateur, et le canal API OData/RFC. Chacune garde les localisateurs
de sa technologie (un id de scripting SAP GUI, un sélecteur de contrôle UI5, un
entity set OData) ; elles partagent **les mêmes contrats et la même méthode** :
une seule règle de complétude pour extraire un tableau, qu'il vienne d'une
grille ALV, d'une table UI5 ou d'un appel RFC ; une même identité de message
(`MO/E/402`) à l'écran et en RFC ; et, sur les deux canaux à écran, la même
perception de l'écran ou de la page active.
Le vocabulaire métier se construit au-dessus, dans les keywords Robot Framework
de votre projet : c'est là qu'un test cesse de dépendre du canal. Un même run
peut traverser les trois
(préparer les données par l'API, piloter l'écran pour ce qu'on teste vraiment,
vérifier le résultat par un autre canal). Comme elles savent aussi écrire,
supprimer et recouper leurs propres écritures par deux canaux, les mêmes
bibliothèques s'ouvrent au-delà du test, vers les jeux de données, les bases à
garnir et les chargements contrôlés (voir « Au-delà du test »
plus bas pour ce qui est prouvé et ce qui ne l'est pas encore).

Ce dépôt publie les **sources des bibliothèques**, leur **documentation** et la
**référence des keywords**. Les bibliothèques sont distribuées sur PyPI sous le
nom `robotframework-sapfx`.

| Bibliothèque | Canal | Pilotée par |
| --- | --- | --- |
| **`SapEccLibrary`** | SAP GUI for Windows (backend ECC, S/4HANA) | L'API SAP GUI Scripting via COM (`pywin32`). Compatible sans changement avec [robotframework-sapguilibrary](https://github.com/frankvanderkuur/robotframework-sapguilibrary) : chacun de ses keywords garde son nom et sa signature, quelques-uns échouent désormais franchement là où elle rendait une valeur trompeuse. |
| **`SapFioriLibrary`** | SAP Fiori / SAPUI5, UI5 Web Components, SAP GUI for HTML | La [bibliothèque Browser](https://github.com/MarketSquare/robotframework-browser) (Playwright), avec des **sélecteurs de contrôles UI5 stables** au lieu des ids DOM générés. Moteur de localisateurs porté de [playwright-sap](https://github.com/ArpitSureka/playwright-sap). |
| **`SapApiLibrary`** | OData v2 et v4, RFC / BAPI | La bibliothèque standard Python pour HTTP (protocole CSRF SAP compris) ; RFC optionnel via `pyrfc`. |

Un quatrième paquet, `sapfx_common`, porte la logique pure que les trois
partagent (attente, scores des ids les plus proches, diff de perception, moteur
de localisateurs humains, contrat d'extraction de tableaux...). Une vingtaine
de ses modules sont des bibliothèques Robot à part entière, importées une par
une et documentées sur leur propre page de la référence des keywords :
`Library    sapfx_common.table_csv` (aussi `table_json`, `table_xlsx`,
`table_svg`, `table_parquet`) écrit une extraction et la relit,
`sapfx_common.table_extract` porte la garde commune
`Table Extract Should Be Complete`, `sapfx_common.artifacts` écrit et relit
des artefacts JSON déterministes, et `sapfx_common.rap_preview` construit le
chemin de l'aperçu Fiori Elements d'un service RAP.

🌐 **[Page du projet SAPFX](https://www.aicabra.com/sapfx.html)** sur AI Cabra.

📖 **[Documentation des keywords](https://cyrilm29.github.io/robotframework-sapfx/)**
(en anglais) : une page de référence par bibliothèque et une pour les modules
de `sapfx_common`, chaque keyword avec ses arguments ; chaque keyword des trois
bibliothèques se termine en plus par un exemple d'utilisation.

## Installation

```bash
pip install robotframework-sapfx            # les trois bibliothèques
pip install "robotframework-sapfx[web]"     # + bibliothèque Browser, pour SapFioriLibrary
rfbrowser init                              # une fois : navigateurs Playwright
```

Autre extra : `parquet` (pyarrow, pour les exports Parquet). Prérequis par
canal :

- **Tous** : Python 3.10 ou plus, Robot Framework 7.4 ou plus.
- **`SapEccLibrary`** : Windows, SAP GUI for Windows, et le scripting activé
  côté serveur (RZ11 `sapgui/user_scripting`) et côté client.
  `Scripting Should Be Fully Enabled` vérifie les deux et nomme le paramètre à
  corriger. Épinglez `pywin32` exactement dans votre fichier d'environnement :
  c'est la première source de casse COM.
- **`SapFioriLibrary`** : l'extra `web` et `rfbrowser init`. Aucun système SAP
  n'est nécessaire pour l'essayer : l'OpenUI5 Demo Kit public est une cible
  valable.
- **Le RFC de `SapApiLibrary`** (optionnel) : `pyrfc`, épinglé
  (`pip install pyrfc==3.3.1` : SAP a archivé le projet et toutes ses versions
  PyPI sont retirées, donc pip n'en choisit plus aucune seul ; roues
  précompilées jusqu'à Python 3.12 seulement), et le runtime SAP NW RFC, qu'une
  installation de SAP GUI for Windows 8.00 fournit en général déjà (composant
  « SAP NWRFC x64 Shared »). Sans lui, les keywords RFC le disent et le reste
  de la bibliothèque fonctionne.

Les systèmes SAP encore accessibles gratuitement pour s'exercer (SAP a arrêté
l'image Docker ABAP Platform Trial), ainsi que les prérequis côté SAP, sont
décrits dans [docs/testing-without-sap.fr.md](docs/testing-without-sap.fr.md).

**Depuis la 0.8.8 ou une version antérieure** : deux mots de passe pouvaient se
montrer là où ils ne devaient pas, et la 0.8.9 ferme les deux.

- Sur une page qui reprend le focus pendant son chargement, comme la page de
  connexion d'un système ABAP, un mot de passe saisi par
  `Log In Via Identity Provider`, `Fill Ui5 Input`, `Fill Dom Input`,
  `Fill Wc Input` ou `Fill Sid Input` pouvait arriver dans un autre champ,
  visible à l'écran et sur une capture.
- Le mot de passe d'un SAProuter porté par une chaîne de connexion (`/P/...`)
  était répété par `Open Connection By String` quand il échouait, et par
  `Get Open Sap Gui Connections` et `Sap Gui Should Have No Open Connection`.

Si c'est votre cas, cherchez le mot de passe dans vos anciennes captures, vos
`output.xml` et vos `log.html`, et changez-le s'ils ont été partagés.

Cette version fait aussi échouer, en disant pourquoi, beaucoup de keywords qui
donnaient une réponse fausse sans rien dire : une suite verte pour une mauvaise
raison peut devenir rouge. Les changements que vous avez le plus de chances de
rencontrer :

- `Status Message Should Be Success` échoue sur une barre de statut vide, et
  `User Should Not Be Authorized` sur un champ d'autorisation mal orthographié.
- `Read Abap List` rend toute la liste, et non la seule page affichée, et
  `Read Ui5 Table` ne décale plus les valeurs quand une colonne est masquée.
- `Wait Until Api Available` s'arrête à la première connexion refusée :
  réessayer pouvait verrouiller le compte SAP.
- Les keywords de job de fond jugent le mandant de la connexion (`client=*`
  pour tous).
- `tag=` désigne un seul UI5 Web Component, et non plus toute sa famille : un
  compte peut baisser.
- `Run Transaction` refuse un code qui commence par `/o`.

**Depuis la 0.8.7 ou une version antérieure** : `Log In Via Identity Provider`,
`Fill Ui5 Input`, `Fill Dom Input` et `Fill Wc Input` écrivaient en clair dans
`output.xml` la valeur saisie, même donnée comme un `Secret`. La 0.8.8 ne le
fait plus. Si vous avez saisi un mot de passe avec eux, cherchez-le dans vos
anciens `output.xml` et `log.html`, et changez-le s'ils ont été partagés. Trois
autres changements peuvent se voir dans une suite : `Fill Multiple Selection`
remplace désormais la sélection de son critère au lieu de s'y ajouter ;
`Read Rfc Table` et `Wait For Background Job` refusent, avant l'appel, une
valeur plus longue que le champ comparé ; et les raisons de verrouillage de
`Get User Logon State` et `Read Standard Users Status`, décalées d'un bit
jusqu'à la 0.8.7, sont maintenant justes. `Scripting Should Be Fully Enabled`
échoue quand aucune session SAP GUI n'est ouverte : il passait sans avoir rien
lu.

## Démarrage rapide

**SAP GUI** (identifiants en ligne de commande :
`robot -v "PASSWORD: Secret:..." suite.robot` ; la variable typée de Robot
Framework 7.4 garde le mot de passe hors des journaux, même en niveau TRACE) :

```robotframework
*** Settings ***
Library    SapEccLibrary

*** Variables ***
${CONNECTION}    MY SYSTEM
${USER}          DEVELOPER
${PASSWORD}      ${EMPTY}
${GRID}          wnd[0]/usr/cntlGRID1/shellcont/shell

*** Test Cases ***
Read The Clients Table In SE16
    Open Sap Logon
    Connect To Session With Retry
    Open Connection    ${CONNECTION}
    Log In To Sap    ${USER}    ${PASSWORD}
    Scripting Should Be Fully Enabled
    Use ALV Grid In Data Browser
    Input Text    wnd[0]/usr/ctxtDATABROWSE-TABLENAME    T000
    Send Vkey    0
    Send Vkey    8
    ${rows}=    Read Full Grid    ${GRID}
    Log    ${rows}
```

Dans un vrai projet, les ids des éléments SAP vivent dans un fichier de
resources de keywords métier, et les cas de test ne parlent que le langage
métier.

**SAP Fiori / SAPUI5** (tourne tel quel sur l'OpenUI5 Demo Kit public) :

```robotframework
*** Settings ***
Library    Browser
Library    SapFioriLibrary    ui5_timeout=20s

*** Test Cases ***
Search The API Reference
    New Browser    chromium    headless=True
    New Page       https://sdk.openui5.org/#/api
    Fill Ui5 Input    Button    controlType=SearchField
    ${xpath}=    Get Ui5 Xpath    controlType=SearchField
    Log    ${xpath}
    [Teardown]    Close Browser
```

**OData** (un service SAP Gateway, ici la boutique de démonstration EPM de
l'image trial ABAP) :

```robotframework
*** Settings ***
Library    SapApiLibrary

*** Variables ***
${PASSWORD}    ${EMPTY}

*** Test Cases ***
Count The Products
    Open Api Session    http://localhost:50000    user=DEVELOPER
    ...                 password=${PASSWORD}    sap_client=001
    ${count}=    Get Odata Count    /sap/opu/odata/sap/SEPMRA_SHOP/Products
    Should Be True    ${count} > 0
    ${first}=    Get Odata Entities    /sap/opu/odata/sap/SEPMRA_SHOP/Products    top=3
    Length Should Be    ${first}    3
    [Teardown]    Close All Api Sessions
```

## Ce que les bibliothèques apportent

- **Une vraie synchronisation**, jamais d'attente fixe : `Wait Until Busy Done`,
  `Wait Until Element Present` (SAP GUI), `Wait For Ui5 Idle` (réseau,
  indicateurs d'occupation et période de calme continue, sur les pages UI5 et
  non UI5). L'état qu'un test attend a son keyword, sans boucle de reprise : un
  popup ouvert ou fermé (`Wait For Ui5 Popup`), un contrôle parti
  (`Ui5 Control Should Not Be Visible`), un toast, un thème, l'écran SAP GUI
  attendu (`Current Screen Should Be`), les lignes qu'une mise à jour asynchrone
  écrit (`Wait For Rfc Table Rows`, `Wait For Odata Entities`). Une page
  illisible n'est jamais prise pour une absence.
- **Des assertions indépendantes de la langue** : `Run Transaction` compare
  la transaction réellement active à celle demandée, jamais un texte
  traduit ; `Get Status Message Identity` lit la classe, le type et le numéro
  du message ; `Ui5 Should Have No Messages Of Type` juge le type du message
  côté web. Dates et nombres se saisissent au format de l'utilisateur
  (`Input Date`, `Input Number`, `Fill Ui5 Date`), et le mode affichage ou
  modification d'un écran se lit sur un champ
  (`Element Should Be Changeable`), jamais sur son titre traduit.
- **Des tableaux lus comme des données** : grilles ALV par titre de colonne
  (`Read Grid`, `Read Full Grid`, `Get Grid Column Titles`), table controls,
  arbres, listes ABAP classiques, tables UI5 et grilles SAP GUI for HTML, lues
  jusqu'à la dernière ligne par `Read Full Ui5 Table` et `Read Full Webgui Grid` ; un
  seul contrat d'extraction pour tous les canaux, qui refuse une lecture
  partielle au lieu de la faire passer pour complète, et cinq formats d'export
  (CSV, JSON Lines, XLSX, SVG, Parquet).
- **La bonne ligne, par une valeur qu'elle porte** : `Find Row By Column Value`
  (SAP GUI), `Click Ui5 Table Row` (SAP Fiori) et `Double Click Webgui Grid Row`
  (une transaction classique dans le navigateur) descendent jusqu'à elle, où
  qu'un tri ou une nouvelle entrée l'ait déplacée.
- **Des localisateurs humains** : sur SAP GUI, `Fill Field By Label`,
  `Click Button By Label`, `Read Field By Label`, par libellé visible et
  géométrie ; sur SAP Fiori, `label=` dans tout keyword qui prend un sélecteur
  de contrôle (`Click Ui5 Control    label=Go`). Une ambiguïté est toujours
  remontée avec ses candidats, jamais tranchée par un premier résultat
  silencieux.
- **Un écran entier en un appel** : `Fill Screen Fields`
  (SAP GUI), `Fill Ui5 Fields` (SAP Fiori) et `Fill Webgui Fields` (une
  transaction classique dans le navigateur) prennent des couples
  `Libellé=valeur`, dates, cases et listes comprises ; `Read ...` et
  `... Should Be` font le reste. `Fill Table Control Rows` (SAP GUI) et
  `Add Ui5 Table Rows` (SAP Fiori) ajoutent les postes d'une commande, ligne
  après ligne, par titre de colonne. `Pick F4 Value`, `Pick Ui5 Value Help` et
  `Pick Webgui F4 Value` choisissent une valeur dans l'aide à la saisie d'un
  champ.
- **Un choix par sa clé, la même dans toutes les langues** :
  `Select Combo Box Entry By Key` (SAP GUI), `Select Ui5 Dropdown Entry By Key`
  et `Select Ui5 Tab By Key` (SAP Fiori) ; `Set Ui5 Checked State` met une case
  ou un interrupteur dans l'état voulu.
- **Les transactions classiques dans le navigateur** (SAP GUI for HTML) :
  `Run Webgui Transaction` change de transaction dans la session ouverte,
  `Webgui Status Message Should Be` juge le message par son type,
  `Send Webgui Vkey` échoue quand la page ne transmet pas la touche à SAP, et
  `Log Off Webgui Session` termine la session.
- **Cinq moteurs de résolution côté web** : UI5 `role` et `xpath`
  hiérarchique (`//Table//Button[@text='Edit']`), `sid` pour SAP GUI for HTML,
  `wc` pour les pages UI5 Web Components sans runtime classique, et `dom` (rôle
  ARIA et nom accessible) pour les zones non SAP des pages hybrides ; les
  iframes imbriquées des launchpads par une pile de frames ;
  `Get Page Composition` dit quelle technologie vit où.
- **Des échecs qui indiquent la correction** : un élément SAP GUI absent liste
  les ids les plus proches à l'écran, avec leur score, et nomme l'écran
  réellement affiché ; `Resolve Ui5 With Fallback` essaie les autres moteurs
  web avec un avertissement journalisé.
- **La perception de l'écran**, pour le débogage : `Get Screen Signature`
  (vue complète, différentielle ou formulaire de l'écran actif),
  `Get Open Windows`, `Get Ui5 Page Tree` et son mode différentiel.
- **Des préflights qui nomment leur remède** : scripting côté serveur et
  client, posture de sécurité du poste, activation de la Gateway,
  disponibilité du canal RFC ; et la configuration de sécurité du serveur ABAP
  lue par RFC (paramètres de profil jugés sur leur code de retour).
- **Le canal API comme plateforme de données** : CRUD OData complet avec CSRF,
  `$batch`, pagination pilotée par le serveur, perception du `$metadata` avec
  les libellés humains, une fabrique de données de test qui nettoie derrière
  elle, BAPI jugées par type de message et refus assertés par identifiant de
  message, lectures de tables RFC, jobs de fond et leur spool, IDocs sortants
  (création, attente sur le code de statut, lien avec l'IDoc entrant par son
  TID) et documents de modification.
- **Un garde-fou d'écriture** sur les canaux SAP GUI, HTTP (OData) et RFC,
  pas sur le navigateur : un fichier de politique désigné par
  `SAPFX_SESSION_POLICY` peut placer chaque session en mode `read_only` ou
  restreindre les transactions et les modules fonction qu'elle peut lancer ;
  une écriture refusée n'atteint jamais SAP. C'est un garde-fou
  d'exploitation : les autorisations SAP restent le vrai contrôle.
- **Des lectures de sécurité et d'exploitation** : utilisateurs et rôles de
  test créés et supprimés derrière une liste blanche (`Ensure Test User`,
  `Ensure Test Role`), les échecs d'autorisation d'un autre utilisateur lus
  dans SU53, le journal d'erreurs et le registre de services de la Gateway, le
  certificat TLS que STRUST déclare confronté à celui que l'ICM sert, et la
  nature d'un service OData (RAP, BOPF, Gateway ou CAP) prouvée par son
  `$metadata` (`Get Odata Service Nature`).
- **Plusieurs sessions SAP GUI** par alias dans une même suite (`Log In To Sap`
  garde les autres connexions de l'utilisateur sauf demande contraire,
  `Close Sap Gui Connection` ferme une connexion et vérifie qu'elle a disparu),
  la navigation
  dans le launchpad SAP Fiori par intent et la connexion par un fournisseur
  d'identité, les compteurs de tuiles lus comme des nombres
  (`Get Flp Tile Counter`), le mode Espaces et Pages lu de trois façons
  (`Get Flp Spaces Mode`), et des lectures d'identité (release, kernel,
  mandant ; par HTTP seul avec `Get Abap Software Components`) qui prouvent à
  quel système un test parle réellement.

Les équipes qui testent des applications UI5 avec un outillage JavaScript
connaissent [wdi5](https://github.com/ui5-community/wdi5),
la référence hors de Robot Framework. SAPFX ne le remplace pas : son périmètre
est l'automatisation de tests SAP dans Robot Framework, où le client lourd, le
canal API et Fiori partagent un exécuteur, un rapport et les mêmes contrats.

## Ce que couvre la bibliothèque libre

La bibliothèque libre porte ce qu'il faut à un test pour piloter SAP sur ses
canaux : se connecter, percevoir, trouver, agir, attendre, lire et vérifier,
ainsi que les protocoles derrière. Les outils de l'atelier construits au-dessus
n'en font pas partie : le support des agents IA (cartes d'écran numérotées,
captures annotées, diagnostic agrégé), l'auto-réparation des localisateurs,
les baselines visuelles et la veille de dérive, les keywords de politique
d'écriture et d'approbation, la télémétrie, l'analyse d'impact, la
cartographie du paysage, le verdict de release, les artefacts de campagne et
l'extraction de table par RFC. Ils ont quitté la bibliothèque libre dans la
version 0.8.6 et font partie des outils de l'atelier, délivrés sur devis ; les
versions précédentes sur PyPI les gardent, sous la même licence Apache 2.0. De
nouvelles capacités rejoignent la bibliothèque libre au fil du temps,
quelques-unes à chaque version.

Désormais, un keyword public ne quitte la bibliothèque libre qu'après un avis
de dépréciation : sa documentation commence par *DEPRECATED* et nomme son
remplaçant (Robot Framework avertit alors à chaque appel), ce README le cite,
et il n'est retiré qu'au plus tôt deux versions et 90 jours plus tard.

Déprécié aujourd'hui, depuis la version 0.8.6 : `Lookup Business Term` dans les
trois bibliothèques. Importer `Library    sapfx_common.vocabulary` et appeler le
keyword du même nom qui s'y trouve : mêmes arguments, même résultat.

## Au-delà du test

Les bibliothèques ont été conçues pour tester SAP, et cela reste leur cœur. Ce
qui rend un test fiable (écrire une donnée par un canal, la relire par un autre
canal indépendant, la supprimer et constater qu'elle a disparu) fonctionne aussi
en dehors d'un test. Trois usages en découlent :

- **Jeux de données de test** : créer des jeux complets et cohérents,
  identifiables comme données de test, pour alimenter les campagnes.
- **Garnir des bases pour les tests de performance** : peupler des bases SAP
  vides ou incomplètes avant une campagne de charge.
- **Chargements de paramétrage et de migration** : charger des données métier
  complexes dans un environnement cible, et contrôler le chargement par un
  second canal, par exemple dans une migration d'ECC vers S/4HANA.

Pour être précis sur l'état : l'écriture, la suppression et le contrôle croisé
par deux canaux sont validés en direct sur des systèmes SAP de développement,
jamais sur un système client. Les trois usages eux-mêmes sont un cap, pas des
fonctions livrées. Il n'existe pas encore de générateur de jeux de données dans
les bibliothèques, aucun volume ni temps de chargement n'a été mesuré, et
aucune migration n'a été jouée. L'angle pour les migrations est le chargement
scripté et son contrôle croisé, pas le remplacement des outils de chargement et
de migration de SAP.

## Documentation

| Document | Sujet |
| --- | --- |
| [Référence des keywords](https://cyrilm29.github.io/robotframework-sapfx/) | Tous les keywords des trois bibliothèques et des modules de `sapfx_common` (en anglais) |
| [docs/architecture.fr.md](docs/architecture.fr.md) | Comment les bibliothèques sont construites et s'articulent |
| [docs/fiori-architecture.fr.md](docs/fiori-architecture.fr.md) | Le côté web : sélecteurs UI5, moteurs, frames, pages hybrides |
| [docs/testing-without-sap.fr.md](docs/testing-without-sap.fr.md) | Les systèmes SAP disponibles pour tester, les prérequis côté SAP |
| [docs/sap-test-data.fr.md](docs/sap-test-data.fr.md) | Les données et cibles de test disponibles sans système client |
| [docs/ecc-validation.fr.md](docs/ecc-validation.fr.md) | La validation sur un système ABAP réel, pas à pas |
| [docs/hardening-test-environment.fr.md](docs/hardening-test-environment.fr.md) | Liste de contrôle de sécurité : serveur, poste, côté web |
| [docs/migrating-from-sapguilibrary.fr.md](docs/migrating-from-sapguilibrary.fr.md) | Migrer depuis robotframework-sapguilibrary |
| [docs/migrating-from-cbta.fr.md](docs/migrating-from-cbta.fr.md) | Migrer depuis SAP CBTA |
| [docs/audit-upstream.fr.md](docs/audit-upstream.fr.md) | Les keywords de robotframework-sapguilibrary absorbés par SapEccLibrary, et ce qui a changé |

Chaque document existe en anglais et en français (`*.fr.md`). Ils ont été
écrits avec les bibliothèques dans l'atelier du mainteneur : quand ils
mentionnent une couche de resources métier (`resources/`), des tests
(`tests/`), des scripts, des plans (`specs/`), des recorders ou des agents
de test, ils décrivent cet atelier, qui ne fait pas partie de ce dépôt.

## Organisation

```text
src/SapEccLibrary/      SAP GUI for Windows (COM) ; keywords/ un mixin par
                        capacité, y compris ceux de robotframework-sapguilibrary
src/SapFioriLibrary/    Fiori / UI5 / Web Components / SAP GUI for HTML
                        (bibliothèque Browser) ; JavaScript injecté dans *.js.tpl
src/SapApiLibrary/      OData v2/v4 et RFC / BAPI optionnels
src/sapfx_common/       logique pure partagée
docs/                   documentation des bibliothèques (EN/FR), docs/libdoc/ = pages des keywords
```

## Signalements

Les rapports d'anomalie et les suggestions sont les bienvenus en
[issues GitHub](https://github.com/CyrilM29/robotframework-sapfx/issues).

## Licence

Apache 2.0. Inclut du code absorbé de robotframework-sapguilibrary, des
moteurs de localisateurs portés de playwright-sap et des techniques adaptées de
RoboSAPiens et de playwright-praman ; voir [LICENSE](LICENSE) et
[NOTICE](NOTICE).

## Marques

SAP, SAP ECC, SAP S/4HANA, SAP Fiori, SAP BTP, SAP Business AI Platform, SAP HANA, SAP NetWeaver, SAP
GUI, SAPUI5, ABAP et les autres produits et services SAP cités sont des marques
commerciales ou des marques déposées de SAP SE ou de ses sociétés affiliées en
Allemagne et dans d'autres pays. SAPFX est un projet open source indépendant,
sans affiliation, parrainage ni approbation de SAP SE.
