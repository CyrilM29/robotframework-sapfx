"""L'absence d'un élément, vérifiée ou attendue.

`Element Should Be Present` n'avait pas de contraire : une suite écrivait `Element Is
Present` puis `Should Not Be True` (« False should not be true », rien de l'écran dans le
message), et attendre la fermeture d'un dialogue demandait `Wait Until Keyword Succeeds`
autour des deux.
"""
from typing import TYPE_CHECKING, Any

from robot.api import logger
from robot.utils import timestr_to_secs

from sapfx_common.gui_element_id import GuiElementIdInput
from sapfx_common.polling import poll_until


class AbsenceKeywords:
    """Mixin ajouté à :class:`SapEccLibrary` : vérifier qu'un élément n'est pas là."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement.
        def _absence_message(self, message: str) -> str: ...
        def element_is_present(self, element_id: Any) -> bool: ...
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...

    def element_should_not_be_present(self, element_id: GuiElementIdInput, message=None,
                                      timeout="0s"):
        """Vérifie qu'un élément n'est pas à l'écran.

        Sert à prouver qu'un champ est caché pour un profil d'utilisateur, ou qu'une fenêtre s'est
        refermée : ``wnd[1]`` désigne la première fenêtre ouverte par-dessus la principale. Le
        contraire est `Element Should Be Present`. Pour savoir sans faire échouer le test, prendre
        `Element Is Present`.

        Arguments :
        - ``element_id`` : l'identifiant de l'élément (voir `Trouver l'identifiant d'un élément`).
        - ``message`` : le texte de l'échec, à la place du texte habituel.
        - ``timeout`` : combien de temps laisser à l'élément pour partir, ``10s`` par exemple. Le
          keyword réussit dès qu'il a disparu. Sans lui, l'écran est lu une seule fois.

        Échoue quand l'élément est encore là, en nommant l'écran affiché, et quand SAP GUI ne répond
        pas : ne rien lire ne prouve pas une absence.

        Un identifiant mal écrit est toujours absent, donc toujours vert. Pour prouver une
        disparition, vérifier d'abord avec le même identifiant que l'élément était là.

        Exemple :
        | `Click Button By Label`    Number of Entries
        | `Element Should Be Present`    wnd[1]
        | `Dismiss Modal Window`
        | `Element Should Not Be Present`    wnd[1]    timeout=10s
        """
        budget = timestr_to_secs(timeout)
        if poll_until(lambda: not self.element_is_present(element_id), budget):
            logger.info(self._absence_message("Élément '%s' absent, comme attendu." % element_id))
            return
        self.take_screenshot()
        if message is not None:
            raise AssertionError(message)
        waited = " après %g s d'attente" % budget if budget > 0 else ""
        raise AssertionError(self._absence_message(
            "L'élément '%s' est encore présent%s." % (element_id, waited)))
