"""Le dialogue « connexions multiples » de SAP GUI : garder les autres connexions, ou les terminer.

Quand un utilisateur déjà connecté ouvre une connexion de plus, SAP GUI s'arrête sur
« License Information for Multiple Logons » (``SAPMSYST/0500``). Sa PREMIÈRE option met fin
aux autres connexions de cet utilisateur et perd leurs données non enregistrées ; la seconde
les garde. Répondre sans lire l'écran peut donc fermer la session d'une personne au travail
(vu le 2026-11-23, corrigé le 2026-12-27).

Les options se reconnaissent à leur nom technique, leur libellé étant traduit. Un système qui
interdit les connexions multiples (``login/disable_multi_gui_login``) pose une autre question,
sur un autre écran : ce fichier ne la traite pas.

Aucun keyword ici : la réponse sert à `Open Sap Session`.
"""
from typing import Any, Literal

from robot.api import logger

OtherLogons = Literal["keep", "end"]

# Options du dialogue par nom technique (libellés relevés en anglais sur a4h, 754).
_END_OTHERS = "radMULTI_LOGON_OPT1"     # « end any other logons in the system »
_KEEP_OTHERS = "radMULTI_LOGON_OPT2"    # « without ending any other logons in the system »
_WHO = ("txtMULTI_LOGON_TEXT", "txtMULTI_LOGON_TEXT2")
_OPTION_OF = {"keep": _KEEP_OTHERS, "end": _END_OTHERS}


def _field(library: Any, window: int, name: str) -> Any:
    return library.session.findById("wnd[%s]/usr/%s" % (window, name), False)


def _dialog_window(library: Any) -> Any:
    """L'indice du dialogue de connexions multiples, ou ``None``."""
    window = library._topmost_modal_window()
    if window is None or _field(library, window, _END_OTHERS) is None:
        return None
    return window


def answer_multiple_logon(library: Any, other_logons: OtherLogons) -> bool:
    """Répond au dialogue s'il est ouvert et rend ``True`` ; ``False`` sans rien toucher sinon.
    Rien n'est validé quand l'option demandée n'est pas offerte ou ne se coche pas."""
    window = _dialog_window(library)
    if window is None:
        return False
    who = " ".join(str(field.Text).strip() for field in (
        _field(library, window, name) for name in _WHO) if field is not None)
    option = _field(library, window, _OPTION_OF[other_logons])
    if option is None:
        library.take_screenshot()
        raise AssertionError(
            "The multiple logon dialog does not offer to %s the other logons (%s). "
            "Nothing was confirmed: close the other session, use another user, or pass "
            "other_logons=%s if that is really wanted."
            % (other_logons, who, "keep" if other_logons == "end" else "end"))
    label = str(option.Text).strip().rstrip(".")
    option.Select()
    if not _field(library, window, _OPTION_OF[other_logons]).Selected:
        library.take_screenshot()
        raise AssertionError(
            "The option « %s » of the multiple logon dialog could not be selected: "
            "nothing was confirmed." % label)
    library.session.findById("wnd[%s]/tbar[0]/btn[0]" % window).press()
    library.wait_until_busy_done()
    if _dialog_window(library) is not None:
        library.take_screenshot()
        raise AssertionError("The multiple logon dialog is still open after « %s »." % label)
    logger.info("Multiple logon dialog answered: « %s ». %s" % (label, who))
    return True
