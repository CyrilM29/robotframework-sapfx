
  // ---- Lignes de table (Find / Click / Select Ui5 Table Row) ----------------
  // Deux tables, deux rendus : `sap.m.Table` garde ses lignes et en ajoute à
  // mesure qu'on descend, `sap.ui.table.Table` recycle une dizaine de lignes
  // sous une barre de défilement. La page les ramène à une seule description :
  // les lignes affichées, ce qu'on y lit, où les cliquer, et s'il en reste.
  function rowModelContext(t, row) {
    let model;
    try { const info = t.getBindingInfo(typeof t.getRows === 'function' ? 'rows' : 'items'); model = info ? info.model : undefined; }
    catch (e) {}
    try { return row.getBindingContext(model) || null; } catch (e) { return null; }
  }
  // Les valeurs simples du modèle sous la ligne (`TravelID`).
  function scalarValues(data) {
    const out = {};
    Object.keys(data || {}).forEach((k) => {
      const v = data[k];
      if (k.indexOf('@') === -1 && (v === null || /^(string|number|boolean)$/.test(typeof v))) out[k] = v;
    });
    return out;
  }
  // Un endroit de la ligne qui ouvre LA LIGNE : sa flèche de navigation, sinon
  // une cellule sans lien ni champ, sinon le bord d'une cellule.
  function rowTarget(t, row, position) {
    const arrow = visibleDomId(row.getId() + '-imgNav');
    if (arrow) return { selector: '[id="' + arrow + '"]', corner: false };
    const action = document.getElementById(t.getId() + '-rowact' + position);
    const icon = action && Array.from(action.querySelectorAll('.sapUiTableActionIcon'))
      .find((e) => wcVisible(e) && /Navigation/.test(String((byId(e.id.replace(/-icon$/, '')) || { getType: () => 'Navigation' }).getType())));
    if (icon && icon.id) return { selector: '[id="' + icon.id + '"]', corner: false };
    const dom = row.getDomRef();
    if (!dom) return null;
    const cells = Array.from(dom.children).map((td, i) => ({ td: td, n: i + 1 }))
      .filter((c) => /sapMListTblCell|sapUiTableContentCell|sapUiTableDataCell/.test(c.td.className) && wcVisible(c.td));
    const quiet = cells.find((c) => !c.td.querySelector('a, button, input, textarea, select, [role="button"], [role="link"], [role="checkbox"], [role="combobox"], [role="switch"]'));
    const cell = quiet || cells[0];
    return cell ? { selector: '[id="' + dom.id + '"] > :nth-child(' + cell.n + ')', corner: !quiet } : null;
  }
  function rowSelector(t, row, position) {
    const m = visibleDomId(row.getId() + '-selectMulti') || visibleDomId(row.getId() + '-selectSingle')
      || visibleDomId(t.getId() + '-rowsel' + position);
    return m ? { selector: '[id="' + m + '"]', corner: false } : null;
  }
  // La place d'une ligne dans la table entière. Une ligne FIXE ne défile pas : la compter depuis
  // la première visible lui donnait l'index d'une autre.
  function gridRowIndex(row, counted) {
    try { const own = row.getIndex(); return own >= 0 ? own : counted; } catch (e) { return counted; }
  }
  // La table, un contrôle qui la porte, ou son bouton « Plus » attend le serveur : ce
  // qu'elle montre est l'état d'AVANT. Une `sap.m.Table` qui charge sa page suivante ne se
  // dit pas occupée elle-même, seul son bouton l'est.
  function tableIsBusy(t) {
    const busy = (c) => { try { return !!(c && c.getBusy && c.getBusy()); } catch (e) { return false; } };
    for (let c = t; c; c = typeof c.getParent === 'function' ? c.getParent() : null) if (busy(c)) return true;
    return busy(byId(t.getId() + '-trigger'));
  }
  // La ligne NÉE d'un geste (Add Ui5 Table Rows) : l'application la pose en tête ou à la fin, et sa
  // place était celle d'une autre. OData dit d'une ligne qu'elle a été créée dans la page, et garde
  // son contexte quand le serveur lui donne sa clé ; un modèle de la page (JSON) garde l'objet.
  function markTableRows(id) {
    const t = byId(String(id));
    const b = t && t.getBinding(typeof t.getRows === 'function' ? 'rows' : 'items');
    if (!b) return false;
    const client = isKind(b.getModel(), 'sap.ui.model.ClientModel');
    const all = client ? b.getModel().getProperty(b.getPath(), b.getContext()) || []
      : (b.getAllCurrentContexts || b.getCurrentContexts).call(b);
    const known = new WeakSet(Object.keys(all).map((k) => all[k]).filter((one) => one && typeof one === 'object'));
    window.__SAPFX_ROW_MARK = { table: String(t.getId()), client: client, known: known };
    return true;
  }
  function isNewRow(t, ctx) {
    const mark = window.__SAPFX_ROW_MARK;
    if (!mark || !ctx || mark.table !== String(t.getId())) return false;
    const one = mark.client ? ctx.getObject() : ctx;
    return !!one && typeof one === 'object' && !mark.known.has(one)
      && (mark.client || (typeof ctx.created === 'function' && !!ctx.created()));
  }
  // Les contrôles qui portent ce nom, les plus proches de la table : sa barre d'outils d'abord.
  function nearestNamed(arg) {
    const wanted = JSON.parse(String(arg));
    const t = byId(String(wanted.id));
    const nodes = reachableNodes(Object.keys(controlsNamed(wanted.name))).map((id) => document.getElementById(id));
    for (let scope = t && t.getDomRef(); scope; scope = scope.parentElement) {
      const inside = nodes.filter((node) => scope.contains(node));
      if (inside.length) return describeControls(inside.map((node) => node.id));
    }
    return [];
  }
  // Ce qui, dans une `sap.ui.table.Table`, ne défile pas : ses lignes fixes, en haut et en bas. Un mode
  // donné par son seul nom (`Auto`) n'en a pas, et la grille ignore alors ses anciennes propriétés.
  function fixedRows(t) {
    const mode = called(t, 'getRowMode', null);
    if (typeof mode === 'string') return { top: 0, bottom: 0 };
    const count = (side, old) => Number(called(mode, 'getFixed' + side + 'RowCount', called(t, old, 0))) || 0;
    return { top: count('Top', 'getFixedRowCount'), bottom: count('Bottom', 'getFixedBottomRowCount') };
  }
  // Les lignes à partir d'une place : lire une longue table ne relit pas à chaque page tout ce qui précède.
  function tableRowsFrom(arg) {
    const wanted = JSON.parse(String(arg));
    return tableRows(wanted.id, Number(wanted.from));
  }
  // Où en est le défilement de la table et de ce qui la porte ; avec `place`, l'y remet.
  function tablePlace(arg) {
    const wanted = JSON.parse(String(arg)), t = byId(String(wanted.id));
    const boxes = [];
    for (let el = called(t, 'getDomRef', null); el; el = el.parentElement) boxes.push(el);
    if (!boxes.length) return null;
    const grid = typeof t.getRows === 'function';
    if (wanted.place) {
      if (grid) t.setFirstVisibleRow(wanted.place.first);
      boxes.forEach((el, i) => { el.scrollTop = wanted.place.tops[i] || 0; });
    }
    return { first: grid ? Number(t.getFirstVisibleRow()) : 0, tops: boxes.map((el) => el.scrollTop) };
  }
  function tableRows(id, from) {
    if (!isUI5()) return null;
    const found = identifyControl(id);
    const t = found.control, out = found.out;
    const grid = !!t && typeof t.getRows === 'function';
    if (!t || !(grid || typeof t.getItems === 'function') || typeof t.getColumns !== 'function') return out;
    out.supported = true;
    let mode = '';
    try { mode = String(grid ? t.getSelectionMode() : t.getMode()); } catch (e) {}
    out.selection_mode = mode;
    const columns = tableColumns(t), hidden = {};
    out.headers = tableHeaders(columns);
    // Une colonne sans place à cette largeur le dit elle-même, table vide comprise : la première
    // ligne ajoutée n'aurait pas sa cellule.
    columns.forEach((c, n) => { if (!called(c, 'getVisible', true) || called(c, 'isHidden', false)) hidden[out.headers[n]] = true; });
    let length = null, final = true;
    try {
      const b = t.getBinding(grid ? 'rows' : 'items');
      length = b ? b.getLength() : null;
      if (b && typeof b.isLengthFinal === 'function') final = !!b.isLengthFinal();
    } catch (e) {}
    const all = grid ? t.getRows() : t.getItems();
    out.grid = grid;
    out.first = grid ? Number(t.getFirstVisibleRow()) : 0;
    out.rows = [];
    out.others = [];                     // la place de ce qui n'est pas une ligne : groupe, total
    let pending = false;                 // une cellule dessinée sans sa zone de saisie
    all.forEach((row, i) => {
      if (!grid && i < from) return;
      const place = grid ? gridRowIndex(row, out.first + i) : i;
      const ctx = rowModelContext(t, row);
      if (typeof row.getCells !== 'function' || (grid && ctx && !isDataRow(t, row))) out.others.push(place);
      if (typeof row.getCells !== 'function' || (row.getVisible && !row.getVisible())) return;
      if (grid && !isDataRow(t, row)) return;                  // vide, pas encore arrivée, groupe, total
      let data = null;
      try { data = ctx ? ctx.getObject() : null; } catch (e) {}
      const cells = {}, controls = {};
      row.getCells().forEach((cell, n) => {
        const header = out.headers[n] || ('col' + n);
        if (cellIsHidden(row, cell, n)) hidden[header] = true;
        else {
          const read = cellRead(cell);
          cells[header] = read.text; controls[header] = String(cell.getId());
          pending = pending || read.pending;
        }
      });
      const dom = row.getDomRef();
      out.rows.push({
        id: String(row.getId()), index: place, cells: cells, properties: scalarValues(data),
        controls: controls, is_new: isNewRow(t, ctx), path: ctx && typeof ctx.getPath === 'function' ? String(ctx.getPath()) : '',
        inert: !grid && typeof row.getType === 'function' && row.getType() === 'Inactive',
        selected: grid ? !!dom && dom.getAttribute('aria-selected') === 'true' : !!(row.getSelected && row.getSelected()),
        target: rowTarget(t, row, i), selector: rowSelector(t, row, i),
      });
    });
    out.hidden = Object.keys(hidden);
    out.total = length;
    out.total_final = final;
    out.loading = pending || tableIsBusy(t) || (grid && !!length && !out.rows.length);
    // Les en-têtes de groupe d'une `sap.m.Table` ne comptent pas dans le total du modèle.
    const reached = grid ? out.first + all.length : all.filter((row) => typeof row.getCells === 'function').length;
    const grows = grid || (typeof t.getGrowing === 'function' && t.getGrowing());
    out.more = !!grows && length !== null && (reached < length || (!final && grid));
    out.scrolled = grid && out.first > 0;
    return out;
  }
  // Une ligne garde son identifiant quand la table change son contenu (tri, filtre,
  // rafraîchissement, défilement) : entre la lecture et le clic, le même endroit peut
  // porter une AUTRE ligne. Le garde relit la valeur qui la désigne à l'instant de CHAQUE appui
  // (Playwright appuie de nouveau quand un voile couvrait la ligne), et avale le geste si elle a
  // changé : l'application ne le reçoit jamais. Oublié là, il se retire au bout de son délai.
  function guardRowClick(arg) {
    const wanted = JSON.parse(String(arg));
    const events = ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'];
    const guard = { refused: null, landed: false };
    const expires = Date.now() + Number(wanted.ttl);
    const text = (v) => String(v === undefined ? null : v);
    const stillThere = () => {
      const row = ((tableRows(wanted.table) || {}).rows || []).find((r) => r.id === wanted.row);
      return !!row && text(row.cells[wanted.column]) === text(wanted.cell)
        && text(row.properties[wanted.column]) === text(wanted.property);
    };
    const judge = (ev) => {
      if (Date.now() > expires) { guard.release(); return; }
      if (guard.refused === null || ev.type === 'pointerdown') guard.refused = !stillThere();
      if (guard.refused) { ev.stopImmediatePropagation(); ev.preventDefault(); }
      else if (ev.type === 'click') guard.landed = true;
    };
    guard.release = () => events.forEach((name) => window.removeEventListener(name, judge, true));
    if (window.__SAPFX_ROW_GUARD) window.__SAPFX_ROW_GUARD.release();
    events.forEach((name) => window.addEventListener(name, judge, true));
    window.__SAPFX_ROW_GUARD = guard;
    return true;
  }
  // Ce que le clic est devenu : 'refused' (avalé, une autre ligne avait pris la place), 'landed', ou
  // 'none' quand aucun clic n'est arrivé. Une page qui a changé ne connaît plus le garde : 'landed'.
  function rowClickOutcome() {
    const guard = window.__SAPFX_ROW_GUARD;
    if (!guard) return 'landed';
    guard.release();
    delete window.__SAPFX_ROW_GUARD;
    return guard.refused ? 'refused' : guard.landed ? 'landed' : 'none';
  }
  // Une page de lignes de plus : la barre de défilement d'une table à lignes
  // recyclées, le bouton « Plus » ou la descente d'une table qui grandit. Rend
  // l'identifiant du bouton quand c'est à l'appelant de le cliquer.
  function tableAdvance(arg) {
    const wanted = JSON.parse(String(arg));
    const t = byId(String(wanted.id));
    if (!t) return null;
    if (typeof t.getRows === 'function') {
      const fixed = fixedRows(t), step = Math.max(1, t.getRows().length - fixed.top - fixed.bottom - 1);
      const next = typeof wanted.to === 'number' ? Math.max(0, wanted.to - fixed.top) : Number(t.getFirstVisibleRow()) + step;
      t.setFirstVisibleRow(wanted.restart ? 0 : next);
      return '';
    }
    const button = visibleDomId(t.getId() + '-trigger');
    if (button) return button;
    const items = t.getItems();
    const last = items.length ? items[items.length - 1].getDomRef() : null;
    if (last) last.scrollIntoView({ block: 'end' });
    return '';
  }
