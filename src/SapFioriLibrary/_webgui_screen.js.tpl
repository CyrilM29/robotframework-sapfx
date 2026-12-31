() => {
  // Les éléments de l'écran SAP que la page WebGUI montre. Le fichier DOIT commencer par la
  // fonction (voir `_webgui_grid.js.tpl`). Lecture pure, rien n'est injecté.
  //
  // Chaque élément publie dans son `lsdata` le SID et le TYPE que SAP GUI lui donne
  // (`GuiCTextField`, `GuiCheckBox`), et la longueur d'un champ ; sa valeur COURANTE vit dans la
  // page : le `lsdata` garde celle que SAP a envoyée. Seule la fenêtre la plus haute compte : les
  // autres attendent. La valeur d'un mot de passe ne quitte pas la page.
  const published = (node, name) => {
    const found = new RegExp('[{,\\s]["\']?' + name + '["\']?\\s*:\\s*["\']([^"\']*)["\']')
      .exec(node.getAttribute('lsdata') || '');
    return found ? found[1] : '';
  };
  const level = (sid) => Number((/^wnd\[(\d+)\]/.exec(sid) || [])[1]);
  const text = (value) => String(value || '').replace(/[\s\u00a0]+/g, ' ').trim();
  const isTrue = (node, name) => node.getAttribute(name) === 'true';

  const shown = [];
  for (const node of document.querySelectorAll('[lsdata]')) {
    const sid = published(node, 'SID');
    if (sid.indexOf('wnd[') !== 0) continue;
    const box = node.getBoundingClientRect();
    if (node.offsetParent === null || box.width <= 0 || box.height <= 0) continue;
    shown.push({ node: node, sid: sid, box: box });
  }
  const top = shown.reduce((highest, one) => Math.max(highest, level(one.sid)), 0);

  // `lsdata` est indexé, en littéral JS (`{3:'A\x2dB'}`) ou, sur les versions récentes, en JSON
  // (`{"3":"A-B"}`). Liste déroulante : 3 = sa liste, 4 = la clé choisie ; cadre : 1 = son titre ;
  // icône : 22 = le libellé qui la précède.
  const recent = (node) => /^\{\s*"/.test(node.getAttribute('lsdata') || '');
  const indexed = (node, index) => {
    const found = new RegExp('[{,]["\']?' + index + '["\']?\\s*:\\s*(?:"((?:[^"\\\\]|\\\\.)*)"|\'((?:[^\'\\\\]|\\\\.)*)\')')
      .exec(node.getAttribute('lsdata') || '');
    return found ? String(found[1] || found[2] || '').replace(/\\x([0-9a-f]{2})|\\u([0-9a-f]{4})/gi,
      (all, short, long) => String.fromCharCode(parseInt(short || long, 16))) : '';
  };
  // Une liste déroulante est toujours en `readonly`. Les anciennes versions le DÉMENTENT sur celle
  // qui se modifie (`aria-readonly="false"`), les récentes le confirment sur celle en affichage.
  const changeable = (node, type, typed) => {
    if (node.disabled || isTrue(node, 'aria-disabled') || isTrue(node, 'aria-readonly')) return false;
    if (type === 'GuiComboBox') return recent(node) || node.getAttribute('aria-readonly') === 'false';
    if (/^Gui(C?TextField|PasswordField)$/.test(type)) return typed && !node.readOnly;
    return true;
  };

  const elements = [];
  for (const one of shown) {
    const node = one.node;
    const type = published(node, 'Type');
    // Les cellules d'une grille ALV se lisent par `Read Webgui Grid`.
    if (type.indexOf('Gui') !== 0 || one.sid.indexOf('wnd[' + top + ']/usr/') !== 0
        || one.sid.indexOf('/shellcont') >= 0) continue;
    const typed = node.tagName === 'INPUT' || node.tagName === 'TEXTAREA';
    const secret = type === 'GuiPasswordField' || node.type === 'password';
    const list = type === 'GuiComboBox';
    elements.push({
      sid: one.sid, type: secret ? 'GuiPasswordField' : type, id: node.id,
      text: secret ? '' : typed ? String(node.value || '')
        : type === 'GuiBox' ? text(indexed(node, 1)) : text(node.innerText),
      tooltip: text(node.title),
      changeable: changeable(node, type, typed),
      checked: isTrue(node, 'aria-checked'),
      max_length: Number(node.getAttribute('maxlength')) || 0,
      list: list ? indexed(node, 3) : '', key: list ? indexed(node, 4) : '',
      labels: (node.getAttribute('aria-labelledby') || (type === 'GuiLabel' ? indexed(node, 22) : ''))
        .split(/\s+/).filter(Boolean),
      left: Math.round(one.box.left), top: Math.round(one.box.top),
      width: Math.round(one.box.width), height: Math.round(one.box.height)
    });
  }
  return { session: shown.length > 0, window: top, elements: elements };
}
