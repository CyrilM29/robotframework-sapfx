"""Logique pure des **GuiTableControl** (tables de dynpro classiques).

Le dernier grand objet GUI sans couche de confort : contrairement à l'ALV
(GuiGridView, ``keywords/_grid.py``), un table control ne matérialise que
ses lignes VISIBLES ; lire ou viser une ligne absolue impose de piloter la
scrollbar verticale et de ré-acquérir l'objet COM après chaque défilement.
Ce module porte la partie déterministe : correspondance titre de colonne ->
index (ambiguïté toujours remontée, jamais de premier-match silencieux),
plan de défilement par fenêtres, et positionnement (scroll, index local)
d'une ligne absolue. Le pilotage COM vit dans le mixin.
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence


def unique_titles(raw_titles: Sequence[str]) -> list[str]:
    """Titres de colonnes exploitables comme clés de dict : colonne sans
    titre nommée ``COL<n>`` (1-based), titre en doublon suffixé `` (2)``,
    `` (3)``… Une lecture ne perd JAMAIS une colonne en silence."""
    counts: dict[str, int] = {}
    titles: list[str] = []
    for index, raw in enumerate(raw_titles):
        title = (raw or "").strip() or ("COL%d" % (index + 1))
        counts[title] = counts.get(title, 0) + 1
        titles.append(title if counts[title] == 1
                      else "%s (%d)" % (title, counts[title]))
    return titles


def column_index_by_title(raw_titles: Sequence[str], wanted: str,
                          context: str = "") -> int:
    """Index (0-based) de la colonne au titre ``wanted`` (insensible à la
    casse, blancs de bordure ignorés). Plusieurs colonnes portent ce titre =
    ValueError invitant à employer la forme dédoublonnée (`` (2)``…) de
    `unique_titles` ; aucun = la forme dédoublonnée est aussi tentée, puis
    ValueError listant les titres disponibles."""
    target = str(wanted).strip().casefold()
    matches = [index for index, title in enumerate(raw_titles)
               if (title or "").strip().casefold() == target]
    if len(matches) == 1:
        return matches[0]
    where = " dans '%s'" % context if context else ""
    if len(matches) > 1:
        raise ValueError(
            "Titre de colonne '%s' ambigu%s (%d colonnes le portent) : "
            "employer la forme dédoublonnée ('%s (2)'…) telle que "
            "Read Table Control la retourne." % (wanted, where, len(matches),
                                                 wanted))
    deduplicated = unique_titles(raw_titles)
    matches = [index for index, title in enumerate(deduplicated)
               if title.casefold() == target]
    if len(matches) == 1:
        return matches[0]
    raise ValueError(
        "Aucune colonne titrée '%s'%s. Titres disponibles : %s"
        % (wanted, where, ", ".join(repr(t) for t in deduplicated) or "aucun"))


#: Préfixe qui désigne une colonne par son NOM technique (propriété ``Name`` de
#: la colonne, le champ de dynpro) au lieu de son titre affiché, traduit.
FIELD_PREFIX = "field:"


def column_index(raw_titles: Sequence[str], names: Sequence[str], wanted: str,
                 context: str = "") -> int:
    """Index (0-based) de la colonne ``wanted`` : par TITRE (voir
    :func:`column_index_by_title`), ou par NOM technique avec la forme
    ``field:<NOM>``, locale-safe. Le nom se compare en entier ou sur sa partie
    après le dernier ``-`` (``field:RLTYP`` désigne ``BUT100-RLTYP``), sans
    casse ; plusieurs colonnes ou aucune = ValueError listant les noms."""
    text = str(wanted).strip()
    if not text.casefold().startswith(FIELD_PREFIX):
        return column_index_by_title(raw_titles, text, context)
    target = text[len(FIELD_PREFIX):].strip().casefold()
    matches = [index for index, name in enumerate(names)
               if (name or "").strip().casefold() == target
               or (name or "").strip().casefold().rsplit("-", 1)[-1] == target]
    if len(matches) == 1:
        return matches[0]
    where = " dans '%s'" % context if context else ""
    raise ValueError(
        "%s colonne de nom technique '%s'%s. Noms disponibles : %s"
        % ("Plusieurs" if matches else "Aucune", target.upper(), where,
           ", ".join(repr(n) for n in names) or "aucun"))


def window_plan(total_rows: int, visible_rows: int) -> list[tuple[int, int, int]]:
    """Plan de lecture d'une table entière : liste de
    ``(position_scroll, index_local_de_départ, nombre_de_lignes)`` couvrant
    CHAQUE ligne exactement une fois.

    La subtilité, constatée live (SE11, 47 lignes pour 22 visibles) : la
    scrollbar d'un GuiTableControl plafonne à ``total - visible`` (ici 25),
    demander la position 44 lève un ``com_error``. La dernière fenêtre est
    donc bornée et **chevauche** la précédente : elle doit être lue à partir
    d'un index local décalé, sinon les lignes de fin sont lues deux fois et
    les vraies dernières lignes jamais. Table vide : plan vide ; table
    entièrement visible : une seule fenêtre."""
    if total_rows <= 0:
        return []
    if visible_rows <= 0 or visible_rows >= total_rows:
        return [(0, 0, total_rows)]
    plan: list[tuple[int, int, int]] = []
    max_position = total_rows - visible_rows
    next_row = 0
    while next_row < total_rows:
        position = min(next_row, max_position)
        local = next_row - position
        count = visible_rows - local
        plan.append((position, local, count))
        next_row += count
    return plan


def window_for_row(row: int, total_rows: int, visible_rows: int) -> tuple[int, int]:
    """``(position de scroll, index local)`` pour atteindre la ligne ABSOLUE
    ``row``. La position est alignée sur les fenêtres puis bornée au dernier
    scroll possible (``total - visible``, la limite réelle de la scrollbar) :
    la ligne reste dans la fenêtre même en fin de table. Ligne hors bornes =
    ValueError actionnable."""
    if row < 0 or (total_rows > 0 and row >= total_rows):
        raise ValueError(
            "Ligne %d hors bornes : la table compte %d ligne(s) (indices "
            "0..%d)." % (row, total_rows, max(0, total_rows - 1)))
    if visible_rows <= 0:
        return 0, row
    max_position = max(0, total_rows - visible_rows)
    position = min(row - (row % visible_rows), max_position)
    return position, row - position


def as_entry_rows(rows: Any, *, first_filled: bool = True) -> list[dict[str, Any]]:
    """Les lignes à saisir : une liste de dictionnaires (colonne, valeur), ou un seul dictionnaire.
    ``first_filled`` refuse une première valeur vide : dans un tableau SAP GUI, c'est elle qui dit
    qu'une ligne est remplie."""
    given = [rows] if hasattr(rows, "items") else rows
    if not isinstance(given, (list, tuple)) or not given:
        raise ValueError("Les lignes se donnent dans une liste de dictionnaires, un par ligne (titre de "
                         "colonne et valeur) ; reçu : %r." % (rows,))
    wanted = []
    for number, row in enumerate(given, 1):
        if not hasattr(row, "items") or not row:
            raise ValueError("La ligne %d n'est pas un dictionnaire (titre de colonne et valeur) : %r."
                             % (number, row))
        values = {str(title): value for title, value in row.items()}
        first = next(iter(values))
        if first_filled and (values[first] is None or not str(values[first]).strip()):
            raise ValueError("La ligne %d commence par la colonne '%s', vide : commencer par une colonne "
                             "que toute ligne remplie porte." % (number, first))
        wanted.append(values)
    return wanted


def described_row(values: Mapping[str, Any]) -> str:
    """Une ligne à saisir, écrite pour un message d'échec."""
    return ", ".join("%s=%s" % (title, value) for title, value in values.items())


def drop_trailing_blank_rows(rows: Sequence[Mapping[str, str]]) -> list[dict[str, str]]:
    """Les lignes lues, sans les lignes ENTIÈREMENT vides qui les suivent.

    Un table control réserve des lignes de deux façons. Sur SE11, une ligne
    réservée n'a aucune cellule (``GetCell`` lève) et la lecture s'arrête là.
    Sur RSA7 (mesuré le 2026-11-07, 754 et 758), les 17 lignes visibles sont
    MATÉRIALISÉES avec des cellules vides, un bouton par ligne compris, alors
    que la table ne porte aucune donnée : sans ce filtre, elles sortaient
    comme 17 lignes réelles. Seules les lignes vides de FIN sont retirées :
    une ligne vide suivie d'une ligne remplie est une donnée telle que
    l'écran l'affiche, et la retirer décalerait les indices en silence."""
    kept = [dict(row) for row in rows]
    while kept and not any(value for value in kept[-1].values()):
        kept.pop()
    return kept
