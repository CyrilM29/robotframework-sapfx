> [🇬🇧 English](hardening-test-environment.md) · **🇫🇷 Français**

# Durcir l'environnement de test SAP

L'automatisation de tests concentre le risque en un seul endroit : un poste qui
détient de **vrais identifiants SAP**, tape de **vraies données dans de vrais
écrans**, enregistre écrans et frappes, et expose une API d'automatisation que
n'importe quel processus local peut piloter. Ce guide est la checklist de
sécurité de cet environnement (versant serveur, poste, web et agents IA
via MCP), et relie chaque point aux **keywords de préflight** qui le vérifient
automatiquement.

Sources : SAP GUI Scripting Security Guide (help.sap.com), note de sécurité
SAP 3472837 / CVE-2025-0055 (janvier 2025), annonce GA de SAP GUI for Windows
8.10 (SAP Community, juillet 2026), note de sécurité SAP 3747367
(Patch Day de juillet 2026, SAP GUI for HTML).

## 1. Versant serveur (paramètres de profil RZ11)

Le SAP GUI Scripting est **désactivé par défaut** (`sapgui/user_scripting =
FALSE`). Un script a **exactement les droits de l'utilisateur qui le lance** :
le serveur ne distingue pas le trafic scripté du trafic humain. La conséquence
joue dans les deux sens :

- le scripting n'élève aucun privilège, mais
- un script sans surveillance peut créer de la mauvaise donnée en masse, à la
  vitesse des autorisations de l'utilisateur de test.

Posture recommandée :

| Paramètre | Valeur recommandée | Pourquoi |
|---|---|---|
| `sapgui/user_scripting` | `TRUE` (en MAJUSCULES !) sur les **systèmes de test uniquement** | prérequis de tout scripting |
| `sapgui/user_scripting_per_user` | `TRUE` | scripting réservé aux utilisateurs détenant **S_SCR Execute(16)** (classe BC_A), à n'accorder qu'au compte de test dédié. C'est le mécanisme SAP officiel pour cantonner le scripting sans serveur d'application dédié |
| `sapgui/user_scripting_set_readonly` | `FALSE` sur les systèmes de test | à `TRUE`, l'API lit mais ne peut plus agir : les tests échouent bizarrement |
| `sapgui/user_scripting_disable_recording` | `FALSE` si vous utilisez le recorder à événements natifs | à `TRUE`, tous les **événements** de scripting sont coupés (le mode `--engine native` du recorder desktop replie automatiquement sur le polling) |

Ne jamais activer le scripting largement en production ; donner à l'utilisateur
de test les rôles métier minimaux qu'exigent les scénarios, rien de plus.

**Préflight :** `Scripting Should Be Fully Enabled` (Suite Setup) échoue tôt
avec le paramètre RZ11 exact à corriger, et nomme désormais la piste
`per_user`/S_SCR quand le serveur refuse le scripting alors que
`user_scripting = TRUE`.

### WebGUI (SAP GUI for HTML) : activer en connaissance de cause

Le moteur WebGUI `sid` a besoin du service ICF
`/default_host/sap/bc/gui/sap/its/webgui`, **inactif par défaut**. Avant de
l'activer, connaître la **note de sécurité SAP 3747367** (Patch Day de
juillet 2026) : une corruption mémoire dans SAP GUI for HTML notée
**CVSS 9.9** (attaquant authentifié → lecture/modification de données,
indisponibilité), qui concerne tout nœud ICF dont le réglage GUI interactif
est actif. Le correctif est un **patch kernel** ABAP (avec arrêt) ; l'unique
contournement (désactiver les nœuds ICF) supprime le WebGUI. Les systèmes
d'essai comme l'image Docker A4H tournent généralement sur un kernel non
patché : les garder sur un réseau isolé, n'activer le service `webgui` que
sur des systèmes de test, et ne jamais l'exposer au-delà du segment de test.

## 2. Versant poste (SAP GUI for Windows)

### Niveau de patch : chiffrement de l'historique de saisie (CVE-2025-0055)

Jusqu'en janvier 2025, SAP GUI for Windows stockait l'**historique de saisie**
(chaque valeur tapée dans les champs, y compris par vos runs de test) dans des
fichiers SQLite locaux (`SAPHistory<WINUSER>.db`) protégés par un **XOR à clé
statique**, trivialement réversible (CVE-2025-0055, note SAP 3472837 ; la
variante SAP GUI for Java est la CVE-2025-0056). Corrigé à partir de **SAP GUI
for Windows 8.00 PL9** ; la 8.10 (GA 16/07/2026, supportée jusqu'au
30/06/2029) embarque le correctif. Attention : la 8.00 sort du support complet
le **12/01/2027** : planifier la migration 8.10 des postes de test.

### Désactiver l'historique de saisie sur les postes de test

Même patché, l'historique reste une copie de tout ce que vos suites tapent,
posée dans le profil Windows. Sur un poste de test : **Options → Local Data →
History → désactiver**, et purger les fichiers `SAPHistory*.db` existants.

**Préflight :** `Client Security Should Be Hardened` échoue si le client est
vulnérable à la CVE, si des bases d'historique sont présentes
(`allow_input_history=True` pour tolérer en connaissance de cause), ou si la
version de SAP GUI n'a pas pu être lue (s'attacher d'abord à SAP Logon) ;
`Get Client Security Status` retourne la posture complète en lecture seule
(y compris à travers rf-mcp).

### Autres points du poste

- Compte Windows dédié à l'exécution des tests ; les répertoires de captures
  (`tools/recorder/captures/`, `results/` Robot) restent hors VCS, car les
  captures d'écran peuvent contenir des données personnelles (RGPD) : traiter
  les artefacts de run comme de la donnée.
- La télémétrie de healing (`SAPFX_HEALING_LOG`) **ne journalise jamais les
  valeurs saisies** : c'est voulu ; le préserver en cas d'extension.
- Le journal des touches (`SAPFX_TOUCH_LOG`, inactif tant que la variable ne
  nomme pas un fichier) consigne ce qu'un run a touché : la transaction
  démarrée, le chemin HTTP sans sa requête (service et entity set OData, ou la
  ressource elle-même quand ce n'est pas de l'OData), le module fonction RFC,
  la table que `RFC_READ_TABLE` lit et la transaction qu'un appel RFC joue
  (`ABAP4_CALL_TRANSACTION`). Il **ne journalise jamais une valeur** : ni
  requête, ni corps, ni paramètre RFC hors le nom de cette table ou ce code de
  transaction, ni hôte, ni identifiant. Il ne fait jamais échouer un geste :
  un fichier impossible à écrire est signalé une fois en avertissement. C'est
  un journal de couverture, distinct du journal d'audit, qui consigne les
  décisions de gouvernance et laisse les lectures de côté.
- Le mode accessibilité (réglage du poste) est requis pour lire les listes
  ABAP classiques, voir `Abap List Should Be Readable` (préflight
  fonctionnel, même philosophie).

## 3. Identifiants

- Ne jamais coder en dur des identifiants dans les `.robot` ou les
  resources : les injecter à chaque run depuis les secrets CI ou un coffre
  local, sous forme de **variable typée `Secret`** (Robot Framework 7.4) :
  `-v "SAP_PASSWORD: Secret:…"`. Un `Secret` est masqué partout (même un log
  TRACE n'affiche que `<secret>`) et tous les keywords des trois
  bibliothèques qui acceptent un mot de passe le prennent (`Input Password`,
  `Log In To Sap`, `Open Sap Session`, `Open Api Session`, `Open Rfc Connection`,
  `Log In Via Identity Provider`, `Fill Ui5 Input`, `Fill Dom Input`,
  `Fill Wc Input`, `Fill Sid Input`), en ne le déballant qu'à la frontière
  COM/HTTP, ou en le passant à `Fill Secret` de la bibliothèque Browser côté
  web.
- Une chaîne ordinaire `-v SAP_PASSWORD:…` fonctionne toujours partout, mais
  sa valeur brute affleure dans les logs TRACE quand les keywords répètent
  leurs arguments, et dès le niveau INFO quand l'un des quatre keywords
  `Fill ... Input` ci-dessus la saisit (la bibliothèque Browser journalise
  le texte qu'elle remplit) : la forme typée `Secret` est le réglage
  recommandé. Dans les deux cas, garder les keywords type `Input Password`
  (qui ne journalisent jamais la valeur) pour les champs mot de passe.
- Préférer SNC/SSO quand le paysage le permet (plus de mot de passe en jeu).

## 4. Versant web (Fiori / bibliothèque Browser)

- **Extension recorder MV3** : l'injection est bornée à `activeTab` (geste
  utilisateur requis), pas de permissions d'hôte larges, à préserver ; le zip
  du store est construit depuis les sources (`package.py`), ne jamais ajouter
  de code hébergé à distance (politique MV3).
- **Débogage du navigateur embarqué** (`Enable Embedded Browser Debugging`)
  ouvre un **port de debug CDP** sur le runtime WebView2 : n'importe quel
  processus local peut s'y attacher. Postes de test uniquement, jamais sur une
  machine partagée ; retirer la variable pour l'usage normal.
- **CSP** : le bundle `__SAPFX` est injecté via l'evaluate de Playwright
  (CDP), que la CSP de la page ne bloque pas : aucun assouplissement CSP n'est
  requis sur le système testé (prouvé en live sur la page de connexion du
  launchpad ABAP, qui sert `default-src 'self'` : `fiori_csp_smoke.robot`).
- **Journal propre à Browser** : le journal du processus Node de la bibliothèque
  Browser (`playwright-log.txt`) écrit les valeurs en clair, identifiants passés
  à `New Context` compris : importer la bibliothèque avec
  `enable_playwright_debug=disabled`.

## 5. Versant agents IA / MCP

- rf-mcp tourne en **stdio** (aucune écoute réseau) ; le garder ainsi, sans
  l'exposer via un pont TCP sur une machine partagée.
- Les états API et Fiori sont partitionnés par session rf-mcp. Conserver une
  seule session ECC live par process, car rf-mcp 0.31 n'attribue pas fiablement
  les appels de resources imbriquées (voir `integrations/robotmcp/README.fr.md`).
- La perception (signatures d'écran, screenshots) peut contenir de vraies
  données métier : les transcripts MCP et logs d'agents sont de la **donnée**,
  soumise aux mêmes règles de rétention que les artefacts de run.
- Contenir l'injection de prompt : un agent agit avec les droits de
  l'utilisateur de test : le compte de test à moindre privilège du §1 est
  aussi votre limiteur de rayon d'explosion.
- **Politique d'écriture (depuis le 2026-10-08) : un garde-fou d'exploitation,
  pas un contrôle de sécurité.** Un fichier de politique désigné par la
  variable d'environnement `SAPFX_SESSION_POLICY` (JSON : mode, transactions
  et modules fonction permis ou bloqués) est appliqué par `SapEccLibrary` et
  `SapApiLibrary` AVANT le geste, donc un refus n'envoie rien à SAP
  (`SapFioriLibrary` ne le lit pas : un clic dans le navigateur n'est pas
  couvert) : `read_only` refuse toute écriture, `full` (le défaut) laisse
  passer les écritures et les journalise. Une écriture est le geste
  d'enregistrement à l'écran (touche virtuelle 11, bouton `tbar[0]/btn[11]`, et
  depuis le 2026-12-27 tout bouton qui porte l'icône d'enregistrement, ou la
  touche qui le presse : le dialogue de création d'un ordre de transport
  enregistre par Entrée),
  une méthode HTTP autre que `GET`/`HEAD`, ou un module RFC hors de la liste
  blanche de lecture (un appel RFC synchrone valide en base à son retour, donc
  refuser le seul commit ne protégerait rien). La politique lue dans
  l'environnement est verrouillée, et son empreinte SHA-256 accompagne chaque
  entrée du journal d'audit (fichier JSONL cumulatif avec `SAPFX_AUDIT_LOG`,
  décisions et cibles nommées seulement, jamais une valeur). Qui tient le
  poste peut le contourner. Ne sont pas reconnus à l'écran : une suppression qui
  écrit aussitôt, une entrée de menu, un bouton de la barre d'un contrôle (une
  grille ALV), un « Oui » répondu à une question. `read_only` n'empêche pas non
  plus la trace technique qu'un programme laisse derrière lui, comme le journal
  d'application d'une extraction de test RSA3 : il protège les données, pas les
  journaux. La barrière reste l'autorisation SAP de
  l'utilisateur de test, que ce garde-fou complète sans jamais la remplacer.
  Les listes de transactions valent aussi pour une transaction jouée par RFC
  (`Call Rfc` sur `ABAP4_CALL_TRANSACTION`). Poser une politique depuis une
  suite, approuver une écriture (par un agent ou par une personne, ce que le
  mode `explore` exige) et lire la piste d'audit sont des keywords des outils
  de l'atelier, pas de la bibliothèque libre.

## 6. Chaîne d'approvisionnement

- `pywin32` est épinglé exactement (`==`, convention 6) dans
  `requirements.txt` / `requirements-deploy.txt` ; relire avant toute montée.
- Conserver `constraints-deploy.txt`, le sidecar SHA-256 du ZIP, le SBOM
  CycloneDX et l'attestation de provenance avec chaque release qualifiée.
- PyPI ne livre que les bibliothèques, publiées par Trusted Publishing (aucun
  token stocké) depuis le dépôt public, qui porte leurs sources et leur
  documentation. Le pack de déploiement (l'installation complète : recorders,
  plugins rf-mcp, agents compris) n'est pas distribué publiquement : il est
  remis en privé. Installer les bibliothèques depuis PyPI, ou depuis un pack
  reçu d'une source de confiance et vérifié (sidecar SHA-256, SBOM,
  provenance), jamais depuis un fork.

## 7. Patron de Suite Setup

```robotframework
*** Settings ***
Library     SapEccLibrary
Suite Setup    Preflight

*** Keywords ***
Preflight
    Open Sap Logon
    Connect To Session With Retry
    Open Connection    ${SAP_CONNECTION}
    Scripting Should Be Fully Enabled
    Client Security Should Be Hardened
```

Les deux préflights sont en lecture seule, indépendants de la locale, et
échouent en nommant le paramètre ou l'action poste exacts à corriger.

## Marques

SAP, SAP ECC, SAP S/4HANA, SAP Fiori, SAP BTP, SAP Business AI Platform, SAP HANA, SAP NetWeaver, SAP
GUI, SAPUI5, ABAP et les autres produits et services SAP cités sont des marques
commerciales ou des marques déposées de SAP SE ou de ses sociétés affiliées en
Allemagne et dans d'autres pays. SAPFX est un projet open source indépendant,
sans affiliation, parrainage ni approbation de SAP SE.
