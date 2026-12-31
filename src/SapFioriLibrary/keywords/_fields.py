"""Remplir, lire et vérifier les champs d'un écran UI5 par leur nom affiché, plusieurs à la fois.

Un écran de saisie se décrit comme une liste : ce champ, cette valeur. Écrit contrôle par
contrôle, il demande de connaître le type et l'identifiant de chacun, et de choisir le bon
keyword pour une date, une case ou une liste. Ici le libellé désigne le champ (`label=`, chapitre
``_ui5_bundle_labels``), et le champ dit lui-même comment il se remplit.
"""
import json
from typing import TYPE_CHECKING, Any, Optional

from robot.api import logger
from robot.utils import timestr_to_secs

from sapfx_common.named_fields import (
    as_labels,
    as_named_values,
    as_shown_list,
    by_unique_name,
    is_iso_date,
    numbered_name,
    same_shown_value,
    without_secrets,
)
from sapfx_common.polling import error_headline, poll_until

from .._shown_names import ambiguous_name
from .._ui5_js import ALL_FIELDS_JS, FIELD_STATE_JS, NAMED_FIELDS_JS
from ._base import PermanentFailure
from ._value_help import _key_press

_NO_RUNTIME = ("La page n'a pas de moteur UI5 dans la portée courante : aucun champ à lire. L'application est "
               "peut-être dans un cadre (`Push Ui5 App Frame`).")


class FieldKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : les champs d'un écran, par leur libellé."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        ui5_timeout: Any
        poll_interval: Any
        def _within_reach(self, target: str) -> str: ...
        def _await_last_answer(self, budget: float) -> float: ...
        def _browser(self) -> Any: ...
        def _click_id(self, dom_id: str, budget: "float | None" = None) -> None: ...
        def _evaluate(self, js: str, arg: Any = None) -> Any: ...
        def _page_errors(self) -> str: ...
        def _relaxed_hint(self, selector_parts: dict) -> str: ...
        def _scoped_selector(self, selector: str) -> str: ...
        def _select_entries_by_text(self, control: str, texts: list, budget: float) -> None: ...
        def _wait_control_state(self, *args: Any, **kwargs: Any) -> dict: ...
        def fill_ui5_date(self, *args: Any, **kwargs: Any) -> Any: ...
        def fill_ui5_input(self, *args: Any, **kwargs: Any) -> Any: ...
        def set_ui5_checked_state(self, *args: Any, **kwargs: Any) -> Any: ...

    def fill_ui5_fields(self, values=None, *, containedIn=None, timeout=None, **fields) -> dict[str, Any]:
        """Remplit plusieurs champs d'une page UI5, chacun désigné par le nom affiché à côté.

        Un appel décrit l'écran : ce champ, cette valeur. Le keyword reconnaît chaque champ et fait le
        geste qui convient : texte, date, case, liste déroulante, boutons radio, champ à plusieurs
        valeurs. Pour un champ sans nom affiché, `Fill Ui5 Input` prend une description du contrôle.

        Arguments :
        - ``fields`` : les champs, en arguments nommés : ``First name=Anne``. Une date s'écrit
          ``AAAA-MM-JJ``, une case ``on`` ou ``off``, un choix par le texte de l'entrée, plusieurs
          valeurs dans une liste ou séparées par des virgules. Une valeur vide efface le champ.
        - ``values`` : les mêmes champs dans un dictionnaire, quand un nom contient ``=``.
        - ``containedIn`` : l'identifiant du contrôle où chercher, celui d'un dialogue par exemple,
          quand un nom revient ailleurs sur la page. ``Street @ 2`` désigne aussi le deuxième champ de
          ce nom, dans l'ordre de l'écran.
        - ``timeout`` : combien de temps attendre au plus chaque champ ; sans lui, le délai par défaut
          (voir `Attendre la page`).

        Le nom s'écrit comme à l'écran, sans les deux-points ni l'astérisque ; les majuscules ne
        comptent pas. Un champ à plusieurs valeurs perd celles qu'il portait.

        Rend un dictionnaire : pour chaque nom, ce que la page affiche à la fin. Un code saisi y
        devient souvent un texte, ``Travel from Walldorf (070010)`` pour ``070010``.

        Échoue au premier champ introuvable, ambigu ou qui ne se remplit pas, puis quand la page
        signale une valeur en erreur, message compris. Certaines applications ne contrôlent une valeur
        qu'à l'enregistrement : vérifier aussi ce qui suit. Pour les cellules d'une table, prendre
        `Fill Ui5 Table Row`.

        Exemple :
        | ${shown}=    `Fill Ui5 Fields`    First name=Anne    Date of birth=1990-03-14    Country=England
        | ...    Automatic transmission=off
        | Should Be Equal    ${shown}[Country]    England
        """
        wanted = as_named_values(values, fields)
        budget = self._fields_budget(timeout)
        # Un champ rempli pendant qu'une réponse arrive (un brouillon neuf) reprend la valeur du serveur.
        self._settle(budget)
        for label, value in wanted.items():
            try:
                self._fill_field(label, containedIn, value, budget)
            except AssertionError as error:
                raise PermanentFailure("Champ '%s' : %s" % (label, error)) from error
        self._settle(budget)
        states = self._read_named(list(wanted), containedIn, budget)
        shown = without_secrets({label: state["value"] for label, state in states.items()}, wanted)
        refused = ["  '%s' montre %r : %s" % (label, shown[label], state["state_text"] or "sans explication")
                   for label, state in states.items() if state["state"] == "Error"]
        if refused:
            raise AssertionError("L'application refuse %d valeur(s) :\n%s" % (len(refused), "\n".join(refused)))
        return shown

    def read_ui5_fields(self, *labels, containedIn=None, timeout=None) -> dict[str, Any]:
        """Lit les champs d'une page UI5 par leur nom affiché : tous, ou ceux qu'on nomme.

        Sans argument, le keyword rend tous les champs visibles, ce qui aide à découvrir comment les
        nommer. Les noms rendus se réutilisent dans `Fill Ui5 Fields`, et dans tout keyword qui accepte
        ``label=``. Pour vérifier des valeurs, `Ui5 Fields Should Be` les attend.

        Arguments :
        - ``labels`` : les noms des champs à lire, un par argument ou dans une liste. Sans eux, tous
          les champs visibles qui ont un nom.
        - ``containedIn`` : l'identifiant du contrôle où chercher, celui d'un dialogue par exemple.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).

        Rend un dictionnaire, dans l'ordre de l'écran : le nom et la valeur affichée. Une case vaut
        ``True`` ou ``False``, un choix le texte de l'entrée, un champ à plusieurs valeurs une liste, une
        date le texte affiché, un mot de passe ``***``. Quand deux champs ont le même nom, le deuxième,
        dans l'ordre de l'écran, a pour clé ``Nom @ 2``.

        La page est relue jusqu'à deux lectures identiques. Échoue quand la page n'a pas de moteur UI5,
        n'affiche aucun champ nommé, et quand un nom demandé est introuvable ou désigne plusieurs
        champs. Les tableaux se lisent avec `Read Ui5 Table`.

        Exemple :
        | ${fields}=    `Read Ui5 Fields`
        | Should Be Equal    ${fields}[Automatic transmission]    ${True}
        | ${two}=    `Read Ui5 Fields`    Name    Country
        | Should Be Equal    ${two}[Country]    Germany
        """
        budget = self._fields_budget(timeout)
        names = as_labels(labels)
        if names:
            return {label: state["value"] for label, state in self._read_named(names, containedIn, budget).items()}
        found = self._read_twice(lambda: self._fields(ALL_FIELDS_JS, str(containedIn or "")),
                                 lambda each: each and not any(state["pending"] for state in each), budget)
        if not found:
            raise AssertionError("Aucun champ nommé n'est visible%s.%s" % (
                " dans '%s'" % containedIn if containedIn else " sur la page", self._page_errors()))
        return by_unique_name((state["label"], state["value"]) for state in found)

    def ui5_fields_should_be(self, values=None, *, containedIn=None, timeout=None, **fields) -> None:
        """Attend que plusieurs champs d'une page UI5 affichent la valeur voulue, désignés par leur nom.

        La page est relue jusqu'à ce que tout concorde : inutile d'attendre avant. Au bout du délai,
        l'échec donne tous les écarts à la fois, valeur affichée et valeur attendue. Pour lire sans
        vérifier, prendre `Read Ui5 Fields` ; pour une propriété précise d'un contrôle, `Ui5 Property
        Should Be`.

        Arguments :
        - ``fields`` : les champs et leur valeur attendue, en arguments nommés : ``Country=England``. Une
          case se compare à ``on`` ou ``off``, une date à ``AAAA-MM-JJ`` ou au texte affiché, un champ à
          plusieurs valeurs à une liste, ou à ces valeurs séparées par une virgule. Une valeur entre
          barres obliques est une expression régulière : ``/070010/``.
        - ``values`` : les mêmes champs dans un dictionnaire, quand un nom contient ``=``.
        - ``containedIn`` : l'identifiant du contrôle où chercher, celui d'un dialogue par exemple.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).

        La comparaison porte sur le texte entier, majuscules comprises, aux espaces près. Le nom s'écrit
        comme à l'écran, sans les deux-points ni l'astérisque.

        Échoue aussi quand un nom est introuvable, en donnant le plus proche, ou désigne plusieurs
        champs. Un mot de passe se lit ``***``, donc sa valeur ne se vérifie pas ici.

        Exemple :
        | `Fill Ui5 Fields`    First name=Anne    Date of birth=1990-03-14
        | `Ui5 Fields Should Be`    First name=Anne    Date of birth=1990-03-14    Country=Germany
        """
        wanted = as_named_values(values, fields)
        budget = self._fields_budget(timeout)

        def differing(found: Optional[list]) -> list[tuple]:
            return [(label, value, states) for (label, value), states in zip(wanted.items(), found or [], strict=False)
                    if len(states) != 1 or not same_shown_value(states[0]["value"], value, states[0].get("iso", ""))]

        last: Any = None

        def match() -> bool:
            nonlocal last
            last = self._named_fields(list(wanted), containedIn)
            return last is not None and not differing(last)

        if poll_until(match, budget, step=self.poll_interval):
            return
        if last is None:
            raise AssertionError(_NO_RUNTIME)
        lines = ["  '%s' : %r affiché, %r attendu" % (label, states[0]["value"], value) if len(states) == 1
                 else "  " + self._not_one_field(label, containedIn, states)
                 for label, value, states in differing(last)]
        raise AssertionError("%d champ(s) sur %d ne montrent pas la valeur attendue, relus pendant %g s :\n%s%s"
                             % (len(lines), len(wanted), budget, "\n".join(lines), self._page_errors()))

    # -- internes -------------------------------------------------------------

    def _fields_budget(self, timeout: Any) -> float:
        return float(timestr_to_secs(timeout if timeout is not None else self.ui5_timeout))

    def _settle(self, budget: float) -> None:
        """Attend la réponse du serveur au dernier geste. Une page qui ne se repose jamais n'est pas
        un échec : les champs se remplissent et se lisent quand même."""
        try:
            self._await_last_answer(budget)
        except AssertionError as busy:
            logger.info("La page ne revient pas au repos : %s" % error_headline(busy))

    def _fields(self, js: str, arg: str) -> Optional[list]:
        """Une lecture de la page ; ``None`` quand elle ne se lit pas."""
        try:
            found = self._evaluate(js, arg=arg)
        except Exception:  # noqa: BLE001 (rendu en cours : la lecture suivante tranche)
            return None
        return None if found is None else list(found)

    def _named_fields(self, labels: list, contained_in: Any) -> Optional[list]:
        """Les champs qui portent chacun des noms ; le énième seulement pour ``Nom @ 2``."""
        names = [numbered_name(str(label)) for label in labels]
        found = self._fields(NAMED_FIELDS_JS, json.dumps({"names": [name for name, _rank in names],
                                                          "containedIn": contained_in or None}))
        return found and [states if rank is None else states[rank - 1:rank]
                          for (_name, rank), states in zip(names, found, strict=True)]

    def _read_twice(self, read: Any, ready: Any, budget: float) -> list:
        """Ce que ``read`` rend deux fois de suite à l'identique, ou sa dernière réponse au bout du délai."""
        last: Any = None

        def stable() -> bool:
            nonlocal last
            before = last
            last = read()
            return last is not None and ready(last) and last == before

        poll_until(stable, budget, step=self.poll_interval, at_least=2)
        if last is None:
            raise AssertionError(_NO_RUNTIME)
        return last

    def _read_named(self, labels: list, contained_in: Any, budget: float) -> dict[str, dict]:
        """L'état de chaque champ nommé ; échec si l'un manque ou si deux portent son nom."""
        found = self._read_twice(lambda: self._named_fields(labels, contained_in),
                                 lambda each: all(len(states) == 1 and not states[0]["pending"]
                                                  for states in each), budget)
        for label, states in zip(labels, found, strict=True):
            if len(states) != 1:
                raise AssertionError(self._not_one_field(label, contained_in, states))
        return {label: dict(states[0]) for label, states in zip(labels, found, strict=True)}

    def _not_one_field(self, label: str, contained_in: Any, states: list) -> str:
        if states:
            return ambiguous_name("'%s'" % label, states, "'%s @ 2' désigne le deuxième, et containedIn= le "
                                  "contrôle où chercher." % label, first=1)
        return "'%s' n'est pas à l'écran.%s" % (label, self._relaxed_hint({"label": numbered_name(label)[0]}))

    def _fill_field(self, label: str, contained_in: Any, value: Any, budget: float) -> None:
        """Remplit le champ par le geste de son type."""
        found: Any = None

        def alone() -> bool:
            nonlocal found
            found = self._named_fields([label], contained_in)
            return found is not None and len(found[0]) == 1

        if not poll_until(alone, budget, step=self.poll_interval):
            raise AssertionError(_NO_RUNTIME if found is None else self._not_one_field(label, contained_in, found[0]))
        self._fill_control(found[0][0]["id"], value, budget)

    def _fill_control(self, control: str, value: Any, budget: float) -> str:
        """Remplit un contrôle connu, un champ ou une cellule de table. Rend celui qui a reçu la valeur."""
        state = self._wait_control_state(FIELD_STATE_JS, self._within_reach(control), budget,
                                         lambda s: s["changeable"] and not s["pending"])
        kind, field = state["kind"], state["id"]
        if not state["changeable"]:
            raise PermanentFailure(
                "il ne se remplit pas (%s) : il est en affichage ou désactivé, et montre %r.%s"
                % (state["type"], state["value"],
                   " Sa valeur se choisit dans son aide à la saisie : `Pick Ui5 Value Help`."
                   if state["value_help"] else ""))
        if kind == "checked":
            self.set_ui5_checked_state(value, id=field, timeout=budget)
        elif kind == "choice":
            self._press_choice(state, value, budget)
        elif kind == "list":
            self._select_entries_by_text(field, as_shown_list(value) if state["multiple"] else [str(value)], budget)
        elif kind == "date" and is_iso_date(value):
            self.fill_ui5_date(str(value).strip(), id=field)
        elif kind == "tokens":
            self._replace_tokens(state, as_shown_list(value), budget)
        else:
            self.fill_ui5_input(value, commit="Tab", id=field)
        return str(field)

    def _replace_tokens(self, state: dict, texts: list, budget: float) -> None:
        """Les valeurs du champ deviennent ``texts``. Chacune est attendue, en jeton, avant la suivante :
        UI5 la cherche, et ce qui se tape pendant ce temps la remplace. La dernière peut rester en
        texte : certains champs la prennent ainsi."""
        field = state["id"]
        if state["typed"]:
            self.fill_ui5_input("", id=field)
        self._clear_tokens(state, budget)
        for count, text in enumerate(texts, 1):
            self.fill_ui5_input(text, commit="Enter", id=field)
            if count == len(texts):
                return
            state = self._wait_control_state(FIELD_STATE_JS, field, budget, lambda s, count=count: (
                s["state"] == "Error" or (s["tokens"] >= count and not s["typed"])))
            if state["state"] == "Error" or state["tokens"] < count:
                raise AssertionError("il ne retient pas %r : %s" % (
                    text, state["state_text"] or "le texte reste dans la zone de saisie. Choisir chaque "
                    "valeur dans son aide, avec `Pick Ui5 Value Help`."))

    def _clear_tokens(self, state: dict, budget: float) -> None:
        """Vide le champ au clavier : dans la zone de saisie vide, un retour arrière choisit le dernier
        jeton ; sur un jeton, il le retire. Le jeton suivant ne prend pas toujours le focus."""
        def seen(s: dict) -> tuple:
            return s["tokens"], s["focus"]

        field = state["id"]
        for _press in range(3 * state["tokens"]):
            if not state["tokens"]:
                return
            if state["focus"] == "token":
                self._browser().keyboard_key(_key_press(), "Backspace")
            else:
                self._browser().press_keys(self._scoped_selector('css=[id="%s"] input' % field), "Backspace")
            before = seen(state)
            state = self._wait_control_state(FIELD_STATE_JS, field, budget,
                                             lambda s, before=before: seen(s) != before)
        if state["tokens"]:
            raise AssertionError("ses valeurs ne s'effacent pas : %s." % state["value"])

    def _press_choice(self, state: dict, value: Any, budget: float) -> None:
        entry = next((e for e in state["entries"] if same_shown_value(e["text"], value)), None)
        if entry is None:
            raise PermanentFailure("%r n'est pas un de ses choix : %s." % (
                value, ", ".join("'%s'" % e["text"] for e in state["entries"])))
        if entry["selected"]:
            return
        self._click_id(entry["id"], budget)
        after = self._wait_control_state(FIELD_STATE_JS, state["id"], budget,
                                         lambda s: same_shown_value(s["value"], value), confirmed=True)
        if not same_shown_value(after["value"], value):
            raise AssertionError("il montre %r après le choix de %r." % (after["value"], value))
