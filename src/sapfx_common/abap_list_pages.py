"""Longue liste ABAP classique : recoller ses pages, logique pure.

Une liste classique n'expose que la page affichée, et chaque page renumérote ses lignes à partir
de 0 : lire l'écran une fois, c'est lire le début de la liste en croyant la lire toute (mesuré
sur un rapport de 1 185 lignes dont l'écran n'en portait que 54). :class:`ListPages` reçoit les
écrans l'un après l'autre et rend à chaque ligne son numéro dans la LISTE, celui qu'elle porte
quand la liste est en haut. Une liste qui tient sur un écran garde donc ses numéros.

La position de l'ascenseur ne suffit pas à numéroter une ligne. Pendant le défilement, l'en-tête
de la page en cours reste en haut de l'écran, et la position perd une ligne à chaque saut de page
de la liste (``LINE-COUNT``, ``NEW-PAGE`` ; mesuré sur ``DEMO_LIST_PAGES`` : la position 24 montre
la ligne 26). Chaque écran relit donc la fin du précédent, et c'est ce recouvrement qui dit où il
se place. Un écran qui ne se raccorde pas est relu de plus près ; si rien ne se raccorde, la
lecture est refusée au lieu de rendre une liste mal recollée.

Les E/S COM (faire défiler, relire l'écran) vivent dans ``SapEccLibrary.keywords._abap_list``.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional, Sequence

from .abap_list import LIST_CELL, list_cells
from .object_tree import ScreenElement

#: Les lignes qu'un écran doit partager avec le précédent, en plus de l'en-tête resté en haut
#: (moins sur une fenêtre très basse).
OVERLAP = 6

_Rows = dict[int, tuple]


def list_area(elements: Sequence[ScreenElement]) -> Optional[str]:
    """La zone (``wnd[0]/usr``) qui porte la liste ; ``None`` pour un écran sans liste."""
    cells = list_cells(elements)
    return cells[0].id.rsplit("/", 1)[0] if cells else None


def shifted_id(element_id: str, offset: int) -> str:
    """L'identifiant d'une cellule de liste, sa ligne décalée de ``offset``."""
    return LIST_CELL.sub(lambda m: "/usr/%s[%s,%d]" % (m[1], m[2], int(m[3]) + offset), element_id)


def row_contents(elements: Sequence[ScreenElement]) -> _Rows:
    """``{ligne: ((nature, colonne, texte), ...)}`` : ce qui permet de reconnaître une ligne."""
    rows: _Rows = {}
    for cell in list_cells(elements):
        rows[cell.row] = (*rows.get(cell.row, ()), (cell.kind, cell.column, cell.text))
    return rows


@dataclass(frozen=True)
class _View:
    """Un écran lu : à la position ``position``, la ligne d'écran ``r`` est la ligne
    ``offset + r`` de la liste, de ``frozen`` (sous l'en-tête resté en haut) à ``last``."""
    position: int
    offset: int
    frozen: int
    last: int

    def shows(self, number: int) -> bool:
        return self.frozen <= number - self.offset <= self.last


class ListPages:
    """Les écrans d'une liste, recollés en une suite de lignes numérotées dans la liste."""

    def __init__(self, area: Optional[str] = None, page_size: int = 1):
        #: la zone qui porte la liste et son ascenseur
        self.area = area
        #: les éléments nouveaux de chaque écran, identifiants renumérotés
        self.pages: list[list[ScreenElement]] = []
        #: le contenu de chaque ligne de la liste
        self.rows: _Rows = {}
        self._page_size = max(1, page_size)
        self._views: list[_View] = []
        self._covered = 0
        self._height = self._overlap = 0

    @property
    def elements(self) -> list[ScreenElement]:
        return [element for page in self.pages for element in page]

    def add(self, position: int, elements: Sequence[ScreenElement]) -> int:
        """Ajoute l'écran lu à ``position`` ; rend la position où lire la suite. Une position
        inférieure à ``position`` veut dire que l'écran ne se raccorde pas au précédent : il
        n'est pas ajouté, il faut lire de là. ``ValueError`` quand rien ne se raccorde."""
        rows = row_contents(elements)
        last = max(rows, default=0)
        if not self._views:
            self.pages.append(list(elements))
            self.rows, self._covered, self._height = dict(rows), last, last + 1
            self._overlap = min(OVERLAP, max(1, self._height // 4))
            self._views.append(_View(position, position, 0, last))
            return self._following(position, position, min(max(0, last + 1 - self._page_size), last))
        before = self._views[-1]
        placed = self._place(position, rows, last)
        if placed is None:
            closer = before.position + (position - before.position) // 2
            if closer > before.position:
                return closer
            raise ValueError("l'écran lu à la position %d ne se raccorde pas aux lignes déjà lues "
                             "(la dernière est la ligne %d)" % (position, self._covered))
        offset, frozen = placed
        fresh = {row for row in rows if row >= frozen and row + offset > self._covered}
        self.pages.append([replace(element, id=shifted_id(element.id, offset))
                           for element in elements
                           if (match := LIST_CELL.search(element.id or ""))
                           and int(match[3]) in fresh])
        self.rows.update({row + offset: rows[row] for row in fresh})
        # un écran sans aucune ligne sous l'en-tête est un écran de lignes vides
        seen = last if last >= frozen else self._page_size - 1
        self._views.append(_View(position, offset, frozen, seen))
        self._covered = max(self._covered, offset + seen)
        return self._following(offset, position, frozen)

    def _following(self, offset: int, position: int, frozen: int) -> int:
        """La position de l'écran suivant. Une page de la liste peut finir en chemin et avancer
        l'écran d'une ligne de plus : un cinquième de marge garde le recouvrement."""
        unread = self._covered - offset - frozen - self._overlap
        return position + max(1, unread * 4 // 5)

    def _place(self, position: int, rows: _Rows, last: int) -> Optional[tuple[int, int]]:
        """``(décalage, lignes figées)`` de l'écran dans la liste, ``None`` quand il ne se
        raccorde pas, ou qu'il se raccorde aussi bien à deux endroits."""
        first = position + self._views[-1].offset - self._views[-1].position
        found = [(offset, frozen) for offset in range(first, self._covered + 1)
                 if (frozen := self._frozen_rows(offset, rows)) is not None]
        if not found:
            return None
        offset, frozen = found[0]
        if len(found) == 1 or len({rows.get(row, ()) for row in range(frozen, last + 1)}) <= 1:
            return offset, frozen       # une seule place, ou des lignes toutes pareilles
        if position > self._views[-1].position + 1:
            return None                 # relu de plus près, l'écran se place mieux
        most, second = sorted((self._covered - offset - frozen for offset, frozen in found),
                              reverse=True)[:2]
        return next(place for place in found if self._covered - sum(place) == most) \
            if most > second else None

    def _frozen_rows(self, offset: int, rows: _Rows) -> Optional[int]:
        """Le nombre de lignes figées en haut de l'écran s'il commence à la ligne ``offset``.
        Toutes les autres lignes déjà lues doivent s'y retrouver, et les lignes figées être
        celles d'un en-tête déjà lu : ``None`` sinon."""
        known = self._covered - offset
        row = known
        while row >= 0 and rows.get(row, ()) == self.rows.get(offset + row, ()):
            row -= 1
        frozen = row + 1
        if known - row < self._overlap or frozen > self._height // 2:
            return None
        if frozen and not any(
                all(rows.get(line, ()) == self.rows.get(top + line, ()) for line in range(frozen))
                for top in range(offset, -1, -1)):
            return None
        return frozen

    def show(self, number: int, position: int) -> tuple[int, int]:
        """``(position, décalage)`` : où faire défiler la liste pour voir la ligne ``number``, et
        ce qu'il faut ôter à son numéro pour avoir la ligne d'écran. ``position`` est gardée
        quand la ligne y est déjà."""
        views = [view for view in self._views if view.shows(number)]
        here = next((view for view in views if view.position == position), None)
        view = here or views[0]
        return view.position, view.offset
