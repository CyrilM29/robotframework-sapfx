"""Les réponses en ERREUR qu'une page a reçues, à dire dans l'échec d'une attente.

Une page UI5 charge des dizaines de fichiers : quand le serveur en refuse quelques-uns
(mémoire épuisée, service éteint, droit manquant), elle reste muette et l'attente échoue
sur un effet lointain, « 0 carte sur 3 ». Mesuré le 2026-12-28 : un serveur ABAP
fraîchement démarré rendait 18 des 226 fichiers d'un launchpad en HTTP 500, et rien dans
l'échec ne le disait.

La lecture est PURE (minutage des ressources du navigateur, rien n'est injecté) et
best-effort : elle complète un message d'échec, elle n'en est jamais la cause. Elle ne voit
que ce que le navigateur expose : une réponse d'une autre origine garde son statut caché,
et le minutage s'arrête à 250 entrées. Seul le CHEMIN d'une adresse sort de la page : sa
chaîne de requête peut porter un jeton.
"""
from __future__ import annotations

import re
from typing import Any

from sapfx_common.polling import error_headline

_OBSTACLE_CHARS = 200

# Une erreur du serveur (5xx) explique une page vide mieux qu'un fichier absent (404) :
# elle est nommée d'abord, puis par ordre de départ. Deux 404 ne disent rien et sont tues :
# UI5 essaie d'office le paquet `-preload.js` d'un composant et la traduction de la langue
# du poste, et s'en passe quand ils n'existent pas.
FAILED_REQUESTS_JS = (
    "() => { const optional = e => e.responseStatus === 404 "
    "&& /(-preload\\.js|\\.properties)([?#]|$)/.test(e.name); "
    "const failed = performance.getEntriesByType('resource')"
    ".filter(e => (e.responseStatus || 0) >= 400 && !optional(e))"
    ".sort((a, b) => (b.responseStatus >= 500) - (a.responseStatus >= 500) || a.startTime - b.startTime); "
    "const counts = {}; failed.forEach(e => { counts[e.responseStatus] = (counts[e.responseStatus] || 0) + 1; }); "
    "let path = ''; try { path = failed.length ? new URL(failed[0].name, location.href).pathname : ''; } catch (e) {} "
    "return {counts: counts, path: path}; }"
)


def failed_requests_sentence(state: Any) -> str:
    """La phrase à ajouter à un échec, vide quand la page n'a reçu aucune erreur lisible."""
    counts = (state or {}).get("counts") if isinstance(state, dict) else None
    if not counts:
        return ""
    by_status = sorted(((int(status), int(count)) for status, count in counts.items()),
                       key=lambda item: (item[0] < 500, item[0]))
    listed = ", ".join("%d réponse(s) HTTP %d" % (count, status) for status, count in by_status)
    path = str(state.get("path") or "")
    return " La page a reçu des erreurs depuis son chargement : %s%s." % (
        listed, " ; la première : %s" % path if path else "")


def click_obstacle(failure: BaseException) -> str:
    """Pourquoi un clic n'a pas abouti, en une phrase : ce qui couvre l'élément, que Playwright
    écrit au milieu de son journal d'appel, sinon la première ligne de l'erreur."""
    covers = re.findall(r"(<[^\n]*>)[^\n<]*intercepts pointer events", str(failure))
    if covers:
        return "recouvert par %s" % covers[-1][:_OBSTACLE_CHARS]
    return error_headline(failure)
