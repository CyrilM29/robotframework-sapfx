"""SapEccLibrary : bibliothèque Robot Framework pour SAP GUI (ECC, backend S/4HANA).

Compatible avec robotframework-sapguilibrary 1.2.1 : ses 37 keywords gardent
leur nom et leur signature (``tests/unit/test_upstream_compatibility.py``).
Son code, d'abord vendorisé tel quel, a été absorbé et réécrit le 2026-10-06
(Apache License 2.0, attribution dans NOTICE et en tête de chaque module
dérivé) : connexion (``keywords/_connection.py``), éléments
(``keywords/_elements.py``), saisies (``keywords/_inputs.py``),
vérifications de valeur (``keywords/_value_checks.py``), cellules de grille
(``keywords/_grid_cells.py``), capture sur erreur
(``keywords/_screenshots.py``) et pause explicite (``keywords/_waits.py``).

Ce module compose les mixins et porte `Run Transaction`, indépendant de la
locale. Il s'agit de la bibliothèque de *bas niveau* qui pilote SAP GUI ; les
keywords lisibles métier pour les tests se trouvent dans
``resources/ecc_keywords.resource`` au-dessus de celle-ci.
"""
import os
import threading
from typing import TYPE_CHECKING

from pythoncom import com_error
from robot.api import logger
from robot.utils import timestr_to_secs

from sapfx_common import touch_log
from sapfx_common.com_safety import ensure_com_initialized, is_disconnected_error, raise_if_session_is_lost
from sapfx_common.argument_types import ScreenRef, TableName
from sapfx_common.gui_element_id import GuiElementId
from sapfx_common.library_extension import extend_library
from sapfx_common.policy_gate import gate_for
from sapfx_common.robot_args import NameList
from sapfx_common.session_context import current_execution_namespace
from sapfx_common.transaction_code import TransactionCode, TransactionCodeInput
from sapfx_common.vkeys import VirtualKey

from .keywords import (
    AbapListKeywords,
    AbsenceKeywords,
    AuthorizationFailureKeywords,
    ComboBoxKeywords,
    ConnectionCloseKeywords,
    ConnectionKeywords,
    ConnectionProbeKeywords,
    DdicFieldKeywords,
    DiagnosticsKeywords,
    ElementKeywords,
    EmbeddedBrowserKeywords,
    GridActionKeywords,
    GridCellActionKeywords,
    GridCellKeywords,
    GridFilterKeywords,
    GridKeywords,
    InputKeywords,
    LoginKeywords,
    LogonEntryKeywords,
    MenuKeywords,
    MultipleSelectionKeywords,
    PerceptionKeywords,
    PointerKeywords,
    ScreenCheckKeywords,
    ScreenshotKeywords,
    Se16Keywords,
    ScreenFieldKeywords,
    SemanticKeywords,
    SessionKeywords,
    StatusBarKeywords,
    SystemIdentityKeywords,
    TableControlKeywords,
    TableControlRowsKeywords,
    TabStripKeywords,
    ToolbarKeywords,
    TreeItemKeywords,
    TreeKeywords,
    ValueCheckKeywords,
    ValueHelpKeywords,
    WaitKeywords,
    WindowKeywords,
)
from ._no_session import NO_SAP_SESSION
from .keywords._screenshots import SapWindowScreenshot


class SapEccLibrary(ConnectionKeywords, LogonEntryKeywords, LoginKeywords, ConnectionProbeKeywords,
                    ConnectionCloseKeywords, WaitKeywords, AbsenceKeywords, ScreenCheckKeywords,
                    GridActionKeywords, GridCellActionKeywords, GridFilterKeywords, GridKeywords,
                    AbapListKeywords, TableControlKeywords, TableControlRowsKeywords,
                    TreeKeywords, TreeItemKeywords,
                    ComboBoxKeywords,
                    MenuKeywords, WindowKeywords, SystemIdentityKeywords,
                    StatusBarKeywords, AuthorizationFailureKeywords,
                    TabStripKeywords, ToolbarKeywords,
                    PerceptionKeywords, ScreenshotKeywords, DiagnosticsKeywords,
                    SemanticKeywords, ScreenFieldKeywords, ValueHelpKeywords, EmbeddedBrowserKeywords, PointerKeywords,
                    SessionKeywords, DdicFieldKeywords, Se16Keywords,
                    MultipleSelectionKeywords, GridCellKeywords, ElementKeywords, InputKeywords,
                    ValueCheckKeywords):
    """Teste SAP par SAP GUI pour Windows, le client de bureau de SAP ECC et de SAP S/4HANA.

    La bibliothèque conduit SAP GUI comme le fait un utilisateur : ouvrir une transaction, remplir un champ, presser un
    bouton, lire un tableau. Une suite écrite pour robotframework-sapguilibrary se joue sans changement : ses 37 keywords
    gardent leur nom et leurs arguments.

    == Avant d'exécuter les tests ==
    SAP GUI n'accepte d'être conduit par un programme que si le *scripting* est activé, des deux côtés :
    - sur le serveur SAP, par un administrateur : transaction ``RZ11``, paramètre ``sapgui/user_scripting``, valeur
      ``TRUE`` ;
    - sur le poste, dans les options de SAP GUI : _Accessibilité & Scripting_, puis _Scripting_.

    `Scripting Should Be Fully Enabled` vérifie les deux une fois la session ouverte, et dit lequel manque.

    == Premiers pas ==
    | `Open Sap Logon`
    | `Open Connection By String`    /H/my-sap-host/S/3200
    | `Log In To Sap`    MYUSER    ${SAP_PASSWORD}    client=001
    | `Run Transaction`    SE16
    | `Fill Field By Label`    Table Name    T000
    | `Send Vkey`    0
    | `Close Sap Gui Connection`

    `Open Sap Logon` démarre SAP Logon et s'y attache. Quand il est déjà ouvert, `Connect To Session` suffit. Une
    connexion qui a son entrée dans SAP Logon s'ouvre par son nom, avec `Open Connection`. Pour un mot de passe, déclarer la variable en ``Secret`` sur la ligne de commande (``-v "SAP_PASSWORD: Secret:..."``) : Robot Framework le
    masque alors dans tous les journaux.

    == Trouver l'identifiant d'un élément ==
    Chaque champ, bouton ou tableau d'un écran SAP GUI porte un identifiant, qui se lit comme un chemin depuis la fenêtre.
    ``wnd[0]/usr/txtRSYST-BNAME`` est le champ ``RSYST-BNAME`` dans la zone de travail (``usr``) de la fenêtre principale
    (``wnd[0]``). Une fenêtre ouverte par-dessus est ``wnd[1]``. Les arguments ``element_id``, ``table_id``, ``tree_id``,
    ``tabstrip_id`` et ``toolbar_id`` attendent tous un tel identifiant. Il est le même dans toutes les langues de
    connexion, ce qui en fait l'adresse la plus stable.

    Deux façons de l'obtenir. `Get Screen Signature` liste les éléments de l'écran affiché, avec leur identifiant, leur type
    et leur texte. L'enregistreur de scripts de SAP GUI (menu d'adaptation de la présentation locale, _Script Recording and
    Playback_) écrit l'identifiant de tout ce qu'on clique.

    == Désigner un élément par son libellé ==
    Les keywords dont le nom finit par ``By Label`` prennent le texte qu'on lit à l'écran à la place d'un identifiant :
    `Fill Field By Label`, `Read Field By Label`, `Click Button By Label`, `Select Checkbox By Label`... Ils trouvent
    l'élément par sa position près de ce texte. Le texte dépend de la langue de connexion : ouvrir la session de test dans
    une langue fixe, ou prendre l'identifiant.

    Quand le même texte revient plusieurs fois, une forme plus longue dit lequel. ``Gauche @ Haut`` est le champ à droite
    d'un libellé et sous un autre, ``Table @ 2`` le deuxième champ à droite de ``Table``, ``Cadre >> Libellé`` le champ de
    ce libellé dans le cadre qui a pour titre ``Cadre``. ``Cadre`` peut aussi être un libellé, une case ou un bouton radio :
    la recherche se fait alors autour de lui. `Find Element By Label` donne toutes les formes, et `Read Screen Fields` les
    noms que les champs de l'écran affiché portent déjà.

    Deux arguments reviennent partout. ``exact`` vaut ``False`` par défaut : le début du texte suffit, sans tenir compte des
    majuscules ; ``True`` exige le texte entier. ``scope_radius`` ne sert qu'avec ``Cadre >> Libellé``, quand ``Cadre`` n'est
    pas un cadre dessiné : jusqu'où chercher autour de lui, en pixels, 100 par défaut.

    == Lire une grille ou un arbre ==
    Une *grille ALV* est le tableau standard de SAP GUI, celui de SE16 et de la plupart des rapports. Les lignes se comptent
    à partir de 0. Une colonne a un titre affiché, traduit, et un identifiant technique comme ``CARRID``, le même dans
    toutes les langues : `Get Grid Column Ids` liste les identifiants, `Get Column Id By Title` passe du titre à
    l'identifiant. SAP ne charge que les lignes qu'on a fait défiler : `Read Grid` convient à un tableau court, `Read Full
    Grid` à un long.

    Les transactions plus anciennes affichent souvent un *table control*, un autre objet qui lui ressemble : prendre `Read
    Table Control`, `Get Table Control Cell` et `Set Table Control Cell`.

    Dans un *arbre*, chaque nœud a une clé, donnée par SAP et rarement lisible. `Read Tree Nodes` liste les nœuds avec leur
    clé, `Get Tree Node Key By Text` trouve une clé à partir du texte affiché.

    == Attendre SAP ==
    Un test n'a pas besoin de ``Sleep``. Après un geste qui appelle le serveur, `Wait Until Busy Done` attend que SAP GUI
    soit de nouveau disponible ; `Wait Until Element Present` attend un élément. Les keywords qui attendent renoncent au
    bout de ``timeout``, et sans lui au bout du délai par défaut : 30 secondes, réglées à l'import de la bibliothèque
    (``default_timeout``) ou par `Set Default Timeout`. Un délai s'écrit comme partout dans Robot Framework : ``10s``,
    ``500 ms``, ``2 min``.

    == Contrôles navigateur embarqués ==
    Certains écrans affichent une page web dans SAP GUI. `Enable Embedded Browser Debugging`, appelé avant `Open Sap Logon`,
    puis `Switch To Embedded Browser Page`, confient cette page à la bibliothèque Browser, à importer dans la même suite.
    """

    __version__ = "0.8.9"
    ROBOT_LIBRARY_SCOPE = "SUITE"
    ROBOT_LIBRARY_DOC_FORMAT = "ROBOT"
    # Types métier d'arguments (backlog 2.75) : Robot convertit, Libdoc publie
    # le type avec sa documentation et les formes d'entrée acceptées.
    ROBOT_LIBRARY_CONVERTERS = {VirtualKey: VirtualKey.from_value,
                                NameList: NameList.from_value,
                                GuiElementId: GuiElementId.from_value,
                                ScreenRef: ScreenRef.from_value,
                                TransactionCode: TransactionCode.from_value,
                                TableName: TableName.from_value}

    # Vrais préfixes de navigation de l'OK-code (nouvelle session/fenêtre/onglet).
    # Un tcode de namespace client/partenaire (ex. ``/BEV1/RCA01``, ``/SAPAPO/...``)
    # commence lui aussi par ``/`` mais n'EST PAS un préfixe de navigation.
    _NAV_PREFIXES = ("/n", "/o", "/i")

    # Alias de la session historique (hors registre) : voir keywords/_sessions.py.
    _DEFAULT_ALIAS = "default"

    def _context_state(self):
        namespace = current_execution_namespace()
        return self._state_by_namespace.setdefault(namespace, {})

    # -- registre de sessions par alias (multi-session : keywords/_sessions.py) --
    # ``sapapp`` (le moteur de scripting, un par process saplogon) reste PARTAGÉ
    # au niveau du namespace ; ``session``/``connection`` sont routés vers le
    # slot de l'alias ACTIF ; la compatibilité est totale : sans keyword de
    # registre, tout vit dans l'alias ``default`` comme avant.

    def _session_registry(self):
        return self._context_state().setdefault("sessions", {})

    def _active_alias(self):
        return self._context_state().get("active_alias", self._DEFAULT_ALIAS)

    def _set_active_alias(self, alias):
        self._context_state()["active_alias"] = alias

    def _active_slot(self):
        return self._session_registry().setdefault(self._active_alias(), {})

    def _touch_com_thread(self, slot):
        """Rail de sûreté *STA* : la session appartient au thread COM qui l'a
        bindée, et un proxy COM STA utilisé depuis un AUTRE thread lève
        ``RPC_E_WRONG_THREAD`` (ou une ``AttributeError`` de proxy pywin32),
        que les couches défensives transformaient en perceptions VIDES en PASS
        (relevé live sous rf-mcp le 2026-09-07). Depuis cette date, un accès
        depuis un thread étranger *ré-attache* la session sur ce thread :
        moteur de scripting ré-acquis via la ROT puis ``FindById`` de l'id de
        session mémorisé au bind (``/app/con[0]/ses[0]``), proxy mis en cache
        par thread (vérifié live : la transaction se lit depuis le second
        thread là où l'accès direct échoue). Retourne le proxy à utiliser, ou
        ``None`` pour garder l'objet du slot (thread propriétaire, ou
        ré-attachement impossible : l'ancien ``CoInitialize`` défensif reste,
        et l'appel échouera en nommant la cause). ``SAPFX_STRICT_COM_THREAD=1``
        refuse tout accès cross-thread par une erreur actionnable."""
        ident = threading.get_ident()
        owner = slot.get("com_thread")
        if owner is None or owner == ident:
            return None
        if os.environ.get("SAPFX_STRICT_COM_THREAD") == "1":
            raise RuntimeError(
                "SAP session '%s' is COM-bound to thread %s but accessed from "
                "thread %s, and SAPFX_STRICT_COM_THREAD=1 forbids cross-thread "
                "access. SAP GUI Scripting is STA COM: drive every keyword of "
                "a session from the thread that bound it: multiplex sessions "
                "with `Switch Sap Session`, never with threads."
                % (self._active_alias(), owner, ident))
        proxies = slot.setdefault("thread_proxies", {})
        if ident in proxies:
            return proxies[ident]
        seen = slot.setdefault("threads_seen", set())
        first_time = ident not in seen
        seen.add(ident)
        ensure_com_initialized()
        proxy = self._reattach_on_this_thread(slot)
        if proxy is not None:
            proxies[ident] = proxy
            logger.debug(
                "SAP session '%s': re-attached on thread %s (COM-bound on "
                "thread %s) via the scripting engine and %r."
                % (self._active_alias(), ident, owner, slot.get("session_id")))
            return proxy
        if first_time:
            logger.warn(
                "SAP session '%s': accessed from thread %s (COM-bound on thread "
                "%s) and NOT re-attachable (no session id or scripting engine "
                "unreachable): COM initialised defensively, the next access "
                "may fail naming the cross-thread cause."
                % (self._active_alias(), ident, owner))
        return None

    def _reattach_on_this_thread(self, slot):
        """Proxy de la session pour le thread COURANT : moteur ré-acquis via
        la ROT (`_acquire_scripting_engine`, mixin connexion) puis
        ``FindById(session_id)``. ``None`` si l'un des deux manque ou échoue :
        jamais une exception depuis un accesseur de propriété."""
        session_id = slot.get("session_id")
        acquire = getattr(self, "_acquire_scripting_engine", None)
        if not session_id or acquire is None:
            return None
        try:
            engine = acquire()
            if engine is None:
                return None
            return engine.FindById(session_id)
        except Exception:                       # noqa: BLE001 (best-effort)
            return None

    @property
    def sapapp(self):
        return self._context_state().get("sapapp", -1)

    @sapapp.setter
    def sapapp(self, value):
        self._context_state()["sapapp"] = value

    @property
    def session(self):
        slot = self._active_slot()
        value = slot.get("session", -1)
        if value is None or isinstance(value, int):
            return NO_SAP_SESSION       # vaut -1, et nomme la cause dès qu'on s'en sert
        proxy = self._touch_com_thread(slot)
        return value if proxy is None else proxy

    @session.setter
    def session(self, value):
        slot = self._active_slot()
        slot["session"] = value
        slot.pop("thread_proxies", None)
        slot.pop("user_formats", None)      # ceux de l'utilisateur d'avant (Get User Formats)
        slot.pop("last_screen_signature", None)
        if value is not None and not isinstance(value, int):
            # binde le thread COM propriétaire ; un re-bind volontaire (Connect
            # To Session depuis un autre thread) reprend la propriété. L'id de
            # session (``/app/con[0]/ses[0]``) est mémorisé pour le
            # ré-attachement depuis un autre thread ; illisible -> None.
            slot["com_thread"] = threading.get_ident()
            slot.pop("threads_seen", None)
            try:
                slot["session_id"] = str(value.Id or "") or None
            except Exception:                   # noqa: BLE001 (doublure/panne)
                slot["session_id"] = None

    @property
    def connection(self):
        return self._active_slot().get("connection", -1)

    @connection.setter
    def connection(self, value):
        self._active_slot()["connection"] = value

    @property
    def _saplogon_proc(self):
        return self._context_state().get("saplogon_proc")

    @_saplogon_proc.setter
    def _saplogon_proc(self, value):
        self._context_state()["saplogon_proc"] = value

    @property
    def _last_screen_signature(self):
        """La référence de ``mode=diff``, propre à chaque session : comparer deux
        fenêtres l'une à l'autre annonçait des changements qui n'en étaient pas."""
        return self._active_slot().get("last_screen_signature")

    @_last_screen_signature.setter
    def _last_screen_signature(self, value):
        self._active_slot()["last_screen_signature"] = value

    @property
    def _object_tree_unsupported(self):
        return self._context_state().get("object_tree_unsupported", False)

    @_object_tree_unsupported.setter
    def _object_tree_unsupported(self, value):
        self._context_state()["object_tree_unsupported"] = value

    def __init__(self, screenshots_on_error=True, screenshot_directory=None,
                 default_timeout="30s", poll_interval="0.1s"):
        """``screenshots_on_error`` active la capture de la fenêtre SAP quand un
        keyword échoue (voir `Take Screenshot`), écrite dans
        ``screenshot_directory`` (créé au besoin ; à défaut, le dossier de
        sortie de Robot).

        ``default_timeout`` est la valeur de repli utilisée par chaque keyword
        ``Wait Until ...``. Accepte les chaînes de temps Robot (``30s``, ``500 ms``).

        ``poll_interval`` est le délai entre deux sondages de `Wait Until Busy
        Done` (l'attente la plus fréquemment invoquée, après quasi chaque
        action) : la valeur par défaut convient à une session locale, mais une
        connexion à un serveur SAP distant/plus lent peut bénéficier d'un
        intervalle plus large pour réduire le nombre d'accès COM inutiles."""
        self._state_by_namespace = {}
        self.explicit_wait = 0.0
        self.sapapp = -1
        self.session = -1
        self.connection = -1
        self.take_screenshots = screenshots_on_error
        self._error_screenshots = []
        self.screenshot =SapWindowScreenshot(self._active_window_for_capture,
                                              screenshot_directory)
        self.default_timeout = timestr_to_secs(default_timeout)
        self.poll_interval = timestr_to_secs(poll_interval)
        self._saplogon_proc = None

    @classmethod
    def _has_nav_prefix(cls, transaction):
        """Vrai si la chaîne commence par un préfixe de navigation OK-code (/n, /o, /i).

        ``transaction[:2]`` ne suffit pas : un tcode de namespace commençant par
        N, O ou I (``/IWFND/MAINT_SERVICE``, ``/IWBEP/...``) partage ses deux
        premiers caractères avec un préfixe. La forme du reste tranche : après un
        vrai préfixe ne peut venir qu'un tcode simple (sans ``/``) ou un tcode de
        namespace (commençant par ``/``, ex. ``/n/BEV1/RCA01``). Un reste
        contenant ``/`` sans commencer par ``/`` (``WFND/MAINT_SERVICE``) n'est
        pas un tcode valide : le ``/X`` initial appartenait à un namespace.
        """
        if transaction[:2].lower() not in cls._NAV_PREFIXES:
            return False
        rest = transaction[2:]
        return not rest or rest.startswith("/") or "/" not in rest

    def _refuse_other_window(self, transaction):
        """``/o`` ouvre une AUTRE fenêtre et laisse la session courante, la seule que
        `Run Transaction` sache juger, là où elle était."""
        if transaction[:2].lower() == "/o" and self._has_nav_prefix(transaction):
            raise ValueError(
                "'%s' would open another window, and `Run Transaction` drives and checks the "
                "current one only. Nothing was sent. Open the window with `Create Gui Session`, "
                "then call `Run Transaction` with the code alone." % transaction)

    def run_transaction(self, transaction: TransactionCodeInput, skip_if_error: bool = False):
        """Lance une transaction SAP et vérifie qu'elle s'est vraiment ouverte.

        Une transaction est un écran ou un programme de SAP désigné par un code court, ``SE16`` par
        exemple. Le keyword le saisit dans le champ de commande, comme un utilisateur, attend la
        réponse, puis compare la transaction active à celle demandée. Il marche depuis n'importe
        quel écran : la transaction en cours est quittée d'abord. Pour vérifier qu'un utilisateur
        n'a pas le droit de la lancer, prendre `Transaction Start Should Be Refused`.

        Arguments :
        - ``transaction`` : le code de la transaction. ``SESSION_MANAGER`` revient à l'accueil, d'où
          que l'on parte ; ``/n`` aussi, sauf depuis l'accueil lui-même, qu'il ferme sur un écran
          vide. ``/nex`` ferme la connexion. ``/o`` est refusé, parce qu'il ouvre une autre fenêtre :
          la demander à `Create Gui Session`, puis lancer la transaction.
        - ``skip_if_error`` : ``True`` remplace l'échec par un avertissement dans le journal, pour
          une étape facultative. Par défaut, l'échec arrête le test.

        Échoue quand une autre transaction est active au bout du compte : code inconnu, droit
        manquant. L'échec donne la transaction active et le texte de la barre de statut. Quand un
        dialogue était déjà ouvert, SAP lui répond d'abord et oublie le code : fermer ce dialogue,
        avec `Dismiss Information Dialogs` pour un message d'information, puis recommencer. ``/nex``
        échoue de même si la session vit encore ; `Close Sap Gui Connection` ferme la connexion dans
        tous les cas.

        Exemple :
        | `Run Transaction`    SE16
        | ${transaction}=    `Get Current Transaction`
        | Should Be Equal    ${transaction}    SE16
        """
        # la transaction lancée est jugée sur ``Info.Transaction`` parce qu'un code inexistant
        # laisse un message de type ``S``, jamais ``E``, et que l'amont comparait le texte de la
        # barre en trois langues.
        self._refuse_other_window(transaction)
        gate_for(self, "SapEccLibrary", "Approve Next Write").check_transaction(transaction)
        touch_log.record_transaction("SapEccLibrary", transaction)
        already_prefixed = self._has_nav_prefix(transaction)
        okcode = transaction if already_prefixed else "/n" + transaction
        before = self._screen_identity_or_none() if transaction.lower() == "/n" else None
        closing = transaction.lower() in ("/nex", "/nend")
        dialog = None if closing else self._open_dialog_or_none()
        self.session.findById("wnd[0]/tbar[0]/okcd").text = okcode
        try:
            self.send_vkey(0)
            if closing:
                self._wait_until_closed_or_idle()
            else:
                self.wait_until_busy_done()
        except Exception as exc:
            # /nex et /nend FERMENT la session : la trouver déconnectée, ou
            # absente du moteur, est leur succès (mesuré 2026-09-28 : 30 s
            # d'attente puis une capture ; 2026-10-06 : depuis l'écran de
            # connexion, la session morte ne répond pas RPC_E_DISCONNECTED).
            if closing and (is_disconnected_error(exc) or self._session_is_gone()):
                return
            if closing and skip_if_error and isinstance(exc, AssertionError):
                logger.warn(str(exc))
                return
            raise

        # Les OK-codes système ne démarrent pas de transaction, mais leur EFFET
        # se vérifie : mesuré le 2026-10-07 sur la 758, l'écran de sélection de
        # SU25 Step 1 ignore /n, /nex et F8, et le succès était annoncé quand
        # même (pour /nex, « revenue au repos » valait fermeture).
        if closing or transaction.lower() == "/n":
            try:
                if closing:
                    self._require_session_closed(transaction)
                else:
                    self._require_left_screen(before)
            except AssertionError as exc:
                if not skip_if_error:
                    raise
                logger.warn(str(exc))
            return
        if transaction.lower() == "/i":
            return

        expected = transaction.upper()
        if already_prefixed and len(expected) > 2:
            expected = expected[2:]

        actual = self.session.Info.Transaction
        # Un tcode de namespace peut être rendu par ``Info.Transaction`` avec ou
        # sans son ``/`` initial : les deux côtés sont normalisés à l'identique
        # (aucun tcode valide ne se distingue d'un autre par ses ``/`` de tête).
        if actual.upper().lstrip("/") != expected.lstrip("/"):
            status = self.session.findById("wnd[0]/sbar")
            message = ("Transaction '%s' did not start (active='%s'). Status: %s"
                       % (transaction, actual, status.text))
            if dialog:
                message += (" A dialog was open when the code was sent (%s): SAP answers a message "
                            "dialog first and drops the code. Close it (`Dismiss Information "
                            "Dialogs`), then run the transaction again." % dialog)
            if skip_if_error:
                logger.warn(message)
                return
            self.take_screenshot()
            raise ValueError(message)
        if expected == "SESSION_MANAGER" and dialog is None:
            # L'accueil attendait sous la transaction quittée : SAP le montre, et répond dans un
            # dialogue qu'il ne peut pas le démarrer. Laissé là, ce dialogue avalait le geste
            # suivant (mesuré le 2026-12-29 sur a4h, à tous les coups).
            self.dismiss_information_dialogs()

    def get_current_transaction(self):
        """Donne le code de la transaction SAP ouverte dans la session active.

        Pour vérifier où un geste a mené, sans lire un titre qui change avec la langue. Quand il
        faut aussi le programme et le numéro d'écran, prendre `Get Current Screen` ; pour faire
        échouer le test si l'écran n'est pas le bon, `Current Screen Should Be`.

        Rend un texte : ``SE16`` par exemple, ou ``SESSION_MANAGER`` sur l'accueil, l'écran SAP Easy
        Access. Une même transaction enchaîne souvent plusieurs écrans : son code ne dit pas lequel
        est affiché, ni si un dialogue est ouvert par-dessus.

        Exemple :
        | ${transaction}=    `Get Current Transaction`
        | Should Be Equal    ${transaction}    SE16
        """
        return self.session.Info.Transaction

    def get_status_message(self):
        """Lit la barre de statut, la ligne de messages en bas de l'écran SAP GUI.

        C'est là que SAP dit si un geste a réussi. Le type du message est le même dans toutes les
        langues, son texte est traduit : tester le type, garder le texte pour le journal. Pour
        distinguer deux erreurs l'une de l'autre, `Get Status Message Identity` donne la classe et
        le numéro du message, et `Status Message Should Be` les vérifie.

        Rend deux valeurs, le type et le texte :
        - ``S`` : succès ;
        - ``W`` : avertissement ;
        - ``E`` : erreur ;
        - ``I`` : information ;
        - ``A`` : abandon, la transaction s'est arrêtée.

        Les deux sont vides quand la barre l'est. Le keyword lit la barre à l'instant même : après
        un geste, attendre d'abord avec `Wait Until Busy Done`. La barre lue est celle de la fenêtre
        principale ; un message affiché dans une fenêtre à part n'y figure pas (voir `Modal Window
        Should Not Be Open`).

        Exemple :
        | ${type}    ${text}=    `Get Status Message`
        | Should Be Equal    ${type}    E
        """
        try:
            status = self.session.findById("wnd[0]/sbar")
            return status.messageType, status.text
        except (AttributeError, com_error) as exc:
            raise_if_session_is_lost(exc, "la barre de statut ne se lit pas")
            raise

    def status_message_should_be_success(self):
        """Vérifie que la barre de statut affiche un message de succès.

        La barre de statut est la ligne de messages en bas de l'écran SAP GUI. Le contrôle porte sur
        le type du message, le même dans toutes les langues de connexion. Il accepte n'importe quel
        succès : pour exiger un message précis, « enregistré » et pas un autre, prendre `Status
        Message Should Be` avec sa classe et son numéro.

        Échoue sur un avertissement, une erreur, une information ou un abandon, en donnant le type
        et le texte. Échoue aussi sur une barre vide, qui ne prouve rien : un geste sans effet la
        laisse vide. Beaucoup de gestes réussis n'écrivent rien non plus, une navigation par exemple
        ; vérifier alors l'écran atteint avec `Current Screen Should Be`, ou un champ avec `Element
        Value Should Be`.

        La barre est lue à l'instant même : après un geste, attendre d'abord avec `Wait Until Busy
        Done`. Un message affiché dans une fenêtre à part n'est pas vu ; `Modal Window Should Not Be
        Open` complète le contrôle.

        Exemple :
        | `Run Transaction`    SE38
        | `Input Text`    wnd[0]/usr/ctxtRS38M-PROGRAMM    RSPARAM
        | `Send Vkey`    26
        | `Status Message Should Be Success`
        """
        msg_type, text = self.get_status_message()
        if msg_type == "S":
            return
        self.take_screenshot()
        if not msg_type and not str(text or "").strip():
            raise AssertionError(
                "Expected a success status message but the status bar is empty: SAP displayed "
                "nothing, which does not prove that the action worked. When a success is silent, "
                "check the screen (`Current Screen Should Be`) or a field (`Element Value Should "
                "Be`) instead; when the message comes late, `Status Message Should Be` waits for it.")
        raise AssertionError(
            "Expected a success status message but got type '%s': %s"
            % (msg_type, text)
        )


if not TYPE_CHECKING:
    # Les keywords de l'atelier s'ajoutent ici quand ``_extension`` existe (dépôt
    # privé) ; la distribution publique n'a pas ce module et garde la classe telle
    # quelle.
    SapEccLibrary = extend_library(SapEccLibrary, __package__)
