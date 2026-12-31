"""Mixin de l'horloge de la cible par RFC : `Get Abap System Time`.

La règle vit dans ``sapfx_common.abap_system_time``. Lecture seule.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sapfx_common.abap_system_time import system_time

from ._core import _ApiCore


class RfcSystemTimeKeywords(_ApiCore):
    """Mixin de :class:`SapApiLibrary` : l'heure à laquelle le serveur juge les dates."""

    if TYPE_CHECKING:
        def call_rfc(self, function_name: Any, alias: str = "default", **parameters: Any) -> dict[str, Any]: ...

    def get_abap_system_time(self, alias: str = "default") -> dict[str, str]:
        """Lit la date et l'heure du serveur SAP.

        À prendre comme point de départ de toute date que SAP juge : une date de livraison, le début
        d'une validité, le départ d'un job. L'horloge du poste qui joue le test peut différer de
        celle du serveur, à cause du fuseau horaire ou d'un système de test arrêté sur une autre
        date, et SAP refuse alors une date qui paraissait bonne.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire de trois textes :
        - ``date`` : la date telle que la base SAP l'écrit, ``AAAAMMJJ`` ;
        - ``time`` : l'heure, ``hhmmss`` ;
        - ``at`` : les deux ensemble, ``AAAA-MM-JJ hh:mm:ss``, une forme que les keywords de date de
          Robot Framework savent lire.

        C'est aussi l'heure que `Schedule Background Job` attend dans ``start``, et celle des
        horodatages que rendent les keywords de job. Le keyword lit cette heure, il ne la règle pas.

        Exemple :
        | ${now}=    `Get Abap System Time`    alias=a4h
        | Length Should Be    ${now}[date]    8
        | Length Should Be    ${now}[time]    6
        """
        stamp = system_time(self.call_rfc("MSS_GET_SY_DATE_TIME", alias=alias))
        return {"date": stamp.strftime("%Y%m%d"), "time": stamp.strftime("%H%M%S"),
                "at": stamp.strftime("%Y-%m-%d %H:%M:%S")}
