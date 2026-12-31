"""Localisateurs « humains » SAP GUI : résolution par libellé visible et géométrie.

Idée portée de RoboSAPiens (imbus, Apache-2.0, attribution dans NOTICE) : cibler
un contrôle comme un humain le décrit (« le champ à droite du libellé Table »,
« le bouton Exécuter ») au lieu d'un id technique ``wnd[0]/usr/ctxt...``. Un
libellé survit aux renumérotations de sous-écrans qui cassent les ids ; c'est à
la fois un langage de test lisible ET une ancre de réparation pour le healing.

Deux différences délibérées avec RoboSAPiens :

* **l'ambiguïté est détectée, jamais tranchée en silence** (eux retournent le
  premier match, faiblesse assumée dans leur TODO) : le résolveur retourne TOUS
  les matches de l'étape gagnante, l'appelant échoue avec la liste si besoin ;
* **les tolérances géométriques sont paramétrables** (chez eux codées en dur),
  car sensibles au thème/zoom/DPI ; les défauts reprennent leurs valeurs
  éprouvées.

Grammaire de ``resolve_semantic`` (étendue au-delà du sous-ensemble initial,
toujours réimplémentée sur notre modèle de perception, jamais portée verbatim) :

* ``libellé``        : cascade, élément ancré au libellé (à droite **ou** en
  dessous, en une seule étape : deux directions qui désignent des éléments
  différents sont une ambiguïté à remonter, pas une préférence à trancher),
  sinon élément dont le texte propre correspond (boutons, cases, onglets, jamais
  un champ de saisie : son texte est sa valeur), sinon tooltip,
  sinon le champ SEUL dans un cadre qui porte ce titre (``GuiBox`` « Note » de
  ``SEPM_SO`` ; un cadre à plusieurs contrôles nomme un groupe, jamais un champ),
  sinon le champ qui SUIT la case ou le bouton radio de ce texte, ou celui que
  désignent ensemble son libellé et l'icône posée entre les deux, ``From Date``
  (:mod:`sapfx_common._semantic_followers`) ;
* ``@ libellé``      : uniquement l'élément SOUS le libellé ;
* ``gauche @ haut``  : intersection, à droite de ``gauche`` ET sous ``haut``
  (grilles de champs, séparateur `` @ `` entouré d'espaces) ;
* ``= contenu``      : élément par son texte propre exact, la seule forme qui
  désigne un champ ou une liste déroulante par sa VALEUR ;
* ``N @ libellé``    : le N-ième champ (1-based) de la **grille verticale**
  alignée sous ``libellé`` (``N`` entier positif), trié par proximité
  (``position (1,2,..) @ label`` chez RoboSAPiens) ;
* ``libellé @ N``    : le N-ième champ (1-based) de la **grille horizontale**
  alignée à droite de ``libellé`` (leur ``label @ position (1,2,..)``) ;
* ``ancre >> reste``  : réduit d'abord l'univers de résolution au **voisinage**
  du libellé ``ancre``, ou de la case ou du bouton radio de ce texte (unique
  sur tout l'écran, sinon aucun match), ou à l'INTÉRIEUR du cadre dessiné (``GuiBox``) qui porte ce titre,
  puis résout ``reste`` récursivement dans ce seul voisinage, avec n'importe
  quelle forme ci-dessus, y compris un nouveau ``>>``. Couvre leurs deux cas
  « libellé non-unique ailleurs mais proche d'une ancre unique » et « champ
  sans libellé propre, identifié par son tooltip (l'équivalent F1) près d'une
  ancre unique ». Entre plusieurs réponses, celle de la LIGNE du libellé
  l'emporte quand elle est seule. Le voisinage est la bounding box de l'ancre
  étendue de ``scope_radius`` px (défaut :data:`SCOPE_RADIUS`) : contrairement aux
  tolérances d'alignement (du bruit de rendu), ce rayon exprime une
  **intention** (« jusqu'où s'étend ce que j'appelle le voisinage ») et se
  passe donc en paramètre quand la région visée dépasse le défaut ; un ``>>``
  imbriqué hérite du même rayon. :func:`scope_hint` diagnostique un échec de
  portée (ancre absente, ambiguë, ou voisinage trop étroit) pour des erreurs
  auto-corrigibles.

``exact=False`` (défaut) : correspondance par **préfixe**, insensible à la casse,
l'équivalent du ``~`` RoboSAPiens, pensé pour les tooltips SAP qui finissent
par le raccourci clavier (``Exécuter (F8)``).

Module pur (géométrie sur :class:`~sapfx_common.object_tree.ScreenElement`),
typé, testé hors SAP.
"""
from __future__ import annotations

from typing import Optional, Sequence

from ._semantic_followers import by_follower
from ._semantic_frames import by_frame_title, frame_titles_of, single_field_frames
from ._semantic_labels import as_sap_says, attached_fields, label_ids
from ._semantic_match import (  # noqa: F401  (re-exports : API publique stable)
    ALIGN_TOLERANCE,
    MAX_GEOMETRY_SCALE,
    MAX_HORIZONTAL_GAP,
    MAX_ROW_GAP,
    MAX_VERTICAL_GAP,
    REFERENCE_FIELD_HEIGHT,
    SCOPE_RADIUS,
    _SCOPE_SEPARATOR,
    _STRUCTURAL_TYPES,
    SemanticMatch,
    _anchored,
    _as_position,
    _below_gap,
    _by_own_text,
    _dedupe_sorted,
    _grid_column,
    _grid_row,
    _right_of_gap,
    _row_gap,
    _target_filter,
    geometry_scale,
    is_label,
    scaled,
    text_matches,
)
from ._semantic_scope import on_the_line_of, scope_anchors, scope_hint, scope_of  # noqa: F401
from .object_tree import ScreenElement


def resolve_semantic(elements: Sequence[ScreenElement], locator: str,
                     types: Optional[Sequence[str]] = None, exact: bool = False,
                     align_tolerance: int = ALIGN_TOLERANCE,
                     max_horizontal_gap: int = MAX_HORIZONTAL_GAP,
                     max_vertical_gap: int = MAX_VERTICAL_GAP,
                     changeable_only: bool = False,
                     scope_radius: Optional[int] = None,
                     _scale: Optional[float] = None,
                     max_row_gap: int = MAX_ROW_GAP,
                     _screen: Optional[Sequence[ScreenElement]] = None,
                     _labels: Optional[frozenset[str]] = None
                     ) -> list[SemanticMatch]:
    """Résout un localisateur humain sur la liste des contrôles de l'écran.

    Retourne TOUS les matches de la première étape qui en produit (voir la
    grammaire dans l'en-tête du module), dédupliqués par élément, triés par
    (distance, id). C'est à l'appelant d'exiger l'unicité et de formuler
    l'erreur (liste des candidats) : ce module ne tranche jamais en silence.

    ``changeable_only=True`` restreint les **cibles** (jamais les ancres) aux
    éléments modifiables : le contrat d'une saisie. Indispensable aux positions
    de grille : sans lui, le « to » en lecture seule d'un selection screen
    compterait comme position et ``libellé @ 2`` désignerait le séparateur au
    lieu de la borne HIGH (constaté live sur SE16/T000).

    ``scope_radius`` (px) étend le voisinage de l'opérateur ``>>`` au-delà du
    défaut :data:`SCOPE_RADIUS` : une intention (« le voisinage que je vise »),
    pas une tolérance de rendu ; hérité par les ``>>`` imbriqués. Il est sans
    effet quand l'ancre est le titre d'un cadre dessiné : la portée est alors
    l'intérieur du cadre.

    Toutes les distances (tolérances ET rayon) s'entendent à l'ÉCHELLE DE
    RÉFÉRENCE (rendu 100 %) et sont portées à l'échelle de rendu mesurée sur
    l'écran lui-même (:func:`geometry_scale`) : un poste à DPI élevé, une
    session RDP ou un zoom multiplient la géométrie que rend SAP GUI, et des
    tolérances fixes n'y rattachaient plus aucun libellé. ``_scale`` (privé)
    transmet l'échelle déjà calculée aux appels internes, sans la remesurer
    sur un sous-ensemble ni la cumuler.

    La voie « à droite » a un repli (``max_row_gap``, :data:`MAX_ROW_GAP`) :
    sans champ à moins de ``max_horizontal_gap``, le plus proche sur la même
    ligne, si rien ne s'intercale (libellé court devant une colonne de
    champs). ``_screen`` et ``_labels`` (privés) transmettent l'écran ENTIER et
    ses libellés à un ``>>`` : le contenu d'un cadre et la nature d'un texte
    verrouillé se jugent sur l'écran, jamais sur un voisinage."""
    locator = (locator or "").strip()
    if not locator:
        return []
    screen = elements if _screen is None else _screen
    labels = label_ids(screen) if _labels is None else _labels
    scale = geometry_scale(elements) if _scale is None else _scale
    align_tolerance = scaled(align_tolerance, scale)
    max_horizontal_gap = scaled(max_horizontal_gap, scale)
    max_vertical_gap = scaled(max_vertical_gap, scale)
    max_row_gap = scaled(max_row_gap, scale)
    if _SCOPE_SEPARATOR in locator:
        anchor_text, rest = (part.strip() for part in locator.split(_SCOPE_SEPARATOR, 1))
        radius = scaled(scope_radius if scope_radius is not None else SCOPE_RADIUS,
                        scale)
        anchors = scope_anchors(elements, labels, anchor_text, exact)
        if len(anchors) != 1 or not rest:
            return []
        neighborhood = scope_of(elements, anchors[0], radius)
        if not neighborhood:
            return []
        # Récursion dans le seul voisinage de l'ancre : `reste` accepte
        # n'importe quelle forme de la grammaire (y compris un `>>` imbriqué,
        # qui hérite du même rayon). Tolérances et échelle transmises telles
        # qu'elles ont été reçues : l'échelle est fixée par l'écran entier,
        # jamais remesurée sur le voisinage (qui pourrait n'avoir aucun champ).
        matches = resolve_semantic(neighborhood, rest, types=types, exact=exact,
                                   align_tolerance=align_tolerance,
                                   max_horizontal_gap=max_horizontal_gap,
                                   max_vertical_gap=max_vertical_gap,
                                   changeable_only=changeable_only,
                                   scope_radius=scope_radius, _scale=1.0,
                                   max_row_gap=max_row_gap, _screen=screen,
                                   _labels=labels)
        return on_the_line_of(matches, anchors[0], align_tolerance)
    if locator.startswith("="):
        content = locator[1:].strip()
        return _dedupe_sorted(
            SemanticMatch(el, "content")
            for el in _target_filter(elements, types, changeable_only)
            if text_matches(el.text, content, exact=True))
    if locator.startswith("@"):
        return _anchored(elements, labels, locator[1:].strip(), "below-label",
                         types, exact, align_tolerance, max_vertical_gap,
                         changeable_only)
    if " @ " in locator:
        left_part, right_part = (part.strip() for part in locator.split(" @ ", 1))
        right_position = _as_position(right_part)
        if right_position is not None:
            row = _grid_row(elements, labels, left_part, right_position, types, exact,
                            align_tolerance, changeable_only)
            return row or (by_follower(elements, left_part, types, exact, changeable_only)
                           if right_position == 1 else [])
        left_position = _as_position(left_part)
        if left_position is not None:
            return _grid_column(elements, labels, right_part, left_position, types, exact,
                                align_tolerance, changeable_only)
        left_label, top_label = left_part, right_part
        rights = {m.element.id: m for m in _anchored(
            elements, labels, left_label, "right-of-label", types, exact,
            align_tolerance, max_horizontal_gap, changeable_only, max_row_gap)}
        belows = {m.element.id: m for m in _anchored(
            elements, labels, top_label, "below-label", types, exact,
            align_tolerance, max_vertical_gap, changeable_only)}
        return _dedupe_sorted(
            SemanticMatch(rights[eid].element, "intersection",
                          rights[eid].anchor,
                          rights[eid].distance + belows[eid].distance)
            for eid in rights.keys() & belows.keys())
    # étape ancrée : droite ET dessous ensemble ; si les deux directions
    # désignent des éléments différents, c'est une ambiguïté (remontée à
    # l'appelant), jamais une préférence implicite ; le même élément atteint
    # par les deux voies est naturellement dédupliqué. Un libellé aligné sous
    # l'ancre nomme la ligne suivante : il ne concurrence pas le champ de droite.
    right = _anchored(elements, labels, locator, "right-of-label", types, exact,
                      align_tolerance, max_horizontal_gap, changeable_only,
                      max_row_gap)
    below = _anchored(elements, labels, locator, "below-label", types, exact,
                      align_tolerance, max_vertical_gap, changeable_only)
    if right:
        below = [match for match in below if match.element.id not in labels]
    said = attached_fields(elements, labels, locator, types, exact)
    if right or below:
        return as_sap_says(_dedupe_sorted(right + below), said, changeable_only)
    frames = single_field_frames(screen)
    # Un cadre n'est pas une cible : rien ne s'y clique ni ne s'y saisit. Celui
    # qui ne contient qu'un champ s'efface devant ce champ, sauf si l'appelant
    # demande le type GuiBox.
    framed = {frame.id for frame, _ in frames} if types is None else set()
    for attr in ("text", "tooltip"):
        matches = [m for m in _by_own_text(elements, labels, locator, attr, types, exact,
                                           changeable_only)
                   if m.element.id not in framed]
        if matches:
            return matches
    # En DERNIER, exprès : aucun localisateur qui désignait déjà un contrôle ne
    # change de cible parce que SAP, ou un cadre, porte le même mot.
    return (_dedupe_sorted(match for match in said.values()
                           if match.element.changeable or not changeable_only)
            or by_frame_title(elements, frames, locator, types, exact, changeable_only)
            or by_follower(elements, locator, types, exact, changeable_only))


def _candidate_names(elements: Sequence[ScreenElement], target: ScreenElement,
                     labels: frozenset[str], align_tolerance: int, max_horizontal_gap: int,
                     max_vertical_gap: int, row_gap: int) -> list[str]:
    """Les textes qui peuvent désigner ``target``, du plus proche au plus lointain, sans
    vérifier qu'ils le désignent seul. Distances à l'échelle de l'écran."""
    candidates: list[str] = []
    # Texte/tooltip propres : candidats sauf pour les champs de SAISIE, dont le
    # texte est la VALEUR en cours, volatile, jamais un localisateur. Le test
    # est is_editable_field, pas `changeable` : le vrai SAP GUI marque
    # Changeable=True sur des boutons de toolbar (constaté live A4H) dont le
    # texte est bien un libellé. Celui d'une case ou d'un radio aussi.
    if target.type in _OWN_TEXT_TYPES or not is_editable_field(target):
        for own in (target.text, target.tooltip):
            own = (own or "").strip()
            if own and own not in candidates:
                candidates.append(own)
    anchored: list[tuple[int, str]] = []
    for label in elements:
        text = (label.text or "").strip()
        if not text or label.id not in labels or label.id == target.id:
            continue
        for gap_fn, max_gap in ((_right_of_gap, max_horizontal_gap),
                                (_below_gap, max_vertical_gap)):
            gap = gap_fn(label, target, align_tolerance, max_gap)
            if gap is not None:
                anchored.append((gap, text))
        # Repli de ligne (libellé court) : proposé ici, VÉRIFIÉ plus bas par
        # la re-résolution, comme tout autre candidat.
        row = _row_gap(label, target, elements, align_tolerance, row_gap) \
            if row_gap > 0 else None
        if row is not None:
            anchored.append((row, text))
    named = [label.text.strip() for label in elements if label.id == target.left_label]
    for text in [text for _, text in sorted(anchored)] + named:
        if text and text not in candidates:
            candidates.append(text)
    candidates.extend(frame_titles_of(elements, target.id))
    return candidates


def names_of(elements: Sequence[ScreenElement], target: ScreenElement,
             labels: frozenset[str], scale: float) -> list[str]:
    """Les noms possibles d'un élément, aux tolérances par défaut (:func:`_candidate_names`)."""
    return _candidate_names(elements, target, labels, *(scaled(distance, scale) for distance in (
        ALIGN_TOLERANCE, MAX_HORIZONTAL_GAP, MAX_VERTICAL_GAP, MAX_ROW_GAP)))


def describe_element(elements: Sequence[ScreenElement], element_id: str,
                     align_tolerance: int = ALIGN_TOLERANCE,
                     max_horizontal_gap: int = MAX_HORIZONTAL_GAP,
                     max_vertical_gap: int = MAX_VERTICAL_GAP,
                     _scale: Optional[float] = None,
                     max_row_gap: int = MAX_ROW_GAP,
                     _labels: Optional[frozenset[str]] = None) -> Optional[str]:
    """Localisateur humain **vérifié** pour un élément donné : l'inverse de
    :func:`resolve_semantic`, pensé pour le recorder : transcrire l'id technique
    d'un événement en libellé rejouable.

    Candidats essayés dans l'ordre : texte propre, tooltip, puis les
    libellés-ancres dont l'élément est le voisin (droite/dessous), du plus
    proche au plus lointain, puis le libellé que SAP lui attache, puis le titre du
    cadre qui ne contient que lui. Un candidat n'est retenu QUE s'il **re-résout**
    (via ``resolve_semantic``) vers ce seul élément : garantie de rejouabilité
    que RoboSAPiens n'offre pas (premier match non vérifié). ``None`` si aucun
    localisateur humain fiable n'existe (l'appelant garde alors l'id technique,
    jamais de perte d'information). Tolérances à l'échelle de référence,
    portées à l'échelle de rendu de l'écran comme dans
    :func:`resolve_semantic` (``_scale`` et ``_labels`` privés : déjà mesurés)."""
    target = next((el for el in elements if el.id == element_id), None)
    if target is None:
        return None
    scale = geometry_scale(elements) if _scale is None else _scale
    labels = label_ids(elements) if _labels is None else _labels
    reference = (align_tolerance, max_horizontal_gap, max_vertical_gap, max_row_gap)
    align_tolerance = scaled(align_tolerance, scale)
    max_horizontal_gap = scaled(max_horizontal_gap, scale)
    max_vertical_gap = scaled(max_vertical_gap, scale)
    row_gap = scaled(max_row_gap, scale)
    candidates = _candidate_names(elements, target, labels, align_tolerance,
                                  max_horizontal_gap, max_vertical_gap, row_gap)
    for locator in candidates:
        # exact=False : les mêmes sémantiques (préfixe) que le défaut des
        # keywords au replay : l'unicité sous préfixe implique l'unicité
        # exacte, l'inverse est faux.
        matches = resolve_semantic(
            elements, locator, exact=False,
            align_tolerance=reference[0],
            max_horizontal_gap=reference[1],
            max_vertical_gap=reference[2],
            _scale=scale, max_row_gap=reference[3], _labels=labels)
        if len(matches) == 1 and matches[0].element.id == element_id:
            return locator
    return None


def nearby_labels(elements: Sequence[ScreenElement],
                  limit: Optional[int] = 12) -> list[str]:
    """Les textes de libellés visibles à l'écran (dédupliqués, ordre du
    document), puis les titres des cadres à champ unique, qui en tiennent
    lieu : la matière d'un message d'erreur auto-corrigible, « ce libellé
    n'existe pas, voici ceux qui existent ». ``limit=None`` = tous : un
    message qui en montre une partie doit le DIRE (voir `Find Element By
    Label`), sinon la liste passe pour l'écran entier."""
    seen: list[str] = []
    titled = [frame for frame, _ in single_field_frames(elements)]
    labels = label_ids(elements)
    for element in [el for el in elements if el.id in labels] + titled:
        text = (element.text or "").strip()
        if text and text not in seen:
            seen.append(text)
        if limit is not None and len(seen) >= max(0, int(limit)):
            break
    return seen


# Contrôles dont le TEXTE PROPRE est un libellé cliquable : une case, un radio,
# un bouton, un onglet se désignent par ce texte (« Sched. », « Display »).
_OWN_TEXT_TYPES = frozenset({"GuiCheckBox", "GuiRadioButton", "GuiButton", "GuiTab"})


def nearby_own_texts(elements: Sequence[ScreenElement],
                     limit: Optional[int] = 12) -> list[str]:
    """Les textes PROPRES des cases, radios, boutons et onglets visibles
    (dédupliqués, ordre du document) : le complément de :func:`nearby_labels`
    dans un message d'échec. Relevé live (SM37, 2026-09-07) : la case que
    l'utilisateur lit « Scheduled » porte le texte ``Sched.`` et l'ancienne
    liste, limitée aux GuiLabel, ne le montrait pas."""
    seen: list[str] = []
    for element in elements:
        if element.type not in _OWN_TEXT_TYPES:
            continue
        text = (element.text or "").strip()
        if text and text not in seen:
            seen.append(text)
        if limit is not None and len(seen) >= max(0, int(limit)):
            break
    return seen


# -- perception sémantique : la vue « formulaire » d'un écran ------------------

# Types actionnables SANS être modifiables : ce qu'un humain clique. Les
# GuiMenu en sont exclus pour la même raison que dans Click Button By Label
# (les menus dupliquent le texte des boutons de toolbar : constaté live A4H).
_ACTIONABLE_TYPES = frozenset({"GuiButton", "GuiTab"})

# Types que le vrai SAP GUI marque ``Changeable`` sans qu'ils soient des
# champs de saisie NI des cibles d'un formulaire : les entrées de menu (126
# sur l'accueil A4H, toutes ``Changeable=True``, relevé 2026-09-07 : elles
# ouvraient la carte ``@N`` et la vue formulaire, la première cible de la zone
# utilisateur arrivant au-delà de ``@100``) et les conteneurs de shell.
_NEVER_EDITABLE_TYPES = frozenset({
    "GuiMenu", "GuiMenubar", "GuiShell", "GuiCustomControl",
    "GuiSplitterShell", "GuiDockShell",
})


def is_editable_field(element: ScreenElement) -> bool:
    """Vrai si l'élément est un champ de SAISIE au sens humain : modifiable ET
    ni structurel ni actionnable-par-clic. Le vrai SAP GUI marque ``Changeable``
    des choses qui n'en sont pas (GuiUserArea, boutons de toolbar, entrées de
    menu, shells, constaté live sur A4H) : ``changeable`` seul ne suffit jamais."""
    return (element.changeable
            and element.type not in _STRUCTURAL_TYPES
            and element.type not in _ACTIONABLE_TYPES
            and element.type not in _NEVER_EDITABLE_TYPES)


def actionable_targets(elements: Sequence[ScreenElement]) -> list[ScreenElement]:
    """Les cibles **actionnables** d'un écran, ordre du document : champs
    de saisie (:func:`is_editable_field`) + boutons/onglets (clic). C'est le
    sous-ensemble que partagent la vue affordances (``mode=semantic``) et le
    screenshot annoté : ce sur quoi un agent peut AGIR, débarrassé du bruit
    structurel."""
    return [el for el in elements
            if is_editable_field(el) or el.type in _ACTIONABLE_TYPES]


def screen_affordances(elements: Sequence[ScreenElement],
                       align_tolerance: int = ALIGN_TOLERANCE,
                       max_horizontal_gap: int = MAX_HORIZONTAL_GAP,
                       max_vertical_gap: int = MAX_VERTICAL_GAP) -> list[str]:
    """La vue **formulaire** d'un écran : une ligne par cible actionnable,
    portant son localisateur humain *vérifié* (:func:`describe_element`, émis
    seulement s'il re-résout vers ce seul élément) à côté de l'id technique.

    Format : ``* <libellé>\\t<id>\\t<Type>[\\t= <valeur>]`` pour un champ
    modifiable (``*`` = saisissable, ``= valeur`` = contenu courant), et
    ``  <libellé>\\t<id>\\t<Type>`` pour un bouton/onglet. Un élément sans
    localisateur humain fiable garde ``?`` en colonne libellé, jamais de
    devinette : l'id technique reste alors le seul chemin.

    C'est la perception la plus directement actionnable pour un agent (et la
    moins chère en tokens) : chaque ligne se rejoue telle quelle en
    ``Fill Field By Label`` / ``Click Button By Label``, ou par id."""
    lines: list[str] = []
    # L'échelle de rendu et les libellés se relèvent UNE fois pour tout l'écran :
    # les mêmes pour chaque cible, et deux calculs de moins par ligne.
    scale = geometry_scale(elements)
    labels = label_ids(elements)
    for element in actionable_targets(elements):
        label = describe_element(
            elements, element.id,
            align_tolerance=align_tolerance,
            max_horizontal_gap=max_horizontal_gap,
            max_vertical_gap=max_vertical_gap,
            _scale=scale, _labels=labels)
        editable = is_editable_field(element)
        mark = "* " if editable else "  "
        line = "%s%s\t%s\t%s" % (mark, label if label is not None else "?",
                                 element.id, element.type)
        if editable:
            line += "\t= %s" % (element.text or "").strip()
        lines.append(line)
    return lines
