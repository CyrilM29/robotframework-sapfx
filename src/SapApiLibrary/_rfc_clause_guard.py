"""Mixin interne : ce qui entoure un ``RFC_READ_TABLE``, la garde de ses clauses
``OPTIONS`` avant la lecture et le champ inconnu nommé après un refus.

Aucun keyword : `Read Rfc Table` s'en sert. La logique vit dans
``sapfx_common.rfc_clause_lengths`` et ``sapfx_common.rfc_tables``.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Sequence

from robot.api import logger

from sapfx_common import rfc_channel, rfc_tables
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

    def _name_unknown_fields(self, table: Any, fields: Sequence[str], alias: str,
                             error: Exception) -> None:
        """Ajoute à un refus de lecture les champs demandés que la table n'a pas :
        SAP accuse la table, jamais le champ. Le refus reste celui de SAP, et son
        message reste seul quand le dictionnaire ne prouve rien."""
        name = str(table).strip().upper()
        if rfc_channel.rfc_error_code(error).upper() not in rfc_tables._UNKNOWN_FIELD_CODES:
            return
        try:
            declared = rfc_tables.parse_read_table(self.call_rfc(
                "RFC_READ_TABLE", alias=alias, **rfc_tables.read_table_params(
                    "DD03L", ["FIELDNAME"], ["TABNAME EQ %s" % rfc_tables.abap_quote(name),
                                             "AND AS4LOCAL EQ 'A'"])))
        except Exception as refused:   # noqa: BLE001 : le refus d'origine prime
            logger.debug("Champs de %s non lus (%s) : le refus de SAP reste seul." % (name, refused))
            return
        known = [str(row.get("FIELDNAME", "")).strip() for row in declared]
        rfc_channel.append_to_message(
            error, rfc_tables._format_unknown_fields(name, fields, known))
