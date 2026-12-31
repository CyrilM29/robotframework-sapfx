"""Mixin de diagnostic : préflight du scripting SAP GUI et télémétrie de session.

Le SAP GUI Scripting est désactivé par défaut côté serveur
(``sapgui/user_scripting = FALSE``) et peut être *dégradé silencieusement* par
les paramètres de profil : ``user_scripting_set_readonly`` (l'API ne peut plus
rien modifier), ``user_scripting_disable_recording`` (plus aucun événement :
mode record natif du recorder inopérant), ``user_scripting_per_user``
(autorisation S_SCR requise). Aucun de ces modes ne produit d'erreur franche à
la connexion : les symptômes apparaissent plus tard, au premier keyword qui
échoue bizarrement. Ces keywords lisent l'état réel exposé par l'API
(``GuiConnection.DisabledByServer``, ``GuiSessionInfo.ScriptingModeReadOnly`` /
``ScriptingModeRecordingDisabled``, doc officielle « SAP GUI Scripting API »)
pour échouer TÔT, avec la cause exacte et le paramètre RZ11 à corriger.

Également ici : ``TestToolMode`` (supprime les popups de messages I/A au replay,
update immédiat, pensé par SAP pour les outils de test), la télémétrie de
``session.Info`` (temps de réponse, aller-retours) pour instrumenter les runs,
le préflight du *mode accessibilité*, l'autre réglage silencieux (côté
client, celui-là) dont dépend la lecture des listes ABAP classiques, et le
préflight de *posture de sécurité du poste* (`Get Client Security Status` /
`Client Security Should Be Hardened` : client patché contre la CVE-2025-0055
de l'historique de saisie, historique désactivé sur un poste où les tests
tapent de vraies données ; logique pure dans ``sapfx_common.client_security``).
Voir [docs/hardening-test-environment.md](../../../docs/hardening-test-environment.md).
"""
import os
from typing import TYPE_CHECKING, Any

from pythoncom import com_error

from sapfx_common.abap_list import list_cells
from sapfx_common.client_security import (
    INPUT_HISTORY_UNKNOWN,
    INPUT_HISTORY_VULNERABLE,
    find_history_databases,
    input_history_cve_status,
)

# Sous-types de GuiShell qui ne sont PAS une liste ABAP : chacun se lit par
# son propre keyword (ou est hors API), aucun ne réclame le mode accessibilité.
_NON_LIST_SHELLS = frozenset({
    "GridView", "Tree", "AbapEditor", "TextEdit", "Calendar", "Picture",
    "HTMLViewer", "Toolbar", "Splitter",
})


def _truthy(value):
    """Interprétation Robot-friendly d'un booléen : les arguments non annotés
    arrivent en chaîne (« False » est truthy en Python, piège classique)."""
    if isinstance(value, str):
        return value.strip().lower() not in ("false", "0", "no", "non", "")
    return bool(value)


def _read(obj, attr, default=None):
    """Lecture défensive d'une propriété COM : ``default`` si absente/erreur
    (toutes les propriétés n'existent pas sur toutes les versions de SAP GUI)."""
    try:
        value = getattr(obj, attr)
    except (AttributeError, com_error):
        return default
    return default if value is None else value


class DiagnosticsKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Lecture seule sauf mention contraire.
    Suppose ``self.sapapp`` / ``self.connection`` / ``self.session`` posés par les
    keywords de connexion (`Connect To Session`, `Open Connection...`)."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        session: Any
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...

    def get_scripting_status(self):
        """Lit l'état du scripting SAP GUI, ce qui autorise un programme à conduire les écrans.

        À prendre pour comprendre pourquoi des keywords échouent sur un système nouveau, ou pour
        noter dans le journal la version du client. Rien n'est modifié. Pour arrêter la suite quand
        le scripting n'est pas prêt, `Scripting Should Be Fully Enabled` fait le contrôle et donne
        la correction.

        Rend un dictionnaire :
        - ``gui_version`` : la version de SAP GUI sur le poste, ``8.0 PL6`` par exemple ;
        - ``disabled_by_server`` : vrai quand le serveur refuse le scripting ;
        - ``read_only`` : vrai quand on peut lire les écrans, mais ni saisir ni cliquer ;
        - ``recording_disabled`` : vrai quand l'enregistrement de scripts est coupé ; les tests,
          eux, fonctionnent ;
        - ``ui_guideline`` : le thème visuel affiché ;
        - ``system``, ``client``, ``user`` : où la session est connectée.

        Une clé vaut ``None`` quand elle n'a pas pu être lue. C'est le cas de presque toutes tant
        qu'aucune session n'est ouverte : ``None`` ne veut pas dire que tout va bien.

        Exemple :
        | ${scripting}=    `Get Scripting Status`
        | Should Not Be True    ${scripting}[disabled_by_server]
        | Should Not Be True    ${scripting}[read_only]
        """
        sapapp = getattr(self, "sapapp", None)
        connection = getattr(self, "connection", None)
        session = getattr(self, "session", None)
        # Sans session, le poste et la connexion restent lisibles : un serveur qui
        # refuse le scripting n'ouvre justement aucune session.
        info = None if session is None or isinstance(session, int) else _read(session, "Info")

        major = _read(sapapp, "MajorVersion")
        gui_version = None
        if major is not None:
            gui_version = "%s.%s PL%s" % (
                major, _read(sapapp, "MinorVersion", "?"), _read(sapapp, "Patchlevel", "?"))

        def _bool(value):
            return None if value is None else bool(value)

        return {
            "gui_version": gui_version,
            "disabled_by_server": _bool(_read(connection, "DisabledByServer")),
            "read_only": _bool(_read(info, "ScriptingModeReadOnly")),
            "recording_disabled": _bool(_read(info, "ScriptingModeRecordingDisabled")),
            "ui_guideline": _read(info, "UI_GUIDELINE"),
            "system": _read(info, "SystemName"),
            "client": _read(info, "Client"),
            "user": _read(info, "User"),
        }

    def scripting_should_be_fully_enabled(self, allow_recording_disabled: bool = False):
        """Vérifie que SAP GUI accepte d'être conduit par un programme, et dit quoi corriger sinon.

        À placer dans le setup de la suite, juste après l'ouverture de la connexion. Sans ce
        contrôle, un scripting coupé ou en lecture seule se découvre plus tard, par des échecs qui
        n'en disent pas la cause. `Get Scripting Status` donne le même état sans faire échouer le
        test.

        Arguments :
        - ``allow_recording_disabled`` : ``True`` accepte que l'enregistrement de scripts soit
          coupé. Les tests n'en ont pas besoin ; seul l'enregistreur de SAP GUI en souffre. Refusé
          par défaut.

        Échoue en nommant le paramètre du serveur en cause, qu'un administrateur change par la
        transaction ``RZ11`` :
        - ``sapgui/user_scripting`` doit valoir ``TRUE``, en majuscules. S'il l'est déjà, le système
          réserve sans doute le scripting à certains comptes : demander l'autorisation ``S_SCR`` ;
        - ``sapgui/user_scripting_set_readonly`` doit valoir ``FALSE`` ;
        - ``sapgui/user_scripting_disable_recording`` doit valoir ``FALSE``.

        Échoue aussi quand aucune session n'est ouverte, puisqu'il n'y a alors rien à lire.

        Exemple :
        | `Scripting Should Be Fully Enabled`
        """
        status = self.get_scripting_status()
        problems = []
        if status["disabled_by_server"]:
            problems.append(
                "le scripting est désactivé côté serveur, RZ11 : "
                "sapgui/user_scripting = TRUE (en MAJUSCULES) ; si le paramètre "
                "est déjà TRUE, le système est probablement en "
                "sapgui/user_scripting_per_user = TRUE et ce compte n'a pas "
                "l'autorisation S_SCR Execute(16). C'est d'ailleurs la "
                "configuration recommandée : scripting réservé aux comptes de "
                "test (cf. docs/hardening-test-environment.md)")
        if status["read_only"]:
            problems.append(
                "le scripting est en LECTURE SEULE (aucune action possible), "
                "RZ11 : sapgui/user_scripting_set_readonly = FALSE")
        if status["recording_disabled"] and not allow_recording_disabled:
            problems.append(
                "les événements de scripting sont coupés (record natif/spys "
                "événementiels inopérants), RZ11 : "
                "sapgui/user_scripting_disable_recording = FALSE, ou appeler ce "
                "keyword avec allow_recording_disabled=True si assumé")
        if problems:
            self.take_screenshot()
            raise AssertionError(
                "SAP GUI Scripting dégradé (%s) : %s"
                % (status.get("system") or "système inconnu", " ; ".join(problems)))
        session = getattr(self, "session", None)
        if session is None or isinstance(session, int) or _read(session, "Info") is None:
            # Sans session, get_scripting_status rend None partout : aucun
            # problème VU n'est pas aucun problème.
            raise AssertionError(
                "L'état du scripting n'a pas pu être lu : aucune session SAP GUI "
                "n'est ouverte, ou elle ne répond plus. Ouvrir la session d'abord "
                "(Open Connection ou Open Sap Session), puis appeler ce keyword.")

    def enable_test_tool_mode(self, enabled: bool = True):
        """Met la session SAP dans le mode prévu pour les outils de test, avec moins de fenêtres
        inattendues.

        Dans ce mode, les messages d'information et d'abandon s'écrivent dans la barre de statut, la
        ligne de messages en bas de l'écran, au lieu d'ouvrir une fenêtre. Les messages envoyés à
        tous les utilisateurs par l'administrateur sont ignorés. Les enregistrements en base se font
        aussitôt, sans passer par une file d'attente du serveur.

        À appeler dans le setup, une fois la session ouverte. Pour refermer les messages au cas par
        cas, sans changer de mode, prendre `Dismiss Information Dialogs`.

        Arguments :
        - ``enabled`` : ``True``, par défaut, active le mode ; ``False`` le coupe.

        Un test joué dans ce mode ne voit plus les mêmes fenêtres qu'un utilisateur : le couper
        quand le test porte justement sur un message. Un serveur ancien ignore le réglage sans le
        dire. Échoue quand la session refuse le réglage, ou quand aucune n'est ouverte.

        Exemple :
        | `Enable Test Tool Mode`
        | `Enable Test Tool Mode`    enabled=False
        """
        value = str(enabled).strip().lower() not in ("false", "0", "no", "non", "")
        try:
            self.session.TestToolMode = 1 if value else 0
        except (AttributeError, com_error) as exc:
            raise AssertionError(
                "Could not set TestToolMode on this session (old SAP GUI/kernel?): %s"
                % exc)

    def get_list_rendering_status(self):
        """Dit si le contenu de l'écran affiché peut être lu comme une liste, ou par quel autre
        keyword.

        Une liste ABAP est la sortie en texte des anciens rapports, sans grille. À prendre quand
        `Read Abap List` ne trouve rien, pour savoir si l'écran n'est pas une liste ou si le poste
        la cache. Pour arrêter le test dans ce cas, prendre `Abap List Should Be Readable`.

        Rend un dictionnaire :
        - ``readable_labels`` : le nombre de textes lisibles à l'écran ;
        - ``list_readable`` : vrai quand au moins un de ces textes est une ligne de liste ABAP ; les
          libellés d'un écran de sélection n'en sont pas ;
        - ``shell_rendered`` : vrai quand l'écran porte un contrôle comme une grille, un arbre ou un
          éditeur ;
        - ``shell_subtypes`` : lesquels, ``GridView`` pour une grille, ``Tree`` pour un arbre ;
        - ``accessibility_mode_needed`` : vrai quand la liste est enfermée dans un contrôle
          illisible ;
        - ``hint`` : quoi faire, ou ``None``.

        Quand ``accessibility_mode_needed`` est vrai, activer le mode accessibilité dans les options
        de SAP GUI (_Interaction Design_, puis _Accessibility_) et relancer SAP GUI : un test ne
        peut pas le faire.

        Exemple :
        | ${rendering}=    `Get List Rendering Status`
        | Should Not Be True    ${rendering}[accessibility_mode_needed]
        """
        # le sous-type du shell est lu parce que « un shell et aucun label » alertait à tort sur une
        # grille ALV et sur l'éditeur ABAP. La branche « shell opaque sans label » n'a jamais été
        # vue sur le banc, elle ne tient que par test unitaire. Un texte de liste porte sa colonne
        # et sa ligne dans son id (``usr/lbl[1,3]``), un libellé de dynpro porte un nom.
        elements = self._screen_elements()
        list_readable = any(cell.kind == "lbl" and cell.text for cell in list_cells(elements))
        labels = sum(1 for el in elements
                     if el.type == "GuiLabel" and el.left is not None
                     and (el.text or "").strip())
        shell_types = ("GuiShell", "GuiContainerShell", "GuiCustomControl")
        shell = any(el.type in shell_types for el in elements)
        subtypes = sorted({el.subtype for el in elements
                           if el.type == "GuiShell" and el.subtype})
        opaque = [el for el in elements
                  if el.type == "GuiShell" and el.subtype not in _NON_LIST_SHELLS]
        needed = bool(shell and labels == 0 and (opaque or not subtypes))
        hint = None
        if needed:
            hint = ("Le contenu de cet écran est rendu dans un contrôle shell et "
                    "n'expose aucun label : une liste ABAP classique y est "
                    "illisible par scripting. Activer le mode accessibilité sur "
                    "le poste (Options SAP GUI → Interaction Design → "
                    "Accessibility) PUIS rouvrir la session ; sinon exporter la "
                    "liste (System → List → Save → Local File). Une grille ALV, "
                    "elle, se lit avec Read Grid sans rien changer.")
        elif subtypes and not opaque and not list_readable:
            hint = ("Aucune ligne de liste, mais les shells de cet écran ont un "
                    "sous-type lisible (%s) : rien à corriger sur le poste, lire "
                    "avec le keyword du sous-type (GridView : Read Grid ; Tree : "
                    "Read Tree Nodes ; Calendar : Pick Calendar Date ; AbapEditor : "
                    "hors API)." % ", ".join(subtypes))
        elif labels and not list_readable:
            hint = ("Les textes de cet écran sont ceux d'un dynpro ordinaire, un "
                    "écran de sélection par exemple : le rapport n'a pas affiché "
                    "sa liste. Vérifier l'écran atteint (Current Screen Should Be) "
                    "et que le rapport a bien été lancé (Send Vkey 8, puis Wait "
                    "Until Busy Done).")
        return {
            "readable_labels": labels,
            "shell_rendered": shell,
            "shell_subtypes": subtypes,
            "list_readable": list_readable,
            "accessibility_mode_needed": needed,
            "hint": hint,
        }

    def abap_list_should_be_readable(self):
        """Vérifie que l'écran affiché montre une liste ABAP lisible, avant de la lire.

        Une liste ABAP est la sortie en texte des anciens rapports, sans grille. À placer juste
        avant `Read Abap List` : l'échec dit alors quoi régler sur le poste, au lieu d'une lecture
        vide. `Get List Rendering Status` donne le détail sans faire échouer le test.

        Échoue quand l'écran ne porte aucune ligne de liste, et dit laquelle de ces raisons :
        - l'écran de sélection est resté ouvert : le rapport n'a pas été lancé, ou n'a rien trouvé ;
        - c'est une grille ou un arbre : prendre `Read Grid` ou `Read Tree Nodes` ;
        - SAP GUI cache la liste dans un contrôle : activer le mode accessibilité dans les options
          du poste, puis relancer SAP GUI.

        Exemple :
        | `Abap List Should Be Readable`
        | ${lines}=    `Read Abap List`
        | Should Not Be Empty    ${lines}
        """
        status = self.get_list_rendering_status()
        if status["list_readable"]:
            return
        self.take_screenshot()
        if status["readable_labels"]:
            raise AssertionError("L'écran actif n'affiche aucune ligne de liste ABAP. %s"
                                 % status["hint"])
        raise AssertionError(
            "L'écran actif n'expose aucun label lisible (%s). %s"
            % ("contenu dans un contrôle shell" if status["shell_rendered"]
               else "écran sans contenu de liste",
               status["hint"] or "Cet écran n'affiche probablement pas de liste."))

    def get_client_security_status(self, history_dirs=None):
        """Lit la version de SAP GUI et cherche les historiques de saisie laissés sur le poste de test.

        SAP GUI garde ce qu'on tape dans ses champs, pour le proposer la fois suivante. Sur un poste
        de test, tout ce que les suites saisissent peut finir dans ces fichiers, que les versions
        anciennes protègent mal (vulnérabilité CVE-2025-0055, corrigée en 8.00 PL9). Le keyword lit
        et ne change rien. `Client Security Should Be Hardened` fait échouer la suite sur le même
        constat.

        Arguments :
        - ``history_dirs`` : le dossier où chercher les historiques, ou une liste de dossiers, s'ils
          ont été déplacés. Sans lui, les emplacements habituels du poste. Un dossier donné qui
          n'existe pas est refusé.

        Rend un dictionnaire :
        - ``gui_version`` : la version de SAP GUI ;
        - ``input_history_cve`` : ``patched``, ``vulnerable``, ou ``unknown`` quand la version n'a
          pas pu être lue ou précède 8.00 ;
        - ``input_history_present``, ``input_history_files`` : s'il y a des historiques, et leurs
          fichiers ;
        - ``scripting`` : l'état du scripting, comme dans `Get Scripting Status` ;
        - ``hints`` : les corrections à faire, une liste vide s'il n'y en a pas.

        S'attacher d'abord à SAP Logon avec `Open Sap Logon` ou `Connect To Session` : sans cela, la
        version reste inconnue.

        Exemple :
        | ${posture}=    `Get Client Security Status`
        | Should Be Equal    ${posture}[input_history_cve]    patched
        """
        status = self.get_scripting_status()
        sapapp = getattr(self, "sapapp", None)
        cve = input_history_cve_status(
            _read(sapapp, "MajorVersion"), _read(sapapp, "MinorVersion"),
            _read(sapapp, "Patchlevel"))
        if isinstance(history_dirs, (str, os.PathLike)):
            history_dirs = [history_dirs]
        missing = [str(folder) for folder in history_dirs or () if not os.path.isdir(folder)]
        if missing:
            raise ValueError(
                "Dossier d'historique introuvable : %s. Rien n'y a été cherché : corriger "
                "history_dirs, ou l'omettre pour les emplacements habituels du poste."
                % " ; ".join(missing))
        files = find_history_databases(history_dirs)
        hints = []
        if cve == INPUT_HISTORY_VULNERABLE:
            hints.append(
                "client SAP GUI %s vulnérable sur l'historique de saisie "
                "(CVE-2025-0055) : monter en 8.00 PL9+ ou en 8.10+"
                % (status["gui_version"] or "?"))
        elif cve == INPUT_HISTORY_UNKNOWN:
            hints.append(
                "niveau de patch du client indéterminé : vérifier manuellement "
                "la note SAP 3472837 (chiffrement de l'historique de saisie)")
        if files:
            hints.append(
                "%d base(s) d'historique de saisie présente(s) sur ce poste : "
                "désactiver l'historique (Options SAP GUI → Local Data → "
                "History) et purger ces fichiers : les saisies des tests y "
                "sont persistées" % len(files))
        return {
            "gui_version": status["gui_version"],
            "input_history_cve": cve,
            "input_history_files": files,
            "input_history_present": bool(files),
            "scripting": {
                "disabled_by_server": status["disabled_by_server"],
                "read_only": status["read_only"],
                "recording_disabled": status["recording_disabled"],
            },
            "hints": hints,
        }

    def client_security_should_be_hardened(self, allow_input_history: bool = False,
                                           allow_unknown_patch_level: bool = True,
                                           history_dirs=None):
        """Vérifie que SAP GUI est à jour sur le poste de test, et qu'il ne garde pas l'historique des
        saisies.

        SAP GUI enregistre ce qu'on tape dans ses champs, et les versions d'avant 8.00 PL9 protègent
        mal ces fichiers (vulnérabilité CVE-2025-0055). Ce contrôle regarde le poste ; `Scripting
        Should Be Fully Enabled` regarde le serveur. Pour lire l'état sans faire échouer la suite,
        prendre `Get Client Security Status`.

        Arguments :
        - ``allow_input_history`` : ``True`` accepte des historiques présents, quand les données
          saisies sont fictives. Refusés par défaut.
        - ``allow_unknown_patch_level`` : ``False`` refuse une version lue mais qu'on ne sait pas
          classer, comme celles d'avant 8.00. Acceptée par défaut.
        - ``history_dirs`` : le dossier où chercher les historiques, ou une liste de dossiers. Sans
          lui, les emplacements habituels du poste. Un dossier donné qui n'existe pas est refusé.

        S'attacher d'abord à SAP Logon, avec `Open Sap Logon` ou `Connect To Session` : sans cela,
        la version ne se lit pas, et le keyword échoue.

        Échoue en disant quoi faire : installer un SAP GUI plus récent, ou couper l'historique dans
        ses options (_Local Data_, puis _History_) et effacer les fichiers nommés.

        Exemple :
        | `Client Security Should Be Hardened`    allow_input_history=True
        """
        allow_history = _truthy(allow_input_history)
        allow_unknown = _truthy(allow_unknown_patch_level)
        posture = self.get_client_security_status(history_dirs)
        problems = []
        if posture["gui_version"] is None:
            problems.append(
                "la version de SAP GUI n'a pas été lue, rien ne prouve donc qu'elle est à jour : "
                "s'attacher à SAP Logon d'abord (Open Sap Logon ou Connect To Session)")
        elif posture["input_history_cve"] == INPUT_HISTORY_VULNERABLE:
            problems.append(
                "client SAP GUI %s vulnérable sur l'historique de saisie "
                "(CVE-2025-0055) : monter en 8.00 PL9+ ou en 8.10+"
                % (posture["gui_version"] or "?"))
        elif (posture["input_history_cve"] == INPUT_HISTORY_UNKNOWN
              and not allow_unknown):
            problems.append(
                "niveau de patch du client indéterminé (exigé par "
                "allow_unknown_patch_level=False) : vérifier les notes de "
                "sécurité SAP de janvier 2025")
        if posture["input_history_present"] and not allow_history:
            problems.append(
                "%d base(s) d'historique de saisie sur le poste (%s) : "
                "désactiver l'historique (Options SAP GUI → Local Data → "
                "History) et purger, ou appeler ce keyword avec "
                "allow_input_history=True si assumé"
                % (len(posture["input_history_files"]),
                   " ; ".join(posture["input_history_files"])))
        if problems:
            raise AssertionError(
                "Poste de test non durci : %s" % " ; ".join(problems))
