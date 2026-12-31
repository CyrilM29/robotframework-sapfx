"""L'ABSENCE d'un élément hors du registre UI5 : WebGUI, Web Components, DOM.

Le pendant négatif des trois `... Should Be Visible` de ces moteurs, et le miroir de ce que
fait `Ui5 Control Should Not Be Visible` pour les contrôles UI5. Chaque keyword ATTEND le
départ de l'élément : un popup se referme, un message s'efface, une fenêtre SAP se ferme
après l'aller-retour serveur.

Une page qui ne se lit pas n'est pas une absence, ni un sélecteur qui ne peut rien désigner.
Pour le WebGUI, une page sans aucun élément SAP n'a plus de session : l'élément n'y est pas
« absent », il n'y a plus d'écran ; et la réponse de SAP au dernier geste est attendue
d'abord, une fenêtre d'erreur n'arrivant qu'avec elle. De même une page qui n'a jamais chargé
UI5 Web Components (mauvaise page, mauvais cadre), une page en cours de chargement, et un CSS
mal écrit. Ailleurs, l'absence doit se lire deux fois de suite, une page qui navigue étant
vide un instant.
"""
from typing import TYPE_CHECKING, Any

from robot.utils import timestr_to_secs

from sapfx_common.gui_element_id import GuiElementIdInput
from sapfx_common.polling import error_headline, poll_until

from .._ui5_js import RESOLVE_DOM_JS, RESOLVE_WC_JS, relative_sid
from .._ui5_runtime import build_dom_selector, build_wc_selector, selector_to_json
from ._base import PermanentFailure, accepted

# Les éléments VISIBLES portant exactement ce SID, sous les deux encodages du `lsdata`
# (JSON ou littéral JS). `null` : aucun élément SAP sur la page, donc pas de session. Une fenêtre se
# reconnaît aussi à son `/shell`, comme dans `sid_xpath`.
SID_VISIBLE_PROBE_JS = (
    "(first, second) => { const sid = String((second === undefined) ? first : second); "
    "const nodes = Array.from(document.querySelectorAll('[lsdata]')); if (!nodes.length) return null; "
    "const names = /^wnd\\[[1-9]\\d*\\]$/.test(sid) ? [sid, sid + '/shell'] : [sid]; "
    "const marks = names.flatMap(name => ['\"SID\":\"' + name + '\"', \"SID:'\" + name + \"'\"]); "
    "return nodes.filter(e => { const data = e.getAttribute('lsdata') || ''; "
    "if (!marks.some(mark => data.indexOf(mark) !== -1)) return false; "
    "const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 "
    "&& getComputedStyle(e).visibility !== 'hidden'; }).map(e => String(e.id || sid)); }")

# Ce qui empêche une page où rien ne correspond de prouver une absence, vide quand rien ne
# l'empêche. Le moteur d'UI5 Web Components laisse toujours un élément à lui
# (`ui5-shared-resources`), même quand aucun composant n'est affiché.
WC_OBJECTION_JS = (
    "() => Array.from(document.getElementsByTagName('*'))"
    ".some(e => e.tagName.toLowerCase().indexOf('ui5-') === 0) ? '' : 'sans aucun UI5 Web Component'")

DOM_OBJECTION_JS = "() => document.readyState === 'loading' ? 'encore en chargement' : ''"


class AbsenceKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` : attendre qu'un élément WebGUI, Web
    Component ou DOM quitte l'écran."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        ui5_timeout: Any
        def _await_last_answer(self, budget: float) -> float: ...
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...

    def sid_should_not_be_visible(self, sid: GuiElementIdInput, timeout=None) -> None:
        """Attend qu'un élément du WebGUI ait quitté l'écran, et échoue s'il est encore visible à la
        fin du délai.

        Pour une transaction SAP GUI classique affichée dans le navigateur (voir `Choisir le bon
        moteur`). ``wnd[1]`` désigne la première fenêtre modale : le keyword vérifie alors qu'elle
        s'est fermée, ou qu'un geste n'en a ouvert aucune. La réponse de SAP au dernier geste est
        attendue d'abord.

        Arguments :
        - ``sid`` : l'identifiant que l'élément porte dans SAP GUI, ``wnd[0]/tbar[1]/btn[8]`` par
          exemple.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).

        Un identifiant mal écrit n'est jamais à l'écran, donc le test passe toujours : le vérifier
        une fois avec `Sid Should Be Visible`, avant le geste. Échoue aussi quand la page ne porte
        plus aucun élément SAP : la session est perdue, ce n'est pas une absence. Pour une
        déconnexion, prendre `Log Off Webgui Session`.

        Exemple :
        | `Click Sid`    wnd[0]/tbar[1]/btn[31]
        | `Click Sid`    wnd[1]/tbar[0]/btn[0]
        | `Sid Should Not Be Visible`    wnd[1]
        """
        budget = self._await_last_answer(self._absence_budget(timeout))
        self._require_absent(SID_VISIBLE_PROBE_JS, relative_sid(sid), "élément WebGUI %s" % sid, budget, 1)

    def wc_control_should_not_be_visible(self, *, timeout=None, **selector_parts) -> None:
        """Attend qu'un composant UI5 Web Components ait quitté l'écran, et échoue s'il est encore
        visible à la fin du délai.

        Ces composants sont les balises HTML qui commencent par ``ui5-``. Pour un contrôle UI5
        classique, prendre `Ui5 Control Should Not Be Visible` ; pour un dialogue, `Wait For Ui5
        Popup To Close`.

        Arguments :
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).
        - ``selector_parts`` : ce qui désigne le composant, en arguments nommés : ``tag=Button``,
          ``text=``, ``name=``, ``properties=``, ``id=`` ou ``idSuffix=`` (voir `Choisir le bon
          moteur`).

        Un critère mal écrit ne correspond à rien, donc le test passe toujours : le vérifier une
        fois avec `Wc Control Should Be Visible`, avant le geste. Échoue aussi sur une page sans
        aucun composant de cette sorte : c'est la mauvaise page, ou un cadre où l'on n'est pas entré
        (voir `Une application dans un cadre`).

        Exemple :
        | `Wc Control Should Not Be Visible`    tag=Dialog
        """
        selector = build_wc_selector(**selector_parts)
        self._require_absent(RESOLVE_WC_JS, selector_to_json(selector),
                             "Web Component %s" % selector, self._absence_budget(timeout), 2,
                             WC_OBJECTION_JS)

    def dom_element_should_not_be_visible(self, *, timeout=None, **selector_parts) -> None:
        """Attend qu'un élément HTML ordinaire ait quitté l'écran, et échoue s'il est encore visible à
        la fin du délai.

        Pour les zones qui ne sont pas faites de contrôles SAP : le bouton d'une page de connexion
        une fois connecté, un bandeau de cookies refermé. Pour un contrôle UI5, prendre `Ui5 Control
        Should Not Be Visible`.

        Arguments :
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).
        - ``selector_parts`` : ce qui désigne l'élément, en arguments nommés : ``role=``, ``name=``,
          ``text=``, ``tag=``, ``css=``, ``properties=``, ``id=`` ou ``idSuffix=`` (voir `Choisir le
          bon moteur`).

        Un critère mal écrit ne correspond à rien, donc le test passe toujours : le vérifier une
        fois avec `Dom Element Should Be Visible`, avant le geste. Seul un ``css=`` à la syntaxe
        fausse est refusé, tout de suite. Une page qui charge encore ne prouve rien : le keyword
        attend qu'elle soit chargée. Une page vide, elle, passe : vérifier aussi que l'écran suivant
        est là.

        Exemple :
        | `Dom Element Should Not Be Visible`    role=button    name=Log On
        """
        selector = build_dom_selector(**selector_parts)
        self._require_absent(RESOLVE_DOM_JS, selector_to_json(selector), "élément DOM %s" % selector,
                             self._absence_budget(timeout), 2, DOM_OBJECTION_JS)

    def _absence_budget(self, timeout: Any) -> float:
        return float(timestr_to_secs(timeout if timeout is not None else self.ui5_timeout))

    def _require_absent(self, js: str, payload: str, what: str, budget: float, reads: int,
                        objection_js: str = "") -> None:
        """``reads`` lectures vides de suite, en au plus ``budget`` secondes. ``objection_js``
        dit pourquoi une page où rien ne correspond ne prouverait rien."""
        last: dict = {"found": None, "empty_reads": 0, "why": "sans écran SAP"}

        def absent() -> bool:
            try:
                found = accepted(self._evaluate(js, arg=payload))
                objection = self._evaluate(objection_js, arg=payload) if found == [] and objection_js else ""
                if objection:
                    last.update(found=None, why=str(objection))
                else:
                    last.update(found=None if found is None else list(found), why="sans écran SAP")
            except PermanentFailure:
                raise
            except Exception as error:  # noqa: BLE001 (page qui navigue : relue)
                last.update(found=None, why="qui ne se lit pas (%s)" % error_headline(error))
            last["empty_reads"] = last["empty_reads"] + 1 if last["found"] == [] else 0
            return last["empty_reads"] >= reads

        settled = poll_until(absent, budget, step=self.poll_interval, at_least=reads)
        if settled:
            return
        if last["found"] is None:
            raise AssertionError("Absence non vérifiable : %s, sur une page %s." % (what, last["why"]))
        if not last["found"]:
            raise AssertionError("Absence non établie après %g s : %s, vu puis disparu, sans deux "
                                 "lectures vides de suite." % (budget, what))
        raise AssertionError("Encore visible après %g s : %s (%d occurrence(s))."
                             % (budget, what, len(last["found"])))
