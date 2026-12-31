"""Mixin de l'attente de LIGNES par RFC : `Wait For Rfc Table Rows`.

SAP écrit souvent après avoir rendu la main : mise à jour asynchrone, job, tRFC. Relire la
table une seule fois donne un test qui passe ou casse selon la charge du système, et la
boucle qu'un appelant écrit autour de `Read Rfc Table` attend aussi quand la LECTURE est
fausse (champ inconnu, droit refusé), pour échouer au bout du délai sur la mauvaise cause.
"""
from __future__ import annotations

from typing import Any

from robot.utils import timestr_to_secs

from sapfx_common import rfc_channel, row_waits
from sapfx_common.argument_types import TableNameInput
from sapfx_common.robot_args import NameListInput

from ._core import _ApiCore


class RfcTableWaitKeywords(_ApiCore):
    """Mixin de :class:`SapApiLibrary` : attendre des lignes de table par RFC."""

    def wait_for_rfc_table_rows(self, table: TableNameInput, fields: NameListInput,
                                alias: str = "default", options: Any = None, *,
                                minimum: int = 1, count: Any = None, timeout: str = "30s",
                                poll: str = "1s") -> list[dict[str, str]]:
        """Attend que des lignes d'une table SAP répondent à une condition, ou qu'il n'en reste aucune.

        SAP n'écrit pas toujours tout avant de rendre la main : une mise à jour, un job ou un appel
        vers un autre système finit parfois après l'écran. Le keyword relit la table jusqu'à trouver
        ce qu'on attend. Pour une seule lecture, prendre `Read Rfc Table`. Un job et un IDoc ont
        leur propre attente, qui reconnaît aussi l'échec : `Wait For Background Job` et `Wait For
        Idoc Status`.

        Arguments :
        - ``table`` : le nom technique, en majuscules (``SFLIGHT``).
        - ``fields`` : les champs à lire, en liste ou séparés par des virgules.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``options`` : la condition, écrite comme pour `Read Rfc Table`. C'est là que se dit l'état
          attendu : ``STATUS = '53'``.
        - ``minimum`` : combien de lignes attendre au moins, 1 par défaut.
        - ``count`` : le nombre exact à attendre, à la place de ``minimum``. ``count=0`` attend
          qu'il ne reste rien.
        - ``timeout`` : combien de temps attendre au plus, 30 secondes par défaut.
        - ``poll`` : le temps entre deux lectures, 1 seconde par défaut.

        Rend les lignes lues, comme `Read Rfc Table`.

        Échoue au bout du délai, avec le nombre attendu, le nombre lu et les premières lignes. Une
        condition fausse par construction finit de la même façon : l'essayer d'abord sur des données
        connues. Une lecture que SAP refuse (un champ inconnu, un droit manquant) échoue tout de
        suite, avec sa cause ; une liaison réseau coupée est retentée.

        Exemple :
        | ${rows}=    `Wait For Rfc Table Rows`    SCARR    CARRID,CURRCODE    alias=a4h
        | ...    options=CARRID = 'LH'
        | Should Be Equal    ${rows}[0][CURRCODE]    EUR
        | `Wait For Rfc Table Rows`    SCARR    CARRID    alias=a4h    options=CARRID = '??'    count=0
        """
        least, exact = row_waits.expected_rows(minimum, count)
        seen: dict[str, Any] = {"rows": None, "readings": 0}

        def arrived() -> bool:
            seen["readings"] += 1
            seen["rows"] = self.read_rfc_table(  # type: ignore[attr-defined]
                table, fields, alias=alias, options=options)
            return row_waits.rows_arrived(len(seen["rows"]), least, exact)

        lost = rfc_channel.poll_rfc(arrived, timestr_to_secs(timeout), timestr_to_secs(poll))
        if lost is not None or not row_waits.rows_arrived(len(seen["rows"]), least, exact):
            raise AssertionError(row_waits.format_rows_timeout(
                "Table %s, condition %s" % (table, options or "aucune"), "ligne", least, exact,
                seen["rows"], timeout, seen["readings"], str(lost or "")))
        return list(seen["rows"])
