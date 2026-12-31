"""L'en-tête repliable d'une page SAP Fiori, déplié quand un geste vise ce qu'il porte.

La barre de filtres d'une liste vit dans cet en-tête. UI5 le replie quand on descend dans la page, ou
quand les lignes arrivent (1.71) : la même ligne de test passait ou échouait selon la taille de la
fenêtre et la vitesse du serveur. Une personne déplierait la barre d'un clic ; les gestes le font.
"""
import re
from typing import TYPE_CHECKING, Any

from robot.api import logger
from robot.utils import timestr_to_secs

from sapfx_common.polling import poll_until

from .._ui5_js import FOLDED_HEADER_BUTTONS_JS

_ID_IN_SELECTOR = re.compile(r'\[id="([^"]+)"\]')
_UNFOLDING_SECS = 5.0


class PageHeaderMixin:
    """Mixin composé dans :class:`SapFioriLibrary` : aucun keyword, un service rendu aux gestes."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        ui5_timeout: Any
        def _browser(self) -> Any: ...
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _scoped_selector(self, *args: Any, **kwargs: Any) -> Any: ...

    def _folded_header_button(self, target: str) -> str:
        """Le bouton qui déplie l'en-tête où se trouve ``target`` (un identifiant, ou un sélecteur qui
        le porte) ; vide quand l'élément n'est pas dans un en-tête replié."""
        found = _ID_IN_SELECTOR.search(target)
        return "".join(self._evaluate(FOLDED_HEADER_BUTTONS_JS, arg=[found.group(1) if found else target]) or [])

    def _within_reach(self, target: str) -> str:
        """Déplie l'en-tête de page qui cache ``target``, et rend ``target`` : un geste l'enveloppe."""
        button = self._folded_header_button(target)
        if button:
            logger.info("L'en-tête de la page est replié et cache %s : il est déplié d'abord." % target)
            self._browser().click(self._scoped_selector('css=[id="%s"]' % button))
            poll_until(lambda: not self._folded_header_button(target),
                       min(_UNFOLDING_SECS, timestr_to_secs(self.ui5_timeout)), step=self.poll_interval)
        return target
