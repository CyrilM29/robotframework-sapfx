"""Mixin de l'attente d'ENTITÉS OData : `Wait For Odata Entities`.

Une écriture faite par l'écran, un job ou un autre service n'est visible par OData qu'une
fois sa mise à jour passée. La boucle qu'un appelant écrit autour de `Get Odata Entities`
attend aussi quand la requête est fausse (400, 403), et prend un 404 pour une erreur alors
qu'il répond justement « cette entité n'existe pas ».
"""
from __future__ import annotations

from typing import Any

from robot.utils import timestr_to_secs

from sapfx_common import row_waits
from sapfx_common.argument_types import ODataPathInput
from sapfx_common.polling import poll_until

from ._core import _ApiCore
from ._http import _RequestError


class OdataWaitKeywords(_ApiCore):
    """Mixin de :class:`SapApiLibrary` : attendre des entités OData."""

    def wait_for_odata_entities(self, path: ODataPathInput, alias: str = "default", *,
                                minimum: int = 1, count: Any = None, timeout: str = "30s",
                                poll: str = "1s", **query: str) -> list:
        """Attend que des enregistrements apparaissent dans un service OData, ou en disparaissent.

        Une donnée écrite ailleurs, par un écran, un job ou un autre service, n'arrive pas toujours
        tout de suite. Le keyword relit jusqu'à la trouver. Quand rien n'est à attendre, `Get Odata
        Entities` lit une seule fois.

        Arguments :
        - ``path`` : le chemin de l'entity set (la liste), ou d'un seul enregistrement avec sa clé.
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``minimum`` : combien d'enregistrements attendre au moins (1 par défaut).
        - ``count`` : le nombre exact à attendre, à la place de ``minimum``. ``count=0`` attend
          qu'il n'en reste aucun.
        - ``timeout`` : combien de temps attendre au plus, 30 secondes par défaut.
        - ``poll`` : le temps entre deux lectures, 1 seconde par défaut.
        - ``query`` : les options OData, en arguments nommés et sans leur ``$``. L'état attendu
          s'écrit dans le filtre : ``filter=OrderId eq '1' and Status eq 'P'``.

        Rend la liste des enregistrements lus, comme `Get Odata Entities`. Une clé que le service ne
        connaît pas compte pour zéro.

        Échoue à la fin du délai, avec le nombre attendu, le nombre lu et les premiers
        enregistrements. Une requête refusée (filtre mal écrit, droit absent) échoue tout de suite ;
        un serveur momentanément indisponible (statuts 502, 503, 504) est relu.

        Seule la première page du service est comptée. Pour attendre un grand nombre, resserrer le
        filtre : un ``count`` n'est jamais atteint tant que le service annonce une page suivante, et
        l'échec le dit.

        Exemple :
        | ${found}=    `Wait For Odata Entities`    /sap/opu/odata/sap/SEPMRA_SHOP/Products    alias=a4h
        | ...    filter=Id eq 'AR-FB-1000'    count=1
        | Should Be Equal    ${found}[0][Name]    Ring Binder - Green
        | `Wait For Odata Entities`    /sap/opu/odata/sap/SEPMRA_SHOP/Products('NONE')    count=0    alias=a4h
        """
        least, exact = row_waits.expected_rows(minimum, count)
        seen: dict[str, Any] = {"rows": None, "readings": 0, "error": "", "partial": False}

        def arrived() -> bool:
            seen["readings"] += 1
            try:
                rows, seen["partial"] = self._entities_or_none_left(path, alias, query)
            except _RequestError as err:
                if err.status not in row_waits.TRANSIENT_HTTP:
                    raise
                seen["error"] = str(err)
                return False
            seen["rows"], seen["error"] = rows, ""
            if exact is not None and seen["partial"]:
                return False   # d'autres suivent : ce compte n'est pas celui de la liste
            return row_waits.rows_arrived(len(rows), least, exact)

        if not poll_until(arrived, timestr_to_secs(timeout), max(0.1, timestr_to_secs(poll))):
            message = row_waits.format_rows_timeout(
                "%s%s" % (path, " (%s)" % query if query else ""), "entité", least, exact,
                seen["rows"], timeout, seen["readings"], seen["error"])
            if seen["partial"]:
                message += ("\nSeule la première page est comptée, et le service en annonce une "
                            "suivante : resserrer filter=, ou compter la liste entière avec Get "
                            "Odata Count.")
            raise AssertionError(message)
        return list(seen["rows"])

    def _entities_or_none_left(self, path: str, alias: str,
                               query: dict[str, str]) -> tuple[list, bool]:
        """Les entités de la première page et « une autre page suit », ou une liste vide
        quand la CLÉ demandée n'existe pas. Un service
        inactif ou un nom faux rendent aussi 404 : l'entity set doit répondre, sinon l'adresse
        est fausse et rien ne prouve une absence. Un entity set qui refuse d'être lu en entier
        (filtre exigé, liste non offerte) répond quand même qu'il existe ; un refus de droit ou
        une panne n'en dit rien."""
        try:
            rows, next_link = self._read_first_page(path, alias, query)  # type: ignore[attr-defined]
            return rows, next_link is not None
        except _RequestError as err:
            entity_set = row_waits.entity_set_of(path)
            if err.status != 404 or not entity_set:
                raise
            try:
                self.get_odata(entity_set, alias=alias, top="1")  # type: ignore[attr-defined]
            except _RequestError as probe:
                if probe.status == 404:
                    raise err from probe
                if probe.status not in row_waits.ADDRESS_EXISTS_HTTP:
                    raise
            return [], False
