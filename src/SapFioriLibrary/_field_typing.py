"""Remplir un champ de la page sans que le texte parte dans un autre (public).

``Fill Text`` et ``Fill Secret`` de Browser font deux gestes : sélectionner le champ, puis
taper dans l'élément qui a le FOCUS. Une page qui reprend le focus entre les deux reçoit le
texte ailleurs, sans aucune erreur. Mesuré le 2026-12-28 sur la page de connexion d'un
serveur ABAP, qui remet le focus sur l'utilisateur un instant après son chargement : le champ
« Password » restait vide et le début du mot de passe s'affichait, en clair, derrière le nom
de l'utilisateur.

`type_text` demande donc à la page QUI a reçu la frappe : l'événement ``input`` porte son vrai
destinataire, shadow DOM compris. Un champ qui met en forme, coupe à sa longueur, se vide
après un scan ou disparaît une fois rempli a bien reçu le sien : il n'est jamais retapé. Un
autre champ qui a reçu le texte retrouve sa valeur d'avant, et la frappe recommence. Aucune
valeur ne sort de la page : un secret ne traverse donc aucun journal.
"""

from __future__ import annotations

import time
from typing import Any, Optional

from robot.api import logger

from sapfx_common.polling import error_headline
from sapfx_common.secrets import Secret, reveal_secret

#: Frappes tentées avant de conclure que la page ne laisse pas le champ tranquille.
ATTEMPTS = 5
#: Le temps, en secondes, que la page finisse de s'installer entre deux frappes.
PAUSE = 0.2

# Écoute les frappes du cadre du champ. `beforeinput` précède la frappe : c'est là que se
# relève la valeur d'avant d'un champ qui n'était pas visé. Un libellé vaut pour son champ,
# comme pour Browser ; un champ redessiné pendant la frappe garde son identifiant.
WATCH_TYPING_JS = """(element) => {
  const field = element.control || element, view = field.ownerDocument.defaultView;
  if (view.__sapfxTyping) view.__sapfxTyping.stop();
  const watch = view.__sapfxTyping = {field, before: field.value, received: false, strays: []};
  const listen = (event) => {
    const target = event.composedPath()[0];
    if (target === field || field.contains(target) || (field.id && target.id === field.id)
        || (target.isContentEditable && target.contains(field))) {
      if (event.type === 'input') watch.received = true;
    } else if (event.isTrusted && !watch.strays.some((one) => one.target === target)) {
      watch.strays.push({target, before: event.type === 'beforeinput' ? target.value : undefined});
    }
  };
  const types = ['beforeinput', 'input'];
  watch.stop = () => types.forEach((type) => view.removeEventListener(type, listen, true));
  types.forEach((type) => view.addEventListener(type, listen, true));
}"""

# 'typed', ou 'lost' : le texte est parti ailleurs, l'autre champ est remis à sa valeur. Lu
# sur la page et non sur le champ, qui a pu disparaître une fois rempli. Une page où personne
# n'a rien reçu est jugée sur le champ : perdu s'il a été retiré, ou s'il n'a plus le focus et
# n'a pas changé. `empty` : le texte à taper est vide, un champ vide l'a donc déjà. Une page
# rechargée entre-temps ne peut plus rien dire : comme une page qui a navigué, elle n'est pas
# retapée, un formulaire parti deux fois étant pire.
TYPING_OUTCOME_JS = """(first, second) => {
  const empty = second === undefined ? first : second, watch = window.__sapfxTyping;
  if (!watch) return 'typed';
  watch.stop();
  delete window.__sapfxTyping;
  const field = watch.field;
  if (watch.received) return 'typed';
  if (!watch.strays.length && field.isConnected
      && ((empty && !field.value) || field.matches(':focus') || field.value !== watch.before)) return 'typed';
  watch.strays.forEach(({target, before}) => {
    if (typeof before !== 'string' || target.value === before) return;
    const owner = target.tagName === 'TEXTAREA' ? HTMLTextAreaElement : HTMLInputElement;
    Reflect.getOwnPropertyDescriptor(owner.prototype, 'value')['set'].call(target, before);
    target.dispatchEvent(new Event('input', {bubbles: true, composed: true}));
  });
  return 'lost';
}"""


def scope_of(selector: str) -> Optional[str]:
    """Le cadre où vit ``selector`` (``iframe#a >>> css=#b`` : dans ``iframe#a``), ou ``None``
    pour la page."""
    frame, chained, _ = str(selector).rpartition(" >>> ")
    return "%s >>> css=body" % frame if chained else None


def type_text(browser: Any, selector: str, text: Any) -> None:
    """Remplit ``selector`` avec ``text`` et recommence tant que la page a repris le focus.

    Un ``Secret`` passe par ``Fill Secret`` : ``Fill Text`` écrit « Fills the text '...' » au
    niveau INFO, et ne masque pas la valeur dans l'erreur de Playwright."""
    empty = str(reveal_secret(text)) == ""
    for attempt in range(1, ATTEMPTS + 1):
        browser.evaluate_javascript(selector, WATCH_TYPING_JS)
        if isinstance(text, Secret):
            browser.fill_secret(selector, text)
        else:
            browser.fill_text(selector, text)
        if _outcome(browser, selector, empty) != "lost":
            return
        logger.info("The page took the focus while the text was being typed into %s: typed again (%d of %d)."
                    % (selector, attempt, ATTEMPTS))
        time.sleep(PAUSE)
    raise AssertionError(
        "Le champ %s n'a pas reçu le texte en %d frappes : la page reprend le focus pendant la saisie, et le "
        "texte partait dans un autre champ (remis à sa valeur s'il est dans le même cadre). Attendre que la "
        "page ait fini de s'installer avant de remplir." % (selector, ATTEMPTS))


def _outcome(browser: Any, selector: str, empty: bool) -> str:
    """Ce que la page dit de la frappe. Une page qui a navigué aussitôt remplie ne répond
    plus : le texte est parti avec elle, il ne se retape pas."""
    try:
        return str(browser.evaluate_javascript(scope_of(selector), TYPING_OUTCOME_JS, arg=empty))
    except Exception as error:  # noqa: BLE001 (contexte détruit par la navigation)
        logger.info("The typing into %s could not be read back: %s" % (selector, error_headline(error)))
        return "typed"
