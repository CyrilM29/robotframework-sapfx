
  // ---- Listes déroulantes (Select Ui5 Dropdown Entry By Key) ----------------
  // Un `sap.m.Select`, un `sap.m.ComboBox` et un `sap.m.MultiComboBox` portent
  // la même API d'entrées (`getItems`, `getKey`) et d'ouverture (`isOpen`),
  // mais pas le même rendu : l'entrée d'un Select EST l'élément de la liste
  // ouverte, celle des deux autres y est représentée par une ligne distincte,
  // que le contrôle range dans les données de l'entrée. C'est ce lien qui
  // désigne la ligne à cliquer sans passer par son texte, traduit et parfois
  // partagé par deux entrées. Le NOM de cette donnée change d'une version à
  // l'autre (`sapMComboBoxBaseListItem` en 1.71, `InputWithSuggestionsListItem`
  // en 1.120 et après) : elle se reconnaît à sa valeur, une ligne de liste.
  function visibleDomId(id) {
    const el = id ? document.getElementById(id) : null;
    return (el && wcVisible(el)) ? String(id) : '';
  }
  function dropdownRowId(item) {
    let row = null;
    try {
      const linked = item.data() || {};
      row = Object.keys(linked).map((k) => linked[k])
        .find((v) => v && typeof v.isA === 'function' && v.isA('sap.m.ListItemBase'));
    } catch (e) {}
    try { return visibleDomId(String((row && row.getId ? row : item).getId())); }
    catch (e) { return ''; }
  }
  // Une entrée vaut par sa sélection RÉELLE (`getSelectedItem(s)`) : une clé
  // vide est une entrée valable, que `getSelectedKey` ne distingue pas de
  // l'absence de sélection.
  function dropdownSelectedItems(c) {
    let items = [];
    try {
      if (typeof c.getSelectedItems === 'function') items = c.getSelectedItems() || [];
      else { const one = c.getSelectedItem ? c.getSelectedItem() : null; items = one ? [one] : []; }
    } catch (e) {}
    return items;
  }
  function dropdownState(id) {
    if (!isUI5()) return null;
    const c = byId(String(id));
    if (!c) return { missing: true };
    const out = { id: String(c.getId()), type: '', supported: false };
    try { out.type = String(c.getMetadata().getName()); } catch (e) {}
    out.supported = typeof c.getItems === 'function' && typeof c.isOpen === 'function'
      && (typeof c.getSelectedKey === 'function' || typeof c.getSelectedKeys === 'function');
    if (!out.supported) return out;
    out.multiple = typeof c.getSelectedKeys === 'function';
    out.changeable = !(c.getEnabled && !c.getEnabled()) && !(c.getEditable && !c.getEditable());
    out.open = !!c.isOpen();
    out.opener = visibleDomId(out.id + '-arrow') || out.id;
    const chosen = dropdownSelectedItems(c);
    out.selected = chosen.map((i) => String(i.getKey()));
    out.entries = [];
    (c.getItems() || []).forEach((item) => {
      if (!item || typeof item.getKey !== 'function') return;
      try { if (item.getMetadata().getName() === 'sap.ui.core.SeparatorItem') return; } catch (e) {}
      out.entries.push({
        key: String(item.getKey()), text: String(item.getText ? item.getText() : ''),
        selected: chosen.indexOf(item) !== -1,
        enabled: !(item.getEnabled && !item.getEnabled()),
        row: out.open ? dropdownRowId(item) : '',
      });
    });
    return out;
  }
