"""Mixin d'*extraction tabulaire* du canal RFC (2026-09-16).

Le quatrième canal rejoint le contrat commun de
:mod:`sapfx_common.table_extract`, celui que l'écran SAP GUI, le WebGUI et
UI5 partagent depuis le 2026-09-15. Il apporte le même piège et une
difficulté de plus : ``RFC_READ_TABLE`` tronque en silence comme le WebGUI,
et contrairement aux trois autres canaux il ne DÉCLARE aucun total, donc le
total doit être mesuré par un module distinct. Le raisonnement, ses mesures
et la règle du filtre vivent dans :mod:`sapfx_common.rfc_extract`.

Voisin de ``_rfc_reads.py`` et non ajouté dedans (convention #13) : celui-là
lit des PREUVES d'exploitation que l'on juge (documents de modification,
statuts d'IDoc, journaux), celui-ci rend un tableau que l'on RESTITUE, et les
deux n'ont ni le même contrat de sortie ni les mêmes gardes.
"""
from __future__ import annotations

from typing import Any, Optional, Sequence

from robot.api import logger

from sapfx_common import rfc_channel, rfc_extract
from sapfx_common.argument_types import TableNameInput

from ._rfc_spool import RfcSpoolKeywords


class RfcExtractKeywords(RfcSpoolKeywords):
    """Mixin de :class:`SapApiLibrary` : extraire un tableau par le canal RFC."""

    def _global_temporary_names(self, alias: str) -> Optional[frozenset[str]]:
        """Les tables temporaires globales de la cible jointe par ``alias``,
        lues UNE fois par connexion puis gardées : le comptage les consulte
        ensuite sans aller-retour. ``None`` quand le dictionnaire ne se laisse
        pas lire (un compte sans droit sur ``DD02L``) : le comptage se fait
        alors sans cette garde, il n'est pas refusé.

        La mémoire est tenue par l'OBJET connexion : un alias refermé puis
        rouvert, même vers un autre système, relit son dictionnaire (une table
        temporaire sur une release est une table ordinaire sur une autre)."""
        memory = self._rfc_connection_memory(alias)
        if "global_temporary" not in memory:
            memory["global_temporary"] = self._read_global_temporary_names(alias)
        return memory["global_temporary"]

    def _read_global_temporary_names(self, alias: str) -> Optional[frozenset[str]]:
        """Deux lectures du dictionnaire : ``DD03L`` dit si ``DD02L`` porte le
        drapeau (le demander à ``RFC_READ_TABLE`` sur une release qui ne le
        connaît pas est refusé par un code qui accuse la table), puis ``DD02L``
        rend les seules tables qui le portent."""
        try:
            declared = self.read_rfc_table(
                "DD03L", ["FIELDNAME"], alias=alias, rowcount=1,
                options=["TABNAME = 'DD02L'", "AND FIELDNAME = '%s'" % rfc_extract.GTT_FIELD,
                         "AND AS4LOCAL = 'A'"])
            if not declared:
                return frozenset()
            rows = self.read_rfc_table(
                "DD02L", ["TABNAME", rfc_extract.GTT_FIELD], alias=alias,
                options=["%s = 'X'" % rfc_extract.GTT_FIELD, "AND AS4LOCAL = 'A'"])
        except Exception as error:   # noqa: BLE001 : la garde manque, le comptage reste possible
            logger.info("Dictionnaire illisible sur la connexion RFC '%s' (%s) : les tables "
                        "temporaires globales ne sont pas écartées du comptage."
                        % (alias, error))
            return None
        return frozenset(rfc_extract.global_temporary_tables(rows))

    def _count_tables(self, tables: Sequence[str], alias: str) -> dict[str, int]:
        """Le total de chaque table de ``tables`` en UN appel du module de
        comptage (aucun pour une liste vide). Une table temporaire globale est
        refusée AVANT l'appel ; un total négatif ou absent fait échouer en
        nommant sa table."""
        names = list(dict.fromkeys(str(name).strip().upper() for name in tables))
        temporary = self._global_temporary_names(alias) or frozenset()
        for name in names:
            if name in temporary:
                raise ValueError(rfc_extract.global_temporary_table_message(name))
        if not names:
            return {}
        try:
            response: Any = self.call_rfc(rfc_extract.COUNT_FUNCTION, alias=alias,
                                          IT_TABLES=[{"TABNAME": name} for name in names])
        except Exception as err:   # noqa: BLE001 : re-levé en nommant le remède
            label = names[0] if len(names) == 1 else "%d tables (%s...)" % (len(names), names[0])
            remedy = rfc_extract.count_function_missing_message(label, err)
            # Le refus de SAP garde son code : `Rfc Should Fail With Code` le juge dessus.
            if rfc_channel.append_to_message(err, remedy):
                raise
            raise RuntimeError(remedy) from err
        return rfc_extract.entries_totals(response, names)

    def count_rfc_table_rows(self, table: TableNameInput, alias: str = "default") -> int:
        """Compte les lignes d'une table SAP, sans les transférer.

        SAP fait le compte lui-même : sur une grande table, c'est bien plus rapide que de la lire.
        Utile avant et après un traitement, ou pour vérifier qu'une lecture complète n'a rien perdu.

        Arguments :
        - ``table`` : le nom technique de la table, ``SFLIGHT`` par exemple.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un nombre entier. Un 0 dit que la table est réellement vide, pas qu'elle est inconnue.

        Toute la table est comptée, dans le mandant de la connexion : aucune condition n'est
        possible. Pour compter les lignes d'une sélection, lire un seul champ avec `Read Rfc Table`
        et prendre la longueur de la liste.

        Échoue, en disant pourquoi :
        - quand l'objet n'existe pas ou n'est qu'une structure, qui n'a pas de lignes ;
        - quand c'est une vue, que SAP ne sait pas compter ainsi : lire son champ clé avec `Read Rfc
          Table` ;
        - quand c'est une table temporaire, vide hors du programme qui la remplit ;
        - quand l'utilisateur n'a pas le droit d'appeler la fonction de comptage.

        Exemple :
        | ${total}=    `Count Rfc Table Rows`    SNWD_PD    alias=a4h
        | Should Be Equal As Integers    ${total}    205
        """
        nom = str(table or "").strip().upper()
        if not nom:
            raise ValueError(
                "Aucune table nommée : Count Rfc Table Rows a besoin du nom "
                "de la table à compter.")
        return self._count_tables([nom], alias)[nom]

