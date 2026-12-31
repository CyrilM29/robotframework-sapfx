"""Mixin des *listes ABAP classiques* : les lire en entier, alignées sur leur
en-tête, et agir sur la ligne d'un contenu donné.

Né de la fiche scénario 9 (A4H, 2026-10-01), sur les listes de SM37 (jobs),
SP01 (spools) et l'aperçu des étapes de SM36. `Read Abap List` reconstruit
les lignes par la géométrie et jette les cellules vides : une ligne à trou y
décale toutes ses valeurs d'une colonne, et la ligne « liste vide » d'une
liste sans donnée sort comme une donnée, donc compter ses lignes ne prouve
rien. Ces listes portent pourtant leur structure dans leurs identifiants
(``lbl[<colonne>,<ligne>]``, case ``chk[1,<ligne>]`` sur chaque ligne de
données). `Read Abap List Rows` s'en sert ; `Select Abap List Row` coche la
case de la ligne voulue (le préalable de « Job > Delete » dans SM37 et de
« Display contents » dans SP01) et relit son état.

`Read Abap List` garde sa forme (compatibilité). SAP GUI n'expose que la page
affichée : tous ces keywords font défiler la liste et rendent les numéros de
ligne de la LISTE, pas de l'écran. Logique pure dans ``sapfx_common.abap_list``
(lignes, en-tête) et ``sapfx_common.abap_list_pages`` (pages recollées).
"""
from typing import TYPE_CHECKING, Any

from pythoncom import com_error
from robot.api import logger

from sapfx_common.abap_list import (aligned_rows, attach_icons, find_list_cell,
                                    list_cells, list_summary, matching_rows, reconstruct_rows)
from sapfx_common.abap_list_pages import ListPages, list_area, row_contents, shifted_id

# Chaque page coûte un aller-retour avec SAP : au-delà, la lecture prend des minutes.
_MAX_LIST_ROWS = 5000


def _without_message(elements):
    """L'écran sans sa barre de statut : un message n'est pas un écran qui s'ouvre."""
    return [(item.id, item.text) for item in elements if "/sbar" not in item.id]


class AbapListKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Suppose ``self.session`` connectée."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        def _screen_elements(self, *args: Any, **kwargs: Any) -> Any: ...
        def abap_list_should_be_readable(self) -> Any: ...
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...
        def wait_until_busy_done(self, *args: Any, **kwargs: Any) -> Any: ...
        session: Any

    # -- la liste et ses pages --------------------------------------------------

    def _list_scrollbar(self, area):
        """``(position, maximum, lignes par page)`` de l'ascenseur de la liste."""
        try:
            bar = self.session.findById(area).verticalScrollbar
            return int(bar.Position), int(bar.Maximum), int(bar.PageSize)
        except (AttributeError, com_error, TypeError, ValueError) as exc:
            raise AssertionError(
                "L'ascenseur de la liste (%s) ne se lit pas (%s) : la liste pourrait continuer "
                "sous l'écran, elle n'est donc pas rendue. Attendre la fin de l'affichage par "
                "Wait Until Busy Done, puis relire." % (area, exc)) from exc

    def _scroll_list(self, area, position):
        """Fait défiler la liste ; rend la position où elle se trouve vraiment."""
        try:
            self.session.findById(area).verticalScrollbar.Position = position
        except (AttributeError, com_error) as exc:
            raise AssertionError("La liste (%s) refuse de défiler jusqu'à la ligne %d : %s."
                                 % (area, position, exc)) from exc
        self.wait_until_busy_done()
        return self._list_scrollbar(area)[0]

    def _read_list_pages(self, first_page_only=False):
        """La liste affichée, toutes pages recollées, l'ascenseur remis où il était. Une liste
        d'une seule page, ou un écran sans liste, est lu une fois et rendu tel quel."""
        elements = self._screen_elements()
        area = list_area(elements)
        start, maximum, page_size = self._list_scrollbar(area) if area else (0, 0, 1)
        if maximum + page_size > _MAX_LIST_ROWS and not first_page_only:
            raise AssertionError(
                "La liste compte environ %d lignes, plus que les %d que la bibliothèque lit en la "
                "faisant défiler : restreindre la sélection du rapport."
                % (maximum + page_size, _MAX_LIST_ROWS))
        pages, position = ListPages(area, page_size), start
        try:
            if start:
                position = self._scroll_list(area, 0)
                elements = self._screen_elements()
            while True:
                following = pages.add(position, elements)
                if first_page_only or following > position >= maximum:
                    return pages
                reached = self._scroll_list(area, min(following, maximum))
                if reached == position:
                    raise AssertionError(
                        "La liste ne défile pas au-delà de la ligne %d alors que l'ascenseur en "
                        "annonce d'autres : elle n'est pas rendue tronquée." % position)
                position = reached
                maximum = self._list_scrollbar(area)[1]     # change d'une page à l'autre
                elements = self._screen_elements()
        except ValueError as exc:
            raise AssertionError("La liste n'a pas pu être lue en entier : %s. Soit elle a changé "
                                 "pendant la lecture (la relire une fois l'affichage terminé), soit "
                                 "ses pages ne se distinguent pas." % exc) from exc
        finally:
            if area and position != start:
                self._scroll_list(area, start)

    def _show_list_row(self, pages, number):
        """Met à l'écran la ligne ``number`` de la liste ; rend ce qu'il faut ôter à ce numéro pour
        avoir la ligne d'écran. La ligne est relue quand la liste a défilé : agir sur sa voisine ne
        se verrait pas."""
        if len(pages.pages) == 1:
            return 0
        position = self._list_scrollbar(pages.area)[0]
        target, offset = pages.show(number, position)
        if target != position:
            self._scroll_list(pages.area, target)
            shown = row_contents(self._screen_elements()).get(number - offset, ())
            if shown != pages.rows.get(number, ()):
                raise AssertionError(
                    "La ligne %d de la liste n'est pas revenue à l'écran après défilement (lu %r) : "
                    "la liste a changé, la relire." % (number, shown))
        return offset

    def read_abap_list(self):
        """Lit une liste ABAP classique en entier, ligne par ligne.

        Une liste ABAP classique est la sortie texte d'un rapport : des textes disposés en colonnes,
        sans grille derrière. SM37 et SP01 en affichent. Pour une grille ALV, prendre `Read Grid`.

        Rend une liste de lignes, chacune étant la liste de ses textes, de gauche à droite. Les
        cellules vides sont absentes, si bien que la deuxième valeur d'une ligne n'est pas toujours
        celle de la deuxième colonne. Pour lire par colonne, prendre `Read Abap List Rows`, qui
        range chaque valeur sous son titre.

        Le keyword fait défiler une longue liste pour la lire toute, puis la remet où elle était.
        Un rapport à sauts de page répète son en-tête à chaque page : ces lignes sont rendues aussi.
        Tout écran SAP porte des textes, et ceux d'un écran ordinaire seraient rendus comme une
        liste : vérifier d'abord où l'on est, avec `Current Screen Should Be` par exemple.

        Échoue quand l'écran ne porte aucun texte lisible (`Abap List Should Be Readable` le vérifie
        d'avance et dit quoi faire), et au-delà de 5000 lignes : restreindre alors la sélection du
        rapport.

        Exemple :
        | `Use Standard List In Data Browser`
        | `Reach Se16 Selection Screen`    SCARR
        | `Send Vkey`    8
        | ${lines}=    `Read Abap List`
        | Should Be Equal    ${lines}[2][1]    CARRID
        | Should Be Equal    ${lines}[3][1]    AA
        | `Use ALV Grid In Data Browser`
        """
        # la liste SE16 standard (dynpro ``SAPMSSY0/120``) se lit sans le mode accessibilité de SAP
        # GUI. Le cas d'un shell opaque sans aucun label, que ce mode corrigerait, n'a jamais été
        # observé.
        # page par page : la géométrie ne vaut qu'entre des textes affichés ensemble.
        rows = [row for page in self._read_list_pages().pages for row in reconstruct_rows(page)]
        if not rows:
            # Même diagnostic (et même message) que le préflight : une seule
            # source de vérité pour « pourquoi cette liste est illisible ».
            self.abap_list_should_be_readable()
            self.take_screenshot()
            raise AssertionError(
                "Aucune liste ABAP détectée sur l'écran actif : des labels sont "
                "présents mais aucun n'est positionné (géométrie indisponible).")
        return rows

    def read_abap_list_rows(self, header="auto", rows="auto", icons: bool = False):
        """Lit une liste ABAP classique en rangeant chaque valeur sous le titre de sa colonne.

        Une liste ABAP classique est la sortie texte d'un rapport : des textes disposés en colonnes,
        sans grille derrière. SM37 et SP01 en affichent. Pour une grille ALV, prendre `Read Grid`.
        `Abap List Should Be Readable` vérifie d'avance que la liste se lit.

        Arguments :
        - ``header`` : la ligne des titres. Par défaut, le keyword la reconnaît. S'il se trompe,
          donner le texte exact d'un titre, ou son numéro de ligne SAP, le second nombre de
          ``lbl[4,13]`` quand la liste est en haut.
        - ``rows`` : ``auto`` rend les lignes à case à cocher si la liste en a, sinon toutes celles
          sous les titres, sans les messages ni les titres répétés à chaque page. ``selectable`` ne garde que les lignes à case, ``all``
          rend tout.
        - ``icons`` : ``True`` lit aussi les icônes, ce qui est plus lent. Par défaut, elles sont
          ignorées, et une cellule qui n'affiche qu'une icône se lit vide.

        Rend une liste de dictionnaires ``{titre: valeur}``, avec un texte vide pour une cellule
        absente. S'y ajoutent ``_row`` (le numéro de ligne dans la liste), ``_selectable`` (la ligne
        a une case), ``_checkbox`` (l'identifiant de cette case) et, sur demande, ``_icons``
        (``{titre: nom d'icône}``). Une liste sans donnée rend une liste vide. Les titres suivent la
        langue de connexion.

        Le keyword fait défiler une longue liste pour la lire toute, puis la remet où elle était.
        Au-delà du premier écran, ``_checkbox`` ne désigne plus rien d'affiché : cocher par `Select
        Abap List Row`.

        Échoue quand aucune ligne de titres n'est reconnue (donner alors ``header``), et au-delà de
        5000 lignes : restreindre la sélection du rapport.

        Exemple :
        | ${rows}=    `Read Abap List Rows`
        | Should Be Equal    ${rows}[0][CARRID]    AA
        | Should Be True    ${rows}[0][_selectable]
        | `Run Transaction`    SMICM
        | `Click Application Toolbar Button`    B_INTF
        | ${services}=    `Read Abap List Rows`    icons=True
        | Should Be Equal    ${services}[1][_icons][Actv]    S_OKAY
        """
        # avec ``icons=True``, un appel COM par cellule vide des lignes rendues, toutes colonnes
        # confondues : c'est pourquoi l'option est éteinte par défaut.
        pages = self._read_list_pages()
        elements = pages.elements
        result = aligned_rows(elements, header=header, rows=rows)
        for skipped in result["ignored"]:
            logger.info("Ligne %s de la liste ignorée (une cellule sur "
                        "plusieurs colonnes : message, pas une donnée) : %r"
                        % (skipped["_row"], skipped["text"]))
        if str(icons).strip().lower() not in ("true", "yes", "1"):
            return result["rows"]
        wanted_rows = {int(row["_row"]) for row in result["rows"]}
        return attach_icons(result, self._read_list_icons(
            pages, [cell for cell in list_cells(elements)
                    if cell.kind == "lbl" and not cell.text and cell.row in wanted_rows]))

    def _read_list_icons(self, pages, cells):
        """``{identifiant: icône}`` des cellules qui en portent une, chacune lue sur la page qui
        l'affiche."""
        if len(pages.pages) == 1:
            return self._read_displayed_icons(pages, cells)
        start = self._list_scrollbar(pages.area)[0]
        try:
            return self._read_displayed_icons(pages, cells)
        finally:
            self._scroll_list(pages.area, start)

    def _read_displayed_icons(self, pages, cells):
        found = {}
        unreadable = []
        shown_row, offset = None, 0
        for cell in cells:
            if cell.row != shown_row:
                shown_row, offset = cell.row, self._show_list_row(pages, cell.row)
            try:
                # la PROPRIÉTÉ est lue dans le try, jamais par un getattr à
                # défaut : un proxy sur un thread étranger lève AttributeError
                # sur IconName, et ce défaut se lirait « aucune icône »
                icon = str(self.session.findById(shifted_id(cell.id, -offset)).IconName or "")
            except (AttributeError, com_error) as exc:
                # une icône illisible n'est jamais « aucune icône » : l'absence
                # d'icône PORTE une valeur (« Actv » vide = service inactif)
                unreadable.append("%s (%s)" % (cell.id, exc))
                continue
            if icon:
                found[cell.id] = icon
        if unreadable:
            raise AssertionError(
                "Read Abap List Rows icons=True : %d cellule(s) dont l'icône n'a pas pu être "
                "lue, donc impossible à distinguer d'une cellule sans icône : %s"
                % (len(unreadable), ", ".join(unreadable[:10])))
        return found

    def read_abap_list_summary(self):
        """Lit les compteurs encadrés en tête d'une liste ABAP classique.

        Une liste ABAP classique est la sortie texte d'un rapport, sans grille. Les moniteurs de
        files SM58, SMQ1 et SMQ2 y placent un cadre qui dit combien d'entrées ils ont trouvées.
        C'est ce nombre qu'il faut lire, plutôt que de compter les lignes affichées : SM58, par
        exemple, n'écrit ses données qu'une ligne sur deux. Pour les lignes elles-mêmes, `Read Abap
        List Rows`.

        Rend une liste de dictionnaires, un par ligne du cadre : ``row`` (le numéro de ligne),
        ``label`` (le libellé) et ``value`` (la valeur, en texte ; ``Convert To Integer`` avant de
        calculer). Une ligne de titre a une valeur vide.

        Une liste sans cadre rend une liste vide, sans échouer. C'est le cas de SM58 quand sa
        sélection ne trouve rien. Les libellés suivent la langue de connexion.

        Exemple :
        | `Run Transaction`    SMQ1
        | `Send Vkey`    F8
        | ${summary}=    `Read Abap List Summary`
        | Length Should Be    ${summary}    3
        """
        return list_summary(self._read_list_pages(first_page_only=True).elements)

    def double_click_abap_list_cell(self, text, column=None, header="auto"):
        """Double-clique une cellule d'une liste ABAP classique, désignée par son texte.

        Une liste ABAP classique est la sortie texte d'un rapport, sans grille. Le double-clic y
        ouvre le détail d'une ligne ou le niveau suivant : dans SMQ2, la file, puis ses unités. Pour
        une grille ALV, prendre `Double Click Grid Cell` ; pour cocher une ligne, `Select Abap List
        Row`.

        Arguments :
        - ``text`` : le texte entier de la cellule, majuscules comprises. Les espaces du début et de
          la fin ne comptent pas.
        - ``column`` : le titre de la colonne où chercher, écrit comme à l'écran, majuscules
          comprises. Par défaut, toutes ; à donner quand le texte se répète.
        - ``header`` : la ligne des titres, comme dans `Read Abap List Rows`. La recherche porte sur
          les lignes placées dessous.

        Toute la liste est cherchée, et elle défile au besoin jusqu'à la cellule. Rend l'identifiant
        de celle-ci à l'écran. Le keyword attend la réponse de SAP, puis vérifie que l'écran a
        changé. `Send Vkey` avec ``F3`` revient à la liste.

        Échoue quand aucune cellule ne porte ce texte, quand plusieurs le portent, ou quand rien ne
        s'est ouvert.

        Exemple :
        | ${cell}=    `Double Click Abap List Cell`    LH    column=CARRID
        | `Send Vkey`    F3
        """
        pages = self._read_list_pages()
        try:
            cell = find_list_cell(pages.elements, text, column=column, header=header)
        except ValueError as exc:
            raise AssertionError(str(exc)) from exc
        cell_id = shifted_id(cell.id, -self._show_list_row(pages, cell.row))
        displayed = pages.elements if len(pages.pages) == 1 else self._screen_elements()
        before = _without_message(displayed)
        try:
            self.session.findById(cell_id).setFocus()
            # F2 à la fenêtre qui porte la liste : une liste en fenêtre modale n'est pas wnd[0]
            self.session.findById(cell_id.split("/")[0]).sendVKey(2)
        except (AttributeError, com_error) as exc:
            raise AssertionError("Double-clic impossible sur %s : %s" % (cell_id, exc)) from exc
        self.wait_until_busy_done()
        shown = self._screen_elements()
        if _without_message(shown) == before:
            message = next((item.text.strip() for item in shown if item.type == "GuiStatusbar"), "")
            raise AssertionError(
                "Le double-clic sur %s (%r) n'a rien ouvert : l'écran est inchangé.%s"
                % (cell_id, text, " Message de SAP : %s" % message if message else ""))
        return cell_id

    def select_abap_list_row(self, text, column=None, header="auto"):
        """Coche la case d'une ligne de liste ABAP classique, désignée par le texte d'une cellule.

        Une liste ABAP classique est la sortie texte d'un rapport, sans grille. Dans SM37 ou SP01,
        les actions du menu portent sur les lignes cochées : cocher d'abord, agir ensuite. Pour une
        grille ALV, prendre `Select Grid Rows`.

        Arguments :
        - ``text`` : le texte entier d'une cellule de la ligne, majuscules comprises.
        - ``column`` : le titre de la colonne où chercher, écrit comme à l'écran, majuscules
          comprises. Par défaut, toutes ; à donner quand le texte se répète.
        - ``header`` : la ligne des titres, comme dans `Read Abap List Rows`.

        Toute la liste est cherchée, et elle défile au besoin jusqu'à la ligne. Rend la ligne
        cochée, sous la forme que donne `Read Abap List Rows` : ``${row}[_row]`` ou la valeur sous
        un titre. La case est relue. Les lignes déjà cochées le restent, et l'action suivante
        porterait aussi sur elles : partir d'une liste où rien n'est coché.

        Échoue quand aucune ligne à case ne porte ce texte, avec un échantillon des valeurs lues, ou
        quand plusieurs le portent.

        Exemple :
        | ${row}=    `Select Abap List Row`    LH    column=CARRID
        | Should Be Equal    ${row}[CARRNAME]    Lufthansa
        """
        pages = self._read_list_pages()
        rows = aligned_rows(pages.elements, header=header, rows="selectable")["rows"]
        found = matching_rows(rows, text, column)
        if not found:
            sample = [row.get(column, "") if column else
                      next((v for k, v in row.items() if not k.startswith("_") and v), "")
                      for row in rows[:10]]
            raise AssertionError(
                "Aucune ligne sélectionnable de la liste ne porte %r%s (%d lignes ; "
                "échantillon : %s)." % (text, " dans la colonne %r" % column if column else "",
                                        len(rows), sample))
        if len(found) > 1:
            raise AssertionError(
                "%d lignes portent %r%s (lignes de liste %s) : préciser column=."
                % (len(found), text, " dans la colonne %r" % column if column else "",
                   [row["_row"] for row in found]))
        row = found[0]
        row["_checkbox"] = shifted_id(row["_checkbox"], -self._show_list_row(pages, row["_row"]))
        try:
            box = self.session.findById(row["_checkbox"])
            box.selected = True
            selected = bool(box.selected)
        except (AttributeError, com_error) as exc:
            raise AssertionError("La case %s de la ligne %s ne se coche pas : %s"
                                 % (row["_checkbox"], row["_row"], exc)) from exc
        if not selected:
            raise AssertionError("La case %s relue décochée après sélection."
                                 % row["_checkbox"])
        return row
