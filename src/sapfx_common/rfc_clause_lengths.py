"""Un littéral plus long que le champ qu'une clause ``OPTIONS`` compare, logique pure.

``RFC_READ_TABLE`` ne répond pas « aucune ligne » à une valeur trop longue. Sur
la 754, le ``SELECT`` dynamique s'arrête par ``SAPSQL_DATA_LOSS`` et une simple
lecture laisse un dump sur le système lu ; la 758 refuse toute la clause par
``OPTION_NOT_VALID``, sans nommer le champ ni sa longueur. Ce module lit la clause, en tire les
comparaisons d'un champ à un littéral, et nomme celles que le module ne
supporterait pas ; la longueur des champs vient de l'appelant (`Read Rfc Table`
la demande à ``RFC_READ_TABLE`` avec ``NO_DATA``).

Mesuré le 2026-12-25 sur ``a4h`` (754) et ``abap2023`` (758), opérateur par
opérateur et type par type, avec les mêmes bornes :

* l'échec sort de ``=``, ``<>``, ``>=`` et des autres comparaisons, de ``IN`` et
  de ``BETWEEN``, jamais de ``LIKE`` (un motif trop long y est accepté, ou
  refusé proprement par ``OPTION_NOT_VALID``) ;
* il frappe les champs texte, NUMC, date (``2016-11-18`` a dix caractères pour
  huit), heure (``12:00:00``) et RAW (deux chiffres hexadécimaux par octet) ;
* les espaces de fin d'un littéral ne comptent pas, ni les zéros de tête d'un
  NUMC (``'00400'`` contre un champ de quatre est accepté, ``'10400'`` non).

Non jugés, donc transmis tels quels : un nombre packé, un entier ou une chaîne
courte (la longueur déclarée n'y est pas celle du littéral), et toute clause
d'une forme que ce module ne reconnaît pas.
"""
from __future__ import annotations

import re
from typing import Iterable, Iterator, Mapping, NamedTuple, Sequence

#: Un littéral (quotes internes doublées), une parenthèse, une virgule, ou un mot.
_TOKEN = re.compile(r"'(?:[^']|'')*'|[(),]|[^\s'(),]+")
_COMPARISONS = frozenset({"=", "<>", "<", ">", "<=", ">=",
                          "EQ", "NE", "LT", "GT", "LE", "GE"})
#: Le nom que SAP donne au type, et la forme attendue quand elle se dit en deux mots.
_KIND_NAMES = {"C": "CHAR", "N": "NUMC", "D": "DATS", "T": "TIMS", "X": "RAW"}
_KIND_HINTS = {"D": " Une date s'écrit AAAAMMJJ.", "T": " Une heure s'écrit HHMMSS."}


class ComparedLiteral(NamedTuple):
    """Un littéral comparé à un champ dans une clause ; ``value`` sans ses quotes."""

    field: str
    value: str


class FieldWidth(NamedTuple):
    """Le type (``C``, ``N``, ``D``, ``T``, ``X``...) et la longueur déclarés d'un champ."""

    kind: str
    length: int


def compared_literals(clauses: Sequence[str]) -> list[ComparedLiteral]:
    """Les littéraux que ``clauses`` comparent à un champ, dans l'ordre : les
    comparaisons simples, ``[NOT] IN (...)`` et ``[NOT] BETWEEN ... AND ...``.
    ``LIKE`` n'y est pas : un motif trop long ne plante jamais le module. Une
    condition coupée entre deux clauses se lit comme SAP la lit, recollée."""
    tokens = _TOKEN.findall(" ".join(clauses))
    found: list[ComparedLiteral] = []
    for index, token in enumerate(tokens):
        if token[0] in "'(),":
            continue
        following = tokens[index + 1:]
        if following and following[0].upper() == "NOT":
            following = following[1:]
        field = token.rsplit("~", 1)[-1].upper()
        found += [ComparedLiteral(field, _unquoted(text)) for text in _operands(following)]
    return found


def _operands(tokens: Sequence[str]) -> Iterator[str]:
    """Les littéraux de l'opérateur qui ouvre ``tokens`` ; rien s'il n'y en a pas."""
    if len(tokens) < 2:
        return
    operator = tokens[0].upper()
    if operator in _COMPARISONS:
        candidates = tokens[1:2]
    elif operator == "BETWEEN":
        candidates = tokens[1:4:2]
    elif operator == "IN" and tokens[1] == "(":
        end = tokens.index(")") if ")" in tokens else len(tokens)
        candidates = tokens[2:end]
    else:
        return
    yield from (text for text in candidates if text.startswith("'"))


def _unquoted(literal: str) -> str:
    return literal[1:-1].replace("''", "'")


def fields_to_measure(literals: Iterable[ComparedLiteral],
                      known: Iterable[str] = ()) -> list[str]:
    """Les champs dont il faut connaître la longueur pour juger ``literals``,
    sans doublon, hors de ceux déjà ``known``. Un littéral d'un seul caractère
    tient dans tout champ : il ne coûte aucune lecture."""
    already = set(known)
    return list(dict.fromkeys(item.field for item in literals
                              if len(item.value.rstrip(" ")) > 1 and item.field not in already))


def declared_widths(described: Iterable[Mapping[str, object]]) -> dict[str, FieldWidth]:
    """Le type et la longueur de chaque champ de la table ``FIELDS`` rendue par
    ``RFC_READ_TABLE``. Un champ sans longueur lisible n'y est pas : il ne sera
    pas jugé."""
    widths: dict[str, FieldWidth] = {}
    for entry in described:
        length = str(entry.get("LENGTH", "")).strip()
        if length.isdigit():
            widths[str(entry.get("FIELDNAME", "")).strip().upper()] = FieldWidth(
                str(entry.get("TYPE", "")).strip().upper(), int(length))
    return widths


def _overflows(value: str, width: FieldWidth) -> bool:
    text = value.rstrip(" ")
    if width.kind == "N":
        return text.isdigit() and len(text.lstrip("0")) > width.length
    if width.kind == "X":
        return len(text) > 2 * width.length
    return width.kind in _KIND_NAMES and len(text) > width.length


def overlong_literals(literals: Iterable[ComparedLiteral],
                      widths: Mapping[str, FieldWidth]) -> list[ComparedLiteral]:
    """Ceux de ``literals`` qui feraient planter la lecture, d'après ``widths``."""
    return [item for item in literals
            if item.field in widths and _overflows(item.value, widths[item.field])]


def format_overlong(table: str, literals: Sequence[ComparedLiteral],
                    widths: Mapping[str, FieldWidth]) -> str:
    """Le refus : chaque littéral, son champ et sa longueur, puis le remède."""
    described, hints = [], ""
    for item in literals:
        width = widths[item.field]
        described.append("'%s' (%d caractères) contre %s-%s (%s %d)" % (
            item.value, len(item.value.rstrip(" ")), table, item.field,
            _KIND_NAMES[width.kind], width.length))
        hint = _KIND_HINTS.get(width.kind, "")
        hints += hint if hint not in hints else ""
    return ("Littéral plus long que le champ qu'il compare : %s. Lecture refusée avant "
            "l'appel : SAP ne répondrait pas « aucune ligne », RFC_READ_TABLE s'arrêterait "
            "par SAPSQL_DATA_LOSS en laissant un dump sur le système (release 754), ou "
            "refuserait la clause sans nommer le champ (758, OPTION_NOT_VALID). Aucune ligne "
            "ne peut porter cette valeur dans ce champ : corriger la valeur, ou comparer le "
            "champ qui la porte vraiment.%s" % (" ; ".join(described), hints))
