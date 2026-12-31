"""Mixin *extraction tabulaire du canal web* : ce qu'une table DÉCLARE.

Il existe parce que les deux canaux web savent rendre un tableau et ne savent
pas dire qu'ils n'en ont rendu qu'un morceau.

* `Get Ui5 Table Info` : le contrat d'une table UI5, par opposition à son
  contenu. `Read Ui5 Table`, son voisin d'`_actions.py`, rend les lignes
  INSTANCIÉES : mesuré le 2026-09-15 sur une List Report Fiori Elements, 30
  lignes pour 4133 déclarées par le binding, toutes les 30 parfaitement
  remplies. Aucune ligne vide, aucune numérotation qui saute, aucun signal :
  seul le total déclaré fait la différence entre un inventaire et un extrait.

* `Read Webgui Grid` / `Get Webgui Grid Info` : la lecture d'une ALV rendue par
  le WebGUI, que le canal ne savait pas faire du tout. Il comptait les entrées
  d'une table (par le popup SE16) sans jamais pouvoir lire la table elle-même.
  Deux faits de rendu sont encodés dans la sonde : le DOM éclate une grille à
  colonnes figées en deux tables HTML alors que les SID des cellules la
  ré-unifient, et la grille publie dans son ``lsdata`` les identifiants
  TECHNIQUES de ses colonnes (``ColumnIDs``) plus son total (``totalRows``).
  Mesuré : 2000 lignes déclarées, 43 à 200 rendues, sous leur numéro absolu.

Ces keywords perçoivent, ils ne jugent pas : la règle de refus est commune aux
trois canaux et vit dans :mod:`sapfx_common.table_extract`
(`Table Extract Should Be Complete`), pour qu'un canal de plus n'oblige pas à
la réécrire, et l'oublier.

Extrait de ``_actions.py`` / ``_engines.py`` (convention #13).
"""

from typing import TYPE_CHECKING, Any

from robot.utils import timestr_to_secs

from sapfx_common.polling import poll_until

from .._ui5_js import (
    TABLE_INFO_JS,
    WEBGUI_GRID_PROBE_JS,
    relative_sid,
)
from .._ui5_runtime import build_control_selector, without_rows
from ._base import PermanentFailure


class TableKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` (voir ce module).
    Suppose la plomberie de ``_base.py`` disponible par composition."""

    if TYPE_CHECKING:
        # Contrat du composite, pour mypy seulement : les
        # keywords annotés font vérifier leurs corps.
        poll_interval: Any
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _resolve_one(self, *args: Any, **kwargs: Any) -> str: ...

    # -- tables UI5 ------------------------------------------------------------

    def get_ui5_table_info(self, index: int = 0, *, timeout=None, **selector_parts):
        """Dit combien de lignes une table UI5 contient en tout, et combien sont chargées dans la page.

        Une longue table SAP Fiori ne charge que ses premières lignes, sans que rien ne le montre
        dans leur contenu. Appeler ce keyword avant de se fier à ce que rend `Read Ui5 Table`, ou
        pour vérifier un nombre de résultats sans les lire.

        Arguments :
        - ``index`` : quelle table prendre quand plusieurs correspondent, à partir de 0 (la première
          par défaut).
        - ``timeout`` : combien de temps attendre la table au plus ; sans lui, le délai par défaut
          (voir `Attendre la page`). Les lignes ne sont pas attendues : appeler d'abord `Wait For
          Ui5 Table Rows`.
        - ``selector_parts`` : ce qui désigne la table, en arguments nommés : ``controlType=``,
          ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend un dictionnaire, dont les clés utiles sont :
        - ``declared_rows`` : le total annoncé par l'application, ou ``None`` si elle n'en donne
          pas.
        - ``rendered_rows`` : le nombre de lignes chargées dans la page, sans les en-têtes de groupe
          ni les emplacements vides.
        - ``complete`` : ``True`` quand tout est chargé, ``False`` quand il en manque, ``None``
          quand le total est inconnu ou encore provisoire.
        - ``length_final`` : ``False`` quand le total est provisoire.
        - ``columns`` : les en-têtes affichés.

        Les autres décrivent la table : ``type``, ``source``, ``binding``, ``selector``,
        ``headers``, ``contexts``, ``growing`` et ``growing_threshold``. Échoue quand aucun contrôle
        ne correspond, et quand celui qui correspond n'a pas de lignes, un bouton par exemple.

        Exemple :
        | ${table}=    `Get Ui5 Table Info`    idSuffix=fe::table::Travel::LineItem-innerTable
        | Should Be Equal As Integers    ${table}[declared_rows]    4133
        | Should Not Be True    ${table}[complete]
        """
        selector = build_control_selector(**selector_parts)
        dom_id = self._resolve_one(selector_parts, index, timeout, noun="table")
        brut = self._evaluate(TABLE_INFO_JS, arg=dom_id)
        if not isinstance(brut, dict):
            raise AssertionError(
                "Lecture du contrat de table impossible pour %s : pas de "
                "runtime UI5 sur la portée courante, ou contrôle disparu entre "
                "sa résolution et sa lecture. Sonder avec Ui5 Runtime Is "
                "Present, et vérifier la portée de frame (Set/Push Ui5 Frame)."
                % selector)
        if not brut.get("source"):
            raise PermanentFailure(without_rows(brut, str(selector))
                                   + "Désigner la table elle-même, par controlType=sap.m.Table ou "
                                   "sap.ui.table.Table ; dans une application SAP Fiori elements, par "
                                   "idSuffix= jusqu'à -innerTable.")
        return _ui5_table_verdict(brut, str(selector))

    # -- grilles ALV du WebGUI (SAP GUI for HTML) ------------------------------

    def read_webgui_grid(self, sid="", timeout=None):
        """Lit une grille ALV affichée dans le WebGUI, avec le nombre total de ses lignes.

        La grille ALV est le tableau à colonnes des transactions SAP ; le WebGUI les affiche dans le
        navigateur. Pour une table d'application SAP Fiori, prendre `Read Ui5 Table`.

        Arguments :
        - ``sid`` : l'identifiant de la grille, ``wnd[0]/usr/cntlGRID1/shellcont/shell`` par
          exemple. La forme complète que donne SAP GUI (``/app/con[0]/ses[0]/wnd[0]/...``) convient
          aussi. Inutile quand l'écran n'en porte qu'une.
        - ``timeout`` : combien de temps attendre la grille, ``20s`` après l'exécution d'un écran de
          sélection. Sans lui, la page est lue une seule fois, tout de suite.

        Rend un dictionnaire, dont les clés utiles sont :
        - ``rows`` : une liste, un dictionnaire par ligne, rangé par nom technique de colonne
          (``MANDT``).
        - ``columns`` et ``headers`` : les noms techniques, et le titre affiché de chacun.
        - ``declared_rows`` : le total annoncé par la grille ; ``rendered_rows`` : le nombre de
          lignes lues.
        - ``complete`` : ``False`` quand il manque des lignes, ``None`` quand le total est inconnu.
        - ``row_numbers`` : le numéro de chaque ligne dans la grille, à partir de 1.
        - ``sid`` : l'identifiant de la grille lue.

        Les autres décrivent l'affichage et le défilement. Une case cochée rend ``X`` et une case
        vide un texte vide ; une icône rend son infobulle, ou à défaut le nom de son image. Le
        serveur n'envoie qu'une partie d'une longue grille : vérifier ``complete`` avant de compter
        ou de comparer, et prendre `Read Full Webgui Grid` s'il manque des lignes. Échoue quand l'écran n'a pas
        de grille (une liste ABAP classique n'en est pas une), et, sans attendre, quand il en a
        plusieurs sans que ``sid`` soit donné : le message donne leurs identifiants.

        Exemple :
        | ${extract}=    `Read Webgui Grid`
        | Should Be True    ${extract}[complete]
        | Should Be Equal As Integers    ${extract}[declared_rows]    2
        """
        # une sélection de 2000 lignes a rendu 200 lignes dans la page, les premières ;
        # ni la valeur 200 ni sa cause ne sont établies, donc ``visible_rows`` et ``scrolling`` se
        # journalisent, ils ne s'assertent pas.
        # jamais la première de plusieurs grilles en silence, le relevé porterait le contenu d'un
        # autre tableau que celui annoncé.
        if timeout is None:
            return self._read_webgui_grid_once(sid)
        last: dict = {"extract": None, "error": None}

        def rendered() -> bool:
            try:
                last.update(extract=self._read_webgui_grid_once(sid), error=None)
            except PermanentFailure:
                raise
            except Exception as error:  # noqa: BLE001 (grille pas encore rendue : relue)
                last.update(extract=None, error=error)
            return bool(last["extract"] and last["extract"]["columns"])

        if poll_until(rendered, timestr_to_secs(timeout), step=self.poll_interval):
            return last["extract"]
        raise AssertionError("Grille WebGUI non rendue après %s : %s" % (
            timeout, last["error"] or "elle ne déclare aucune colonne.")) from last["error"]

    def _read_webgui_grid_once(self, sid: Any) -> dict:
        return _webgui_grid_verdict(self._webgui_grid_payload(sid))

    def _webgui_grid_payload(self, sid: Any) -> dict:
        """Ce que la page rend d'UNE grille, trouvée et désignée sans ambiguïté."""
        wanted = relative_sid(sid or "")
        brut = self._evaluate(WEBGUI_GRID_PROBE_JS, arg=wanted)
        if not isinstance(brut, dict):
            raise AssertionError(
                "Lecture de grille WebGUI impossible : la page n'a pas "
                "répondu. Vérifier qu'une session WebGUI est rendue (Webgui Is "
                "Present) et la portée de frame (Set/Push Ui5 Frame).")
        _refuse_undesignated_grid(brut, wanted)
        return brut

    def get_webgui_grid_info(self, sid="", timeout=None):
        """Décrit une grille ALV affichée dans le WebGUI, sans rendre ses lignes.

        La grille ALV est le tableau à colonnes des transactions SAP ; le WebGUI les affiche dans le
        navigateur. À prendre pour vérifier qu'on est devant la bonne grille, ou combien de lignes
        une sélection a trouvées. Pour le contenu, prendre `Read Webgui Grid`.

        Arguments :
        - ``sid`` : l'identifiant de la grille, ``wnd[0]/usr/cntlGRID1/shellcont/shell`` par
          exemple. La forme complète que donne SAP GUI (``/app/con[0]/ses[0]/wnd[0]/...``) convient
          aussi. Inutile quand l'écran n'en porte qu'une.
        - ``timeout`` : combien de temps attendre la grille, ``20s`` après l'exécution d'un écran de
          sélection. Sans lui, la page est lue une seule fois, tout de suite.

        Rend le dictionnaire de `Read Webgui Grid`, sans la clé ``rows``. Pour un nombre de
        résultats, lire ``declared_rows``, le total annoncé par la grille, et non ``rendered_rows``,
        qui s'arrête aux lignes envoyées à la page. Échoue dans les mêmes cas.

        Exemple :
        | ${grid}=    `Get Webgui Grid Info`
        | Should Be Equal    ${grid}[container]    GRID1
        """
        verdict = dict(self.read_webgui_grid(sid, timeout))
        verdict.pop("rows", None)
        return verdict


def _ui5_table_verdict(payload, description):
    """Normalise le constat du bundle en dict JSON-safe, complétude comprise."""
    declare = payload.get("declared_rows")
    declare = None if declare is None else int(declare)
    rendues = int(payload.get("rendered_rows") or 0)
    final = payload.get("length_final")
    if declare is None or final is False:
        complet = None
    else:
        complet = rendues >= declare
    entetes = [str(h) for h in (payload.get("headers") or [])]
    return {"type": str(payload.get("type") or ""),
            "source": str(payload.get("source") or ""),
            "binding": str(payload.get("binding") or ""),
            "selector": description,
            "columns": entetes,
            "headers": {h: h for h in entetes},
            "rendered_rows": rendues,
            "declared_rows": declare,
            "contexts": payload.get("contexts"),
            "length_final": final,
            "growing": payload.get("growing"),
            "growing_threshold": payload.get("growing_threshold"),
            "complete": complet}


def _refuse_undesignated_grid(payload, wanted):
    """Refuse une grille introuvable, ou une parmi plusieurs, en disant ce que l'écran porte."""
    if not payload.get("found"):
        candidats = [str(c) for c in (payload.get("candidates") or [])]
        elements = int(payload.get("lsdata_elements") or 0)
        if wanted and candidats:
            raise AssertionError(
                "Aucune grille WebGUI au SID %r. Grilles rendues sur cet "
                "écran : %s." % (wanted, ", ".join(candidats)))
        if elements:
            raise AssertionError(
                "Aucune grille ALV (GuiGridView) sur cet écran WebGUI, alors "
                "que %d élément(s) lsdata y sont rendus : la sortie est "
                "peut-être une liste ABAP classique et non une grille. Dans "
                "SE16, Use ALV Grid In Data Browser bascule le mode "
                "d'affichage." % elements)
        raise AssertionError(
            "Aucun élément WebGUI (lsdata) rendu dans la portée courante : la "
            "session WebGUI n'est pas (ou plus) affichée. Sonder avec Webgui "
            "Is Present, et vérifier la portée de frame (Set/Push Ui5 Frame).")

    candidats = [str(c) for c in (payload.get("candidates") or [])]
    if not wanted and len(candidats) > 1:
        raise PermanentFailure(
            "Cet écran WebGUI porte %d grilles ALV et aucune n'a été désignée : "
            "%s. Prendre la première serait un choix silencieux, et le fichier "
            "produit porterait le contenu d'un autre tableau que celui annoncé. "
            "Passer le SID voulu à Read Webgui Grid."
            % (len(candidats), ", ".join(candidats)))


def _webgui_grid_verdict(payload):
    """Normalise ce que la page rend d'une grille WebGUI en dict JSON-safe, complétude comprise."""
    declare = payload.get("declared_rows")
    declare = None if declare is None else int(declare)
    rendues = int(payload.get("rendered_rows") or 0)
    colonnes = [str(c) for c in (payload.get("columns") or [])]
    titres = {str(k): str(v) for k, v in (payload.get("headers") or {}).items()}
    lignes = [{str(k): ("" if v is None else str(v)) for k, v in ligne.items()}
              for ligne in (payload.get("rows") or [])]
    return {"sid": str(payload.get("sid") or ""),
            "candidates": [str(c) for c in (payload.get("candidates") or [])],
            "container": str(payload.get("container") or ""),
            "columns": colonnes,
            "headers": {c: titres.get(c, c) for c in colonnes},
            # Ce que le balayage des en-têtes a RÉELLEMENT trouvé. La carte des
            # titres rebouche chaque trou par l'identifiant de colonne, donc
            # elle a la même forme qu'on ait tout trouvé ou rien : seul ce
            # compteur les distingue.
            "headers_found": int(payload.get("headers_found") or 0),
            "rows": lignes,
            "row_numbers": [int(number) for number in payload.get("row_numbers") or []],
            "rendered_rows": rendues,
            "cell_prefix": str(payload.get("cell_prefix") or ""),
            "declared_rows": declare,
            "visible_rows": payload.get("visible_rows"),
            "first_visible_row": payload.get("first_visible_row"),
            "declared_columns": payload.get("declared_columns"),
            "scrolling": str(payload.get("scrolling") or ""),
            "scrolling_on_demand": bool(payload.get("scrolling_on_demand")),
            "client_cell_threshold": payload.get("client_cell_threshold"),
            "first_row_index": payload.get("first_row_index"),
            "last_row_index": payload.get("last_row_index"),
            "complete": None if declare is None else rendues >= declare}
