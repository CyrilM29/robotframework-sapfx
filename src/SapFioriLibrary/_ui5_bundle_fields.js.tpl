
  // ---- Les champs d'un écran, par leur nom (Fill / Read Ui5 Fields) ---------
  // Un champ se lit comme on le voit : le texte de la zone de saisie et non la propriété (un
  // champ `sap.ui.mdc` garde un modèle de conditions), le texte de l'entrée choisie et non sa
  // clé, les jetons un par un, une case par son état.
  const FIELDS_WITH_OWN_NAME = ['sap.m.CheckBox', 'sap.m.Switch', 'sap.m.InputBase',
                                'sap.m.SearchField', 'sap.m.Select'];
  // Un champ composé est dessiné et libellé avant de recevoir le contrôle qu'il contient.
  const COMPOSED_FIELDS = ['sap.ui.mdc.field.FieldBase', 'sap.ui.comp.smartfield.SmartField'];
  // Le champ composé que ce contrôle est, ou porte : Fiori Elements V4 l'enveloppe encore, et son
  // libellé mène à `<champ>-inner`, dessiné ou pas. Cette zone de saisie, elle, n'en porte aucun.
  function composedField(c) {
    if (COMPOSED_FIELDS.some((type) => isKind(c, type))) return c;
    const at = /^(.+?)(-inner)+$/.exec(String(called(c, 'getIdForLabel', '') || ''));
    const field = at && byId(at[1]);
    if (!field || !isKind(field, COMPOSED_FIELDS[0])) return null;
    for (let holder = field; holder; holder = called(holder, 'getParent', null)) if (holder === c) return field;
    return null;
  }

  // Des boutons radio posés côte à côte sans groupe : UI5 donne le libellé au premier.
  function choiceButtons(c) {
    if (isKind(c, 'sap.m.RadioButtonGroup')) return c.getButtons() || [];
    if (isKind(c, 'sap.m.SegmentedButton')) return c.getItems() || [];
    if (!isKind(c, 'sap.m.RadioButton') || !attachedNames(labelEnablement(), c).length) return null;
    const near = [];
    registryForEach((o) => {
      if (isKind(o, 'sap.m.RadioButton') && o.getParent() === c.getParent()
          && o.getGroupName() === c.getGroupName()) near.push(o);
    });
    return near;
  }
  function choiceEntries(c, buttons) {
    let key = null;
    try { key = isKind(c, 'sap.m.SegmentedButton') ? String(c.getSelectedItem()) : null; } catch (e) {}
    // L'entrée d'un `SegmentedButton` n'est pas dessinée : son bouton l'est.
    return buttons.map((b) => ({
      id: visibleDomId(b.getId()) || visibleDomId(b.getId() + '-button'), text: shownName(b.getText ? b.getText() : ''),
      selected: key === null ? !!(b.getSelected && b.getSelected()) : String(b.getId()) === key,
    }));
  }
  function shownText(c, root) {
    try {
      if (isKind(c, 'sap.m.RatingIndicator') || isKind(c, 'sap.m.Slider')) return String(c.getValue());
      if (isKind(c, 'sap.m.ObjectNumber')) return wsCollapse((c.getNumber() || '') + ' ' + (c.getUnit() || c.getNumberUnit() || ''));
      if (typeof c.getText === 'function') return wsCollapse(c.getText());
    } catch (e) {}
    const copy = root.cloneNode(true);
    copy.querySelectorAll('.sapUiPseudoInvisibleText,.sapUiInvisibleText,[aria-hidden="true"]')
      .forEach((n) => n.remove());
    return wsCollapse(copy.textContent);
  }
  function isoDay(c) {
    let day = null;
    try { day = c.getDateValue(); } catch (e) {}
    if (!day || isNaN(day.getTime())) return '';
    const two = (n) => ('0' + n).slice(-2);
    return ('000' + day.getFullYear()).slice(-4) + '-' + two(day.getMonth() + 1) + '-' + two(day.getDate());
  }
  function called(c, getter, otherwise) {
    try { return typeof c[getter] === 'function' ? c[getter]() : otherwise; } catch (e) { return otherwise; }
  }
  function fieldState(id) {
    if (!isUI5()) return null;
    const outer = byId(String(id));
    if (!outer || !outer.getDomRef()) return { missing: true };
    const c = touchedControl(outer);
    const root = c.getDomRef();
    const out = {
      pending: c === outer && !!composedField(c),
      id: String(c.getId()), type: String(c.getMetadata().getName()), kind: 'shown', changeable: false, value: '',
      state: String(called(c, 'getValueState', '') || 'None'),
      state_text: String(called(c, 'getValueStateText', '') || ''),
      value_help: !!called(c, 'getShowValueHelp', false),
    };
    const checked = checkedState(out.id);
    const buttons = choiceButtons(c);
    if (buttons) {
      out.kind = 'choice'; out.changeable = isChangeable(c); out.entries = choiceEntries(c, buttons);
      out.value = (out.entries.find((e) => e.selected) || {}).text || '';
      return out;
    }
    if (checked && checked.supported) {
      out.kind = 'checked'; out.changeable = checked.changeable; out.value = checked.checked;
      return out;
    }
    const list = dropdownState(out.id);
    if (list && list.supported) {
      out.kind = 'list'; out.changeable = list.changeable; out.multiple = list.multiple;
      const chosen = list.entries.filter((e) => e.selected).map((e) => wsCollapse(e.text));
      out.value = list.multiple ? chosen : (wsCollapse(called(c, 'getValue', '')) || chosen[0] || '');
      return out;
    }
    const input = root.matches('input,textarea') ? root : root.querySelector('input:not([type=hidden]),textarea');
    if (!input || isKind(c, 'sap.m.Slider')) { out.value = shownText(c, root); return out; }
    out.changeable = isChangeable(c) && !input.readOnly && !input.disabled;
    if (typeof c.getTokens === 'function') {
      out.kind = 'tokens';
      out.value = (c.getTokens() || []).map((t) => wsCollapse(t.getText()));
      // Un texte tapé qui n'est pas devenu un jeton est aussi une valeur du champ : la barre de
      // filtres d'une application SAP Fiori elements V2 cherche avec lui.
      out.tokens = out.value.length;
      out.typed = wsCollapse(input.value);
      if (out.typed) out.value.push(out.typed);
      const active = document.activeElement;
      out.focus = active === input ? 'input' : active && root.contains(active) ? 'token' : '';
      return out;
    }
    out.kind = isKind(c, 'sap.m.DatePicker') && !isKind(c, 'sap.m.DateRangeSelection') ? 'date' : 'text';
    if (out.kind === 'date') out.iso = isoDay(c);
    out.value = input.type === 'password' && input.value ? '***' : wsCollapse(input.value);
    return out;
  }
  function statesOf(ids) { return ids.map(fieldState).filter((state) => state && !state.missing); }
  // Tout champ que l'écran nomme, dans son ordre ; sous un dialogue ouvert, les siens seuls.
  function allFields(containedIn) {
    if (!isUI5()) return null;
    const scope = containedIn ? containerDom(containedIn) : null;
    if (containedIn && !scope) return [];
    const labels = {}, own = {};
    eachNamedControl((c, names, isLabel) => {
      if (scope && !scope.contains(c.getDomRef())) return;
      if (isLabel) labels[String(c.getId())] = names[0];
      else if (FIELDS_WITH_OWN_NAME.some((type) => isKind(c, type))) own[String(c.getId())] = names[0];
    });
    const named = Object.assign(own, labels);
    return statesOf(reachableNodes(Object.keys(named)))
      .map((state) => Object.assign(state, { label: named[state.id] }));
  }
  // Les champs qui répondent à chacun des noms, désignés comme par `label=`.
  function namedFields(payload) {
    if (!isUI5()) return null;
    const wanted = JSON.parse(payload);
    const scope = wanted.containedIn ? containerDom(wanted.containedIn) : null;
    if (wanted.containedIn && !scope) return wanted.names.map(() => []);
    return wanted.names.map((name) => statesOf(reachableNodes(Object.keys(controlsNamed(name))
      .filter((id) => !scope || scope.contains(document.getElementById(id))))));
  }
