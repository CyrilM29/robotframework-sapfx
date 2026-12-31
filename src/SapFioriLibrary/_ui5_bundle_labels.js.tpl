
  // ---- Désigner un contrôle par le nom qu'on lui voit (label=) --------------
  // Un champ porte son libellé à côté de lui, un bouton ou un lien porte le sien, une icône
  // ne le montre qu'en info-bulle, un champ de recherche en texte d'invite. UI5 tient lui-même
  // le lien libellé vers champ (`LabelEnablement`, de la 1.71 à la 2.x) : ni la place sur
  // l'écran, ni l'identifiant du libellé n'entrent en jeu.
  const NAMED_BY_THEIR_TEXT = [
    ['sap.m.Button', 'getText'], ['sap.m.Link', 'getText'], ['sap.m.CheckBox', 'getText'],
    ['sap.m.RadioButton', 'getText'], ['sap.m.IconTabFilter', 'getText'],
    ['sap.m.SegmentedButtonItem', 'getText'], ['sap.m.GenericTile', 'getHeader'],
    ['sap.m.StandardListItem', 'getTitle'], ['sap.m.ObjectListItem', 'getTitle'],
    ['sap.m.ActionListItem', 'getText'], ['sap.m.MenuItem', 'getText'],
    ['sap.ui.unified.MenuItem', 'getText'], ['sap.tnt.NavigationListItem', 'getText'],
  ];
  const NAMED_BY_A_HINT = ['sap.m.InputBase', 'sap.m.SearchField', 'sap.m.Select', 'sap.ui.core.Icon'];

  function isKind(c, type) {
    try { return typeof c.isA === 'function' && c.isA(type); } catch (e) { return false; }
  }
  // Le nom tel qu'on le lit : sans l'étoile d'un champ obligatoire, sans les deux-points, sans
  // les caractères invisibles qu'un texte traduit porte pour ses coupures.
  function shownName(text) {
    return wsCollapse(String(text == null ? '' : text).replace(/[\u00AD\u200B-\u200F\u2060\uFEFF]/g, ''))
      .replace(/[\s:\uFF1A*]+$/, '');
  }
  function nameMatcher(want) {
    const rx = /^\/(.+)\/([a-z]*)$/.exec(String(want));
    if (rx && rx[1].length <= MATCH_PROPS_MAX_PATTERN_LENGTH) {
      try { const re = new RegExp(rx[1], rx[2].replace('g', '')); return (name) => re.test(name); } catch (e) {}
    }
    const exact = shownName(want).toLowerCase();
    return (name) => name.toLowerCase() === exact;
  }
  function shownNode(node) { return !!node && wcVisible(node); }
  // L'en-tête d'une page SAP Fiori porte la barre de filtres d'une liste. UI5 le replie quand on
  // descend, ou quand les lignes arrivent. Ce qu'il porte garde son nom et sa valeur : un clic le
  // montre, et le même test ne doit pas dépendre de la hauteur de la fenêtre.
  function foldedHeaders() {
    return Array.from(document.querySelectorAll('[id$="-expandBtn"]')).filter(shownNode).map((button) => {
      const title = byId(button.id.replace(/-expandBtn$/, ''));
      const page = isKind(title, 'sap.f.DynamicPageTitle') ? called(title, 'getParent', null) : null;
      const parts = [].concat(called(page, 'getHeader', null) || called(page, 'getHeaderContent', null) || []);
      return { button: String(button.id), parts: parts.map((part) => called(part, 'getDomRef', null)).filter(Boolean) };
    });
  }
  // Pour chaque identifiant, le bouton qui déplie l'en-tête où il se trouve, ou ''.
  function foldedHeaderButtons(ids) {
    const folded = isUI5() ? foldedHeaders() : [];
    return ids.map((id) => {
      const node = folded.length ? document.getElementById(String(id)) : null;
      const header = node && folded.find((h) => h.parts.some((part) => part.contains(node)));
      return header ? header.button : '';
    });
  }
  // À l'écran, ou à un clic de l'être : dans un en-tête replié, sauf ce que l'application y masque.
  function namedNode(node, folded) {
    if (!node || shownNode(node)) return !!node;
    const header = (folded || foldedHeaders()).find((h) => h.parts.some((part) => part.contains(node)));
    for (let el = header ? node : null; el && !header.parts.includes(el); el = el.parentElement)
      if (window.getComputedStyle(el).display === 'none') return false;
    return !!header;
  }
  function labelEnablement() {
    try {
      return sap.ui.require('sap/ui/core/LabelEnablement') || (sap.ui.core && sap.ui.core.LabelEnablement) || null;
    } catch (e) { return null; }
  }
  function attachedNames(enablement, c, folded) {
    let ids = [];
    try { ids = enablement ? enablement.getReferencingLabels(c) || [] : []; } catch (e) {}
    return ids.map((id) => {
      const node = document.getElementById(id), label = byId(id);
      if (!namedNode(node, folded)) return '';
      let text = '';
      try { text = label && label.getText ? label.getText() : ''; } catch (e) {}
      return shownName(text || node.textContent);
    }).filter(Boolean);
  }
  // Un champ composé (`sap.ui.mdc.Field`, un `SmartField`) porte le libellé, et contient le
  // contrôle que l'on remplit ou que l'on lit. UI5 sait lequel : c'est là que mène un clic
  // sur le libellé.
  function touchedControl(c) {
    let node = null;
    try { node = document.getElementById(c.getIdForLabel()); } catch (e) {}
    const root = c.getDomRef();
    while (node && node !== root && root.contains(node)) {
      const inner = node.id ? byId(node.id) : null;
      if (inner && inner !== c && namedNode(node)) return inner;
      node = node.parentElement;
    }
    return c;
  }
  function ownNames(c, root) {
    const names = [];
    const named = NAMED_BY_THEIR_TEXT.find((k) => isKind(c, k[0]));
    if (!named && !NAMED_BY_A_HINT.some((type) => isKind(c, type))) return names;
    try { if (named && typeof c[named[1]] === 'function') names.push(c[named[1]]()); } catch (e) {}
    const own = names.map(shownName).filter(Boolean);
    if (own.length) return own;
    try { if (c.getPlaceholder) names.push(c.getPlaceholder()); } catch (e) {}
    const inner = root.querySelector('input,textarea');
    [root, inner].forEach((node) => {
      if (node) names.push(node.getAttribute('title'), node.getAttribute('aria-label'));
    });
    return names.map(shownName).filter(Boolean);
  }
  // Chaque contrôle que l'écran nomme et ses noms, le champ composé et le contrôle qu'on y touche compris.
  function eachNamedControl(visit) {
    const enablement = labelEnablement(), folded = foldedHeaders();
    registryForEach((c) => {
      try {
        const root = c.getDomRef();
        if (!namedNode(root, folded)) return;
        const attached = attachedNames(enablement, c, folded);
        if (attached.length) {
          visit(c, attached, true);
          const touched = touchedControl(c);
          if (touched !== c) visit(touched, attached, true);
        }
        const own = ownNames(c, root);
        if (own.length) visit(c, own, false);
      } catch (e) {}
    });
  }
  function controlsNamed(want) {
    const matches = nameMatcher(want), found = {};
    eachNamedControl((c, names) => { if (names.some(matches)) found[String(c.getId())] = true; });
    return found;
  }
  // Les nœuds des fenêtres ouvertes, la plus haute d'abord.
  function openWindowNodes() {
    let open = [];
    try {
      const manager = sap.ui.require('sap/m/InstanceManager') || (sap.m && sap.m.InstanceManager);
      open = (manager.getOpenDialogs() || []).concat(manager.getOpenPopovers() || []);
    } catch (e) {}
    const depth = (node) => Number(window.getComputedStyle(node).zIndex) || 0;
    return open.map((w) => { try { return w.getDomRef(); } catch (e) { return null; } })
      .filter(shownNode).sort((a, b) => depth(b) - depth(a));
  }
  // Un nom désigne le contrôle le plus intérieur, dans la fenêtre du dessus quand elle en
  // porte un : ce que recouvre un dialogue ne se touche pas. L'ordre est celui de l'écran.
  function reachableNodes(ids) {
    let nodes = ids.map((id) => document.getElementById(id)).filter(Boolean);
    nodes = nodes.filter((node) => !nodes.some((other) => other !== node && node.contains(other)));
    const top = openWindowNodes().find((win) => nodes.some((node) => win.contains(node)));
    if (top) nodes = nodes.filter((node) => top.contains(node));
    nodes.sort((a, b) => (a.compareDocumentPosition(b) & 4 ? -1 : 1));
    return nodes.map((node) => String(node.id));
  }
  // Ce que la page donne à lire : pour le message d'un nom introuvable.
  function visibleNames() {
    if (!isUI5()) return null;
    const attached = [], own = [];
    eachNamedControl((c, names, isLabel) => (isLabel ? attached : own).push(...names));
    return Array.from(new Set(attached.concat(own)));
  }
  function describeControls(ids) {
    return (ids || []).map((id) => {
      const c = byId(String(id));
      let type = '';
      try { type = String(c.getMetadata().getName()); } catch (e) {}
      return { id: String(id), type: type };
    });
  }
