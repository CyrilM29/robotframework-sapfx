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
from sapfx_common.com_safety import shell_subtype
from sapfx_common.object_tree import LEAF_SHELL_SUBTYPES
from sapfx_common.robot_args import OptionalNameListInput, as_name_list, as_optional_int
from sapfx_common.table_control import unique_titles

from ._grid_rows import GridNotLoadedError, load_rows, on_screen

# Le remède joint à l'erreur de conversion de `max_rows` : l'incident vécu est
# une liste de colonnes passée en POSITION (donc dans le trou de max_rows).
_COLUMNS_HINT = "Une liste de colonnes se passe par columns=."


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
        """Donne les identifiants techniques des colonnes d'une grille ALV, dans l'ordre d'affichage.

        Beaucoup de keywords de grille demandent une colonne par son identifiant technique,
        ``CARRID`` par exemple, que l'écran ne montre pas : il affiche un titre, traduit dans la
        langue de connexion. Voir `Lire une grille ou un arbre`. Pour avoir les deux côte à côte,
        prendre `Get Grid Column Titles`.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).

        Rend une liste de textes. Échoue quand l'élément n'est pas une grille ALV, en disant ce
        qu'il est. Un table control n'a pas d'identifiants de ce genre : `Read Table Control` le lit
        par ses titres.

        Exemple :
        | ${ids}=    `Get Grid Column Ids`    wnd[0]/usr/cntlGRID1/shellcont/shell
        | List Should Contain Value    ${ids}    CARRID
        """
        grid = self._grid(table_id)
        return [col for col in grid.ColumnOrder]

    def count_blank_grid_rows(self, rows, columns: OptionalNameListInput = None):
        """Compte les lignes entièrement vides d'un relevé de grille ALV.

        SAP GUI ne charge les lignes d'une longue grille qu'au fil du défilement, et une ligne pas
        encore chargée se lit vide, sans erreur. Le nombre de lignes d'un relevé ne prouve donc pas
        qu'il est complet. À appeler après `Read Full Grid`, avant de comparer le relevé ou de
        l'écrire dans un fichier : 0 est le résultat attendu.

        Arguments :
        - ``rows`` : la liste rendue par `Read Full Grid` ou `Read Grid`. Le keyword travaille sur
          cette liste et ne relit pas l'écran.
        - ``columns`` : les colonnes à regarder, sous le nom qu'elles portent dans le relevé. Par
          défaut, toutes. Utile quand une colonne est toujours remplie, un numéro de ligne par
          exemple, et cacherait une ligne vide.

        Rend un nombre. Échoue quand une colonne demandée n'existe dans aucune ligne, ou quand
        ``rows`` n'est pas une liste de lignes.

        Exemple :
        | @{columns}=    Create List    CARRID    CARRNAME
        | ${rows}=    `Read Full Grid`    wnd[0]/usr/cntlGRID1/shellcont/shell    columns=${columns}
        | ${blank}=    `Count Blank Grid Rows`    ${rows}    ${columns}
        | Should Be Equal As Integers    ${blank}    0
        """
        return blank_rows(rows, as_name_list(columns, "columns") or None)

    def get_grid_column_titles(self, table_id: GuiElementIdInput):
        """Donne le titre affiché de chaque colonne d'une grille ALV, avec son identifiant technique.

        Sert à passer de ce qu'on lit à l'écran à ce qu'attendent les keywords de grille, ou à
        comprendre pourquoi une colonne reste introuvable.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).

        Rend un dictionnaire ``{identifiant technique: titre}``, dans l'ordre d'affichage. Les
        titres sont ceux de la langue de connexion. Un titre peut être vide, et plusieurs colonnes
        peuvent porter le même : c'est l'identifiant technique qui les départage.

        Échoue quand l'élément n'est pas une grille ALV. Pour chercher une seule colonne, `Get
        Column Id By Title`.

        Exemple :
        | ${titles}=    `Get Grid Column Titles`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell
        | Should Be Equal    ${titles}[PRICE]    Airfare
        | Should Be Equal    ${titles}[SEATSMAX_B]    Capacity
        """
        grid = self._grid(table_id)
        return {str(cid): grid.GetDisplayedColumnTitle(cid)
                for cid in grid.ColumnOrder}

    def get_column_id_by_title(self, table_id: GuiElementIdInput, title):
        """Trouve l'identifiant technique d'une colonne de grille ALV à partir du titre affiché.

        Beaucoup de keywords de grille, `Get Cell Value` ou `Set Grid Filter` par exemple, demandent
        l'identifiant technique, que l'écran ne montre pas. Le titre change avec la langue de
        connexion : dans un test joué en plusieurs langues, écrire directement l'identifiant.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``title`` : le titre lu en tête de colonne. Les majuscules et les espaces du début et de
          la fin ne comptent pas.

        Rend l'identifiant technique, ``CARRID`` par exemple.

        Échoue quand aucune colonne ne porte ce titre, en listant ceux de la grille. Échoue aussi
        quand plusieurs colonnes le portent : le message donne leurs identifiants, à passer tels
        quels aux autres keywords.

        Exemple :
        | ${column}=    `Get Column Id By Title`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    Airfare
        | Should Be Equal    ${column}    PRICE
        | ${column}=    `Get Column Id By Title`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    Capacity (2)
        | Should Be Equal    ${column}    SEATSMAX_B
        """
        # la grille de ``BCALV_GRID_DEMO`` porte trois colonnes « Capacity » ; prendre la première
        # en silence lirait la mauvaise.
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
        """Lit une cellule de grille ALV en désignant la colonne par son titre affiché.

        La même lecture que `Get Cell Value`, qui demande l'identifiant technique de la colonne.
        Pour retrouver aussi la ligne par son contenu, prendre `Get Cell Value By Row Content`. Dans
        un table control, `Get Table Control Cell` ; dans une liste ABAP classique, `Read Abap List
        Rows`.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``row_num`` : la ligne, comptée à partir de 0.
        - ``title`` : le titre lu en tête de colonne, dans la langue de connexion. Les majuscules ne
          comptent pas.

        Rend le texte affiché dans la cellule. Échoue quand la ligne n'existe pas, ou quand le titre
        est absent de la grille ou porté par plusieurs colonnes. Pour lire toute une longue grille,
        `Read Full Grid` est plus rapide que cellule par cellule.

        Exemple :
        | ${fare}=    `Get Cell Value By Column Title`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    0    Airfare
        | ${same}=    `Get Cell Value`    wnd[0]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    0    PRICE
        | Should Be Equal    ${fare}    ${same}
        """
        col_id = self.get_column_id_by_title(table_id, title)
        return self.get_cell_value(table_id, row_num, col_id)

    def set_cell_value_by_column_title(self, table_id: GuiElementIdInput, row_num: int, title, text):
        """Écrit dans une cellule de grille ALV en désignant la colonne par son titre affiché.

        La même écriture que `Set Cell Value`, qui demande l'identifiant technique de la colonne. La
        grille doit être en mode modification. Pour un table control, le tableau des écrans de
        saisie classiques, prendre `Set Table Control Cell`.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``row_num`` : la ligne, comptée à partir de 0.
        - ``title`` : le titre lu en tête de colonne, dans la langue de connexion. Les majuscules ne
          comptent pas.
        - ``text`` : la valeur, écrite comme l'utilisateur la taperait, avec son format de date et
          de nombre (`Get User Formats` le donne).

        La cellule est relue. Rien n'est validé ni enregistré : envoyer Entrée par `Send Vkey`, puis
        enregistrer. Échoue quand la cellule est protégée, ou quand le titre est absent ou porté par
        plusieurs colonnes.

        Exemple :
        | `Set Cell Value By Column Title`    wnd[1]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    0    Airfare    999.00
        | ${price}=    `Get Cell Value`    wnd[1]/usr/cntlBCALV_GRID_DEMO_0100_CONT1/shellcont/shell    0    PRICE
        | Should Be Equal    ${price}    999.00
        """
        col_id = self.get_column_id_by_title(table_id, title)
        self.set_cell_value(table_id, row_num, col_id, text)

    def find_row_by_column_value(self, table_id: GuiElementIdInput, title, value, ignore_case: bool = False):
        """Cherche dans une grille ALV la première ligne dont une colonne porte une valeur.

        Un numéro de ligne change dès qu'on trie, qu'on filtre ou que les données bougent ; la
        chercher par son contenu est plus sûr. Pour lire une cellule de cette ligne, `Get Cell Value
        By Row Content` fait les deux d'un coup ; pour la sélectionner, `Select Row By Column
        Value`. Dans un table control, `Find Table Control Row`.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``title`` : le titre affiché en tête de colonne. SE16 peut être réglée pour afficher le
          nom des champs : le titre est alors ce nom, ``CARRID`` par exemple.
        - ``value`` : la valeur entière, écrite comme la grille l'affiche. Un nombre se compare comme
          son texte.
        - ``ignore_case`` : ``True`` ne tient pas compte des majuscules. Par défaut, elles comptent.

        Rend le numéro de la ligne, compté à partir de 0, ou -1 quand aucune ne correspond. Contrôler
        ce -1 avant de réutiliser le numéro : les keywords de cellule le refusent.

        SAP GUI ne charge les lignes d'une longue grille qu'en défilant. La recherche les fait
        charger avant de conclure, puis remet la grille où elle était. Elle échoue quand la grille
        refuse de défiler, au lieu de rendre une absence non prouvée.

        Exemple :
        | ${row}=    `Find Row By Column Value`    wnd[0]/usr/cntlGRID1/shellcont/shell    CARRID    LH
        | Should Be True    ${row} >= 0
        | ${absent}=    `Find Row By Column Value`    wnd[0]/usr/cntlGRID1/shellcont/shell    CARRID    ZZ
        | Should Be Equal As Integers    ${absent}    -1
        """
        grid = self._grid(table_id)
        col_id = self.get_column_id_by_title(table_id, title)

        def cell(row: int) -> str:
            text = str(grid.GetCellValue(row, col_id) or "")
            return text.lower() if ignore_case else text

        wanted = str(value).lower() if ignore_case else str(value)
        found, blank = -1, []
        for row in range(int(grid.RowCount)):
            text = cell(row)
            if not text.strip() and not on_screen(grid, row):
                blank.append(row)
            elif text == wanted:
                found = row
                break
        if not blank:
            return found
        # Vide hors de l'écran : peut-être pas chargée, donc relue une fois affichée.
        load_rows(grid, table_id, blank[0], blank[-1])
        return next((row for row in blank if cell(row) == wanted), found)

    def select_row_by_column_value(self, table_id: GuiElementIdInput, title, value, ignore_case: bool = False):
        """Sélectionne dans une grille ALV la première ligne dont une colonne porte une valeur.

        Réunit `Find Row By Column Value` et `Select Table Row`. C'est souvent le geste à faire
        avant un bouton qui agit sur la ligne choisie, « Supprimer » ou « Détail » par exemple. Pour
        sélectionner plusieurs lignes, prendre `Select Grid Rows`.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``title`` : le titre affiché en tête de colonne, dans la langue de connexion.
        - ``value`` : la valeur entière, écrite comme la grille l'affiche.
        - ``ignore_case`` : ``True`` ne tient pas compte des majuscules. Par défaut, elles comptent.

        Rend le numéro de la ligne, compté à partir de 0. Échoue quand aucune ligne ne porte la
        valeur, y compris parmi celles que l'écran ne montre pas, ou quand la grille n'accepte pas
        la sélection.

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
        """Lit une cellule de grille ALV sur la ligne reconnue par la valeur d'une autre colonne.

        Par exemple, la devise de la compagnie ``LH`` : on dit quelle colonne reconnaît la ligne,
        avec quelle valeur, et quelle colonne lire. La lecture reste juste après un tri ou un
        filtre, là où un numéro de ligne changerait.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``anchor_title`` : le titre de la colonne qui reconnaît la ligne.
        - ``anchor_value`` : la valeur cherchée dans cette colonne, écrite comme la grille
          l'affiche.
        - ``target_title`` : le titre de la colonne à lire.
        - ``ignore_case`` : ``True`` ne tient pas compte des majuscules dans la valeur cherchée. Par
          défaut, elles comptent.

        Rend le texte affiché dans la cellule. Quand plusieurs lignes portent la valeur, la première
        est lue : choisir une colonne qui ne se répète pas.

        Échoue quand aucune ligne ne porte la valeur, y compris parmi celles que l'écran ne montre
        pas, ou quand un titre est absent ou porté par plusieurs colonnes.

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
        """Lit une grille ALV en entier, en la faisant défiler pour charger toutes ses lignes.

        SAP GUI ne charge les lignes d'une longue grille qu'au moment de les afficher ; lues trop
        tôt, elles sont vides. À prendre dès que la grille dépasse l'écran, alors que `Read Grid`
        convient à une grille courte. `Count Blank Grid Rows` vérifie ensuite que rien n'est resté
        vide. Pour un table control, `Read Table Control`, qui défile de lui-même.

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``page_step`` : le nombre de lignes par défilement. Par défaut, la hauteur visible de la
          grille. Une valeur plus grande peut laisser des lignes vides.
        - ``max_rows`` : le nombre de lignes à lire au plus. Sans lui, toutes. Une lecture coupée
          laisse un avertissement dans le journal.
        - ``columns`` : les colonnes voulues, par leur identifiant technique : une liste, ou
          ``CARRID,CARRNAME``. Sans lui, toutes.

        Rend une liste de dictionnaires, un par ligne, comme `Read Grid`. La grille revient ensuite
        à la ligne où elle était. Échoue quand l'élément n'est pas une grille ALV, ou quand une
        colonne demandée n'existe pas.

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
        load_rows(grid, table_id, 0, total - 1, page_step)
        return self.read_grid(table_id, max_rows=max_rows, columns=columns)

    def read_grid(self, table_id: GuiElementIdInput, max_rows=None, columns: OptionalNameListInput = None):
        """Lit les lignes d'une grille ALV en une liste de dictionnaires, un par ligne.

        Convient à une grille qui tient à l'écran. Au-delà, prendre `Read Full Grid`, qui charge les
        lignes en défilant. Une grille ALV n'est ni un table control (`Read Table Control`), ni une
        liste ABAP classique (`Read Abap List Rows`).

        Arguments :
        - ``table_id`` : l'identifiant de la grille (voir `Trouver l'identifiant d'un élément`).
        - ``max_rows`` : le nombre de lignes à lire au plus. Sans lui, toutes. Une lecture coupée
          laisse un avertissement dans le journal.
        - ``columns`` : les colonnes voulues, par leur identifiant technique : une liste, ou
          ``CARRID,CARRNAME``. L'écrire toujours avec son nom, ``columns=``, parce que la deuxième
          place est celle de ``max_rows``. Sans lui, toutes.

        Rend une liste de dictionnaires. Les clés sont les identifiants techniques quand ``columns``
        est donné, sinon les titres affichés, qui changent avec la langue et la variante d'affichage
        de l'utilisateur. Un titre répété prend un numéro, ``Capacity (2)``, et une colonne sans
        titre devient ``COL3``, d'après sa place comptée à partir de 1.

        Échoue quand des lignes se lisent vides puis se remplissent une fois affichées : la grille
        n'était pas chargée, et le message renvoie à `Read Full Grid`. Échoue aussi quand une
        colonne demandée n'existe pas, en listant celles de la grille.

        Exemple :
        | `Reach Se16 Selection Screen`    SCARR
        | `Send Vkey`    8
        | ${rows}=    `Read Grid`    wnd[0]/usr/cntlGRID1/shellcont/shell    max_rows=3    columns=CARRID,CARRNAME
        | Length Should Be    ${rows}    3
        | Should Be Equal    ${rows}[0][CARRID]    AA
        """
        # sans titres rendus uniques, les trois colonnes « Capacity » de ``BCALV_GRID_DEMO`` se
        # fondaient en une clé, et le relevé rendait 11 colonnes pour 13 affichées.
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
            self._announce_wrapped_grid(table_id, found_id)
            return found
        self.take_screenshot()
        raise ValueError(
            "L'élément '%s' n'est pas une grille ALV (GuiShell/GridView : le "
            "sous-type décide) et aucune grille n'a été trouvée en dessous "
            "(%d niveaux explorés). Vérifier le localisateur avec Get Screen "
            "Signature : l'écran rend-il bien une grille ?"
            % (table_id, self._MAX_CONTAINER_DEPTH))

    def _announce_wrapped_grid(self, table_id, found_id):
        """Dit UNE fois par grille qu'elle a été trouvée sous un conteneur.

        Jamais silencieux : la même règle que l'auto-réparation de
        localisateurs. Un test qui passe grâce à une descente doit le dire,
        sinon le localisateur périmé survit indéfiniment. Répété à chaque
        keyword (273 fois en 16 tests), il noyait les autres avertissements.
        """
        announced = self.__dict__.setdefault("_announced_grids", set())
        announce = logger.info if (table_id, found_id) in announced else logger.warn
        announced.add((table_id, found_id))
        announce(
            "Grid '%s' n'est pas la grille elle-même mais un conteneur : "
            "grille trouvée à '%s' et utilisée. Les releases récentes "
            "enveloppent l'ALV dans des GuiSplitterShell, à une profondeur "
            "qui varie selon la transaction. Mettre le localisateur à jour "
            "si ce système devient la cible principale." % (table_id, found_id))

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
        self._announce_wrapped_grid(table_id, found_id)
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
