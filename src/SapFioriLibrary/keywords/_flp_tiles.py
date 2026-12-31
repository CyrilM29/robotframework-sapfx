"""Mixin tuiles du launchpad : compteur affiché et configuration d'une tuile.

`Get Flp Tile Counter`, `Wait For Flp Tile Counter`, `Refresh Flp Tile
Counter` et `Get Flp Tile Configuration`, nés de la fiche scénario 7
(2026-09-29) : confronter le chiffre d'une tuile dynamique à un agrégat lu par
un autre canal. Jusque-là le compteur se lisait par une sonde JavaScript
inline dans un page object, et la configuration d'une tuile (le service
qu'elle interroge) par un double décodage JSON d'une réponse OData, deux
capacités génériques qui n'avaient rien à faire dans la couche métier
(convention #12). Le rafraîchissement est né de la revue indépendante du même
jour : une tuile chargée au démarrage du launchpad garde sa valeur jusqu'à
son prochain rafraîchissement (450 s pour celle du scénario), donc encadrer
sa LECTURE par deux mesures d'un autre canal n'encadre pas sa REQUÊTE.

Les lectures sont PURES, sans injection du bundle ; `Refresh Flp Tile
Counter`, le seul qui agit (le shell réinterroge le service de la tuile, aucune
donnée n'est écrite), vit dans le mixin voisin ``_flp_tile_refresh`` depuis le
2026-10-06. Les sondes vivent dans ``_flp_js``, la logique (intent à
paramètres, symboles numériques, verdict du compteur, fraîcheur,
configuration) dans ``sapfx_common.flp_tiles``. Extrait au format des autres
mixins (convention #13).
"""

from typing import TYPE_CHECKING, Any

from robot.api import logger
from robot.utils import is_truthy, timestr_to_secs

from sapfx_common import flp_tiles
from sapfx_common.polling import poll_until

from .._flp_js import (
    FLP_TILE_CONFIGURATION_PROBE_JS,
    FLP_TILE_COUNTERS_PROBE_JS,
    PAGE_NUMBER_SAMPLE_PROBE_JS,
)
from sapfx_common.argument_types import FlpIntentInput

from ._base import PermanentFailure


class TileWithoutCounter(AssertionError):
    """La tuile rendue n'a aucun contenu numérique : statique, ou pas encore dessinée."""

    ROBOT_SUPPRESS_NAME = True


class FlpTileKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` (voir ce module). Suppose
    ``self._evaluate``, ``self._flp_result``, ``self.ui5_timeout`` et
    ``self.poll_interval`` disponibles par composition."""

    if TYPE_CHECKING:
        # Contrat du composite, pour mypy seulement : les
        # keywords annotés font vérifier leurs corps.
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _flp_result(self, *args: Any, **kwargs: Any) -> Any: ...
        poll_interval: Any
        ui5_timeout: Any

    def _rendered_tiles(self):
        tiles = self._evaluate(FLP_TILE_COUNTERS_PROBE_JS)
        if tiles is None:
            raise AssertionError(
                "Aucun runtime UI5 sur la portée courante : aucune tuile ne "
                "peut être lue. Vérifier la portée de frame (`Get Ui5 Frame "
                "Stack`) : les tuiles vivent dans le shell, pas dans "
                "l'application.")
        return list(tiles)

    def _page_number_symbols(self):
        try:
            sample = self._evaluate(PAGE_NUMBER_SAMPLE_PROBE_JS)
        except Exception:      # noqa: BLE001 (sonde : symboles inconnus)
            sample = ""
        return flp_tiles.number_symbols(sample)

    @staticmethod
    def _pick_tile(matches, seen, intent, index, what):
        if not matches:
            raise AssertionError(
                "Aucune %s d'intent '%s' sur la portée courante. Vues : %s. "
                "Une application du catalogue n'est pas forcément sur "
                "l'accueil de l'utilisateur (vérifier `List Flp Groups`)."
                % (what, flp_tiles.normalize_intent(intent),
                   flp_tiles.describe_tile_candidates(seen)))
        if index is None or str(index).strip() == "":
            if len(matches) > 1:
                raise PermanentFailure(
                    "%d %ss portent l'intent '%s' (la même application "
                    "épinglée dans plusieurs groupes) : %s. Passer `index=` "
                    "pour en désigner une." % (
                        len(matches), what, flp_tiles.normalize_intent(intent),
                        flp_tiles.describe_tile_candidates(matches)))
            return matches[0]
        position = int(index)
        if not 0 <= position < len(matches):
            raise AssertionError(
                "index=%d hors des %d %s(s) d'intent '%s'."
                % (position, len(matches), what,
                   flp_tiles.normalize_intent(intent)))
        return matches[position]

    def get_flp_tile_counter(self, intent: FlpIntentInput, index=None, ignore_parameters: bool = False):
        """Lit le nombre affiché sur une tuile du launchpad, tel qu'il est à cet instant.

        Une tuile dynamique porte un compteur : le nombre de commandes à approuver, par exemple. La
        tuile se désigne par l'application qu'elle ouvre, jamais par son titre, qui est traduit.
        Pour attendre que le nombre arrive, ce qu'un test veut presque toujours, prendre `Wait For
        Flp Tile Counter`.

        Arguments :
        - ``intent`` : l'adresse de l'application dans le launchpad, ``SalesOrder-manage`` par
          exemple (un objet, un tiret, une action), avec ses paramètres si la tuile en a :
          ``SalesOrder-manage?Status=Open``.
        - ``index`` : laquelle prendre quand plusieurs tuiles ouvrent la même application, à partir
          de 0. Sans lui, plusieurs tuiles font échouer.
        - ``ignore_parameters`` : ``True`` ne compare que l'objet et l'action, sans les paramètres.

        Rend un dictionnaire. Les clés utiles : ``number`` (le nombre entier, ``None`` s'il reste un
        doute), ``loaded`` (``False`` tant que la tuile affiche ``...``), ``rendered`` (le texte
        affiché), ``value``, ``truncated`` (l'affichage coupe le nombre) et ``reason``. Les autres
        décrivent la tuile et l'écriture des nombres.

        Échoue quand aucune tuile n'ouvre cette application, en listant celles de la page, et quand
        la tuile n'a pas de compteur.

        Exemple :
        | ${tile}=    `Get Flp Tile Counter`    EPMPurchaseOrder-approve
        | Should Be Equal    ${tile}[intent_source]    target
        """
        seen = self._rendered_tiles()
        return self._tile_counter(self._pick_tile(
            flp_tiles.select_tiles(seen, intent, is_truthy(ignore_parameters)),
            seen, intent, index, "tuile rendue"), intent)

    def _tile_counter(self, tile, intent):
        """Le compteur d'UNE tuile rendue, dans la forme de `Get Flp Tile Counter`."""
        contents = tile.get("contents") or []
        if not contents:
            raise TileWithoutCounter(
                "La tuile '%s' (%s) n'a aucun contenu numérique : tuile statique, sans "
                "compteur, ou tuile que la page n'a pas fini de dessiner. `Get Flp Tile "
                "Configuration` dit si elle a un service (`service_url`)."
                % (flp_tiles.normalize_intent(intent), tile.get("tile_id")))
        if len(contents) > 1:
            raise PermanentFailure(
                "La tuile '%s' (%s) porte %d contenus numériques : lequel est "
                "« le » compteur n'est pas décidable ici. Valeurs : %s."
                % (flp_tiles.normalize_intent(intent), tile.get("tile_id"),
                   len(contents), [c.get("value") for c in contents]))
        content = contents[0]
        symbols = self._page_number_symbols()
        verdict = flp_tiles.tile_counter_verdict(
            content.get("value"), content.get("scale"),
            content.get("rendered"), symbols)
        base, parametres = flp_tiles.split_intent(tile.get("intent"))
        debug = flp_tiles.parse_debug_info(tile.get("debug"))
        result = {
            "intent": base,
            "intent_parameters": parametres,
            "tile_id": str(tile.get("tile_id") or ""),
            "intent_source": "target" if tile.get("target") else "href",
            "chip_id": debug.get("chip_id", ""),
            "chip_instance_id": debug.get("chip_instance_id", ""),
            "value": str(content.get("value") or ""),
            "scale": str(content.get("scale") or ""),
            "rendered": str(content.get("rendered") or "").strip(),
            "group_symbol": symbols.get("group", ""),
            "decimal_symbol": symbols.get("decimal", ""),
        }
        result.update(verdict)
        return result

    @staticmethod
    def _comparable_counter(result, accept_truncated):
        """Refuse aussitôt un compteur chargé qui n'est pas un entier
        comparable (état stable : attendre n'y changerait rien)."""
        if result["number"] is None:
            raise AssertionError(
                "Le compteur de la tuile '%s' est chargé mais n'est pas un "
                "entier comparable : %s." % (result["intent"], result["reason"]))
        if result["truncated"] and not is_truthy(accept_truncated):
            raise AssertionError(
                "Le compteur de la tuile '%s' est tronqué à l'affichage : %s. "
                "La propriété porte %s ; passer `accept_truncated=True` pour "
                "comparer la propriété malgré tout."
                % (result["intent"], result["reason"], result["number"]))
        return result

    def wait_for_flp_tile_counter(self, intent: FlpIntentInput, timeout=None,
                                  accept_truncated: bool = False, index=None,
                                  ignore_parameters: bool = False):
        """Attend qu'une tuile du launchpad affiche son nombre, et le rend.

        Une tuile dynamique montre ``...`` le temps que son nombre arrive du serveur. Aucune autre
        attente ne voit cette arrivée, pas même `Wait For Ui5 Idle`.

        Arguments :
        - ``intent`` : l'adresse de l'application que la tuile ouvre, ``SalesOrder-manage`` par
          exemple (un objet, un tiret, une action), avec ses paramètres si elle en a.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).
        - ``accept_truncated`` : ``True`` accepte un nombre que la tuile coupe à l'affichage.
        - ``index`` : laquelle prendre quand plusieurs tuiles ouvrent la même application, à partir
          de 0. Sans lui, plusieurs tuiles font échouer.
        - ``ignore_parameters`` : ``True`` ne compare que l'objet et l'action, sans les paramètres.

        Rend le même dictionnaire que `Get Flp Tile Counter` ; ``number`` est la valeur à comparer.

        Échoue quand la tuile affiche encore ``...`` à la fin du délai. Échoue tout de suite quand
        attendre ne changerait rien : plusieurs tuiles sans ``index``, une tuile sans compteur, un
        nombre arrondi (``12K``, ``1,5``) ou coupé, dont la comparaison donnerait un faux résultat.

        Le piège : une tuile déjà chargée répond aussitôt, avec un nombre qui peut dater de
        plusieurs minutes. Après une écriture, prendre `Refresh Flp Tile Counter`.

        Exemple :
        | ${tile}=    `Wait For Flp Tile Counter`    EPMPurchaseOrder-approve    timeout=60s
        | Should Be Equal As Integers    ${tile}[number]    19
        """
        # l'attente porte sur la valeur et non sur `Wait For Ui5 Idle`, qui ne voit pas la requête
        # de la tuile en 1.71 (que l'état ``Loaded`` ne prouve rien est déjà dit dans
        # sapfx_common/flp_tiles.py).
        budget = timestr_to_secs(timeout if timeout is not None else self.ui5_timeout)
        last = {}

        def _check():
            try:
                result = self.get_flp_tile_counter(
                    intent, index=index, ignore_parameters=ignore_parameters)
            except AssertionError as err:
                if isinstance(err, PermanentFailure):
                    raise
                last["found"] = isinstance(err, TileWithoutCounter)
                if last["found"] and "static" not in last:
                    last["static"] = self._is_static_tile(intent, ignore_parameters)
                    if last["static"]:
                        raise PermanentFailure(
                            "La tuile '%s' est une tuile statique : elle n'affiche pas de compteur."
                            % flp_tiles.normalize_intent(intent)) from err
                last["error"] = str(err)
                return None
            last["result"] = result
            last.pop("error", None)
            return result if result["loaded"] else None

        result = poll_until(_check, budget, step=self.poll_interval)
        if not result:
            vu = last.get("result")
            if vu is None:
                raise AssertionError(
                    "Tuile '%s' %s après %s s : %s"
                    % (flp_tiles.normalize_intent(intent),
                       "sans compteur" if last.get("found") else "introuvable",
                       budget, last.get("error", "aucune lecture")))
            raise AssertionError(
                "Le compteur de la tuile '%s' n'est pas chargé après %s s : "
                "dernière valeur %r (%s)."
                % (vu["intent"], budget, vu["value"], vu["reason"]))
        return self._comparable_counter(result, accept_truncated)

    def page_number_symbols_should_match_decimal_notation(self, decimal_format_key):
        """Vérifie que la page écrit les nombres comme l'utilisateur SAP l'a demandé dans ses réglages.

        ``1.950`` vaut mille neuf cent cinquante pour l'un, presque deux pour l'autre. Dans SAP,
        chaque utilisateur a sa notation décimale ; une page SAP Fiori peut suivre celle-là, ou
        celle de la langue du navigateur. À vérifier avant de comparer un nombre lu à l'écran, un
        compteur de tuile par exemple.

        Arguments :
        - ``decimal_format_key`` : la notation de l'utilisateur, telle que SAP la garde dans le
          champ ``DCPFM`` de la table ``USR01`` : vide pour ``1.234.567,89``, ``X`` pour
          ``1,234,567.89``, ``Y`` pour ``1 234 567,89``.

        Rend un dictionnaire, ``group`` (le séparateur des milliers) et ``decimal`` (celui des
        décimales), tels que la page les emploie.

        L'échec donne les deux écritures. Échoue aussi sur une page sans SAPUI5, et pour une
        notation inconnue.

        Exemple :
        | ${symbols}=    `Page Number Symbols Should Match Decimal Notation`    ${EMPTY}
        | Should Be Equal    ${symbols}[decimal]    ,
        """
        attendus = flp_tiles.symbols_for_decimal_notation(decimal_format_key)
        lus = self._page_number_symbols()
        if not lus:
            raise AssertionError(
                "La page n'a pas formaté son échantillon numérique : aucun "
                "runtime UI5 sur la portée courante, ou formateur absent.")
        if lus != attendus:
            raise AssertionError(
                "La page groupe par %r et sépare les décimales par %r ; la "
                "notation décimale %r de l'utilisateur impose %r et %r."
                % (lus["group"], lus["decimal"], decimal_format_key,
                   attendus["group"], attendus["decimal"]))
        return lus

    def get_flp_tile_configuration(self, intent: FlpIntentInput, index=None,
                                   ignore_parameters: bool = False):
        """Lit comment une tuile est réglée, et surtout quel service lui donne son nombre.

        Utile pour vérifier un compteur : on lit l'adresse du service, on l'interroge par un autre
        moyen, et on compare au nombre de `Wait For Flp Tile Counter`. La tuile est cherchée dans
        les groupes de l'utilisateur, sur un launchpad servi par un système ABAP.

        Arguments :
        - ``intent`` : l'adresse de l'application que la tuile ouvre, ``SalesOrder-manage`` par
          exemple (un objet, un tiret, une action), avec ses paramètres si elle en a.
        - ``index`` : laquelle prendre quand plusieurs tuiles ouvrent la même application, à partir
          de 0. Sans lui, plusieurs tuiles font échouer.
        - ``ignore_parameters`` : ``True`` ne compare que l'objet et l'action, sans les paramètres.

        Rend un dictionnaire. Les clés utiles : ``service_url`` (l'adresse qui donne le nombre, vide
        pour une tuile sans compteur), ``service_path`` et ``service_query`` (la même, coupée au
        ``?``), ``service_refresh_interval`` (en secondes), ``title``, ``group_id`` et
        ``configuration`` (le réglage entier). ``service_query`` compte : un filtre change le
        nombre.

        Échoue quand aucune tuile des groupes n'ouvre cette application, en listant celles qui y
        sont. Une tuile dont le réglage ne se lit pas est laissée de côté sans empêcher de lire les
        autres ; l'échec la nomme.

        Exemple :
        | ${conf}=    `Get Flp Tile Configuration`    EPMPurchaseOrder-approve
        | Should Be Equal    ${conf}[service_path]    /sap/opu/odata/SAP/SEPMRA_PO_APV/PurchaseOrders/$count
        """
        return self._group_tile(intent, index, ignore_parameters)[0]

    def _group_tiles(self):
        """Les tuiles des groupes avec leur configuration, et le nom de celles dont la configuration
        ne se lit pas : une tuile abîmée n'empêche pas de lire les autres."""
        raw = self._flp_result(self._evaluate(FLP_TILE_CONFIGURATION_PROBE_JS),
                               service="LaunchPage")
        seen: list = []
        unreadable: list = []
        for entry in raw or []:
            try:
                conf = flp_tiles.decode_tile_configuration(entry.get("configuration"))
            except ValueError as err:
                unreadable.append("« %s » (%s) : %s" % (
                    entry.get("title") or "", entry.get("tile_instance_id") or "?", err))
                logger.info("Tuile des groupes écartée : %s" % unreadable[-1])
                continue
            cible = conf.get("navigation_target_url") or ""
            if not cible and conf.get("navigation_semantic_object"):
                cible = "#%s-%s" % (conf.get("navigation_semantic_object"),
                                    conf.get("navigation_semantic_action") or "")
                if conf.get("navigation_semantic_parameters"):
                    cible += "?" + str(conf.get("navigation_semantic_parameters"))
            chemin, requete = flp_tiles.split_service_url(conf.get("service_url"))
            seen.append({
                "intent": cible,
                "title": str(entry.get("title") or ""),
                "group_id": str(entry.get("group_id") or ""),
                "tile_instance_id": str(entry.get("tile_instance_id") or ""),
                "chip_id": str(entry.get("chip_id") or ""),
                "base_chip_id": str(entry.get("base_chip_id") or ""),
                "service_url": str(conf.get("service_url") or ""),
                "service_path": chemin,
                "service_query": requete,
                "service_refresh_interval": conf.get("service_refresh_interval"),
                "display_number_unit": str(conf.get("display_number_unit") or ""),
                "configuration": conf,
            })
        return seen, unreadable

    def _group_tile(self, intent, index, ignore_parameters):
        """La tuile des groupes désignée, et combien y ouvrent la même application."""
        seen, unreadable = self._group_tiles()
        matches = flp_tiles.select_tiles(seen, intent, is_truthy(ignore_parameters))
        try:
            chosen = dict(self._pick_tile(matches, seen, intent, index, "tuile des groupes"))
        except AssertionError as err:
            if not unreadable:
                raise
            raise AssertionError("%s Tuiles écartées : %s." % (err, " ; ".join(unreadable))) from err
        chosen["intent"], chosen["intent_parameters"] = flp_tiles.split_intent(chosen["intent"])
        return chosen, len(matches)

    def _is_static_tile(self, intent, ignore_parameters) -> bool:
        """Les tuiles des groupes qui ouvrent cette application sont toutes du modèle statique de
        SAP ; faux dès qu'un doute reste."""
        try:
            matches = flp_tiles.select_tiles(self._group_tiles()[0], intent, is_truthy(ignore_parameters))
        except Exception:  # noqa: BLE001 (launchpad sans ce service, page qui navigue)
            return False
        return bool(matches) and all("STATIC_APPLAUNCHER" in one["base_chip_id"] for one in matches)
