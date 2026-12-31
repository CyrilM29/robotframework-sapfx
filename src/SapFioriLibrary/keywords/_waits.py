"""Attendre l'ÉTAT d'un contrôle UI5, sans boucle chez l'appelant.

Une page Fiori se dessine par morceaux : une lecture unique, juste après un geste, peut
rendre l'état d'avant. Chaque suite entourait donc ses lectures d'un ``Wait
Until Keyword Succeeds`` et d'un keyword écrit pour l'occasion (278 boucles comptées le
2026-12-28), presque toujours pour l'un de ces quatre besoins :

- `Ui5 Control Should Not Be Visible` : un contrôle parti de l'écran ;
- `Ui5 Property Should Be` : une propriété qui prend sa valeur ;
- `Wait For Ui5 Match Count` : un nombre de contrôles atteint ;
- `Wait For Ui5 Table Rows` : les lignes d'une table arrivées du serveur.

Une règle commune : une page qui ne se lit pas (aucun runtime UI5, navigation en cours)
n'est ni une absence, ni un compte de zéro. L'attente continue, puis l'échec le dit.
"""
from typing import TYPE_CHECKING, Any, Optional

from robot.utils import timestr_to_secs

from sapfx_common.polling import poll_until

from .._ui5_js import FOLDED_HEADER_BUTTONS_JS, RESOLVE_ROLE_JS, RESOLVE_VISIBLE_ROLE_JS
from .._ui5_runtime import build_control_selector, selector_to_json
from ._actions import UnknownUi5Property
from ._base import PermanentFailure

_NO_RUNTIME = ("Aucun runtime UI5 sur la portée courante : rien ne peut y être lu. Sonder avec "
               "`Ui5 Runtime Is Present`, et vérifier la portée de frame avec `Get Ui5 Frame Stack`.")


def same_property_value(value: Any, expected: Any) -> bool:
    """Une valeur lue dans la page contre celle qu'écrit une suite, où tout est texte :
    ``30`` vaut ``"30"``, et un booléen s'écrit ``True``, ``true`` ou ``${True}``."""
    if value == expected:
        return True
    if isinstance(value, bool):
        return str(expected).strip().lower() == str(value).lower()
    return str("" if value is None else value).strip() == str("" if expected is None else expected).strip()


def loaded_rows(table: dict) -> int:
    """Les lignes chargées d'une table, jamais plus que ce que son binding déclare : filtrée,
    elle garde un instant à l'écran ses lignes d'avant."""
    rendered = int(table.get("rendered_rows") or 0)
    declared = table.get("declared_rows")
    return rendered if declared is None else min(rendered, int(declared))


class ControlWaitKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : attendre l'état d'un contrôle."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        ui5_timeout: Any
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _page_errors(self) -> str: ...
        def _relaxed_hint(self, *args: Any, **kwargs: Any) -> Any: ...
        def get_ui5_property(self, *args: Any, **kwargs: Any) -> Any: ...
        def get_ui5_table_info(self, *args: Any, **kwargs: Any) -> Any: ...

    def ui5_control_should_not_be_visible(self, *, timeout=None, **selector_parts) -> None:
        """Attend qu'un contrôle quitte l'écran, et échoue s'il y est encore à la fin du délai.

        Pour vérifier qu'un message a disparu, qu'une ligne a été supprimée, ou qu'un bouton n'est
        pas proposé à cet utilisateur. Un contrôle resté dans la page mais masqué compte comme
        parti. Pour une fenêtre de dialogue, prendre `Wait For Ui5 Popup To Close`. C'est le
        contraire de `Ui5 Control Should Be Visible`.

        Arguments :
        - ``timeout`` : combien de temps laisser au contrôle pour partir ; sans lui, le délai par
          défaut (voir `Attendre la page`).
        - ``selector_parts`` : ce qui désigne le contrôle, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        L'absence est lue deux fois de suite, parce qu'une page qui se redessine retire un contrôle
        un instant. L'échec nomme les contrôles encore visibles, cinq au plus. Échoue aussi sur une
        page sans SAPUI5, où l'absence ne prouverait rien, et quand le contrôle est dans la barre de
        filtres repliée : l'application le propose toujours, à un clic.

        Le piège : une description mal écrite ne correspond à rien, et la vérification passe.
        Vérifier d'abord que le contrôle est là, avec la même description et `Ui5 Control Should Be
        Visible`, puis faire le geste, puis vérifier qu'il est parti. Quand il ne doit jamais
        apparaître, laisser d'abord la page se dessiner avec `Wait For Ui5 Ready`.

        Exemple :
        | `Ui5 Control Should Be Visible`    controlType=sap.m.MessageStrip    properties={'type': 'Success'}
        | ${strip}=    `Get Ui5 Ids`    controlType=sap.m.MessageStrip    properties={'type': 'Success'}
        | `Click Ui5 Control`    controlType=sap.m.Button    containedIn=${strip}[0]
        | `Ui5 Control Should Not Be Visible`    controlType=sap.m.MessageStrip    properties={'type': 'Success'}
        """
        selector = build_control_selector(**selector_parts)
        payload = selector_to_json(selector)
        visible: Optional[list] = None
        folded: dict[str, str] = {}
        empty_reads = 0

        def gone() -> bool:
            nonlocal visible, folded, empty_reads
            # Le comptage visible rend une liste vide sans runtime UI5 : c'est le moteur
            # de résolution, muet dans ce cas, qui dit si la page se lit.
            matching = self._read_page(RESOLVE_ROLE_JS, payload)
            visible = None if matching is None else self._read_page(RESOLVE_VISIBLE_ROLE_JS, payload)
            # Un re-rendu retire le contrôle un instant : l'absence se lit deux fois de suite.
            # Dans un en-tête replié, l'application le propose encore : il n'est pas parti.
            folded = {}
            if matching and visible == []:
                buttons = self._read_page(FOLDED_HEADER_BUTTONS_JS, matching)
                visible = None if buttons is None else visible
                folded = {one: button for one, button in zip(matching, buttons or [], strict=False) if button}
            empty_reads = empty_reads + 1 if visible == [] and not folded else 0
            return empty_reads >= 2

        budget = self._budget(timeout)
        if poll_until(gone, budget, step=self.poll_interval, at_least=2):
            return
        if visible is None:
            raise AssertionError(_NO_RUNTIME)
        if folded:
            control, button = next(iter(folded.items()))
            raise AssertionError(
                "%s n'est pas à l'écran, mais l'application le propose toujours : il est dans l'en-tête de la "
                "page, replié. Pour vérifier que l'en-tête est replié : Ui5 Control Should Be Visible    id=%s"
                % (control, button))
        if not visible:
            raise AssertionError(
                "%s vu une seule fois absent, à la fin des %g s : ce peut être un re-rendu. Donner un "
                "`timeout` plus long." % (selector, budget))
        raise AssertionError(
            "%d contrôle(s) UI5 correspondant à %s encore visible(s) après %g s : %s."
            % (len(visible), selector, budget, ", ".join(str(i) for i in visible[:5])))

    def ui5_property_should_be(self, property_name, expected, index: int = 0, *, timeout=None,
                               **selector_parts) -> None:
        """Attend qu'une propriété d'un contrôle prenne la valeur voulue, et échoue sinon.

        Une propriété est ce que l'application règle sur un contrôle : ``enabled``, ``value``,
        ``valueState``. La dernière est la plus utile dans un test : elle dit si un champ est en
        erreur, sans dépendre de la langue du message. Pour le texte affiché, prendre `Ui5 Text
        Should Be` ; pour lire la valeur sans attendre, `Get Ui5 Property`.

        Arguments :
        - ``property_name`` : le nom de la propriété, ``valueState`` par exemple.
        - ``expected`` : la valeur attendue, complète : ``Error``, ``30``, ``True``. ``${EMPTY}``
          attend une propriété vide.
        - ``index`` : quel contrôle prendre quand plusieurs correspondent, à partir de 0 (le premier
          par défaut).
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).
        - ``selector_parts`` : ce qui désigne le contrôle, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        L'échec donne la dernière valeur lue. Une propriété que le contrôle ne connaît pas échoue
        tout de suite, avec la liste des siennes.

        ``valueState`` vaut ``Error``, ``Warning``, ``Success``, ``Information`` ou ``None``. Un
        champ n'est souvent contrôlé qu'au moment où on le quitte : cliquer dans le champ suivant
        avant de vérifier.

        Exemple :
        | `Fill Ui5 Input`    SAPFX, too long a name    idSuffix=nameInput
        | `Click Ui5 Control`    idSuffix=emailInput
        | `Ui5 Property Should Be`    valueState    Error    idSuffix=nameInput
        """
        last: dict = {}

        def reached() -> bool:
            try:
                last["value"] = self.get_ui5_property(property_name, index=index, **selector_parts)
            except UnknownUi5Property:
                raise
            except Exception as error:  # noqa: BLE001 (contrôle pas encore rendu : on relit)
                last["error"] = error
                return False
            last.pop("error", None)
            return same_property_value(last["value"], expected)

        budget = self._budget(timeout)
        if poll_until(reached, budget, step=self.poll_interval):
            return
        if "value" not in last:
            raise last["error"]
        if "error" in last:
            raise AssertionError(
                "La propriété '%s' de %s valait %r, attendu %r, puis le contrôle ne se lisait plus au bout "
                "des %g s : %s" % (property_name, build_control_selector(**selector_parts), last["value"],
                                   expected, budget, last["error"]))
        raise AssertionError(
            "La propriété '%s' de %s vaut %r, attendu %r (relue pendant %g s)."
            % (property_name, build_control_selector(**selector_parts), last["value"], expected, budget))

    def wait_for_ui5_match_count(self, count=None, minimum=None, *, timeout=None,
                                 **selector_parts) -> int:
        """Attend que le nombre de contrôles correspondant à une description soit atteint, et rend ce
        nombre.

        Pour une liste qui se remplit, des tuiles qui apparaissent, un filtre qui réduit les
        résultats. Pour les lignes d'une table, prendre `Wait For Ui5 Table Rows` ; pour compter
        sans attendre, `Get Ui5 Match Count`.

        Arguments :
        - ``count`` : le nombre exact attendu.
        - ``minimum`` : le nombre à partir duquel l'attente s'arrête. Donner l'un des deux,
          ``count`` ou ``minimum``, jamais les deux.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).
        - ``selector_parts`` : ce qui désigne les contrôles, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend le nombre de contrôles une fois que deux lectures de suite sont d'accord, pour ne pas
        s'arrêter sur une liste à moitié remplie. L'échec donne le dernier nombre lu. Échoue sur une
        page sans SAPUI5.

        Les contrôles masqués comptent aussi, dès lors qu'ils sont dans la page. Pour vérifier qu'un
        contrôle a quitté l'écran, prendre `Ui5 Control Should Not Be Visible` plutôt que
        ``count=0``.

        Exemple :
        | `Wait For Ui5 Match Count`    count=4    controlType=sap.m.StandardListItem
        | `Click Ui5 Control`    idSuffix=-trigger
        | ${items}=    `Wait For Ui5 Match Count`    count=8    controlType=sap.m.StandardListItem
        | Should Be Equal As Integers    ${items}    8
        """
        exact, floor = _wanted_count(count, minimum)
        selector = build_control_selector(**selector_parts)
        payload = selector_to_json(selector)
        found: Optional[int] = None

        def matches() -> bool:
            return found is not None and (found == exact if exact is not None else found >= floor)

        def settled() -> bool:
            nonlocal found
            previous = found
            ids = self._read_page(RESOLVE_ROLE_JS, payload)
            found = None if ids is None else len(ids)
            return matches() and found == previous

        budget = self._budget(timeout)
        if poll_until(settled, budget, step=self.poll_interval, at_least=2):
            assert found is not None
            return found
        if found is None:
            raise AssertionError(_NO_RUNTIME)
        if matches():
            raise AssertionError(
                "%d contrôle(s) UI5 correspondent à %s, un nombre lu une seule fois à la fin des %g s : "
                "la liste changeait encore. Donner un `timeout` plus long." % (found, selector, budget))
        raise AssertionError(
            "%d contrôle(s) UI5 correspondent à %s après %g s, attendu %s.%s"
            % (found, selector, budget, exact if exact is not None else "au moins %d" % floor,
               self._relaxed_hint(selector_parts) if not found else self._page_errors()))

    def wait_for_ui5_table_rows(self, minimum=1, total=None, index: int = 0, *, timeout=None,
                                **selector_parts) -> dict:
        """Attend que les lignes d'une table soient arrivées du serveur.

        À placer entre le lancement d'une recherche et la lecture de la table par `Read Ui5 Table`.
        Les lignes vides que certaines tables dessinent pour remplir l'écran ne comptent pas.

        Arguments :
        - ``minimum`` : combien de lignes doivent être affichées, 1 par défaut. Une table ne dessine
          que celles qui tiennent à l'écran : un grand nombre peut ne jamais être atteint.
        - ``total`` : le nombre de lignes que la table annonce en tout. À préférer après un filtre,
          parce que les anciennes lignes restent un instant à l'écran et suffiraient à ``minimum``.
          ``0`` attend une table vide. Quand il est donné, ``minimum`` ne compte plus.
        - ``index`` : quelle table prendre quand plusieurs correspondent, à partir de 0 (la première
          par défaut).
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).
        - ``selector_parts`` : ce qui désigne la table, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend un dictionnaire, le même que `Get Ui5 Table Info` : ``rendered_rows`` (les lignes
        dessinées), ``declared_rows`` (le total annoncé), ``complete`` et les autres.

        L'échec dit combien de lignes la table portait. Quand ``total`` n'est jamais atteint,
        vérifier que cette table annonce un total : certaines ne le font pas.

        Exemple :
        | ${table}=    `Wait For Ui5 Table Rows`    idSuffix=fe::table::Travel::LineItem-innerTable
        | Should Be True    ${table}[rendered_rows] >= 1
        """
        floor = int(minimum)
        wanted = None if total in (None, "", "None") else int(str(total))
        last: dict = {}

        def arrived() -> bool:
            try:
                # Un tour de lecture : l'attente est tenue ici, pas dans la résolution.
                last["table"] = self.get_ui5_table_info(index=index, timeout="0s", **selector_parts)
            except PermanentFailure:
                raise
            except Exception as error:  # noqa: BLE001 (table pas encore rendue : on relit)
                last["error"] = error
                return False
            table = last["table"]
            if wanted is None:
                return loaded_rows(table) >= floor
            return table.get("declared_rows") == wanted and table.get("length_final") is not False

        budget = self._budget(timeout)
        if poll_until(arrived, budget, step=self.poll_interval):
            return last["table"]
        if "table" not in last:
            raise last["error"]
        table = last["table"]
        raise AssertionError(
            "La table %s porte %d ligne(s) de données après %g s, attendu %s (lignes rendues : %s ; total "
            "déclaré : %s%s).%s" % (
                table.get("selector"), loaded_rows(table), budget,
                "au moins %d" % floor if wanted is None else "un total de %d" % wanted,
                table.get("rendered_rows"), table.get("declared_rows"),
                ", provisoire" if table.get("length_final") is False else "", self._page_errors()))

    def _budget(self, timeout: Any) -> float:
        return float(timestr_to_secs(timeout if timeout is not None else self.ui5_timeout))

    def _read_page(self, js: str, payload: Any) -> Optional[list]:
        """Une lecture de la page, ``None`` quand elle ne se lit pas."""
        try:
            found = self._evaluate(js, arg=payload)
        except Exception:  # noqa: BLE001 (rendu en cours : la lecture suivante tranche)
            return None
        return None if found is None else list(found)


def _wanted_count(count: Any, minimum: Any) -> tuple:
    """``(nombre exact ou None, plancher)`` : un seul des deux critères est donné."""
    given = [value for value in (count, minimum) if value not in (None, "", "None")]
    if len(given) != 1:
        raise ValueError("Wait For Ui5 Match Count attend count= (exactement) ou minimum= (au moins), "
                         "l'un ou l'autre ; reçu count=%r et minimum=%r." % (count, minimum))
    value = int(str(given[0]))
    if value < 0:
        raise ValueError("Un nombre de contrôles ne peut pas être négatif : %d." % value)
    return (value, 0) if minimum in (None, "", "None") else (None, value)
