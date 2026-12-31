"""Faire défiler une grille ALV du WebGUI jusqu'à une ligne, et la remettre à sa place.

Le geste est celui de l'utilisateur, sur la barre de défilement : un clic dans sa piste avance d'une page, ce que la
molette ne fait pas, sans changer la sélection ni la cellule courante. La poignée est tirée quand la ligne est loin, et
quand la piste est trop courte pour un clic, ce qui arrive avant la fin d'une longue liste.
"""
import time
from typing import TYPE_CHECKING, Any

from robot.api import logger

from sapfx_common.polling import poll_until

from ._base import PermanentFailure

#: En deçà, la piste ne se clique plus à coup sûr : la poignée est tirée.
_TRACK_PIXELS = 3
#: Au-delà de ce nombre de pages, la poignée va plus vite que les clics.
_FAR_PAGES = 4
#: Un défilement resté sans effet est refait après ce délai.
_SCROLL_AGAIN_SECS = 3.0
STEP_SECS = 0.05


class GridScroll:
    """Une page à la fois : un geste n'est refait qu'une fois son effet vu, ou son délai passé."""

    def __init__(self, library: Any, sid: str) -> None:
        self._library, self._sid = library, sid
        self._place: Any = None
        self._moved = 0.0

    def towards(self, wanted: int, payload: dict, budget: float) -> None:
        """Avance vers la ligne ``wanted``, si la page montre l'effet du geste précédent."""
        if payload["place"] == self._place and time.monotonic() - self._moved < _SCROLL_AGAIN_SECS:
            return
        self._library._scroll_webgui_grid(self._sid, payload, wanted, budget)
        self._place, self._moved = payload["place"], time.monotonic()


class WebguiGridScrollMixin:
    """Mixin sans keyword, composé dans :class:`SapFioriLibrary` : la ligne d'une grille sous les yeux, et son double-clic."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        def _browser(self, *args: Any, **kwargs: Any) -> Any: ...
        def _browser_limit(self, seconds: float) -> Any: ...
        def _observe_requests(self) -> None: ...
        def resolve_sid(self, sid: Any) -> Any: ...
        def _click_within(self, css: str, budget: Any = None, modifiers: tuple = (), **options: Any) -> None: ...
        def _scoped_selector(self, selector: Any) -> Any: ...
        def _webgui_dialog_hint(self) -> str: ...
        def _webgui_grid_payload(self, sid: Any) -> dict: ...
        def wait_for_ui5_idle(self, *args: Any, **kwargs: Any) -> Any: ...

    def _show_webgui_grid_row(self, sid: str, number: int, budget: float) -> None:
        """Amène la ligne ``number`` (à partir de 1) sous les yeux : une ligne présente dans la page mais défilée
        hors de vue ne se clique pas."""
        scroll = GridScroll(self, sid)
        deadline = time.monotonic() + budget

        def shown() -> bool:
            payload = self._webgui_grid_payload(sid)
            place = payload["place"]
            self._refuse_covered_webgui_grid(sid, payload)
            if place["first"] is not None and place["first"] <= number <= place["last"]:
                return True
            scroll.towards(number, payload, max(1.0, deadline - time.monotonic()))
            return False

        if not poll_until(shown, budget, step=min(float(self.poll_interval), STEP_SECS), at_least=2):
            raise AssertionError("La ligne %d de la grille WebGUI '%s' n'est pas venue à l'écran en %g s.%s" % (
                number, sid, budget, self._webgui_dialog_hint()))

    def _double_click_webgui_cell(self, sid: str, number: int, column: int, budget: float) -> None:
        """Amène la cellule à l'écran, la double-clique et attend la réponse de SAP."""
        self._show_webgui_grid_row(sid, number, budget)
        cell = "%s/row[%d]/cell[%d]" % (self._webgui_grid_payload(sid)["cell_prefix"], number, column)
        self._observe_requests()
        with self._browser_limit(budget) as browser:
            browser.click_with_options(self.resolve_sid(cell), clickCount=2)
        self.wait_for_ui5_idle()

    def _refuse_covered_webgui_grid(self, sid: str, payload: dict) -> None:
        if payload["covered_by"]:
            raise PermanentFailure("La fenêtre %s couvre la grille WebGUI '%s', qui ne peut ni défiler ni recevoir un clic. "
                                   "La refermer d'abord, par `Dismiss Webgui Windows` ou par son bouton. Elle affiche : %r." % (
                                       payload["covered_by"], sid, payload["covered_text"]))

    def _scroll_webgui_grid(self, sid: str, payload: dict, wanted: int, budget: float) -> None:
        """Un geste vers la ligne ``wanted`` : une page par la piste, ou la poignée tirée."""
        self._refuse_covered_webgui_grid(sid, payload)
        place = payload["place"]
        if not place["bar"]:
            raise PermanentFailure("La grille WebGUI '%s' ne montre pas sa ligne %d et ne porte pas de barre de "
                                   "défilement." % (sid, wanted))
        first, last = place["first"] or 1, place["last"] or 1
        page, down = last - first + 1, wanted > last
        room = place["bar_height"] - place["handle_top"] - place["handle_height"] if down else place["handle_top"]
        distance = wanted - last if down else first - wanted
        if distance > _FAR_PAGES * page:
            share = max(0, wanted - 1 - page // 2) / max(1, int(payload["declared_rows"] or 1))
            self._drag_webgui_handle(place, share * place["bar_height"])
        elif room < _TRACK_PIXELS:
            self._drag_webgui_handle(place, place["bar_height"] if down else 0)
        else:
            self._click_within('[id="%s"]' % place["bar"], budget, position_x=place["bar_width"] / 2,
                               position_y=place["bar_height"] - room / 2 if down else room / 2)

    def _drag_webgui_handle(self, place: dict, top: float) -> None:
        """Tire la poignée à ``top`` pixels du haut de la barre."""
        from Browser.utils.data_types import MouseButtonAction
        browser = self._browser()
        bar = browser.get_boundingbox(self._scoped_selector('[id="%s"]' % place["bar"]))
        across, grip = bar["x"] + place["bar_width"] / 2, place["handle_height"] / 2
        browser.mouse_move(across, bar["y"] + place["handle_top"] + grip)
        browser.mouse_button(MouseButtonAction.down)
        try:
            browser.mouse_move(across, bar["y"] + (place["handle_top"] + top) / 2 + grip)
            browser.mouse_move(across, bar["y"] + top + grip)
        finally:
            browser.mouse_button(MouseButtonAction.up)

    def _put_webgui_grid_back(self, sid: str, place: dict, budget: float) -> None:
        """Remet la grille où elle était. La lecture est faite : un échec ici ne la perd pas."""
        try:
            payload = self._webgui_grid_payload(sid)
            now = payload["place"]
            if payload["covered_by"] or not now["bar"] or now["first"] == place["first"]:
                return
            self._drag_webgui_handle(now, 0 if place["first"] == 1 else place["handle_top"])
            self.wait_for_ui5_idle(timeout=budget)
        except Exception as error:  # noqa: BLE001 (une grille redessinée n'a plus de place à rendre)
            logger.debug("Grille '%s' non remise à sa place : %s" % (sid, error))
