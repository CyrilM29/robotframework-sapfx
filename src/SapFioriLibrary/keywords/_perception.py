"""Mixin perception : arbre UI5 et fiche de controle.

`Get Ui5 Page Tree` (``mode=diff`` : differentiel depuis la derniere
perception) et la fiche d'un controle au registre (`Get Ui5 Control Info`,
`Get Ui5 Aggregation Info`, `Get Ui5 Control Metadata`).

Extrait de ``SapFioriLibrary.py`` (convention #13).
"""

import json
from typing import TYPE_CHECKING, Any, Literal

from robot.api import logger
from robot.utils import timestr_to_secs

from sapfx_common.perception_diff import diff_perception
from sapfx_common.polling import poll_until

from .._ui5_js import (
    CONTROL_INFO_JS,
    CONTROL_METADATA_JS,
    DUMP_TREE_JS,
)
from .._ui5_runtime import (
    build_control_selector,
    selector_to_json,
)

# Première ligne d'un diff demandé dans un autre cadre : un commentaire, le texte reste du XML.
_OTHER_FRAME = "autre cadre que la lecture précédente : arbre entier, rien à comparer"


class PerceptionKeywords:
    """Mixin compose dans :class:`SapFioriLibrary` (voir ce module).
    Suppose la page active de Browser accessible via ``self._browser()``
    et la plomberie de ``_base.py`` disponible par composition."""

    if TYPE_CHECKING:
        # Contrat du composite, pour mypy seulement : les
        # keywords annotés font vérifier leurs corps.
        def _act_with_retry(self, *args: Any, **kwargs: Any) -> Any: ...
        def _decode_image_to_gray(self, *args: Any, **kwargs: Any) -> Any: ...
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _page_png(self, *args: Any, **kwargs: Any) -> Any: ...
        def _relaxed_hint(self, *args: Any, **kwargs: Any) -> Any: ...
        def _scoped_selector(self, *args: Any, **kwargs: Any) -> Any: ...
        poll_interval: Any
        ui5_timeout: Any
        _last_page_tree: Any
        _ui5_frame: Any

    def get_ui5_page_tree(self, mode: Literal["full", "diff"] = "full"):
        """Rend la liste des contrôles SAPUI5 dessinés dans la page, avec leur type, leur identifiant
        et leurs textes.

        C'est la lecture à faire quand on écrit un test : elle montre comment la page s'appelle de
        l'intérieur, donc quoi mettre dans ``controlType``, ``properties`` ou ``idSuffix``. Quand on
        sait déjà ce qu'on cherche, `Get Ui5 Ids` et `Get Ui5 Control Info` sont plus courts à lire.

        Arguments :
        - ``mode`` : ``full`` (par défaut) rend tout. ``diff`` ne rend que ce qui a changé depuis
          l'appel précédent, pratique juste après un clic.

        Rend un texte au format XML, les contrôles emboîtés comme dans la page. Chaque balise porte
        le nom court du type, puis ``id``, ``controlType`` (le type entier) et les textes et valeurs
        affichés, coupés à 200 caractères. En ``diff``, une ligne ``-`` a disparu, une ligne ``+``
        est apparue, et le reste est compté. Le premier appel en ``diff`` rend tout.

        Attend qu'un contrôle au moins soit dessiné, dans le délai par défaut (voir `Attendre la
        page`). Échoue si rien ne vient : la page n'est pas une page SAPUI5, ou l'application est
        dans un cadre où il faut entrer. Après être entré dans un cadre, ou en être sorti, ``diff``
        rend de nouveau tout, avec une première ligne qui le dit : deux cadres ne se comparent pas.

        Exemple :
        | ${tree}=    `Get Ui5 Page Tree`
        | Should Contain    ${tree}    sap.m.Table
        | ${changes}=    `Get Ui5 Page Tree`    mode=diff
        """
        def _dump_tree():
            try:
                return self._evaluate(DUMP_TREE_JS, arg=None)
            except Exception:
                # transitoire pendant un re-rendu (ex. navigation par hash) : le
                # sondage doit continuer, pas s'interrompre sur la première erreur.
                return None

        tree = poll_until(_dump_tree, timestr_to_secs(self.ui5_timeout), step=self.poll_interval)
        if not tree:
            raise AssertionError(
                "No UI5 control tree on the current page (UI5 not ready, or "
                "not a UI5 app). Call Get Page Composition to see which "
                "technologies this page hosts (and which engines/frames to "
                "use).")
        frame, previous = self._last_page_tree or (self._ui5_frame, None)
        self._last_page_tree = (self._ui5_frame, tree)
        if str(mode).strip().lower() != "diff":
            return tree
        if frame != self._ui5_frame:
            logger.info("Cadre de la lecture précédente : %s ; cadre courant : %s."
                        % (frame or "page principale", self._ui5_frame or "page principale"))
            return "<!-- %s -->\n%s" % (_OTHER_FRAME, tree)
        return diff_perception(previous, tree, xml=True)

    # -- fiche de contrôle : type, propriétés, contexte de liaison --------------

    def _control_info(self, selector_parts, aggregation=None, index=None,
                      model=None):
        """Appelle ``controlInfo`` du bundle et traduit ``null`` (pas de
        runtime UI5) en échec actionnable, commun aux deux keywords."""
        payload = {"selector": json.loads(
            selector_to_json(build_control_selector(**selector_parts)))}
        if aggregation is not None:
            payload["aggregation"] = str(aggregation)
            payload["index"] = int(index or 0)
        if model:
            payload["model"] = str(model)
        result = self._evaluate(CONTROL_INFO_JS, arg=json.dumps(payload))
        if result is None:
            raise AssertionError(
                "Aucun runtime UI5 sur la portée courante : impossible de "
                "lire la fiche des contrôles. Sonder d'abord avec `Ui5 "
                "Runtime Is Present`, et vérifier la portée de frame avec "
                "`Get Ui5 Frame Stack`.")
        return result

    def get_ui5_control_info(self, model=None, **selector_parts):
        """Donne la fiche des contrôles qui correspondent : type exact, propriétés, et donnée affichée.

        Utile pour comprendre un contrôle, ou pour retrouver la clé d'un enregistrement que l'écran
        ne montre pas. Pour une seule propriété, `Get Ui5 Property` est plus direct.

        Arguments :
        - ``model`` : le nom du modèle dont lire la donnée. Un modèle est la réserve de données où
          puise l'application ; sans ce nom, on lit le modèle par défaut.
        - ``selector_parts`` : ce qui désigne le contrôle, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend une liste d'un dictionnaire par contrôle dessiné :
        - ``id``, ``type`` (le nom entier, ``sap.m.Table``) et ``rendered``.
        - ``properties`` : les propriétés à valeur simple. ``property_keys`` donne le nom de toutes,
          y compris celles dont la valeur est une liste.
        - ``binding`` : la donnée liée, ``None`` s'il n'y en a pas, sinon ``path`` (son adresse),
          ``object`` (ses champs simples) et ``object_keys`` (le nom de tous ses champs).

        La lecture n'attend pas. Aucun contrôle trouvé rend une liste vide, sans échec. Échoue sur
        une page sans SAPUI5.

        Exemple :
        | ${info}=    `Get Ui5 Control Info`    idSuffix=SEPMRA_C_PD_Product--responsiveTable
        | Should Be Equal    ${info}[0][type]    sap.m.Table
        """
        return list(self._control_info(selector_parts, model=model) or [])

    def get_ui5_aggregation_info(self, aggregation, index: int = 0, model=None,
                                 **selector_parts):
        """Liste les éléments contenus dans un contrôle, même ceux que la page n'a pas dessinés.

        Une agrégation est une famille d'enfants d'un contrôle : les ``items`` d'une liste, les
        ``columns`` d'une table. Les entrées d'une liste déroulante fermée n'existent pas encore à
        l'écran, mais le contrôle les connaît : ce keyword les lit. Pour les lignes d'une table avec
        leurs valeurs, prendre `Read Ui5 Table`.

        Arguments :
        - ``aggregation`` : le nom de la famille, ``items``, ``columns`` ou ``rows`` par exemple.
          `Get Ui5 Control Metadata` donne celles que le contrôle possède.
        - ``index`` : quel contrôle prendre quand plusieurs correspondent, à partir de 0 (le premier
          par défaut).
        - ``model`` : le nom du modèle dont lire la donnée des enfants ; sans lui, le modèle par
          défaut.
        - ``selector_parts`` : ce qui désigne le contrôle, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend une liste de fiches, avec les mêmes clés que `Get Ui5 Control Info` ; ``rendered`` dit
        si l'enfant est dessiné. Une agrégation vide rend une liste vide.

        La lecture n'attend pas. Échoue quand aucun contrôle ne correspond, quand ``index`` dépasse
        leur nombre, ou quand le contrôle n'a pas cette agrégation.

        Exemple :
        | ${columns}=    `Get Ui5 Aggregation Info`    columns    idSuffix=fe::table::Travel::LineItem-innerTable
        | Should Be Equal    ${columns}[0][type]    sap.m.Column
        """
        result = self._control_info(selector_parts, aggregation=aggregation,
                                    index=index, model=model)
        if isinstance(result, dict) and "__out_of_range" in result:
            matched = int(result["__out_of_range"] or 0)
            if matched == 0:
                raise AssertionError(
                    "No UI5 control matched %s on the current page.%s"
                    % (selector_parts, self._relaxed_hint(selector_parts)))
            raise AssertionError(
                "%s matched %d control(s); index %s is out of range."
                % (selector_parts, matched, index))
        if isinstance(result, dict) and "__no_aggregation" in result:
            raise AssertionError(
                "Le contrôle résolu ne déclare pas d'agrégation '%s' : "
                "vérifier son type avec `Get Ui5 Control Info` (les listes "
                "portent `items`, les tables `rows`/`items` selon la "
                "famille)." % result["__no_aggregation"])
        return list(result or [])

    def get_ui5_control_metadata(self, **selector_parts):
        """Décrit ce qu'un contrôle SAPUI5 sait faire : ses propriétés, ses enfants possibles, ses
        événements.

        La lecture porte sur la définition du contrôle, pas sur ses valeurs du moment, que donne
        `Get Ui5 Control Info`. Elle répond à deux questions pratiques : quelles propriétés mettre
        dans ``properties=``, quelle agrégation donner à `Get Ui5 Aggregation Info`.

        Arguments :
        - ``selector_parts`` : ce qui désigne le contrôle, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend une liste d'un dictionnaire par contrôle trouvé :
        - ``id``, ``type`` et ``lineage`` (le type, puis tous ceux dont il hérite).
        - ``properties`` : pour chaque nom, ``type`` et ``default``.
        - ``aggregations`` et ``associations`` : pour chaque nom, ``type`` et ``multiple`` (un seul
          enfant, ou plusieurs).
        - ``events`` : les événements.

        Chaque membre porte aussi ``origin``, le type qui le définit, et ``borrowed``, ``True``
        quand il est hérité.

        La lecture n'attend pas. Aucun contrôle trouvé rend une liste vide. Échoue sur une page sans
        SAPUI5.

        Exemple :
        | ${metadata}=    `Get Ui5 Control Metadata`    idSuffix=SEPMRA_C_PD_Product--responsiveTable
        | Should Be Equal    ${metadata}[0][properties][growingThreshold][type]    int
        """
        payload = {"selector": json.loads(
            selector_to_json(build_control_selector(**selector_parts)))}
        result = self._evaluate(CONTROL_METADATA_JS, arg=json.dumps(payload))
        if result is None:
            raise AssertionError(
                "Aucun runtime UI5 sur la portée courante : impossible de "
                "lire l'inventaire de métadonnées. Sonder d'abord avec `Ui5 "
                "Runtime Is Present`, et vérifier la portée de frame avec "
                "`Get Ui5 Frame Stack`.")
        return list(result or [])

    # -- assertion visuelle (parité du canal ECC) -------------------------------


