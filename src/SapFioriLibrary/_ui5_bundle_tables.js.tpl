  // ==== Chapitre : LECTURE D'UN TABLEAU UI5 ==================================
  // Extrait de `_ui5_bundle_capture.js.tpl` le 2026-09-15 (convention #13 :
  // un chapitre par fichier). La couture est reelle : la capture sert le
  // recorder (decrire un controle pour en faire un localisateur), ceci sert
  // l'EXTRACTION (sortir le contenu d'une table avec son contrat). Les deux
  // chapitres sont concatenes dans le meme IIFE, donc `controlText` reste
  // visible de ses deux appelants.
  // ---- Lecture de table UI5 (parité avec Read Grid côté ECC) ----------------
  // Extrait le texte significatif d'un contrôle cellule, quel que soit son type.
  function controlText(c) {
    if (!c) return '';
    try {
      if (typeof c.getText === 'function' && c.getText()) return String(c.getText());
      if (typeof c.getTitle === 'function' && c.getTitle()) return String(c.getTitle());
      if (typeof c.getValue === 'function' && c.getValue() !== undefined && c.getValue() !== null && c.getValue() !== '')
        return String(c.getValue());
      if (typeof c.getNumber === 'function' && c.getNumber()) return String(c.getNumber());
      if (typeof c.getSelected === 'function') return c.getSelected() ? 'true' : 'false';
    } catch (e) {}
    // Repli DOM : `innerText` et non `textContent`. Le second COLLE les
    // morceaux d'une cellule composite, produisant une valeur qui n'existe
    // nulle part à l'écran (mesuré le 2026-09-15 sur une List Report Fiori
    // Elements : un sap.fe.macros.Field rendant description et identifiant
    // donnait « Sightseeing in New York City, New York4 133 »). `innerText`
    // respecte le rendu et sépare les deux ; le repli reste `textContent`,
    // qui seul répond sur un noeud non rendu.
    try {
      const dom = c.getDomRef && c.getDomRef();
      if (dom) return drawnText(dom);
    } catch (e) {}
    return '';
  }
  function drawnText(dom) {
    const text = dom.innerText !== undefined && dom.innerText !== null ? dom.innerText : dom.textContent;
    return String(text || '').trim();
  }
  // Le texte d'une cellule. `sap.m.ObjectIdentifier` en affiche deux, l'un sous l'autre : n'en
  // rendre qu'un perdait le titre de la ligne. Une cellule qui se remplit se lit comme un champ :
  // sa valeur interne n'est pas ce qu'on y voit (mesuré le 2026-12-30 : `2252,SGD,` pour un montant
  // de Fiori Elements en édition, `Laptops\nLaptops` pour une liste déroulante). `pending` : le champ
  // est dessiné et sa zone de saisie ne l'est pas encore.
  function cellRead(c) {
    if (!c) return { text: '', pending: false };
    if (isKind(c, 'sap.m.ObjectIdentifier'))
      return { text: [c.getTitle(), c.getText()].filter((text) => !!text).join('\n'), pending: false };
    const field = fieldState(c.getId()) || {};
    if (field.kind && field.kind !== 'shown') return { text: [].concat(field.value).join('\n'), pending: false };
    const drawn = c.getDomRef && c.getDomRef();
    const text = composedField(c) ? '' : drawn && /^sap\.fe\.macros\./.test(c.getMetadata().getName())
      ? drawnText(drawn) : controlText(c);
    return { text: text, pending: !!field.pending };
  }
  // Les colonnes d'une table et leurs en-têtes, dans l'ORDRE DES CELLULES de ses
  // lignes. Une `sap.ui.table.Table` ne donne aucune cellule à une colonne masquée
  // (personnalisation, préférence de l'utilisateur) ni sans gabarit : la compter glissait
  // chaque valeur sous l'en-tête de la voisine, en silence (mesuré le 2026-12-29).
  // Une `sap.m.Table`, elle, garde la cellule d'une colonne qu'elle n'affiche pas.
  function tableColumns(t) {
    if (typeof t.getColumns !== 'function') return [];
    const recycled = typeof t.getItems !== 'function' && typeof t.getRows === 'function';
    return (t.getColumns() || []).filter((c) => !recycled
      || ((!c.getVisible || c.getVisible()) && (!c.getTemplate || c.getTemplate())));
  }
  // Deux colonnes du même en-tête : la seconde devient `Status (2)`, comme dans une
  // grille ALV. Sans suffixe, elle écrasait la valeur de la première, en silence.
  function tableHeaders(cols) {
    const seen = Object.create(null);
    return cols.map((col, i) => {
      let h = '';
      try {
        if (typeof col.getHeader === 'function') h = controlText(col.getHeader());
        if (!h && typeof col.getLabel === 'function') h = controlText(col.getLabel());
      } catch (e) {}
      h = h || ('col' + i);
      seen[h] = (seen[h] || 0) + 1;
      return seen[h] === 1 ? h : h + ' (' + seen[h] + ')';
    });
  }
  // Une cellule que la table n'affiche pas à cette largeur : ni contrôle rendu, ni
  // emplacement dans la ligne. Son texte se lirait vide, ce qui n'est pas sa valeur.
  function cellIsHidden(row, cell, n) {
    try {
      return !cell.getDomRef() && !!row.getDomRef() && !document.getElementById(row.getId() + '-cell' + n)
        && !document.getElementById(row.getId() + '_cell' + n);
    } catch (e) { return false; }
  }
  // Une ligne de DONNÉES d'une `sap.ui.table.Table` : ni un en-tête de groupe ni un total
  // (les compter faisait dire complète une table à qui il en manquait), ni un emplacement sans
  // donnée, qu'elle dessine toujours en même nombre. La même règle pour lire et pour chercher.
  function isDataRow(t, row) {
    return !!rowModelContext(t, row) && !(typeof row.getType === 'function' && row.getType() !== 'Standard');
  }
  // Les lignes d'une table et l'agrégation qui les porte.
  function tableItems(t) {
    if (typeof t.getItems === 'function')
      return { source: 'items', rows: (t.getItems() || []).filter((row) => !(row.isGroupHeader && row.isGroupHeader())) };
    if (typeof t.getRows !== 'function') return { source: null, rows: [] };
    return { source: 'rows', rows: (t.getRows() || []).filter((row) => typeof row.getCells !== 'function'
      || isDataRow(t, row)) };
  }
  // Lit une table sap.m.Table (getItems/getCells) ou sap.ui.table.Table (getRows, lignes
  // VISIBLES seulement, virtualisation) vers une liste d'objets {en-tête: valeur}.
  // Rend un CONSTAT, pas seulement des lignes : le type du contrôle, la voie de lecture
  // employée, le nombre de lignes candidates et combien ont été écartées faute de
  // cellules. Sans ces compteurs, un contrôle qui porte bien des lignes mais ne les
  // expose pas par `getCells` (sap.ui.documentation.LightTable, mesuré 2026-08-30) est
  // indiscernable d'une table légitimement vide : l'appelant rendait alors [] en
  // silence, vert et faux. C'est `tableReadVerdict` (Python) qui tranche.
  function readTable(controlId) {
    if (!isUI5()) return null;
    const t = byId(controlId);
    if (!t) return null;
    let type = '';
    try { type = String(t.getMetadata && t.getMetadata().getName ? t.getMetadata().getName() : ''); }
    catch (e) {}
    const hasColumns = (typeof t.getColumns === 'function');
    const cols = tableColumns(t);
    const headers = tableHeaders(cols);
    const found = tableItems(t), items = found.rows, source = found.source;
    const out = [], hidden = {};
    let skipped = 0, pending = false;
    items.forEach((row) => {
      if (typeof row.getCells !== 'function') { skipped++; return; }   // en-tête de groupe
      const cells = row.getCells();
      const obj = {};
      cells.forEach((cell, i) => {
        const header = headers[i] || ('col' + i);
        const read = cellRead(cell);
        obj[header] = read.text;
        pending = pending || read.pending;
        if (obj[header] === '' && cellIsHidden(row, cell, i)) hidden[header] = true;
      });
      out.push(obj);
    });
    // Le total DÉCLARÉ voyage avec les lignes, pour que `Read Ui5 Table` puisse
    // AVERTIR quand il n'a rendu qu'une partie de la table. Rendre une lecture
    // partielle en silence est le défaut que tout ce lot combat ; ce keyword
    // garde son contrat (il rend les lignes instanciées, des suites légitimes
    // en dépendent) mais cesse d'être muet, comme la réparation de localisateur
    // qui journalise toujours ce qu'elle a fait.
    let declared = null;
    for (const nom of ['items', 'rows']) {
      let b = null;
      try { b = t.getBinding(nom); } catch (e) {}
      if (!b) continue;
      try { declared = b.getLength(); } catch (e) {}
      break;
    }
    return { type: type, source: source, hasColumns: hasColumns, headers: headers,
             candidates: items.length, skipped: skipped, declared: declared,
             hidden: Object.keys(hidden), pending: pending,
             rows: out };
  }

  // Ce qu'une table UI5 DÉCLARE contenir, par opposition à ce qu'elle a rendu.
  // La seule chose qui distingue « la table tient en N lignes » de « la lecture
  // s'est arrêtée à N lignes », et rien d'autre ne le trahit : mesuré le
  // 2026-09-15 sur une List Report Fiori Elements, `getItems()` rendait 30
  // lignes (le seuil de croissance) quand le binding en déclarait 4133, et les
  // 30 étaient parfaitement remplies. `isLengthFinal` à false signale que le
  // total lui-même est provisoire (le modèle n'a pas fini de compter), auquel
  // cas il ne borne rien et doit être rapporté comme tel.
  function tableInfo(controlId) {
    if (!isUI5()) return null;
    const t = byId(controlId);
    if (!t) return null;
    let type = '';
    try { type = String(t.getMetadata && t.getMetadata().getName ? t.getMetadata().getName() : ''); }
    catch (e) {}
    const hasColumns = (typeof t.getColumns === 'function');
    const cols = tableColumns(t);
    const headers = tableHeaders(cols);
    const found = tableItems(t), rendered = found.rows.length, source = found.source;
    let declared = null, lengthFinal = null, contexts = null, binding = '';
    for (const name of ['items', 'rows']) {
      let b = null;
      try { b = t.getBinding(name); } catch (e) {}
      if (!b) continue;
      binding = name;
      try { declared = b.getLength(); } catch (e) {}
      try { lengthFinal = (typeof b.isLengthFinal === 'function') ? b.isLengthFinal() : null; }
      catch (e) {}
      try { contexts = (b.getCurrentContexts() || []).length; } catch (e) {}
      break;
    }
    let growing = null, threshold = null;
    try { growing = (typeof t.getGrowing === 'function') ? t.getGrowing() : null; } catch (e) {}
    try { threshold = (typeof t.getGrowingThreshold === 'function') ? t.getGrowingThreshold() : null; }
    catch (e) {}
    return { type: type, source: source, binding: binding, headers: headers,
             rendered_rows: rendered, declared_rows: declared, contexts: contexts,
             length_final: lengthFinal, growing: growing, growing_threshold: threshold,
             columns: cols.length };
  }

