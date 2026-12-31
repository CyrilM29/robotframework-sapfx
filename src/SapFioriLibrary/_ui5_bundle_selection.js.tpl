
  // ---- Cases, interrupteurs et onglets (Set Ui5 Checked State, Select Ui5 Tab By Key) ----
  // L'état binaire d'un contrôle porte un nom par type (`selected`, `state`,
  // `pressed`), et l'endroit à cliquer aussi : la case ou le curseur, car le milieu
  // d'une case étirée à la largeur du formulaire tombe à côté de son libellé. Un
  // bouton radio, lui, écoute sur toute sa surface, et son rond est un cercle SVG
  // vide jusqu'en 1.120 au moins : cliquer son centre touche le dessin d'en dessous.
  const CHECKABLE = [
    { type: 'sap.m.Switch', property: 'State', part: '-switch' },
    { type: 'sap.m.ToggleButton', property: 'Pressed', part: '' },
    { type: 'sap.m.RadioButton', property: 'Selected', part: '', only_on: true },
    { type: 'sap.m.CheckBox', property: 'Selected', part: '-CbBg' },
  ];
  function identifyControl(id) {
    const c = byId(String(id));
    if (!c) return { control: null, out: { missing: true } };
    let type = '';
    try { type = String(c.getMetadata().getName()); } catch (e) {}
    return { control: c, out: { id: String(c.getId()), type: type, supported: false } };
  }
  function isChangeable(c) {
    return !(c.getEnabled && !c.getEnabled()) && !(c.getEditable && !c.getEditable())
      && !(c.getDisplayOnly && c.getDisplayOnly());
  }
  function checkedState(id) {
    if (!isUI5()) return null;
    const found = identifyControl(id);
    const c = found.control, out = found.out;
    const kind = c && CHECKABLE.find((k) => typeof c.isA === 'function' && c.isA(k.type));
    if (!kind) return out;
    out.supported = true;
    out.only_on = !!kind.only_on;
    out.changeable = isChangeable(c);
    // Une case n'est « partielle » que cochée : décochée, UI5 garde la propriété et ne
    // l'affiche plus.
    const on = !!c['get' + kind.property]();
    out.partial = on && !!(c.getPartiallySelected && c.getPartiallySelected());
    out.checked = on && !out.partial;
    out.target = visibleDomId(out.id + kind.part) || out.id;
    // UI5 change la propriété d'abord et redessine après : tant que l'attribut d'accessibilité
    // dit autre chose, l'écran montre encore l'ancien état.
    const root = document.getElementById(out.id), states = '[aria-checked],[aria-pressed]';
    const node = root && (root.matches(states) ? root : root.querySelector(states));
    out.shown = node ? node.getAttribute('aria-checked') || node.getAttribute('aria-pressed') || '' : '';
    out.painted = !out.shown || out.shown === (out.partial ? 'mixed' : String(out.checked));
    return out;
  }
  // Les onglets d'une barre, sous-onglets compris. Un onglet se désigne par sa
  // clé ; sans clé, UI5 prend son identifiant pour clé (`getSelectedKey` le
  // rend). Un onglet qui n'a plus de place dans la barre vit dans un menu, où
  // il est représenté par une COPIE : la copie porte l'identifiant de
  // l'original suivi d'un suffixe, c'est ce lien qui la désigne.
  function tabRowId(tabId) {
    const rows = document.querySelectorAll('.sapMITBSelectItem, [role="menuitem"]');
    for (let i = 0; i < rows.length; i++) {
      if (String(rows[i].id).indexOf(tabId + '-') === 0 && wcVisible(rows[i])) return String(rows[i].id);
    }
    return '';
  }
  function tabBarState(id) {
    if (!isUI5()) return null;
    const found = identifyControl(id);
    const c = found.control, out = found.out;
    if (!c || typeof c.isA !== 'function') return out;
    const whole = c.isA('sap.m.IconTabBar');
    out.supported = whole || c.isA('sap.m.IconTabHeader');
    if (!out.supported) return out;
    const overflow = (whole ? out.id + '--header' : out.id) + '-overflow';
    out.selected = String(c.getSelectedKey() || '');
    // Une barre repliée garde son onglet choisi, contenu caché.
    out.expanded = !whole || !(c.getExpandable && c.getExpandable()) || !c.getExpanded || !!c.getExpanded();
    out.tabs = [];
    const add = (item, opener, depth) => {
      if (typeof item.getKey !== 'function') return;          // un séparateur
      const tabId = String(item.getId());
      const subs = (typeof item.getItems === 'function' && item.getItems()) || [];
      out.tabs.push({
        key: String(item.getKey() || ''), id: tabId, text: String(item.getText ? item.getText() : ''),
        enabled: !(item.getEnabled && !item.getEnabled()), visible: !(item.getVisible && !item.getVisible()),
        parent: subs.length > 0, row: tabRowId(tabId), opener: opener(),
        // Un onglet à sous-onglets porte à côté de son texte le bouton qui les déplie : sur
        // un texte court, le milieu de l'onglet tombe sur ce bouton.
        shown: depth ? '' : (subs.length && visibleDomId(tabId + '-text')) || visibleDomId(tabId),
      });
      subs.forEach((sub) => add(sub,
        () => visibleDomId(tabId + '-expandButton') || visibleDomId(tabId) || visibleDomId(overflow), depth + 1));
    };
    (c.getItems() || []).forEach((item) => add(item, () => visibleDomId(overflow), 0));
    return out;
  }
