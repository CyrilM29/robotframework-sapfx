"""Keywords pratiques pour les tables ALV GridView.

Les opérations primitives sur les grilles (`Get Cell Value`, `Set Cell Value`,
`Get Row Count`, `Select Table Row`, `Click Toolbar Button`) vivent dans
``_grid_cells.py``. Toutes nécessitent de connaître l'*identifiant technique* de
la colonne (ex. ``"MATNR"``), habituellement obtenu via l'enregistreur.

Ce mixin ajoute la couche ergonomique par-dessus : résoudre les colonnes par leur
*titre visible*, et lire une grille entière dans une liste de dicts compatible
Robot pour que les tests puissent faire des assertions sur les données plutôt que
sur les coordonnées de cellules.
"""
from typing import TYPE_CHECKING, Any

from pythoncom import com_error
from robot.api import logger

from sapfx_common.gui_element_id import GuiElementIdInput
from sapfx_common._tabular import blank_rows
from sapfx_common.abap_list import reconstruct_rows
from sapfx_common.com_safety import shell_subtype
from sapfx_common.object_tree import LEAF_SHELL_SUBTYPES
from sapfx_common.robot_args import OptionalNameListInput, as_name_list, as_optional_int
from sapfx_common.table_control import unique_titles

# Le remède joint à l'erreur de conversion de `max_rows` : l'incident vécu est
# une liste de colonnes passée en POSITION (donc dans le trou de max_rows).
_COLUMNS_HINT = "Une liste de colonnes se passe par columns=."


class GridNotLoadedError(RuntimeError):
    """Un relevé de grille porte des lignes que l'ALV n'avait pas chargées."""


class GridKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Opère sur les objets shell GuiGridView
    (plus `Read Abap List` pour les sorties liste classiques, sans objet grille)."""

    if TYPE_CHECKING:
        # Contrat du composite, pour mypy seulement : les lecteurs de grille
        # sont annotés (type NameList), donc leurs corps sont vérifiés.
        session: Any
        def take_screenshot(self, screenshot_name: str = ...) -> Any: ...
        def get_cell_value(self, *args: Any, **kwargs: Any) -> Any: ...
        def select_table_row(self, *args: Any, **kwargs: Any) -> Any: ...
        def set_cell_value(self, *args: Any, **kwargs: Any) -> Any: ...

    def get_grid_column_ids(self, table_id: GuiElementIdInput):
        """Retourne la liste des identifiants techniques des colonnes d'une grille ALV, dans l'ordre d'affichage.

        Exemple :
        | ${ids}=    `Get Grid Column Ids`    wnd[0]/usr/cntlGRID1/shellcont/shell
        | List Should Contain Value    ${ids}    CARRID
        """
        grid = self._grid(table_id)
        return [col for col in grid.ColumnOrder]

    def count_blank_grid_rows(self, rows, columns: OptionalNameListInput = None):
        """Combien de lignes d'un relevé de grille sont *entièrement vides*.

        La garde que le nombre de lignes ne donne PAS. Une ALV ne matérialise
        ses lignes qu'au fil du défilement et rend les lignes non chargées en
        cellules VIDES : le relevé porte alors le bon nombre de lignes, se
        relit fidèlement, se compare à lui-même sans écart, et ne contient
        rien. `Read Grid` refuse ce cas depuis le 2026-10-22 ; ce keyword
        reste la vérification d'un relevé venu d'ailleurs ou de `Read Full
        Grid`.

        Mesuré le 2026-09-15 sur le rapport RSPARAM : la MÊME lecture rendait
        1635 lignes pleines sur un système du banc et 1639 lignes dont 137
        seulement remplies sur l'autre. Ce qui est ÉTABLI est l'écart entre
        les deux mesures, pas sa cause : la matérialisation dépend de la
        fenêtre visible, donc de la géométrie de capture et du poste autant
        que du système, et une seule observation par cible ne permet pas de
        trancher. Ce qui compte en pratique tient quand même : aucun contrôle
        de complétude fondé sur le compte de lignes ne peut attraper le cas.

        Employer `Read Full Grid` (qui fait défiler) pour une lecture
        exhaustive, PUIS ce keyword pour vérifier que le défilement a suffi :
        les deux sont complémentaires, le premier agit, le second constate.

        Exemple :
        | @{columns}=    Create List    CARRID    CARRNAME
        | ${rows}=    `Read Full Grid`    wnd[0]/usr/cntlGRID1/shellcont/shell    columns=${columns}
        | ${blank}=    `Count Blank Grid Rows`    ${rows}    ${columns}
        | Should Be Equal As Integers    ${blank}    0
        """
        return blank_rows(rows, as_name_list(columns, "columns") or None)

    def get_grid_column_titles(self, table_id: GuiElementIdInput):
        """Retourne la carte ``{id technique: titre AFFICHÉ}`` des colonnes d'une
        grille ALV, dans l'ordre d'affichage.

        Le complément de `Get Grid Column Ids`, et ce qui manquait pour
        EXTRAIRE un tableau plutôt que l'asserter. Les deux lectures n'ont pas
        le même usage, et les confondre produit deux défauts opposés : un
        fichier livré avec des ids techniques en en-tête ne ressemble pas à
        l'écran dont il vient et son lecteur ne s'y retrouve pas ; un test qui
        asserte sur des titres affichés dépend de la langue de session
        (convention 3). D'où la carte : les clés restent techniques, les titres
        ne servent qu'à ce qui est LU par un humain.

        Un titre peut être vide (colonne sans en-tête) ou répété (deux colonnes
        au même libellé) : la carte les rend TELS QUELS, sans rien inventer ni
        dédoublonner. C'est à la couche de rendu de décider, et elle ne peut
        décider que si elle voit le cas. `Read Grid` sans ``columns``, lui,
        rend des clés uniques (``Capacity (2)``, ``COL<n>``).

        Sur RSPARAM (ABAP Platform 2023) : ``NAME`` -> ``Parameter Name``,
        ``USER_VALUE`` -> ``User-Defined Value``,
        ``DEFAULT_VALUE`` -> ``System Default Value``.

        Exemple :
        | ${titles}=    `Get Grid Column Titles`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell
        | Should Be Equal    ${titles}[PRICE]    Airfare
        | Should Be Equal    ${titles}[SEATSMAX_B]    Capacity
        """
        grid = self._grid(table_id)
        return {str(cid): grid.GetDisplayedColumnTitle(cid)
                for cid in grid.ColumnOrder}

    def get_column_id_by_title(self, table_id: GuiElementIdInput, title):
        """Résout un ``title`` de colonne visible en son identifiant technique.

        La correspondance est insensible à la casse et ignore les espaces en bordure.
        Lève une exception si aucune colonne ne correspond : l'erreur liste les
        titres disponibles pour faciliter le débogage des localisateurs.

        Un titre porté par PLUSIEURS colonnes est ambigu : échec qui nomme
        leurs ids techniques, jamais la première prise en silence (mesuré sur
        la grille du programme de démonstration ``BCALV_GRID_DEMO`` : trois
        colonnes s'intitulent « Capacity »). La forme dédoublonnée que rend
        `Read Grid` (``Capacity (2)``, ``COL<n>`` pour un titre vide) désigne
        une colonne précise et reste acceptée.

        Exemple :
        | ${column}=    `Get Column Id By Title`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    Airfare
        | Should Be Equal    ${column}    PRICE
        | ${column}=    `Get Column Id By Title`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    Capacity (2)
        | Should Be Equal    ${column}    SEATSMAX_B
        """
        grid = self._grid(table_id)
        col_ids = list(grid.ColumnOrder)
        raw = [grid.GetDisplayedColumnTitle(col_id) for col_id in col_ids]
        wanted = title.strip().lower()
        matches = [col_id for col_id, col_title in zip(col_ids, raw, strict=True)
                   if (col_title or "").strip().lower() == wanted]
        if len(matches) > 1:
            self.take_screenshot()
            raise ValueError(
                "Column title '%s' is ambiguous in grid '%s': columns %s carry it. "
                "Address the column by its technical id, or by the deduplicated "
                "title Read Grid returns ('%s (2)'...)."
                % (title, table_id, ", ".join(str(c) for c in matches),
                   raw[col_ids.index(matches[0])].strip()))
        if not matches:
            titles = unique_titles(raw)
            matches = [col_id for col_id, col_title in zip(col_ids, titles, strict=True)
                       if col_title.lower() == wanted]
        if matches:
            return matches[0]
        self.take_screenshot()
        raise ValueError(
            "No column titled '%s' in grid '%s'. Available: %s"
            % (title, table_id, dict(zip(col_ids, unique_titles(raw), strict=True)))
        )

    def get_cell_value_by_column_title(self, table_id: GuiElementIdInput, row_num: int, title):
        """Comme `Get Cell Value` mais adresse la colonne par son titre visible.

        Exemple :
        | ${fare}=    `Get Cell Value By Column Title`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    0    Airfare
        | ${same}=    `Get Cell Value`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    0    PRICE
        | Should Be Equal    ${fare}    ${same}
        """
        col_id = self.get_column_id_by_title(table_id, title)
        return self.get_cell_value(table_id, row_num, col_id)

    def set_cell_value_by_column_title(self, table_id: GuiElementIdInput, row_num: int, title, text):
        """Comme `Set Cell Value` mais adresse la colonne par son titre visible.

        Le pendant en écriture de `Get Cell Value By Column Title` : évite d'avoir à
        connaître l'identifiant technique de colonne dans le test.

        Exemple :
        | `Set Cell Value By Column Title`    wnd[1]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    0    Airfare    999.00
        | ${price}=    `Get Cell Value`    wnd[1]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    0    PRICE
        | Should Be Equal    ${price}    999.00
        """
        col_id = self.get_column_id_by_title(table_id, title)
        self.set_cell_value(table_id, row_num, col_id, text)

    def find_row_by_column_value(self, table_id: GuiElementIdInput, title, value, ignore_case: bool = False):
        """Retourne l'index (base 0) de la *première* ligne dont la cellule de la
        colonne ``title`` vaut ``value``, ou ``-1`` si aucune.

        Ne lit que les lignes actuellement chargées (cf. `Read Grid`) ; pour une
        grande table, appeler `Read Full Grid` au préalable ou paginer. La
        comparaison est exacte par défaut ; ``ignore_case`` la rend insensible à la
        casse. Retourne ``-1`` plutôt que de lever, pour permettre un test
        d'existence : voir `Select Row By Column Value` pour la variante qui agit.

        Exemple :
        | ${row}=    `Find Row By Column Value`    wnd[0]/usr/cntlGRID1/shellcont/shell    CARRID    LH
        | Should Be True    ${row} >= 0
        | ${absent}=    `Find Row By Column Value`    wnd[0]/usr/cntlGRID1/shellcont/shell    CARRID    ZZ
        | Should Be Equal As Integers    ${absent}    -1
        """
        grid = self._grid(table_id)
        col_id = self.get_column_id_by_title(table_id, title)
        wanted = value.lower() if ignore_case else value
        for row in range(grid.RowCount):
            cell = grid.GetCellValue(row, col_id)
            if (cell.lower() if ignore_case else cell) == wanted:
                return row
        return -1

    def select_row_by_column_value(self, table_id: GuiElementIdInput, title, value, ignore_case: bool = False):
        """Sélectionne la première ligne dont la colonne ``title`` vaut ``value``.

        Lève si aucune ligne ne correspond (l'erreur nomme la colonne et la valeur).
        Retourne l'index de la ligne sélectionnée pour permettre l'enchaînement.

        Exemple :
        | ${row}=    `Select Row By Column Value`    wnd[0]/usr/cntlGRID1/shellcont/shell    CARRID    LH
        | ${carrier}=    `Get Cell Value`    wnd[0]/usr/cntlGRID1/shellcont/shell    ${row}    CARRID
        | Should Be Equal    ${carrier}    LH
        """
        row = self.find_row_by_column_value(table_id, title, value, ignore_case)
        if row < 0:
            self.take_screenshot()
            raise ValueError(
                "No row in grid '%s' has '%s' = '%s'." % (table_id, title, value)
            )
        self.select_table_row(table_id, row)
        return row

    def get_cell_value_by_row_content(self, table_id: GuiElementIdInput, anchor_title, anchor_value,
                                      target_title, ignore_case: bool = False):
        """Lit la cellule ``target_title`` de la ligne repérée par son *contenu* :
        « la ligne dont ``anchor_title`` vaut ``anchor_value`` », l'adressage
        ``contenu @ colonne`` (à la RoboSAPiens) appliqué à l'ALV. Aucun index de
        ligne dans le test : l'adressage survit au tri, au filtre et aux insertions.

        Lève si aucune ligne ne porte cette valeur (mêmes limites de chargement
        différé que `Find Row By Column Value`).

        Exemple :
        | ${name}=    `Get Cell Value By Row Content`    wnd[0]/usr/cntlGRID1/shellcont/shell    CARRID    LH    CARRNAME
        | Should Be Equal    ${name}    Lufthansa
        """
        row = self.find_row_by_column_value(table_id, anchor_title, anchor_value,
                                            ignore_case)
        if row < 0:
            self.take_screenshot()
            raise ValueError(
                "No row in grid '%s' has '%s' = '%s'."
                % (table_id, anchor_title, anchor_value)
            )
        return self.get_cell_value_by_column_title(table_id, row, target_title)

    def read_full_grid(self, table_id: GuiElementIdInput, page_step=None, max_rows=None,
                       columns: OptionalNameListInput = None):
        """Comme `Read Grid` mais *fait défiler* la grille pour forcer le chargement
        différé de toutes les lignes avant de lire.

        SAP ne matérialise les lignes d'une ALV GridView qu'au fur et à mesure du
        défilement. On parcourt donc la grille par fenêtres de ``VisibleRowCount``
        (ou ``page_step`` si fourni) en repositionnant ``FirstVisibleRow``, puis on
        lit l'ensemble. ``max_rows`` plafonne le total lu (journalisé) ;
        ``columns`` restreint la lecture à des colonnes TECHNIQUES (voir
        `Read Grid`). Restaure la position de défilement initiale à la fin.

        Exemple :
        | ${rows}=    `Read Full Grid`    wnd[0]/usr/cntlGRID1/shellcont/shell    columns=CARRID,CARRNAME
        | ${count}=    `Get Row Count`    wnd[0]/usr/cntlGRID1/shellcont/shell
        | Length Should Be    ${rows}    ${count}
        """
        grid = self._grid(table_id)
        total = grid.RowCount
        max_rows = as_optional_int(max_rows, "max_rows", hint=_COLUMNS_HINT)
        if max_rows is not None:
            total = min(total, max_rows)
        page_step = as_optional_int(page_step, "page_step")
        step = page_step if page_step else int(getattr(grid, "VisibleRowCount", 0) or 0)
        if step <= 0:
            step = total or 1
        original = getattr(grid, "FirstVisibleRow", 0)
        first = 0
        while first < total:
            grid.FirstVisibleRow = first      # déclenche le chargement de la fenêtre
            first += step
        try:
            grid.FirstVisibleRow = original
        except com_error:
            pass
        return self.read_grid(table_id, max_rows=max_rows, columns=columns)

    def read_grid(self, table_id: GuiElementIdInput, max_rows=None, columns: OptionalNameListInput = None):
        """Lit une grille ALV dans une liste de dicts ``[{column_title: value, ...}]``.

        Seules les lignes actuellement chargées sont lues ; SAP charge les grilles
        en différé, donc pour les grandes tables employez `Read Full Grid` (qui
        fait défiler) ou passez un plafond ``max_rows``. Le plafond est journalisé
        pour qu'une lecture tronquée ne soit jamais confondue avec une lecture complète.

        Un relevé creux ÉCHOUE au lieu de passer (depuis le 2026-10-22) : une
        ALV rend une ligne non chargée en cellules vides, donc quand le relevé
        porte des lignes entièrement vides, la première est amenée dans la
        fenêtre et relue ; si elle se remplit, l'échec nomme `Read Full Grid`.
        Une ligne restée vide après ce défilement est une vraie ligne vide, et
        le relevé passe. La position de défilement est restaurée.

        ``columns`` (liste d'ids TECHNIQUES, ``CARRID`` … ; une valeur seule,
        une chaîne à virgules ``CARRID,CONNID`` ou une liste-littérale
        ``"['CARRID', 'CONNID']"`` sont acceptées : via rf-mcp tout argument
        arrive en chaîne, et un id technique ne contient pas de virgule)
        restreint la lecture à ces colonnes et fait des ids techniques
        les clés des dicts : indépendant de la locale ET du profil d'affichage
        ALV de l'utilisateur (les titres affichés n'égalent les ids techniques
        que quand le profil montre les noms de champs), et beaucoup moins
        d'appels COM quand la grille est large. Colonne inconnue = échec
        listant les colonnes disponibles. Sans ``columns``, les clés restent
        les titres affichés (comportement historique), rendus uniques : un
        titre vide devient ``COL<n>`` et un titre répété est suffixé
        (``Capacity (2)``), la forme qu'accepte `Get Column Id By Title`.
        Une colonne n'est jamais perdue en silence : mesuré sur la grille de
        ``BCALV_GRID_DEMO``, trois colonnes « Capacity » se fondaient en une
        seule clé, et le relevé rendait 11 colonnes pour 13 affichées.

        Exemple :
        | `Reach Se16 Selection Screen`    SCARR
        | `Send Vkey`    8
        | ${rows}=    `Read Grid`    wnd[0]/usr/cntlGRID1/shellcont/shell    max_rows=3    columns=CARRID,CARRNAME
        | Length Should Be    ${rows}    3
        | Should Be Equal    ${rows}[0][CARRID]    AA
        """
        grid = self._grid(table_id)
        row_count = grid.RowCount
        max_rows = as_optional_int(max_rows, "max_rows", hint=_COLUMNS_HINT)
        if max_rows is not None and row_count > max_rows:
            logger.warn(
                "Grid '%s' has %s rows; reading only the first %s (max_rows)."
                % (table_id, row_count, max_rows)
            )
            row_count = max_rows
        wanted = as_name_list(columns, "columns")
        if wanted:
            available = [str(cid) for cid in grid.ColumnOrder]
            missing = [c for c in wanted if c not in available]
            if missing:
                self.take_screenshot()
                raise ValueError(
                    "Grid '%s' has no technical column(s) %s. Available: %s"
                    % (table_id, ", ".join(missing), ", ".join(available)))
            pairs = [(cid, cid) for cid in wanted]
        else:
            col_ids = list(grid.ColumnOrder)
            pairs = list(zip(col_ids, unique_titles(
                [grid.GetDisplayedColumnTitle(cid) for cid in col_ids]), strict=True))
        rows = []
        for row in range(row_count):
            rows.append({key: grid.GetCellValue(row, cid) for cid, key in pairs})
        self._refuse_unloaded_rows(table_id, grid, pairs, rows)
        return rows

    def _refuse_unloaded_rows(self, table_id, grid, pairs, rows):
        """Échoue si une ligne vide du relevé se remplit une fois affichée.

        Une ALV rend ses lignes non chargées en cellules VIDES au lieu de
        lever : le relevé a le bon nombre de lignes et ne contient rien
        (1639 lignes dont 137 remplies, RSPARAM, 2026-09-15). Une ligne
        réellement vide existe aussi ; on ne la confond pas avec une ligne
        non chargée : la première ligne vide est amenée dans la fenêtre puis
        relue, et seule une ligne qui se remplit prouve le chargement manquant.
        La position de défilement est restaurée dans tous les cas.
        """
        blank = [i for i, row in enumerate(rows)
                 if not any(str(value or "").strip() for value in row.values())]
        if not blank:
            return
        probe, original = blank[0], None
        try:
            original = grid.FirstVisibleRow
            grid.FirstVisibleRow = probe
            reread = [grid.GetCellValue(probe, cid) for cid, _ in pairs]
        except (AttributeError, com_error) as exc:
            logger.warn(
                "Grid '%s': %s of %s rows read are entirely blank and the first one "
                "could not be scrolled into view to tell an empty row from an "
                "unloaded one (%s). `Read Full Grid` scrolls before reading."
                % (table_id, len(blank), len(rows), exc))
            return
        finally:
            if original is not None:
                try:
                    grid.FirstVisibleRow = original
                except (AttributeError, com_error):
                    pass
        if any(str(value or "").strip() for value in reread):
            self.take_screenshot()
            raise GridNotLoadedError(
                "Grid '%s': %s of %s rows read are entirely blank, and row %s holds "
                "data once scrolled into view: the grid had not loaded those rows "
                "when they were read. Use `Read Full Grid`, which scrolls through "
                "the grid before reading, then `Count Blank Grid Rows` to check."
                % (table_id, len(blank), len(rows), probe))
        logger.info("Grid '%s': %s entirely blank row(s), still blank once scrolled "
                    "into view (empty rows, not unloaded ones)." % (table_id, len(blank)))

    def read_abap_list(self):
        """Lit la *liste ABAP classique* affichée (sortie SE38, SE16 sans ALV,
        protocoles…) : lignes de cellules texte ``[[cellule, ...], ...]``, de
        haut en bas, cellules de gauche à droite.

        Ces écrans n'ont AUCUN objet grille scriptable : l'écran n'est qu'une
        nuée de ``GuiLabel`` : la structure est reconstruite par géométrie
        (``sapfx_common.abap_list``, via le même parcours structuré que la
        perception). Complémentaire de `Read Grid` (ALV) : plus besoin de
        forcer `Use ALV Grid In Data Browser` pour une simple assertion de
        contenu.

        *Ce qui est mesuré (A4H, SAP GUI 8.00, 2026-09-07)* : la liste SE16
        STANDARD (`Use Standard List In Data Browser`, dynpro ``SAPMSSY0/120``)
        est rendue en ``GuiLabel`` et se lit ici SANS le mode accessibilité
        SAP GUI. Une sortie rendue dans un shell de sous-type connu (la
        ``GridView`` de RSPARAM, prise un temps pour une liste opaque) se lit
        par le keyword de son sous-type (`Read Grid`), et le cas « shell opaque
        sans aucun label », celui que le mode accessibilité (Options →
        Interaction Design → Accessibility) corrigerait, n'a pas été observé
        sur le poste de laboratoire. L'échec le signale explicitement (même
        diagnostic que `Get List Rendering Status` / `Abap List Should Be
        Readable`, à appeler en préflight pour échouer plus tôt). Lecture seule.

        Exemple :
        | `Use Standard List In Data Browser`
        | `Reach Se16 Selection Screen`    SCARR
        | `Send Vkey`    8
        | ${lines}=    `Read Abap List`
        | Should Be Equal    ${lines}[2][1]    CARRID
        | Should Be Equal    ${lines}[3][1]    AA
        | `Use ALV Grid In Data Browser`
        """
        rows = reconstruct_rows(self._screen_elements())
        if not rows:
            # Même diagnostic (et même message) que le préflight : une seule
            # source de vérité pour « pourquoi cette liste est illisible ».
            self.abap_list_should_be_readable()
            self.take_screenshot()
            raise AssertionError(
                "Aucune liste ABAP détectée sur l'écran actif : des labels sont "
                "présents mais aucun n'est positionné (géométrie indisponible).")
        return rows

    # -- helpers (méthodes internes) ------------------------------------------

    # Profondeur maximale explorée sous un conteneur avant d'abandonner.
    # Mesuré sur ABAP 2023 : la grille est à 2 niveaux sous le conteneur en
    # SE16, à 4 en SM50 (qui insère un panneau HTML et un second splitter).
    _MAX_CONTAINER_DEPTH = 6

    # Ce que lit un GuiShell d'un autre sous-type, pour un refus qui nomme le
    # bon keyword au lieu de laisser fuir une AttributeError COM.
    _SHELL_READERS = {
        "Tree": "un arbre : lire par Read Tree Nodes",
        "Calendar": "un calendrier : Pick Calendar Date",
        "AbapEditor": "un éditeur ABAP : hors API",
        "TextEdit": "un éditeur de texte : hors API",
        "HTMLViewer": "un HTMLViewer : hors API",
        "Picture": "une image : hors API",
    }

    @staticmethod
    def _is_grid_view(obj):
        """Vrai pour une ALV réelle : un ``GuiShell`` de sous-type ``GridView``.
        Sans sous-type exposé (doublure, conteneur), ``ColumnOrder`` décide,
        comme avant ; AVEC un sous-type, ``ColumnOrder`` ne suffit plus, un
        arbre à colonnes en portant une aussi (mesuré le 2026-09-08 sur l'IMG
        de SPRO : `Get Grid Column Ids` passait sur l'arbre en rendant
        ``['HierarchyHeader']``)."""
        subtype = shell_subtype(obj)
        if subtype:
            return subtype == "GridView"
        return hasattr(obj, "ColumnOrder")

    def _grid(self, table_id):
        self.element_should_be_present(table_id)
        grid = self.session.findById(table_id)
        if self._is_grid_view(grid):
            return grid
        subtype = shell_subtype(grid)
        if subtype in LEAF_SHELL_SUBTYPES:
            # Un shell FEUILLE d'un autre sous-type ne contient pas de grille :
            # refuser tout de suite en nommant ce que c'est et le keyword qui
            # le lit. Un Splitter, lui, est un conteneur : on descend.
            self.take_screenshot()
            raise ValueError(
                "Element '%s' est un GuiShell/%s, pas une grille ALV : c'est %s. "
                "Percevoir avec Get Screen Signature (colonne type GuiShell/<SubType>)."
                % (table_id, subtype,
                   self._SHELL_READERS.get(subtype, "un contrôle sans lecteur dédié")))
        # Le chemin visé ne porte pas la grille elle-même. Les releases
        # récentes enveloppent l'ALV dans un ou plusieurs GuiSplitterShell
        # (relevé live le 2026-08-23 sur ABAP 2023), et la profondeur varie
        # d'une transaction à l'autre : il n'existe donc pas de suffixe fixe
        # à concaténer au localisateur. On descend jusqu'au PREMIER GridView
        # réel, c'est-à-dire qu'on adresse l'identité du contrôle plutôt que
        # la mise en page de l'écran.
        found, found_id = self._grid_below(grid, table_id)
        if found is not None:
            # Jamais silencieux : la même règle que l'auto-réparation de
            # localisateurs. Un test qui passe grâce à une descente doit le
            # dire, sinon le localisateur périmé survit indéfiniment. Une fois
            # par grille : répété à chaque keyword (273 fois en 16 tests), il
            # noyait les autres avertissements.
            announced = self.__dict__.setdefault("_announced_grids", set())
            announce = logger.info if (table_id, found_id) in announced else logger.warn
            announced.add((table_id, found_id))
            announce(
                "Grid '%s' n'est pas la grille elle-même mais un conteneur : "
                "grille trouvée à '%s' et utilisée. Les releases récentes "
                "enveloppent l'ALV dans des GuiSplitterShell, à une profondeur "
                "qui varie selon la transaction. Mettre le localisateur à jour "
                "si ce système devient la cible principale." % (table_id, found_id))
            return found
        self.take_screenshot()
        raise ValueError(
            "L'élément '%s' n'est pas une grille ALV (GuiShell/GridView : le "
            "sous-type décide) et aucune grille n'a été trouvée en dessous "
            "(%d niveaux explorés). Vérifier le localisateur avec Get Screen "
            "Signature : l'écran rend-il bien une grille ?"
            % (table_id, self._MAX_CONTAINER_DEPTH))

    def _resolved_grid_id(self, table_id):
        """Identifiant de la grille RÉELLE derrière ``table_id``.

        Rend l'identifiant INCHANGÉ dans les deux cas où il ne faut pas
        intervenir : le chemin porte déjà la grille (cas du 1909 et de toutes
        les suites vertes), ou rien qui ressemble à une grille n'existe en
        dessous (un GuiTableControl, par exemple). La primitive produit
        alors son propre message d'erreur, qui reste le plus juste.
        """
        try:
            element = self.session.findById(table_id)
        except Exception:                                  # noqa: BLE001
            return table_id
        if self._is_grid_view(element) or shell_subtype(element) in LEAF_SHELL_SUBTYPES:
            return table_id
        found, found_id = self._grid_below(element, table_id)
        if found is None or not found_id or found_id == table_id:
            return table_id
        logger.warn(
            "Grid '%s' porte un conteneur : grille réelle '%s' utilisée."
            % (table_id, found_id))
        return found_id

    @staticmethod
    def _children_of(node):
        """Enfants d'un conteneur COM, ou liste vide. Tolérant par dessein :
        un objet sans ``Children``, un accesseur absent ou un appel qui lève
        ne doivent pas faire échouer une simple exploration."""
        children = getattr(node, "Children", None)
        if children is None:
            return []
        try:
            count = int(children.Count)
        except Exception:                                  # noqa: BLE001
            return []
        items = []
        for index in range(count):
            for accessor in ("ElementAt", "Item"):
                method = getattr(children, accessor, None)
                if method is None:
                    continue
                try:
                    child = method(index)
                except Exception:                          # noqa: BLE001
                    continue
                if child is not None:
                    items.append(child)
                break
        return items

    def _grid_below(self, node, base_id):
        """Premier descendant portant ``ColumnOrder``, en parcours en largeur
        borné. Retourne ``(grille, identifiant)`` ou ``(None, None)``."""
        queue = [(node, 0)]
        while queue:
            current, depth = queue.pop(0)
            if depth >= self._MAX_CONTAINER_DEPTH:
                continue
            for child in self._children_of(current):
                if self._is_grid_view(child):
                    return child, str(getattr(child, "Id", "") or base_id)
                queue.append((child, depth + 1))
        return None, None
