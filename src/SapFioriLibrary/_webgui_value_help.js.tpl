() => {
  // L'aide F4 ouverte par-dessus une transaction WebGUI. Le fichier DOIT commencer par la fonction (voir
  // `_webgui_grid.js.tpl`). Lecture pure. Relevé le 2026-12-30 en 754 et en 758 : la liste de valeurs est un contrôle
  // (`GuiSearchHelp`) dont chaque cellule porte son rang (`lsmatrixrowindex`,
  // `lsmatrixcolindex`, à partir de 1) et aucun SID.
  // Au-delà d'une centaine de lignes, la page reçoit la suite pendant qu'on descend : `loaded` est la dernière ligne
  // reçue, `first` et `last` celles qui sont affichées. En 758, seule la barre de défilement (`bar`) la fait venir, et
  // la page jette alors les premières lignes. Une aide qui tient sur une page garde sa barre, poignée masquée (hauteur
  // nulle, vu en 754) : il n'y a alors pas de barre.
  const text = (node) => String((node && (node.innerText || node.textContent)) || '').replace(/[\s\u00a0]+/g, ' ').trim();
  const data = (node) => node.getAttribute('lsdata') || '';
  const level = (node) => Number((/wnd\[(\d+)\]/.exec(data(node)) || [])[1] || 0);
  const shown = Array.from(document.querySelectorAll('[lsdata*="wnd["]')).filter((node) => node.offsetParent !== null);
  const top = shown.reduce((high, node) => Math.max(high, level(node)), 0);
  const here = shown.filter((node) => level(node) === top);
  const table = here.find((node) => data(node).indexOf('GuiSearchHelpResult') !== -1);
  if (!top || !table) {
    return { window: top, list: false, calendar: here.some((node) => /GuiCalendar\b/.test(data(node))), columns: [], rows: [],
             first: 0, last: 0, loaded: 0, bar: null };
  }
  const columns = [];
  for (const head of table.querySelectorAll('th[lsdata]')) {
    const name = (/\/gridRESULT\/col([^'"]+)['"]/.exec(data(head)) || [])[1];
    if (name && name !== 'SelectionColumn') columns.push({ name: name, title: text(head) || name });
  }
  const rows = new Map(), seen = [];
  for (const cell of table.querySelectorAll('td[lsmatrixrowindex]')) {
    const row = Number(cell.getAttribute('lsmatrixrowindex')), column = Number(cell.getAttribute('lsmatrixcolindex'));
    if (!(row > 0 && column > 0) || !cell.id) continue;
    if (!rows.has(row)) {
      rows.set(row, { id: cell.id, number: row, cells: columns.map(() => '') });
      if (cell.offsetParent !== null) seen.push(row);
    }
    rows.get(row).cells[column - 1] = text(cell);
  }
  const size = (id) => { const at = document.getElementById(id); return at ? at.getBoundingClientRect() : { top: 0, height: 0 }; };
  const track = Array.from(table.querySelectorAll('[ct="SCB"]')).map((node) => ({ id: node.id, box: node.getBoundingClientRect() }))
    .find((one) => one.box.height > one.box.width) || { id: '', box: { top: 0, width: 0, height: 0 } };
  const handle = size(track.id + '-hdl');
  const all = Array.from(rows.values()).sort((one, other) => one.number - other.number);
  return { window: top, list: true, calendar: false, columns: columns, rows: all,
           first: seen.length ? Math.min(...seen) : 0, last: seen.length ? Math.max(...seen) : 0,
           loaded: all.length ? all[all.length - 1].number : 0,
           bar: { id: handle.height > 0 ? track.id : '', width: track.box.width, height: track.box.height,
                  handle_top: handle.top - track.box.top, handle_height: handle.height } };
}
