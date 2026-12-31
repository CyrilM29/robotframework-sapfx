"""Sondes PURES du canal *WebGUI* (SAP GUI for HTML / ITS).

Un chapitre à part (convention #13) : ces sondes n'ont rien à voir avec le
bundle ``__SAPFX``, qui est le socle des pages UI5. Une page WebGUI n'a pas de
runtime UI5, et une simple observation ne doit RIEN instrumenter sur la cible,
donc aucune de ces lectures n'injecte quoi que ce soit.

Ce qu'elles partagent, et qui justifie de les tenir ensemble : le SID vit dans
l'attribut ``lsdata`` sous DEUX encodages selon la version de l'ITS (JSON
``"SID":"…"`` des fixtures et anciens ITS, littéral JS ``SID:'…'`` du WebGUI
live S/4 1909, découvert par l'exploration agent du 2026-07-18 : l'ancien
sélecteur JSON-seul ne matchait RIEN sur un vrai système), et un élément est
visible quand son ``offsetParent`` n'est pas nul.

``_ui5_js`` les ré-exporte : tout consommateur historique garde son import.
"""
from importlib import resources


def _read_js_template(name):
    """Charge un gabarit JS embarqué à côté de ce module (fins de ligne LF
    garanties par ``.gitattributes``). Une copie assumée de l'utilitaire de
    ``_ui5_js`` : l'importer de là créerait un cycle, puisque ce module-ci est
    celui que ``_ui5_js`` ré-exporte."""
    return resources.files(__package__).joinpath(name).read_text(encoding="utf-8")


# Présence et comptage. On itère sur `[lsdata]` plutôt que d'interpoler l'id
# dans un sélecteur CSS : les crochets des ids SAP GUI y exigeraient un
# échappement fragile.
WEBGUI_COUNT_PROBE_JS = (
    "(first, second) => { const w = (second === undefined) ? first : second; "
    "if (w === null || w === undefined || w === '') "
    "return document.querySelectorAll('[lsdata]').length; "
    "const tag = 'wnd[' + String(w) + ']'; "
    "const nodes = document.querySelectorAll('[lsdata]'); let n = 0; "
    "for (let i = 0; i < nodes.length; i++) { const e = nodes[i]; "
    "if ((e.getAttribute('lsdata') || '').indexOf(tag) === -1) continue; "
    "if (e.offsetParent === null) continue; n++; } "
    "return n; }")

# Barre de menus. Chaque menu porte le SID que SAP GUI lui donne (`wnd[0]/mbar/menu[4]`,
# ses items `wnd[0]/mbar/menu[4]/menu[11]`), mais pas au même endroit : en 754 il EST
# l'id DOM (celui du bouton finit par `-BtnChoiceMenu`), en 758 il vit dans le `lsdata`
# d'une entrée à l'id opaque (`M0:30::5000`). Un item DIRECT n'a plus aucun `/` après le
# SID de son menu : c'est ce qui l'attribue à SON menu quand plusieurs sont déroulés. En
# 758, le menu qu'un autre remplace n'est pas masqué mais poussé HORS de l'écran, encore
# « rendu » et impossible à cliquer (relevés live 2026-07-18 et 2026-12-28).
_WEBGUI_MENU_NODES = (
    "const sidOf = e => { const id = String(e.id || ''); "
    "if (id.indexOf('wnd[') === 0) return id.slice(-14) === '-BtnChoiceMenu' ? id.slice(0, -14) : id; "
    "const m = /SID[\"']?\\s*:\\s*[\"']([^\"']+)/.exec(e.getAttribute('lsdata') || ''); return m ? m[1] : ''; }; "
    "const onScreen = e => { const box = e.closest('[role=\"menu\"]'); if (!box) return true; "
    "const r = box.getBoundingClientRect(); return r.right > 0 && r.bottom > 0 "
    "&& r.left < window.innerWidth && r.top < window.innerHeight; }; "
    "const childrenOf = (parent, suffix) => Array.from("
    "document.querySelectorAll('[id^=\"wnd[\"], [ct=\"POMNI\"]'))"
    ".filter(e => e.offsetParent !== null && String(e.id || '') !== '' && onScreen(e))"
    ".filter(e => { const sid = sidOf(e); return sid.indexOf(parent + '/menu[') === 0 "
    "&& sid.slice(parent.length + 1).indexOf('/') === -1; })"
    ".filter(e => String(e.id).indexOf('wnd[') !== 0 || suffix === '' "
    "|| String(e.id).slice(-suffix.length) === suffix)"
    ".map(e => String(e.id)); ")

WEBGUI_MENUS_PROBE_JS = (
    "(first, second) => { const w = (second === undefined) ? first : second; " + _WEBGUI_MENU_NODES +
    "return childrenOf('wnd[' + String((w === null || w === undefined || w === '') ? 0 : w) + ']/mbar', "
    "'-BtnChoiceMenu'); }")

WEBGUI_MENU_ITEMS_PROBE_JS = (
    "(first, second) => { const id = String(((second === undefined) ? first : second) || ''); " + _WEBGUI_MENU_NODES +
    "const menu = id.indexOf('wnd[') === 0 ? {id: id} : document.getElementById(id); "
    "const sid = menu ? sidOf(menu) : ''; return sid ? childrenOf(sid, '') : []; }")

# Ce qui mène à la barre, reconnu à sa STRUCTURE (aucun texte) : déjà rendue (`bar`),
# derrière le bouton « More » qui la bascule (`more`, 754), ou dans le popup du bouton
# « Menu » (`menu`, 758).
WEBGUI_HEADER_LAYOUT_PROBE_JS = (
    "() => { const vis = e => { if (!e) return false; const r = e.getBoundingClientRect(); "
    "return r.width > 0 && r.height > 0; }; "
    "const bar = Array.from(document.querySelectorAll('[id]')).filter(e => "
    "String(e.id).indexOf('wnd[0]/mbar/menu[') === 0 && String(e.id).slice(-14) === '-BtnChoiceMenu' "
    "&& e.offsetParent !== null); "
    "if (bar.length) return {layout: 'bar', button: ''}; "
    "const more = Array.from(document.querySelectorAll('[id$=\"-moreButton\"]')).find(vis); "
    "if (more) return {layout: 'more', button: more.id}; "
    "const menu = document.getElementById('cua2sapmenu_btn'); "
    "if (vis(menu)) return {layout: 'menu', button: menu.id}; "
    "return {layout: '', button: ''}; }")


# Textes BRUTS de la zone info système d'une session WebGUI. Les ids sont
# techniques et stables ; leur contenu mêle un libellé traduit et la valeur,
# que `sapfx_common.system_identity.webgui_identity` sépare par la FORME.
WEBGUI_IDENTITY_PROBE_JS = (
    "() => { const out = {}; "
    "const cles = ['SYSTEM', 'CLIENT', 'USER', 'TRANSACTION', 'DYNPRO']; "
    "for (let i = 0; i < cles.length; i++) { "
    "const e = document.getElementById("
    "'sysInfoAreaMenuItemSAPITS_MBAR_' + cles[i]); "
    "out[cles[i].toLowerCase()] = e ? "
    "String(e.innerText || e.textContent || '').replace(/\\s+/g, ' ').trim() "
    ": ''; } return out; }")

# Le texte de la fenêtre la plus haute au-dessus de l'écran : c'est là que SAP affiche un
# message de type I ou A. Une fenêtre se reconnaît à son propre SID (`wnd[1]`), commun aux
# releases ; l'attribut `ct="PW"` de la 754 a disparu en 758 (relevé live 2026-12-28). L'aide F4,
# un contrôle qui occupe sa fenêtre, ne porte que `wnd[1]/shell` (2026-12-30).
WEBGUI_DIALOG_TEXT_PROBE_JS = (
    "() => { const level = e => Number((/SID[\"']?\\s*:\\s*[\"']wnd\\[(\\d+)\\](?:\\/shell)?[\"']/"
    ".exec(e.getAttribute('lsdata') || '') || [])[1] || 0); "
    "const top = Array.from(document.querySelectorAll('[lsdata*=\"wnd[\"]'))"
    ".filter(e => level(e) > 0 && e.getBoundingClientRect().width > 0)"
    ".sort((one, other) => level(other) - level(one))[0]; "
    "return top ? String(top.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 200) : ''; }")

# Les sondes assez longues pour vivre dans leur propre gabarit : la lecture d'une
# grille ALV, la perception d'un écran de sélection SE16 (champs et libellés avec leur
# rectangle, appariés côté Python), le message de la barre de statut et les éléments d'un écran.
WEBGUI_GRID_PROBE_JS = _read_js_template("_webgui_grid.js.tpl").strip()
WEBGUI_SELECTION_PROBE_JS = _read_js_template("_webgui_selection.js.tpl").strip()
WEBGUI_STATUS_PROBE_JS = _read_js_template("_webgui_status.js.tpl").strip()
WEBGUI_SCREEN_PROBE_JS = _read_js_template("_webgui_screen.js.tpl").strip()
WEBGUI_VALUE_HELP_PROBE_JS = _read_js_template("_webgui_value_help.js.tpl").strip()

# Les entrées d'une liste déroulante, dans la page même fermée : clé, texte, élément à cliquer.
WEBGUI_LIST_ENTRIES_JS = (
    "(first, second) => { const list = document.getElementById(String((second === undefined) ? first : second)); "
    "return Array.from(list ? list.querySelectorAll('[data-itemkey]') : []).map(entry => ({id: entry.id, "
    "key: (entry.getAttribute('data-itemkey') || '').trim(), text: String(entry.textContent || '').replace(/[\\s\\u00a0]+/g, ' ').trim()"
    "})); }")
