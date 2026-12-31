"""Garde d'écriture du canal écran, consultée avant le geste d'enregistrement.

`Click Element`, `Send Vkey` et la confirmation d'un modal (`Dismiss Modal
Window`) appellent `check_save_gesture` : avec la
politique par défaut (``full``) le geste passe et il est journalisé ; une
politique imposée par l'environnement (``SAPFX_SESSION_POLICY``) peut le
refuser AVANT que rien ne parte vers SAP.

Le geste se reconnaît à la touche 11 et à son bouton, et depuis le 2026-12-27 à
l'ICÔNE d'enregistrement du bouton : le dialogue qui crée un ordre de transport
(``SAPLSTR8/102``) enregistre par Entrée, et passait en lecture seule. Logique pure dans
``sapfx_common.session_policy``, garde et trace dans ``sapfx_common.policy_gate``.
"""
from sapfx_common.policy_gate import gate_for
from sapfx_common.session_policy import is_save_gesture

LIBRARY = "SapEccLibrary"
APPROVE_KEYWORD = "Approve Next Write"


def _screen_transaction(library) -> str:
    """La transaction de l'écran, lue sans geste (``session.Info``), vide si
    illisible : elle nomme la cible d'un enregistrement, jamais au prix de
    l'erreur du geste lui-même."""
    try:
        return str(library.session.Info.Transaction or "").strip()
    except Exception:                       # noqa: BLE001 (best-effort)
        return ""


def _icon_of(library, element_id) -> str:
    """L'icône du bouton ``element_id``, vide s'il est absent ou illisible :
    la lecture ne remplace jamais l'erreur du geste lui-même."""
    try:
        button = library.session.findById(element_id, False)
        return "" if button is None else str(button.IconName or "")
    except Exception:                       # noqa: BLE001 (best-effort)
        return ""


def check_save_gesture(library, vkey=None, element_id=None, window=0) -> None:
    """Interroge la politique avant un geste d'enregistrement de l'écran.
    ``window`` est la fenêtre qui reçoit la touche : la touche N presse le
    bouton ``btn[N]`` de l'une de ses deux barres d'outils."""
    icon = ""
    if not is_save_gesture(vkey=vkey, element_id=element_id):
        pressed = [element_id] if element_id else [
            "wnd[%s]/tbar[%d]/btn[%s]" % (window, bar, vkey) for bar in (0, 1)]
        icon = next((name for name in (_icon_of(library, one) for one in pressed)
                     if is_save_gesture(icon=name)), "")
        if not icon:
            return
    gate_for(library, LIBRARY, APPROVE_KEYWORD).check_save_gesture(
        vkey=vkey, element_id=element_id, transaction=_screen_transaction(library), icon=icon)
