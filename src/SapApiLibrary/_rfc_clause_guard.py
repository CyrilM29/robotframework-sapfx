"""Mixin interne : la garde des clauses ``OPTIONS`` avant un ``RFC_READ_TABLE``.

Aucun keyword : `Read Rfc Table` et `Wait For Background Job` l'appellent avant
de lire. La logique (lire la clause, juger une longueur) vit dans
``sapfx_common.rfc_clause_lengths``.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Sequence

from robot.api import logger

from sapfx_common import rfc_clause_lengths as lengths
from sapfx_common.session_policy import SessionPolicyError

from ._core import _ApiCore


class RfcClauseGuard(_ApiCore):
    """Mixin de :class:`SapApiLibrary` : refuser un littéral trop long avant l'appel."""

    if TYPE_CHECKING:
        def call_rfc(self, function_name: Any, alias: str = "default",
                     **params: Any) -> Any: ...

    def _refuse_overlong_literals(self, table: Any, clauses: Sequence[str], alias: str) -> None:
        """Échoue si une clause compare un champ de ``table`` à un littéral plus
        long que lui, ce qui laisserait un dump sur le système lu. Les longueurs
        sont lues UNE fois par champ et par connexion (1,5 ms mesurée sur
        ``a4h``), et seulement pour une clause qui compare un littéral."""
        name = str(table).strip().upper()
        literals = lengths.compared_literals(clauses)
        if not literals:
            return
        widths = self._rfc_connection_memory(alias).setdefault("field_widths", {}).setdefault(name, {})
        unknown = lengths.fields_to_measure(literals, widths)
        if unknown:
            widths.update(self._read_field_widths(name, unknown, alias))
        overlong = lengths.overlong_literals(literals, widths)
        if overlong:
            raise ValueError(lengths.format_overlong(name, overlong, widths))

    def _read_field_widths(self, table: str, fields: Sequence[str],
                           alias: str) -> dict[str, lengths.FieldWidth]:
        """Le type et la longueur de ``fields``, sans lire aucune ligne. Vide
        quand le système refuse de les décrire (table ou champ inconnu, type que
        le module ne livre pas) : la lecture qui suit rend alors son propre
        refus, avec son code. Un refus de la politique de session, lui, remonte."""
        try:
            described = self.call_rfc("RFC_READ_TABLE", alias=alias, QUERY_TABLE=table,
                                      NO_DATA="X", FIELDS=[{"FIELDNAME": f} for f in fields])
        except SessionPolicyError:
            raise
        except Exception as error:   # noqa: BLE001 : la lecture réelle dira mieux ce qui manque
            logger.debug("Longueur de %s-%s non lue (%s) : les littéraux de la clause ne sont "
                         "pas contrôlés." % (table, "/".join(fields), error))
            return {}
        return lengths.declared_widths(described.get("FIELDS", []))
