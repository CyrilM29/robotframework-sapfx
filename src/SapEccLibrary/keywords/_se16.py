"""Mixin SE16 : l'ouverture et la lecture des ecrans du Data Browser.

Les primitives d'ECRAN de SE16, partagees par l'inventaire DDIC, la couche
resources et les campagnes (fin des trois copies divergentes) :

- `Use ALV Grid In Data Browser` : le REGLAGE que trois messages d'echec de
  cette bibliotheque nomment deja comme remede (sans lui, la sortie SE16 est
  une liste ABAP sans objet grille scriptable) ; promu de la couche resources,
  hors de portee d'un utilisateur PyPI a qui l'erreur le prescrivait pourtant ;
- `Count Entries On Current Selection Screen` : le comptage « Number of
  Entries », independant du plafond de hits et fiable sur table vide, la ou
  une execution F8 resterait sur l'ecran de selection ;
- `Reach Se16 Selection Screen` : SE16 jusqu'a l'ecran de selection d'une
  table, verdict structure ``reached`` / ``rejected`` / ``dialog`` / ``modal``,
  modales de generation absorbees (popup « choix des champs », dialogue de
  message SAPMSDYP detecte STRUCTURELLEMENT, jamais par son texte localise) ;
- `Get Se16 Selection Criteria` : la carte ``{CHAMP: localisateur}`` DERIVEE
  de la perception semantique (les criteres ``I<n>`` sont positionnels et le
  choix des champs persiste par utilisateur : une carte ecrite a la main
  derive en silence) ;
- ``_read_se16_rows`` : le lecteur de resultat unique (grille ALV restreinte
  aux colonnes techniques, ecran de selection conserve = zero ligne, grille
  absente ailleurs = echec nommant `Use ALV Grid In Data Browser`).

Extrait de ``_ddic.py`` (convention #13) : la classification DD02L et
l'artefact d'inventaire restent la-bas et s'appuient sur ce mixin via la
composition dans :class:`SapEccLibrary`.
"""
from pythoncom import com_error
from robot.api import logger
from robot.api.deco import keyword

from sapfx_common.cross_channel import selection_criteria
from sapfx_common.polling import poll_until
from sapfx_common.robot_args import displayed_count
from sapfx_common.semantic import screen_affordances
from sapfx_common.argument_types import TableNameInput
from typing import TYPE_CHECKING, Literal, Any

# Ecrans standard pilotes par ce mixin. Le Data Browser et le dialogue de
# selection multiple sont des ecrans SAP standard, stables par version : leurs
# ids appartiennent a la bibliotheque (comme le popup F4 de `Pick F4 Value` ou
# les champs RSYST du login), la convention 1 ne vise que les tests.
_SE16_TABLE_FIELD = "wnd[0]/usr/ctxtDATABROWSE-TABLENAME"
_SE16_GRID = "wnd[0]/usr/cntlGRID1/shellcont/shell"
_SE16_MAX_HITS = "wnd[0]/usr/txtMAX_SEL"
_SE16_COUNT_BUTTON = "wnd[0]/tbar[1]/btn[31]"
_SE16_COUNT_RESULT = "wnd[1]/usr/txtG_DBCOUNT"
_SE16_SETTINGS_MENU = "wnd[0]/mbar/menu[3]/menu[0]"
_SE16_OUTPUT_TAB = ("wnd[1]/usr/tabsG_TABSTRIP/tabp0400/"
                    "ssubTOOLAREA:SAPLWB_CUSTOMIZING:0400/")
_SE16_ALV_GRID_RADIO = _SE16_OUTPUT_TAB + "radRSEUMOD-TBALV_GRID"
# Les trois sorties du Data Browser (dialogue « User-Specific Settings »,
# onglet Data Browser, relevé live 2026-09-07) : la grille ALV (le seul objet
# grille scriptable), la liste ALV, et la « Standard SE16 list », une liste
# ABAP classique rendue en GuiLabel (dynpro SAPMSSY0/120), lisible par
# `Read Abap List` sans mode accessibilité (42 labels mesurés sur T000).
_SE16_OUTPUT_RADIOS = {
    "alv_grid": _SE16_ALV_GRID_RADIO,
    "alv_list": _SE16_OUTPUT_TAB + "radRSEUMOD-TBALV_STAN",
    "standard_list": _SE16_OUTPUT_TAB + "radTB_DUMMY",
}
_DIALOG_TEXT = "wnd[1]/usr/txtMESSTXT{index}"


class Se16Keywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Lecture seule : pilote les
    écrans de consultation du Data Browser (SE16), jamais une donnée métier.
    Suppose ``self.session`` posé par les keywords de connexion."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        def click_element(self, *args: Any, **kwargs: Any) -> Any: ...
        def get_status_message(self, *args: Any, **kwargs: Any) -> Any: ...
        def input_text(self, *args: Any, **kwargs: Any) -> Any: ...
        def run_transaction(self, *args: Any, **kwargs: Any) -> Any: ...
        def select_checkbox(self, *args: Any, **kwargs: Any) -> Any: ...
        def select_radio_button(self, *args: Any, **kwargs: Any) -> Any: ...
        def send_vkey(self, *args: Any, **kwargs: Any) -> Any: ...
        session: Any
        def wait_until_busy_done(self, *args: Any, **kwargs: Any) -> Any: ...
        def wait_until_element_present(self, *args: Any, **kwargs: Any) -> Any: ...

    @keyword(tags=["touches:transaction:SE16"])
    def reach_se16_selection_screen(self, table: TableNameInput, timeout=None):
        """Ouvre la transaction SE16 sur une table et s'arrête à son écran de sélection, prêt à être
        rempli.

        SE16 est la transaction qui affiche le contenu d'une table SAP. À prendre quand le test
        porte sur l'écran ou sur le droit de voir la table. Quand seules les données comptent,
        ``Read Rfc Table`` de SapApiLibrary les lit sans écran. Ensuite, `Get Se16 Selection
        Criteria` donne les champs à remplir, et `Send Vkey` avec ``8`` (la touche F8) lance
        l'affichage.

        Arguments :
        - ``table`` : le nom de la table, ``SCARR`` par exemple.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre SAP`).

        Rend un dictionnaire :
        - ``reached`` : vrai quand l'écran de sélection est affiché ;
        - ``verdict`` : ``reached`` ; ``rejected`` quand SAP refuse la table ; ``dialog`` quand un
          message s'est affiché et que l'écran n'est pas venu ; ``modal`` quand une fenêtre inconnue
          reste ouverte, à lire par `Get Screen Signature` ;
        - ``message_type`` et ``message_identity`` : le message de la barre de statut, ``MO/E/419``
          par exemple quand le droit manque ;
        - ``status_text`` et ``dialog_text`` : les textes affichés, traduits, donc à ne pas
          comparer.

        Une table inconnue ou interdite ne fait pas échouer le keyword : vérifier ``reached``. Il
        échoue si l'écran n'apparaît pas dans le délai.

        Pour une table de nombreux champs, SAP demande d'abord lesquels proposer. Le keyword coche
        le premier et valide, et SAP garde ce choix pour l'utilisateur.

        Exemple :
        | ${verdict}=    `Reach Se16 Selection Screen`    SCARR
        | Should Be True    ${verdict}[reached]
        | Should Be Equal    ${verdict}[verdict]    reached
        | `Switch Sap Session`    restricted
        | ${refused}=    `Reach Se16 Selection Screen`    T000
        | Should Be Equal    ${refused}[message_identity]    MO/E/419
        """
        # l'écran de sélection est généré au premier accès à la table, la fin du « busy » ne
        # garantit donc pas qu'il soit là : d'où l'attente de l'élément.
        self.run_transaction("SE16")
        self.wait_until_busy_done()
        self.input_text(_SE16_TABLE_FIELD, str(table).strip().upper())
        self.send_vkey(0)
        self.wait_until_busy_done()
        message_type, status_text = self.get_status_message()
        state = {"reached": False, "verdict": "reached",
                 "message_type": str(message_type or ""),
                 "message_identity": self._se16_message_identity(),
                 "status_text": str(status_text or ""), "dialog_text": ""}
        if message_type == "E":
            state["verdict"] = "rejected"
            return state
        dialog_parts = []
        for _ in range(3):   # au plus : choix des champs + dialogue + marge
            if self.session.findById("wnd[1]", False) is None:
                break
            text = self._read_message_dialog_text()
            if text is not None:
                if text:
                    dialog_parts.append(text)
                logger.info("Dialogue de message SE16 refermé (texte relevé "
                            "pour le journal) : %s" % text)
                self.send_vkey(0, window=1)
                self.wait_until_busy_done()
                continue
            checkbox = self._first_popup_checkbox()
            if checkbox is not None:
                self.select_checkbox(checkbox)
                self.send_vkey(0, window=1)
                self.wait_until_busy_done()
                continue
            state["verdict"] = "modal"
            state["dialog_text"] = " ".join(dialog_parts)
            return state
        state["dialog_text"] = " ".join(dialog_parts)
        if dialog_parts:
            # Après un dialogue refermé, l'écran est soit déjà derrière
            # (sous-seconde), soit ne viendra jamais : sonde brève, jamais le
            # timeout plein (30 s de sondage mort par objet rejeté, sinon).
            if not self._probe_selection_screen(timeout or "5s"):
                state["verdict"] = "dialog"
                return state
        else:
            self.wait_until_element_present(_SE16_MAX_HITS, timeout=timeout)
        state["reached"] = True
        return state

    def _se16_message_identity(self):
        # Une barre illisible ne doit pas coûter le verdict, porté par le type
        # du message, mais elle ne se confond pas avec « aucun message » :
        # ``None`` (illisible) contre ``""`` (rien d'affiché).
        try:
            return str(self.get_status_message_identity().get("identity") or "")
        except (AttributeError, com_error):
            return None

    # Nom EXPOSÉ forcé : la conversion automatique rendrait « Use Alv Grid In
    # Data Browser », alors que trois messages d'échec de cette bibliothèque
    # et huit suites écrivent « ALV ». Robot matche sans la casse, donc rien
    # ne casserait, mais la documentation publiée doit citer le sigle juste.
    @keyword("Use ALV Grid In Data Browser", tags=["touches:transaction:SE16"])
    def use_alv_grid_in_data_browser(self):
        """Règle SE16 pour qu'elle affiche les tables dans une grille ALV, que la bibliothèque sait
        lire.

        SE16, le Data Browser de SAP, affiche ses résultats dans une grille ou dans une simple
        liste, selon un réglage de chaque utilisateur. Sans la grille, `Read Grid` et `Read Full
        Grid` ne trouvent rien à lire. À poser une fois, en tête de suite.

        Le réglage est enregistré pour l'utilisateur et reste après le test ; aucune donnée n'est
        modifiée. Pour le remettre ensuite, lire l'ancien par `Get Data Browser Output` et le
        reposer par `Set Data Browser Output`. L'inverse est `Use Standard List In Data Browser`.

        Le keyword quitte l'écran en cours et revient au début de SE16 : l'appeler avant `Reach Se16
        Selection Screen`.

        Exemple :
        | `Use ALV Grid In Data Browser`
        | `Reach Se16 Selection Screen`    SCARR
        | `Send Vkey`    8
        | `Element Should Be Present`    wnd[0]/usr/cntlGRID1/shellcont/shell
        """
        self.set_data_browser_output("alv_grid")

    @keyword(tags=["touches:transaction:SE16"])
    def use_standard_list_in_data_browser(self):
        """Règle SE16 pour qu'elle affiche les tables dans une liste simple, sans grille.

        SE16, le Data Browser de SAP, affiche ses résultats dans une grille ALV ou dans une liste,
        selon un réglage de chaque utilisateur. À prendre pour tester la liste elle-même, que `Read
        Abap List` sait lire. Dans les autres cas, la grille se lit mieux : `Use ALV Grid In Data
        Browser`.

        Le réglage est enregistré pour l'utilisateur et reste après le test. Remettre la grille dans
        le teardown, sinon les tests suivants qui lisent une grille échouent. Le keyword quitte
        l'écran en cours et revient au début de SE16.

        Exemple :
        | `Use Standard List In Data Browser`
        | `Reach Se16 Selection Screen`    SCARR
        | `Send Vkey`    8
        | ${rows}=    `Read Abap List`
        | Should Not Be Empty    ${rows}
        | `Use ALV Grid In Data Browser`
        """
        self.set_data_browser_output("standard_list")

    @keyword(tags=["touches:transaction:SE16"])
    def set_data_browser_output(self, mode: Literal["alv_grid", "alv_list", "standard_list"]):
        """Choisit comment SE16 affiche ses résultats : une grille ALV, une liste ALV ou une liste
        simple.

        À prendre surtout pour remettre le réglage lu par `Get Data Browser Output`. Pour un choix
        fixe, `Use ALV Grid In Data Browser` et `Use Standard List In Data Browser` se lisent mieux.

        Arguments :
        - ``mode`` : ``alv_grid`` pour la grille, que lisent `Read Grid` et `Read Full Grid` ;
          ``alv_list`` pour la liste ALV ; ``standard_list`` pour la liste simple, que lit `Read
          Abap List`.

        Rend le mode posé.

        Le réglage est enregistré pour l'utilisateur et reste après le test. Le keyword quitte
        l'écran en cours et revient au début de SE16. Un autre mode est refusé.

        Exemple :
        | ${previous}=    `Get Data Browser Output`
        | `Set Data Browser Output`    alv_list
        | ${mode}=    `Get Data Browser Output`
        | Should Be Equal    ${mode}    alv_list
        | `Set Data Browser Output`    ${previous}
        """
        wanted = str(mode or "").strip().lower()
        radio = _SE16_OUTPUT_RADIOS.get(wanted)
        if radio is None:
            raise ValueError(
                "Sortie du Data Browser %r inconnue : attendu %s."
                % (mode, ", ".join(_SE16_OUTPUT_RADIOS)))
        self.run_transaction("SE16")
        self.wait_until_busy_done()
        self.click_element(_SE16_SETTINGS_MENU)
        self.wait_until_busy_done()
        self.wait_until_element_present(radio)
        self.select_radio_button(radio)
        self.send_vkey(0, window=1)
        self.wait_until_busy_done()
        return wanted

    @keyword(tags=["touches:transaction:SE16"])
    def get_data_browser_output(self):
        """Dit comment SE16 affiche ses résultats pour l'utilisateur connecté : grille ou liste.

        À lire en tête de suite avant de changer ce réglage, pour le remettre à la fin par `Set Data
        Browser Output`. Le keyword ouvre la fenêtre des réglages de SE16, lit le choix coché et la
        referme sans rien changer. Il quitte l'écran en cours et revient au début de SE16.

        Rend ``alv_grid`` pour la grille ALV, ``alv_list`` pour la liste ALV ou ``standard_list``
        pour la liste simple.

        Échoue si la fenêtre des réglages ne montre pas un choix et un seul. L'échec donne les
        textes qu'elle affichait, et une capture d'écran la montre.

        Exemple :
        | ${mode}=    `Get Data Browser Output`
        | Should Be Equal    ${mode}    alv_grid
        """
        self.run_transaction("SE16")
        self.wait_until_busy_done()
        self.click_element(_SE16_SETTINGS_MENU)
        self.wait_until_busy_done()
        self.wait_until_element_present(_SE16_ALV_GRID_RADIO)
        selected = [mode for mode, radio in _SE16_OUTPUT_RADIOS.items()
                    if self._radio_selected(radio)]
        texts = []
        if len(selected) != 1:      # à montrer avant de refermer : après, il n'y a plus rien à lire
            texts = [el.text.strip() for el in self._screen_elements() if el.text.strip()]
            self.take_screenshot()
        self.dismiss_modal_window(1)
        if len(selected) != 1:
            raise AssertionError(
                "Le dialogue des paramètres SE16 porte %d sortie(s) cochée(s) (%s) : forme "
                "inattendue. Il affichait : %s."
                % (len(selected), ", ".join(selected) or "aucune", " | ".join(texts[:20]) or "rien"))
        return selected[0]

    def _radio_selected(self, radio_id):
        try:
            radio = self.session.findById(radio_id, False)
        except (AttributeError, com_error):
            return False
        return bool(getattr(radio, "Selected", False)) if radio is not None else False

    def count_entries_on_current_selection_screen(self):
        """Compte les lignes de la table qui répondent aux critères saisis, sans les afficher.

        Le keyword appuie sur le bouton « Number of Entries » de l'écran de sélection de SE16, que
        `Reach Se16 Selection Screen` ouvre. Remplir d'abord les critères voulus ; sans critère,
        toute la table est comptée.

        Le compte ne tient pas compte du nombre maximal de lignes demandé à l'écran : il peut donc
        dépasser ce que la grille affichera. Sans écran, ``Count Rfc Table Rows`` de SapApiLibrary
        rend le même service.

        Rend un nombre entier, 0 quand rien ne répond.

        L'écran de sélection reste ouvert avec ses critères : on peut en changer un et recompter, ou
        lancer l'affichage par `Send Vkey` avec ``8``. Échoue si l'écran affiché n'est pas un écran
        de sélection de SE16, et si SAP n'affiche pas de nombre : un compte illisible n'est jamais
        rendu comme 0.

        Exemple :
        | `Reach Se16 Selection Screen`    SCARR
        | ${n}=    `Count Entries On Current Selection Screen`
        | `Send Vkey`    8
        | ${rows}=    `Get Row Count`    wnd[0]/usr/cntlGRID1/shellcont/shell
        | Should Be Equal As Integers    ${rows}    ${n}
        """
        self.click_element(_SE16_COUNT_BUTTON)
        self.wait_until_busy_done()
        self.wait_until_element_present(_SE16_COUNT_RESULT)
        raw = self.get_value(_SE16_COUNT_RESULT)
        self.send_vkey(12, window=1)
        self.wait_until_busy_done()
        if not any(char.isdigit() for char in str(raw or "")):
            raise AssertionError(
                "Le compteur de SE16 ne porte aucun chiffre (%s affiche %r) : le nombre de lignes "
                "est inconnu, ce n'est pas zéro. Recommencer le comptage, ou afficher le résultat "
                "avec Send Vkey 8." % (_SE16_COUNT_RESULT, raw))
        return displayed_count(raw)

    def get_se16_selection_criteria(self):
        """Donne les champs de l'écran de sélection de SE16, avec l'identifiant à utiliser pour les
        remplir.

        SE16 numérote ses champs (``I1``, ``I2``...) dans un ordre qui dépend de l'utilisateur : un
        identifiant noté un jour peut désigner un autre champ le lendemain. Ce keyword relit l'écran
        et rattache chaque identifiant au nom du champ de la table. L'écran doit être ouvert, par
        `Reach Se16 Selection Screen`.

        Rend un dictionnaire : le nom du champ, ``CARRID`` par exemple, et l'identifiant à passer à
        `Input Text`. Pour un intervalle, c'est la case de gauche, la valeur de début.

        Seuls les champs proposés à l'écran y sont. Pour une table qui en a beaucoup, un champ peut
        manquer : l'ajouter dans SE16, menu « Settings », puis recommencer.

        Échoue si l'écran ne porte aucun de ces champs.

        Exemple :
        | `Reach Se16 Selection Screen`    SCARR
        | ${criteria}=    `Get Se16 Selection Criteria`
        | `Input Text`    ${criteria}[CARRID]    LH
        | ${n}=    `Count Entries On Current Selection Screen`
        | Should Be Equal As Integers    ${n}    1
        """
        criteria = selection_criteria(screen_affordances(self._screen_elements()))
        if not criteria:
            raise AssertionError(
                "get_se16_selection_criteria: no technical selection criterion "
                "found on the current screen. Open a SE16 selection screen "
                "first (Reach Se16 Selection Screen), and perceive the screen "
                "with Get Screen Signature if it is already open.")
        return criteria

    def _read_se16_rows(self, max_rows, columns, timeout=None,
                        context="read_se16_rows"):
        """Résultat SE16 après exécution (F8) : lignes de la grille ALV par
        colonnes TECHNIQUES, ou liste vide quand AUCUNE ligne ne répond (SE16
        reste alors sur l'écran de sélection, sans message d'erreur). Toute
        autre issue est un échec actionnable, jamais « zéro ligne » : la fin
        du « busy » ne garantit pas l'écran (l'issue est SONDÉE), et une
        grille absente hors écran de sélection signifie le plus souvent un
        Data Browser resté en mode liste classique.

        ``context`` nomme le keyword appelant dans les échecs : une seule copie
        de cette logique sert la classification DD02L et le contrat de champs
        DD03L."""
        def outcome():
            if self.session.findById(_SE16_GRID, False) is not None:
                return "grid"
            if self.session.findById(_SE16_MAX_HITS, False) is not None:
                return "selection"
            return None

        state = outcome()
        if state is None:
            seconds = (self._timeout_secs(timeout)
                       if hasattr(self, "_timeout_secs") else 10.0)
            step = float(getattr(self, "poll_interval", 0.2) or 0.2)
            state = poll_until(outcome, seconds, step=step)
        if state == "grid":
            return self.read_full_grid(_SE16_GRID, max_rows=max_rows,
                                       columns=list(columns))
        if state == "selection":
            message_type, message_text = self.get_status_message()
            if message_type == "E":
                raise AssertionError(
                    "%s: SE16 refused the selection (status type E): %s."
                    % (context, message_text))
            return []
        self.take_screenshot()
        raise AssertionError(
            "%s: after execution neither the ALV grid nor "
            "the selection screen is present: the Data Browser is likely in "
            "classic list mode (no scriptable grid object). Run 'Use ALV "
            "Grid In Data Browser' once (persistent per user), or perceive "
            "the screen with Get Screen Signature." % context)

    def _probe_selection_screen(self, timeout):
        """Présence de l'écran de sélection SE16 (sonde bornée, sans échec)."""
        try:
            self.wait_until_element_present(_SE16_MAX_HITS, timeout=timeout)
        except AssertionError:
            return False
        return True

    def _read_message_dialog_text(self):
        """Texte d'un DIALOGUE DE MESSAGE modal (``txtMESSTXT<n>``), ou
        ``None`` quand ``wnd[1]`` n'est pas un dialogue de message. La
        détection est structurelle ; le texte n'alimente que le journal."""
        if self.session.findById(_DIALOG_TEXT.format(index=1), False) is None:
            return None
        parts = []
        for index in range(1, 10):
            element = self.session.findById(
                _DIALOG_TEXT.format(index=index), False)
            if element is None:
                break
            text = str(getattr(element, "Text", "") or "").strip()
            if text:
                parts.append(text)
        return " ".join(parts)

    def _first_popup_checkbox(self):
        """Id (relatif à la session) de la première case à cocher de
        ``wnd[1]``, ou ``None``. Parcours ``Count`` / ``ElementAt`` : jamais
        d'itération Python directe sur une collection COM (motif du dépôt),
        et jamais d'id absolu ``/app/...`` repassé à ``findById``."""
        usr = self.session.findById("wnd[1]/usr", False)
        children = getattr(usr, "Children", None) if usr is not None else None
        for index in range(int(getattr(children, "Count", 0) or 0)):
            child = children.ElementAt(index)
            if getattr(child, "Type", "") == "GuiCheckBox":
                raw = str(getattr(child, "Id", "") or "")
                marker = raw.find("wnd[")
                return raw[marker:] if marker >= 0 else raw
        return None
