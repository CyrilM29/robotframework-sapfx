"""Mixin perception des pages hybrides.

`Get Page Composition` (quelles technologies cohabitent ou : runtime
UI5/WC/lsdata/frameworks + moteurs recommandes par region, descente d'un
niveau dans chaque iframe, best-effort).

Extrait de ``SapFioriLibrary.py`` (convention #13).
"""

from typing import TYPE_CHECKING, Any

from .._ui5_js import (
    PAGE_COMPOSITION_JS,
)
from .._ui5_runtime import (
    recommended_engines,
)


class CompositionKeywords:
    """Mixin compose dans :class:`SapFioriLibrary` (voir ce module).
    Suppose la page active de Browser accessible via ``self._browser()``
    et la plomberie de ``_base.py`` disponible par composition."""

    if TYPE_CHECKING:
        # Contrat du composite, pour mypy seulement : les
        # keywords annotés font vérifier leurs corps.
        def _browser(self, *args: Any, **kwargs: Any) -> Any: ...
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _scoped_selector(self, *args: Any, **kwargs: Any) -> Any: ...
        _ui5_frame: Any
        poll_interval: Any

    # -- sonde de composition (perception des pages hybrides) ------------------

    def get_page_composition(self, include_frames: bool = True):
        """Dit avec quelles technologies la page est faite, et quels keywords prendre pour chaque zone.

        Deux écrans SAP qui se ressemblent peuvent être construits différemment : une application
        SAPUI5, une transaction WebGUI, des Web Components, ou un mélange dans un même launchpad.
        C'est la lecture à faire en premier devant un écran inconnu, ou quand un contrôle visible
        reste introuvable. `Choisir le bon moteur` décrit chaque famille.

        Arguments :
        - ``include_frames`` : ``True`` (par défaut) regarde aussi à l'intérieur des cadres, où un
          launchpad ouvre souvent ses applications. ``False`` les liste sans y entrer.

        Rend un dictionnaire :
        - ``engines`` : les familles de keywords à employer, dans l'ordre : ``role`` et ``xpath``
          (ceux qui portent ``Ui5``), ``sid`` (WebGUI), ``wc`` (Web Components), ``dom`` (tout autre
          HTML).
        - ``url``, ``title``, ``ui5_runtime`` (SAPUI5 est-il là), ``ui5_version`` (``None`` quand la
          page ne la donne pas).
        - ``ui5_controls``, ``wc_hosts``, ``webgui_elements`` : combien d'éléments de chaque sorte.
        - ``wc_hosts_light`` et ``frameworks`` : des précisions pour le diagnostic.
        - ``frames`` : pour chaque cadre, ``selector`` (à donner à `Push Ui5 Frame`), ``src``,
          ``visible``, et sa propre ``composition``, ou ``error`` s'il ne se lit pas.

        Un seul niveau de cadres est lu ; pour descendre, entrer dans le cadre et recommencer. La
        lecture n'attend pas : sur une page qui se dessine, les nombres sont provisoires. Échoue
        quand aucune page n'est ouverte.

        Exemple :
        | ${composition}=    `Get Page Composition`
        | Should Be True    ${composition}[ui5_runtime]
        """
        composition = self._evaluate(PAGE_COMPOSITION_JS, arg=None)
        if not isinstance(composition, dict):
            raise AssertionError(
                "Could not probe the page composition (no document?). "
                "Is a page open in the Browser library?")
        composition["engines"] = recommended_engines(composition)
        if include_frames:
            for frame in composition.get("frames", []):
                frame_scope = self._scoped_selector(frame["selector"])
                try:
                    sub = self._browser().evaluate_javascript(
                        "%s >>> css=body" % frame_scope,
                        PAGE_COMPOSITION_JS, arg=None)
                    if isinstance(sub, dict):
                        sub["engines"] = recommended_engines(sub)
                        frame["composition"] = sub
                    else:
                        frame["error"] = "frame document not probeable"
                except Exception as err:
                    frame["error"] = str(err)
        return composition

    # -- diagnostic agrégé (inspiré des briques Browser 20) --------------------


