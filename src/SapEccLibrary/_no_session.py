"""« Aucune session SAP GUI » : une valeur qui se compare, et qui refuse d'agir.

robotframework-sapguilibrary note l'absence de session par ``-1``, et cette
valeur reste lisible comme telle (``library.session == -1``). Un entier ne sait
pourtant pas dire ce qui manque : chaque keyword joué sans connexion échouait
sur « 'int' object has no attribute 'findById' », et ceux qui prennent une
``AttributeError`` pour un élément absent passaient en silence (mesuré le
2026-12-27 : `Get Modal Buttons` rendait ``[]``, `Dismiss Modal Window`
``False``, `Dismiss Information Dialogs` ``[]``).

L'erreur n'est donc PAS une ``AttributeError`` : aucun garde « élément absent »
ne doit l'avaler.
"""
from __future__ import annotations

from typing import Any


class NoSapSessionError(RuntimeError):
    """Un keyword a voulu lire ou piloter un écran SAP GUI sans session."""

    ROBOT_SUPPRESS_NAME = True


def _refusal() -> NoSapSessionError:
    return NoSapSessionError(
        "No SAP GUI session is open: it was never opened, or it has been closed. "
        "Call `Open Connection` or `Open Connection By String`, or attach "
        "to a running SAP GUI with `Connect To Session`.")


class NoSapSession(int):
    """Vaut ``-1`` ; lire ou écrire un membre de session lève `NoSapSessionError`."""

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):       # protocoles Python (copie, sérialisation)
            raise AttributeError(name)
        raise _refusal()

    def __setattr__(self, name: str, value: Any) -> None:
        # Un entier dérivé accepterait l'écriture en silence (`Enable Test Tool Mode`).
        raise _refusal()


NO_SAP_SESSION = NoSapSession(-1)
