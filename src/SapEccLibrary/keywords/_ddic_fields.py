"""Champs d'une table du dictionnaire, lus dans DD03L par le Data Browser.

Extrait de ``_ddic.py`` : la lecture locale-indépendante du contrat de champs
d'une table, que l'inventaire DDIC et le croisement entre canaux consomment.
"""
from typing import TYPE_CHECKING, Any

from robot.api.deco import keyword

from sapfx_common.argument_types import TableNameInput
from sapfx_common.robot_args import displayed_count

from ._diagnostics import _truthy
from ._se16 import _SE16_MAX_HITS

#: Table des champs du dictionnaire, source du contrat de champs.
_DD03L_TABLE = "DD03L"

#: Colonnes DD03L consommées par le contrat de champs : même règle que pour
#: DD02L, la lecture est RESTREINTE aux ids techniques (indépendants de la
#: locale et du profil d'affichage ALV). Relevé live : la grille en expose 31,
#: neuf suffisent à décrire un champ ; ``AS4LOCAL`` dit de quelle version il vient.
_DD03L_COLUMNS = ("FIELDNAME", "POSITION", "KEYFLAG", "ROLLNAME", "DATATYPE",
                  "LENG", "DECIMALS", "DOMNAME", "CHECKTABLE", "AS4LOCAL")


class DdicFieldKeywords:
    """Mixin ajouté à :class:`SapEccLibrary` : champs d'une table lus dans DD03L."""

    _truthy = staticmethod(_truthy)

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        def _read_se16_rows(self, *args: Any, **kwargs: Any) -> Any: ...
        def get_se16_selection_criteria(self, *args: Any, **kwargs: Any) -> Any: ...
        def input_text(self, *args: Any, **kwargs: Any) -> Any: ...
        def reach_se16_selection_screen(self, *args: Any, **kwargs: Any) -> Any: ...
        def send_vkey(self, *args: Any, **kwargs: Any) -> Any: ...
        def wait_until_busy_done(self, *args: Any, **kwargs: Any) -> Any: ...

    @keyword(tags=["touches:transaction:SE16"])
    def read_ddic_table_fields(self, table: TableNameInput, active_only: bool = True,
                               max_fields: int = 200, timeout=None):
        """Lit la liste des champs d'une table SAP : noms, types, longueurs et clés.

        Utile pour vérifier qu'un champ existe, avec le bon type, ou pour comparer une table entre
        deux systèmes. Le keyword interroge le dictionnaire de données, où SAP décrit ses tables, en
        ouvrant SE16 sur la table ``DD03L``. Il ne fait que lire, mais il quitte la transaction en
        cours. Pour lire le contenu d'une table, passer par `Reach Se16 Selection Screen`.

        Arguments :
        - ``table`` : le nom de la table, ``SCARR`` par exemple.
        - ``active_only`` : par défaut, seule la version active de la table est lue. ``False``
          ajoute les autres versions, une modification pas encore activée par exemple ; la clé
          ``AS4LOCAL`` dit alors de quelle version vient chaque ligne.
        - ``max_fields`` : le nombre maximal de lignes à lire, 200 par défaut. Il doit dépasser le
          nombre de champs.
        - ``timeout`` : combien de temps attendre chaque écran au plus ; sans lui, le délai par
          défaut (voir `Attendre SAP`).

        Rend une liste de dictionnaires, un par champ, dans l'ordre de la table. Les clés sont les
        colonnes de ``DD03L`` : ``FIELDNAME``, ``POSITION``, ``KEYFLAG`` (``X`` pour un champ clé),
        ``ROLLNAME`` (l'élément de données), ``DATATYPE``, ``LENG``, ``DECIMALS``, ``DOMNAME`` (le
        domaine), ``CHECKTABLE`` (la table des valeurs admises) et ``AS4LOCAL`` (``A`` pour la
        version active).

        Échoue quand la table est inconnue, quand ``max_fields`` est atteint (l'augmenter) et quand
        l'utilisateur n'a pas accès à SE16. Si SE16 affiche ses résultats sans grille, appeler `Use
        ALV Grid In Data Browser` une fois : le réglage reste.

        Exemple :
        | ${fields}=    `Read Ddic Table Fields`    SCARR
        | Should Be Equal    ${fields}[1][FIELDNAME]    CARRID
        | Should Be Equal    ${fields}[1][KEYFLAG]    X
        """
        # les critères de DD03L sont trouvés par leur nom, donc la lecture ne dépend pas des champs
        # de sélection que l'utilisateur a choisis dans SE16.
        name = str(table).strip().upper()
        if not name:
            raise AssertionError("read_ddic_table_fields: no table name given.")
        try:
            cap = int(str(max_fields).strip())
        except (TypeError, ValueError):
            cap = 0
        if cap < 1:
            raise AssertionError(
                "read_ddic_table_fields: max_fields must be a strictly "
                "positive integer.")
        state = self.reach_se16_selection_screen(_DD03L_TABLE, timeout)
        if not state["reached"]:
            raise AssertionError(
                "read_ddic_table_fields: SE16 did not reach the %s selection "
                "screen (verdict '%s'): %s. Check SE16/DDIC display "
                "authorizations." % (_DD03L_TABLE, state["verdict"],
                                     state["status_text"]
                                     or state["dialog_text"]))
        criteria = self.get_se16_selection_criteria()
        self.input_text(self._dd03l_criterion(criteria, "TABNAME"), name)
        if self._truthy(active_only):
            self.input_text(self._dd03l_criterion(criteria, "AS4LOCAL"), "A")
        self.input_text(_SE16_MAX_HITS, str(cap))
        self.send_vkey(8)
        self.wait_until_busy_done()
        rows = self._read_se16_rows(cap, list(_DD03L_COLUMNS), timeout,
                                    "read_ddic_table_fields")
        if len(rows) >= cap:
            raise AssertionError(
                "read_ddic_table_fields: the DD03L read hit its row cap (%s "
                "rows for '%s'): the field contract would be silently "
                "truncated. Raise max_fields." % (cap, name))
        if not rows:
            raise AssertionError(
                "read_ddic_table_fields: DD03L returned no field for '%s'. "
                "The object is unknown to the dictionary (or has no active "
                "version): check its name and its class in DD02L before "
                "asking for its field contract." % name)
        # la position se compare en NOMBRE : affichée sans zéros de tête, 10 passait devant 2
        return sorted(rows, key=lambda row: (displayed_count(row.get("POSITION")),
                                             str(row.get("AS4LOCAL", "")),
                                             str(row.get("FIELDNAME", ""))))

    @staticmethod
    def _dd03l_criterion(criteria, field):
        """Localisateur d'un critère DD03L attendu, échec listant les critères
        réellement présents sinon (jamais une saisie à l'aveugle dans un champ
        positionnel qui aurait bougé)."""
        locator = criteria.get(field)
        if locator is None:
            raise AssertionError(
                "read_ddic_table_fields: the DD03L selection screen exposes no "
                "'%s' criterion; present criteria: %s. Reset the field "
                "selection for DD03L in SE16 (Settings > Fields for Selection) "
                "so the key fields are available."
                % (field, ", ".join(sorted(criteria))))
        return locator
