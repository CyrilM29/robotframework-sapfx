"""Le nom qu'on lit à l'écran : ce que disent les échecs d'un ``label=``. Données pures, sans
navigateur."""
from __future__ import annotations

from difflib import get_close_matches
from typing import Any, Iterable

_SAMPLE = 20
_BY_CRITERIA = ("Ajouter controlType= ou containedIn=, ou prendre l'identifiant dans cette liste, avec id=. "
                "index=1 désigne le deuxième.")


def _quoted(names: Iterable[str]) -> str:
    return ", ".join("'%s'" % (name if len(name) <= 60 else name[:59] + "…") for name in names)


def unknown_name(label: Any, names: Iterable[str]) -> str:
    """La fin du message d'un nom que la page ne montre pas : le plus proche d'abord, puis ce
    qu'elle donne à lire. L'échantillon coupé le dit."""
    shown = [str(name) for name in names]
    if not shown:
        return " Aucun nom ne se lit sur la page : elle charge encore, ou l'application est dans un cadre."
    lower = {name.lower(): name for name in reversed(shown)}
    wanted = str(label).strip().lower()
    close = [name for name in shown if wanted and wanted in name.lower()] or [
        lower[key] for key in get_close_matches(wanted, list(lower), n=3, cutoff=0.7)]
    cut = " (%d premiers sur %d)" % (_SAMPLE, len(shown)) if len(shown) > _SAMPLE else ""
    return "%s Noms visibles%s : %s." % (
        " Le plus proche : %s." % _quoted(close[:3]) if close else "", cut, _quoted(shown[:_SAMPLE]))


def ambiguous_name(selector: Any, controls: Iterable[dict], remedy: str = _BY_CRITERIA, first: int = 0) -> str:
    """Le message d'un nom que plusieurs contrôles visibles portent, numérotés à partir de ``first``."""
    listed = list(controls)
    return "%d contrôles visibles correspondent à %s, et rien ne dit lequel est voulu :\n%s\n%s" % (
        len(listed), selector, "\n".join("  %d. %s  id=%s" % (rank, c.get("type") or "?", c.get("id"))
                                         for rank, c in enumerate(listed, first)), remedy)
