"""Mixin *combo box et formats de l'utilisateur* : sélectionner par CLÉ,
lire les entrées, et saisir dates et nombres dans le format de l'utilisateur.

Relevé live le 2026-09-07 (A4H, SAP GUI 8.00) : une ``GuiComboBox`` expose ses
entrées en couples ``(Key, Value)`` et se pose par ``.Key`` comme par
``.Value`` ; le keyword hérité `Select From List By Label` ne connaît que le
libellé LOCALISÉ, échoue sur un combo en affichage par une ``AttributeError``
COM muette (``Property '<unknown>.value' can not be set``) et sur un libellé
inconnu par un ``com_error`` « invalid argument ». Les dates, elles, ne
passent que dans le format de l'utilisateur (``SU3`` > Defaults, ``DATFM``),
et les nombres dans sa notation décimale (``DCPFM``) ; une saisie ISO est
refusée par un message de type ``E`` (00/065). Logique pure dans
``sapfx_common.combo_box`` et ``sapfx_common.user_formats``.
"""
from typing import TYPE_CHECKING, Any

from pythoncom import com_error
from robot.api import logger
from robot.api.deco import keyword

from sapfx_common.gui_element_id import GuiElementIdInput
from sapfx_common.combo_box import (
    entries_as_dicts,
    find_by_key,
    find_by_label,
    format_entries,
)
from sapfx_common.user_formats import (
    describe_formats,
    format_date,
    format_number,
    parse_date,
    parse_time,
)

_TRUTHY = ("1", "true", "yes", "on")

# SU3 (« Maintain Own User Profile ») : l'onglet Defaults et ses trois combos,
# mêmes ids que dans SU01 (relevé live 2026-09-07). C'est un écran SAP
# standard, donc une primitive de bibliothèque (convention 12), comme `Use ALV
# Grid In Data Browser`.
_SU3_TCODE = "SU3"
_SU3_DEFAULTS_TAB = "wnd[0]/usr/tabsTABSTRIP1/tabpDEFA"
_SU3_SUB = "wnd[0]/usr/tabsTABSTRIP1/tabpDEFA/ssubMAINAREA:SAPLSUID_MAINTENANCE:1105/"
_SU3_DECIMAL = _SU3_SUB + "cmbSUID_ST_NODE_DEFAULTS-DCPFM"
_SU3_DATE = _SU3_SUB + "cmbSUID_ST_NODE_DEFAULTS-DATFM"
_SU3_TIME = _SU3_SUB + "cmbSUID_ST_NODE_DEFAULTS-TIMEFM"


def _as_bool(value):
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in _TRUTHY


class ComboBoxKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Suppose ``self.session`` connectée."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        def get_value(self, *args: Any, **kwargs: Any) -> Any: ...
        def input_text(self, *args: Any, **kwargs: Any) -> Any: ...
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...

    def _combo(self, element_id):
        element_type = self.get_element_type(element_id)
        if element_type != "GuiComboBox":
            self.take_screenshot()
            raise ValueError(
                "Element '%s' est un %s, pas une GuiComboBox." % (element_id, element_type))
        return self.session.findById(element_id)

    def get_combo_box_entries(self, element_id: GuiElementIdInput):
        """Liste les entrées d'une liste déroulante, avec la clé et le libellé de chacune.

        La clé est le code que SAP enregistre (``A``), le libellé est le texte affiché (``Dialog``).
        Le libellé change avec la langue de connexion, la clé non. Utile pour trouver la clé à
        donner à `Select Combo Box Entry By Key`, ou pour vérifier les choix proposés à
        l'utilisateur.

        Arguments :
        - ``element_id`` : l'identifiant de la liste déroulante (voir `Trouver l'identifiant d'un
          élément`).

        Rend une liste de dictionnaires, dans l'ordre affiché, avec les clés ``key`` et ``value``
        (le libellé). Échoue quand l'élément est absent ou n'est pas une liste déroulante.

        Exemple :
        | ${entries}=    `Get Combo Box Entries`    wnd[0]/usr/tabsTABSTRIP1/tabpLOGO/ssubMAINAREA:SAPLSUID_MAINTENANCE:1101/cmbSUID_ST_NODE_LOGONDATA-USTYP
        | Should Be Equal    ${entries}[0][key]    A
        """
        combo = self._combo(element_id)
        try:
            return entries_as_dicts(combo.Entries)
        except (AttributeError, com_error) as exc:
            raise ValueError("Les entrées de '%s' sont illisibles (%s)." % (element_id, exc))

    def get_combo_box_key(self, element_id: GuiElementIdInput):
        """Lit la clé de l'entrée choisie dans une liste déroulante.

        La clé est le code que SAP enregistre. Elle est la même dans toutes les langues, donc plus
        sûre à vérifier que le libellé, que rend `Get Value`.

        Arguments :
        - ``element_id`` : l'identifiant de la liste déroulante (voir `Trouver l'identifiant d'un
          élément`).

        Rend la clé, un texte, exactement comme SAP la donne. Une entrée sans valeur a une clé vide
        ou faite d'une espace, et la même liste contient parfois les deux : comparer avec
        ``${EMPTY}`` ou ``${SPACE}`` selon le cas. Échoue quand l'élément est absent ou n'est pas
        une liste déroulante.

        Exemple :
        | ${key}=    `Get Combo Box Key`    wnd[0]/usr/tabsTABSTRIP1/tabpLOGO/ssubMAINAREA:SAPLSUID_MAINTENANCE:1101/cmbSUID_ST_NODE_LOGONDATA-USTYP
        | Should Be Equal    ${key}    A
        """
        # ne pas retirer les blancs de la clé : une même liste peut porter deux entrées de clés `""`
        # et `" "`, et normaliser à la lecture rendrait une restauration invérifiable.
        combo = self._combo(element_id)
        key = getattr(combo, "Key", "")
        return "" if key is None else str(key)

    def select_combo_box_entry_by_key(self, element_id: GuiElementIdInput, key):
        """Choisit une entrée d'une liste déroulante par sa clé, la même dans toutes les langues.

        La clé est le code que SAP enregistre, le libellé est le texte affiché. `Get Combo Box
        Entries` donne les deux. Pour choisir par le texte affiché, prendre `Select From List By
        Label`.

        Arguments :
        - ``element_id`` : l'identifiant de la liste déroulante (voir `Trouver l'identifiant d'un
          élément`).
        - ``key`` : la clé de l'entrée, avec les mêmes majuscules. Pour l'entrée dont la clé est une
          espace, donner ``${SPACE}``.

        Le keyword attend la réponse de SAP, puis relit la liste. Rend la clé choisie. Échoue quand
        la clé n'existe pas, en listant les entrées, et quand la liste est en affichage : passer
        d'abord la transaction en modification. Certaines listes redessinent l'écran dès qu'on
        choisit ; si la liste n'y est plus, le keyword échoue aussi, faute de pouvoir vérifier.

        Exemple :
        | `Select Combo Box Entry By Key`    wnd[0]/usr/cmbBTCH2170-EVENTID    SAP_SYSTEM_START
        | ${key}=    `Get Combo Box Key`    wnd[0]/usr/cmbBTCH2170-EVENTID
        | Should Be Equal    ${key}    SAP_SYSTEM_START
        | `Select Combo Box Entry By Key`    wnd[0]/usr/cmbBTCH2170-EVENTID    ${SPACE}
        """
        combo = self._combo(element_id)
        entries = entries_as_dicts(combo.Entries)
        self._combo_should_be_changeable(element_id, combo)
        entry = find_by_key(entries, key)
        if entry is None:
            self.take_screenshot()
            raise ValueError(
                "Aucune entrée de clé %r dans '%s'. Entrées :\n%s"
                % (key, element_id, format_entries(entries)))
        return self._set_combo_key(element_id, combo, entry["key"])

    def _set_combo_key(self, element_id, combo, wanted):
        """Pose ``wanted`` (la clé RÉELLE, blancs compris) puis la RELIT sur
        l'élément RÉ-ACQUIS par son id, après la fin de l'aller-retour.

        Une combo porteuse d'un code fonction (le rôle de la transaction BP,
        relevé live sur A4H) déclenche un aller-retour serveur pendant
        l'affectation : l'écran est reconstruit et le proxy acquis avant ne
        vaut plus rien. Mesuré le 2026-09-28, en modification comme en
        création : l'affectation RÉUSSIT, puis toute lecture de l'ancien proxy
        lève ``RPC_E_SERVERFAULT`` (-2147417851), si bien que l'ancienne
        vérification faisait échouer une sélection réussie (4 fois sur 4 le
        2026-09-26). Une erreur COM de l'affectation elle-même n'est ni
        avalée ni crue sur parole : c'est la relecture de l'élément ré-acquis
        qui tranche, et l'erreur est citée si la clé n'y est pas."""
        fault = None
        try:
            combo.Key = wanted
        except com_error as exc:
            fault = exc
        self.wait_until_busy_done()
        fresh = self._find(element_id, raise_on_missing=False)
        if fresh is None:
            self.take_screenshot()
            raise AssertionError(
                "La combo '%s' n'existe plus après la sélection de %r : l'écran "
                "a changé pendant l'aller-retour et la sélection n'est pas "
                "vérifiable%s. Percevoir l'écran atteint (Get Screen "
                "Signature) avant de continuer."
                % (element_id, wanted,
                   " (erreur COM de l'affectation : %s)" % (fault,) if fault else ""))
        try:
            actual = fresh.Key
        except (AttributeError, com_error) as exc:
            raise AssertionError(
                "La clé de la combo '%s' est illisible après la sélection de %r "
                "(%s)." % (element_id, wanted, exc)) from exc
        actual = "" if actual is None else str(actual)
        if actual != wanted:
            self.take_screenshot()
            raise AssertionError(
                "La combo '%s' porte la clé %r après sélection de %r%s."
                % (element_id, actual, wanted,
                   " (erreur COM de l'affectation : %s)" % (fault,) if fault else ""))
        if fault is not None:
            logger.info(
                "Combo '%s' : l'affectation de %r a déclenché un aller-retour "
                "qui a invalidé le proxy (%s) ; sélection VÉRIFIÉE sur l'élément "
                "ré-acquis." % (element_id, wanted, fault))
        return actual

    def select_from_list_by_label(self, element_id: GuiElementIdInput, value):
        """Choisit une entrée d'une liste déroulante par le texte affiché.

        Dans une suite neuve, `Select Combo Box Entry By Key` est plus sûr : le texte est traduit,
        la clé ne l'est pas.

        Arguments :
        - ``element_id`` : l'identifiant de la liste déroulante (voir `Trouver l'identifiant d'un
          élément`).
        - ``value`` : le texte de l'entrée, sans distinction de majuscules. Une entrée qui porte
          exactement ce texte est prise d'abord ; sinon, le début suffit.

        Le keyword attend la réponse de SAP, puis relit la liste. Rend la clé de l'entrée choisie,
        pas son texte. Échoue quand aucune entrée ne correspond, en les listant, quand plusieurs
        commencent par ce texte, et quand la liste est en affichage : passer d'abord la transaction
        en modification.

        Exemple :
        | `Select From List By Label`    wnd[0]/usr/cmbBTCH2170-EVENTID    SAP_SYSTEM_STOP
        | ${key}=    `Get Combo Box Key`    wnd[0]/usr/cmbBTCH2170-EVENTID
        | Should Be Equal    ${key}    SAP_SYSTEM_STOP
        | `Select Combo Box Entry By Key`    wnd[0]/usr/cmbBTCH2170-EVENTID    ${SPACE}
        """
        combo = self._combo(element_id)
        entries = entries_as_dicts(combo.Entries)
        self._combo_should_be_changeable(element_id, combo)
        matches = find_by_label(entries, value, exact=True)
        if not matches:
            matches = find_by_label(entries, value, exact=False)
        if len(matches) != 1:
            self.take_screenshot()
            if not matches:
                raise ValueError(
                    "Aucune entrée au libellé %r dans '%s' (le libellé est "
                    "LOCALISÉ : préférer Select Combo Box Entry By Key). "
                    "Entrées :\n%s" % (value, element_id, format_entries(entries)))
            raise ValueError(
                "Libellé %r ambigu dans '%s' (%d entrées) : préciser, ou passer "
                "par la clé :\n%s" % (value, element_id, len(matches),
                                       format_entries(matches)))
        return self._set_combo_key(element_id, combo, matches[0]["key"])

    def _combo_should_be_changeable(self, element_id, combo):
        if not bool(getattr(combo, "Changeable", True)):
            self.take_screenshot()
            raise ValueError(
                "La combo '%s' est en AFFICHAGE (Changeable=False) : rien à "
                "sélectionner sur cet écran (mode Display), passer en mode "
                "modification d'abord." % element_id)

    # -- formats de l'utilisateur ---------------------------------------------

    @keyword(tags=["touches:transaction:SU3"])
    def get_user_formats(self):
        """Lit les formats de date, de nombre et d'heure de l'utilisateur connecté.

        Dans SAP, ces formats sont un réglage de chaque utilisateur, sans rapport avec la langue.
        Une date écrite ``01.09.2026`` chez l'un s'écrit ``09/01/2026`` chez l'autre, et SAP refuse
        la forme qui n'est pas la sienne. La bibliothèque retient les formats lus ; `Input Date`,
        `Read Date Field`, `Read Time Field` et `Input Number` s'en servent ensuite.

        L'appeler une fois par utilisateur, au début de la suite. Les formats restent avec sa
        session : ils sont oubliés quand elle se ferme ou qu'on s'y rattache, et ne servent jamais
        pour un autre utilisateur. Le keyword passe par la transaction SU3 et quitte celle qui était
        ouverte : une saisie en cours serait perdue.

        Rend un dictionnaire :
        - ``date_format`` : la clé SAP du format de date, ``1`` par exemple, et ``date_pattern``, sa
          forme : ``DD.MM.YYYY`` ;
        - ``decimal_notation`` : la clé de la notation des nombres, vide, ``X`` ou ``Y``, et
          ``decimal_example``, un nombre écrit ainsi : ``1.234.567,89`` ;
        - ``time_format`` : la clé du format d'heure, ``0`` pour 24 heures ;
        - ``gregorian`` : vrai quand le format de date est un de ceux qu'`Input Date` sait écrire.

        Échoue quand l'utilisateur n'a pas accès à SU3. Donner alors le format en argument aux
        quatre keywords.

        Exemple :
        | ${formats}=    `Get User Formats`
        | Should Be Equal    ${formats}[date_pattern]    DD.MM.YYYY
        """
        self.run_transaction(_SU3_TCODE)
        self.wait_until_element_present(_SU3_DEFAULTS_TAB)
        self.click_element(_SU3_DEFAULTS_TAB)
        self.wait_until_busy_done()
        self.wait_until_element_present(_SU3_DATE)
        formats = describe_formats(self.get_combo_box_key(_SU3_DATE),
                                   self.get_combo_box_key(_SU3_DECIMAL),
                                   self.get_combo_box_key(_SU3_TIME))
        self.send_vkey(3)
        self.wait_until_busy_done()
        self._active_slot()["user_formats"] = (self._logon_identity(), formats)
        logger.info("Formats de l'utilisateur : %s" % formats)
        return formats

    def _logon_identity(self):
        """``(utilisateur, mandant, système, connexion)`` de la session active : ce dont les formats
        dépendent. La connexion y est parce que deux systèmes portent parfois le même nom."""
        session = self.session

        def read(*path):
            value = session
            try:
                for name in path:
                    value = getattr(value, name)
            except (AttributeError, com_error):
                return ""
            return str(value or "").strip()
        return (read("Info", "User"), read("Info", "Client"), read("Info", "SystemName"),
                read("Parent", "ConnectionString") or read("Parent", "Description"))

    def _known_user_formats(self, keyword):
        """Les formats lus par `Get User Formats` pour l'utilisateur de la session ACTIVE. Ils sont
        gardés avec la session qui les a lus et partent avec elle ; une autre fenêtre de la même
        connexion les retrouve."""
        wanted = self._logon_identity()
        kept = [slot["user_formats"] for slot in self._session_registry().values()
                if "user_formats" in slot]
        for owner, formats in kept:
            if owner == wanted:
                return formats
        others = ", ".join(sorted({"%s (mandant %s, système %s)" % owner[:3] for owner, _ in kept}))
        raise AssertionError(
            "%s a besoin des formats de l'utilisateur%s : appeler Get User Formats dans cette "
            "session d'abord, ou passer le format en argument.%s"
            % (keyword, " %s (mandant %s, système %s)" % wanted[:3] if wanted[0] else "",
               " Ceux qui sont connus sont ceux de : %s." % others if others else ""))

    def input_date(self, element_id: GuiElementIdInput, iso_date, date_format=None):
        """Saisit une date dans un champ, dans le format de l'utilisateur SAP.

        SAP n'accepte une date que dans le format réglé pour l'utilisateur. La donner ici toujours
        sous la même forme, le keyword la convertit. Pour choisir le jour dans le calendrier du
        champ, prendre `Pick Calendar Date`.

        Arguments :
        - ``element_id`` : l'identifiant du champ (voir `Trouver l'identifiant d'un élément`).
        - ``iso_date`` : la date, écrite ``AAAA-MM-JJ`` : l'année, le mois, le jour.
        - ``date_format`` : la clé SAP du format : ``1`` pour ``DD.MM.YYYY``, ``2`` pour
          ``MM/DD/YYYY``, ``3`` pour ``MM-DD-YYYY``, ``4`` pour ``YYYY.MM.DD``, ``5`` pour
          ``YYYY/MM/DD``, ``6`` pour ``YYYY-MM-DD``. Sans lui, le format lu par `Get User Formats`,
          à appeler avant.

        Rend le texte saisi, ``01.09.2026`` par exemple. Échoue quand la date n'existe pas ou n'est
        pas écrite ainsi, quand `Get User Formats` n'a pas été appelé pour l'utilisateur connecté,
        et quand le champ n'a pas gardé la valeur. Les calendriers japonais, islamique et iranien ne
        sont pas pris en charge : saisir la date avec `Input Text`.

        Exemple :
        | `Get User Formats`
        | `Run Transaction`    SM37
        | ${typed}=    `Input Date`    wnd[0]/usr/ctxtBTCH2170-FROM_DATE    2026-09-01
        | Should Be Equal    ${typed}    01.09.2026
        """
        key = date_format if date_format not in (None, "", "None") else \
            self._known_user_formats("Input Date")["date_format"]
        text = format_date(str(iso_date), key)
        self.input_text(element_id, text)
        return text

    def read_date_field(self, element_id: GuiElementIdInput, date_format=None):
        """Lit une date affichée dans un champ et la rend toujours sous la même forme.

        `Get Value` rend le texte tel que l'utilisateur le voit, ``01.09.2026`` ou ``09/01/2026``
        selon son réglage. Ici, le résultat ne dépend plus de l'utilisateur : il se compare, se trie
        et se calcule.

        Arguments :
        - ``element_id`` : l'identifiant du champ (voir `Trouver l'identifiant d'un élément`).
        - ``date_format`` : la clé SAP du format affiché, de ``1`` à ``6`` (`Input Date` les
          détaille). Sans lui, le format lu par `Get User Formats`, à appeler avant.

        Rend la date écrite ``AAAA-MM-JJ`` : l'année, le mois, le jour. Échoue quand le champ est
        vide, quand le texte n'est pas une date dans ce format, et quand `Get User Formats` n'a pas
        été appelé pour l'utilisateur connecté.

        Exemple :
        | `Get User Formats`
        | `Run Transaction`    STRUST
        | `Double Click Tree Node`    wnd[0]/shellcont/shell    SSLSDFAULT
        | `Set Focus`    wnd[0]/usr/txtPSE-OWNCERT-SUBJECT
        | `Send Vkey`    2
        | ${valid_to}=    `Read Date Field`    wnd[0]/usr/txtCERT-DATETO
        | Should Be Equal    ${valid_to}    2038-01-01
        """
        if date_format in (None, "", "None"):
            key = self._known_user_formats("Read Date Field")["date_format"]
        else:
            key = date_format
        shown = str(self.get_value(element_id) or "").strip()
        if not shown:
            raise AssertionError("Le champ de date %s est vide : aucune date n'y est affichée."
                                 % element_id)
        return parse_date(shown, key)

    def read_time_field(self, element_id: GuiElementIdInput, time_format=None):
        """Lit une heure affichée dans un champ et la rend sur 24 heures.

        Selon le réglage de l'utilisateur SAP, la même heure s'affiche ``13:21:05`` ou ``01:21:05
        PM``. Le résultat ne dépend plus de ce réglage.

        Arguments :
        - ``element_id`` : l'identifiant du champ (voir `Trouver l'identifiant d'un élément`).
        - ``time_format`` : la clé SAP du format affiché : ``0`` pour 24 heures, ``1`` à ``4`` pour
          12 heures suivies d'AM ou PM. Sans lui, le format lu par `Get User Formats`, à appeler
          avant.

        Rend un texte ``HH:MM:SS``, ``13:21:05`` par exemple. L'heure est celle de l'écran, sans
        conversion de fuseau horaire : selon la transaction, c'est l'heure de l'utilisateur, du
        serveur ou l'heure universelle.

        Échoue quand le champ est vide, quand il n'affiche pas les secondes, quand le texte n'est
        pas une heure dans ce format, et quand `Get User Formats` n'a pas été appelé pour
        l'utilisateur connecté.

        Exemple :
        | `Get User Formats`
        | `Run Transaction`    STRUST
        | `Double Click Tree Node`    wnd[0]/shellcont/shell    SSLSDFAULT
        | `Set Focus`    wnd[0]/usr/txtPSE-OWNCERT-SUBJECT
        | `Send Vkey`    2
        | ${time_to}=    `Read Time Field`    wnd[0]/usr/txtCERT-TIMETO
        | Should Be Equal    ${time_to}    00:00:01
        """
        # les clés 1 et 2 (comme 3 et 4) ne diffèrent que par la casse du suffixe AM/PM, d'où une
        # lecture sans distinction de casse. La branche 12 heures n'a été éprouvée que hors SAP.
        if time_format in (None, "", "None"):
            key = self._known_user_formats("Read Time Field")["time_format"]
        else:
            key = time_format
        shown = str(self.get_value(element_id) or "").strip()
        if not shown:
            raise AssertionError("Le champ d'heure %s est vide : aucune heure n'y est affichée."
                                 % element_id)
        return parse_time(shown, key)

    def input_number(self, element_id: GuiElementIdInput, value, decimal_notation=None, decimals=None):
        """Saisit un nombre dans un champ, avec le séparateur décimal de l'utilisateur SAP.

        Chaque utilisateur SAP a sa notation : ``1234.5`` s'écrit ``1234,5`` chez beaucoup d'entre
        eux. Donner ici toujours la même forme, avec un point, et le keyword la convertit.

        Arguments :
        - ``element_id`` : l'identifiant du champ (voir `Trouver l'identifiant d'un élément`).
        - ``value`` : le nombre, avec un point pour les décimales et sans séparateur de milliers :
          ``1234.5``.
        - ``decimal_notation`` : la clé SAP de la notation : vide (``${EMPTY}``) pour
          ``1.234.567,89``, ``X`` pour ``1,234,567.89``, ``Y`` pour ``1 234 567,89``. Sans lui, la
          notation lue par `Get User Formats`, à appeler avant.
        - ``decimals`` : le nombre de décimales à écrire ; la valeur est complétée par des zéros ou
          arrondie, la moitié vers le haut (``2.5`` sans décimale donne ``3``). Sans lui, celles de
          ``value``.

        Rend le texte saisi, sans séparateur de milliers : ``1234,50`` par exemple. Échoue quand
        ``value`` n'est pas un nombre écrit ainsi, quand `Get User Formats` n'a pas été appelé pour
        l'utilisateur connecté, et quand le champ n'a pas gardé la valeur.

        Exemple :
        | `Get User Formats`
        | `Reach Se16 Selection Screen`    SFLIGHT
        | ${criteria}=    `Get Se16 Selection Criteria`
        | ${typed}=    `Input Number`    ${criteria}[PRICE]    1234.5    decimals=2
        | Should Be Equal    ${typed}    1234,50
        """
        if decimal_notation in (None, "None"):
            key = self._known_user_formats("Input Number")["decimal_notation"]
        else:
            key = decimal_notation
        text = format_number(value, key,
                             None if decimals in (None, "", "None") else int(decimals))
        self.input_text(element_id, text)
        return text
