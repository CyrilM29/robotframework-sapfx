  // ---- Aide à la saisie (Pick Ui5 Value Help) -------------------------------
  // Quatre boîtes, une seule lecture : `sap.m.SelectDialog` et
  // `sap.m.TableSelectDialog` portent des lignes `sap.m.ListItemBase`,
  // `sap.ui.comp.valuehelpdialog.ValueHelpDialog` (Fiori Elements V2) et
  // `sap.ui.mdc.valuehelp.Dialog` (V4) une `sap.ui.table.Table`. Relevé live le
  // 2026-12-28 sur OpenUI5 1.71 et 1.154, S/4HANA 1909 et cap-sflight.
  function valueHelpIsA(c, type) {
    try { return typeof c.isA === 'function' && c.isA(type); } catch (e) { return false; }
  }
  function valueHelpText(el) {
    return el ? String(el.innerText || el.value || '').replace(/\s+/g, ' ').trim() : '';
  }
  // Les textes d'une ligne : ses cellules, ou les propriétés d'un élément de liste
  // simple. Une ligne de table que rien ne remplit n'a aucun texte.
  function valueHelpTexts(c) {
    let texts = [];
    try {
      if (typeof c.getCells === 'function') {
        texts = c.getCells().map((cell) => valueHelpText(cell.getDomRef && cell.getDomRef()));
      } else {
        texts = ['getTitle', 'getLabel', 'getText', 'getDescription', 'getValue', 'getInfo']
          .map((name) => (typeof c[name] === 'function' ? String(c[name]() || '').trim() : ''));
      }
    } catch (e) {}
    return texts.filter((text) => text !== '');
  }
  function valueHelpRow(c, el) {
    const table = valueHelpIsA(c, 'sap.ui.table.Row');
    if (!table && !valueHelpIsA(c, 'sap.m.ListItemBase')) return null;
    if (!table && (valueHelpIsA(c, 'sap.m.GroupHeaderListItem') || /-trigger$/.test(c.getId()))) return null;
    const row = { id: String(el.id), texts: valueHelpTexts(c), selected: false, selector: '' };
    if (!row.texts.length) return null;
    try {
      if (table) {
        const owner = c.getParent();
        row.selected = el.getAttribute('aria-selected') === 'true' || el.classList.contains('sapUiTableRowSel');
        row.selector = visibleDomId(owner.getId() + '-rowsel' + owner.getRows().indexOf(c));
        const cell = c.getCells().map((one) => one.getDomRef && one.getDomRef()).find((one) => one && wcVisible(one));
        if (cell && cell.id) row.id = String(cell.id);
      } else row.selected = !!c.getSelected();
    } catch (e) {}
    return row;
  }
  // Le bouton qui valide une sélection : celui que la boîte met en avant. Une boîte à
  // choix unique n'en a pas, elle se referme au clic sur la ligne.
  function valueHelpConfirm(dialog) {
    let buttons = [];
    try { if (dialog.getBeginButton) buttons.push(dialog.getBeginButton()); } catch (e) {}
    try { if (dialog.getButtons) buttons = buttons.concat(dialog.getButtons()); } catch (e) {}
    const found = buttons.find((one) => one && visibleDomId(one.getId())
      && (String(one.getType()) === 'Emphasized' || /-ok$/.test(one.getId())));
    return found ? String(found.getId()) : '';
  }
  // Toutes les lignes sont-elles à l'écran ? Une liste croît par paliers, une table ne
  // dessine que sa fenêtre : la même valeur peut être portée plus loin. Un total que le
  // serveur n'a pas arrêté, ou qui ne se lit pas, compte pour une liste partielle.
  function valueHelpComplete(rows) {
    const owners = new Map();
    rows.forEach((c) => owners.set(c.getParent(), (owners.get(c.getParent()) || 0) + 1));
    return Array.from(owners).every(([owner, shown]) => {
      try {
        const binding = owner.getBinding('rows') || owner.getBinding('items');
        return !binding || ((!binding.isLengthFinal || binding.isLengthFinal()) && binding.getLength() <= shown);
      } catch (e) { return false; }
    });
  }
  function valueHelpState(id) {
    if (!isUI5()) return null;
    const root = document.getElementById(String(id));
    const out = { open: !!(root && wcVisible(root)), rows: [], complete: true, search: '', confirm: '' };
    if (!out.open) return out;
    const seen = {}, controls = [];
    root.querySelectorAll('[data-sap-ui]').forEach((el) => {
      const c = el.id && !seen[el.id] && wcVisible(el) ? byId(el.id) : null;
      if (!c) return;
      seen[el.id] = true;
      if (!out.search && valueHelpIsA(c, 'sap.m.SearchField')) out.search = String(c.getId());
      const row = valueHelpRow(c, el);
      if (row) { out.rows.push(row); controls.push(c); }
    });
    out.complete = valueHelpComplete(controls);
    out.confirm = valueHelpConfirm(byId(String(id)));
    return out;
  }
  // Ce que le champ montre : sa saisie et ses jetons, texte et clé.
  function valueHelpFieldTexts(id) {
    if (!isUI5()) return null;
    const field = document.getElementById(String(id));
    if (!field) return null;
    const texts = Array.from(field.querySelectorAll('input, textarea')).map(valueHelpText);
    field.querySelectorAll('.sapMToken').forEach((el) => {
      texts.push(valueHelpText(el));
      const token = byId(el.id);
      try { texts.push(String(token.getText() || ''), String(token.getKey() || '')); } catch (e) {}
    });
    return Array.from(new Set(texts.filter((text) => text !== '')));
  }
