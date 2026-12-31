"""Le menu natif de Windows que SAP GUI ouvre pour un menu contextuel ne retient plus personne.

Demandé par l'API de scripting, un menu contextuel (clic droit, bouton à menu) ne s'affiche pas : 560
ouvertures mesurées, aucun menu à l'écran. Il arrive pourtant que SAP GUI l'affiche, sous le curseur
de la souris ; l'appel ne revient alors qu'à la fermeture du menu, que personne ne ferme, et un test
est resté arrêté neuf minutes, sans erreur ni délai dépassé (a4h, 2026-12-29). Le menu refermé, le
même appel a rendu la main et l'entrée s'est choisie : la lecture du menu et le choix passent par la
session SAP, pas par ce qui est affiché.

Aucun appel COM dans le fil de garde : il ne parle qu'à Windows, de la seule fenêtre de la session.
"""
import ctypes
import threading
from contextlib import contextmanager
from typing import Any, Iterator

from robot.api import logger

_MENU_MODES = 0x04 | 0x10       # GUI_INMENUMODE, GUI_POPUPMENUMODE
_WM_CANCELMODE = 0x001F
_CHECK_EVERY = 0.25             # secondes entre deux regards pendant l'appel


class _GuiThreadInfo(ctypes.Structure):
    """``GUITHREADINFO`` de Windows."""
    _fields_ = [("cbSize", ctypes.c_uint32), ("flags", ctypes.c_uint32),
                ("hwndActive", ctypes.c_void_p), ("hwndFocus", ctypes.c_void_p),
                ("hwndCapture", ctypes.c_void_p), ("hwndMenuOwner", ctypes.c_void_p),
                ("hwndMoveSize", ctypes.c_void_p), ("hwndCaret", ctypes.c_void_p),
                ("rcCaret", ctypes.c_int32 * 4)]


def _user32() -> Any:
    """L'API des fenêtres de Windows, ``None`` ailleurs."""
    library = getattr(ctypes, "windll", None)
    return library.user32 if library is not None else None


def close_native_menu(handle: int) -> bool:
    """Referme le menu natif ouvert par le fil de la fenêtre ``handle`` ; faux s'il n'y en a pas."""
    windows = _user32()
    if windows is None or not handle:
        return False
    thread = windows.GetWindowThreadProcessId(ctypes.c_void_p(handle), None)
    info = _GuiThreadInfo(cbSize=ctypes.sizeof(_GuiThreadInfo))
    if not thread or not windows.GetGUIThreadInfo(thread, ctypes.byref(info)):
        return False
    if not info.flags & _MENU_MODES or not info.hwndMenuOwner:
        return False
    return bool(windows.PostMessageW(ctypes.c_void_p(info.hwndMenuOwner), _WM_CANCELMODE, 0, 0))


def _window_handle(session: Any) -> int:
    try:
        return int(session.findById("wnd[0]").Handle)
    except Exception:       # sans fenêtre lisible, pas de garde : l'appel dira lui-même la cause
        return 0


@contextmanager
def native_menu_released(session: Any) -> Iterator[None]:
    """Le temps du bloc, referme le menu natif qui retiendrait l'appel, et l'écrit au journal."""
    handle = _window_handle(session)
    if not handle:
        yield
        return
    finished = threading.Event()
    closed: list[bool] = []

    def watch() -> None:
        while not finished.wait(_CHECK_EVERY):
            if close_native_menu(handle):
                closed.append(True)

    guard = threading.Thread(target=watch, name="sapfx-native-menu", daemon=True)
    guard.start()
    try:
        yield
    finally:
        finished.set()
        guard.join()
        if closed:
            logger.info("SAP GUI a affiché son menu contextuel et retenait l'appel : menu refermé, "
                        "le geste continue.")
