"""L'heure SYSTÈME d'un serveur ABAP, depuis la réponse de ``MSS_GET_SY_DATE_TIME``.

Une date que le serveur juge (« pas dans le passé », « valable aujourd'hui », une fenêtre de
job) se calcule sur SON horloge : elle peut avancer, retarder ou être gelée par rapport à celle
du poste. Mesuré : une création refusée après minuit parce que le poste était au lendemain.
"""
from __future__ import annotations

import datetime as _dt
from collections.abc import Mapping
from typing import Any


def system_time(row: Mapping[str, Any]) -> _dt.datetime:
    """``sy-datum`` et ``sy-uzeit`` de la réponse (``SAPDATE``, ``SAPTIME``). Une réponse vide ou
    illisible lève : une date ne se calcule jamais sur une horloge devinée."""
    time = str(row.get("SAPTIME") or "").strip()
    try:
        if not time:                       # minuit s'écrit « 000000 », jamais vide
            raise ValueError
        return _dt.datetime.strptime("%s%s" % (row.get("SAPDATE"), time.zfill(6)), "%Y%m%d%H%M%S")
    except ValueError:
        raise ValueError("Heure système illisible : %r." % (dict(row),)) from None
