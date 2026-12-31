() => {
  // Le message de la barre de statut WebGUI. Le fichier DOIT commencer par la fonction
  // (voir `_webgui_grid.js.tpl`). Lecture pure, rien n'est injecté.
  //
  // La barre se reconnaît à son SID (`wnd[N]/sbar_msg`). Elle est toujours dans la page,
  // masquée quand elle est vide, et publie `messageType` et `applicationText` dans son
  // `lsdata`, un littéral JS (`\x20`, `\'`). `null` = aucune barre, donc pas de session.
  const published = (node, name) => {
    const pattern = new RegExp(name + '["\']?\\s*:\\s*(?:\'((?:[^\'\\\\]|\\\\.)*)\'|"((?:[^"\\\\]|\\\\.)*)")');
    const found = pattern.exec(node.getAttribute('lsdata') || '');
    if (!found) return '';
    return (found[1] === undefined ? found[2] : found[1]).replace(
      /\\(?:x([0-9a-f]{2})|u([0-9a-f]{4})|(.))/gi,
      (all, hex, unicode, other) =>
        (hex || unicode) ? String.fromCharCode(parseInt(hex || unicode, 16)) : other);
  };
  const bars = Array.from(document.querySelectorAll('[lsdata*="/sbar_msg"]'))
    .map(node => ({type: published(node, 'messageType'), text: published(node, 'applicationText')}));
  return bars.length ? (bars.find(bar => bar.type) || bars[0]) : null;
}
