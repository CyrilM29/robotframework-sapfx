"""Mixin du rafraîchissement d'une tuile du launchpad : `Refresh Flp Tile
Counter`.

Extrait de ``_flp_tiles`` le 2026-10-06 (convention #13) : c'est le seul
keyword des tuiles qui AGIT, en demandant au shell de réinterroger le service
de la tuile (aucune donnée n'est écrite) ; les autres lisent. Né de la revue
indépendante de la fiche scénario 7 (2026-09-29) : une tuile chargée au
démarrage du launchpad garde sa valeur jusqu'à son prochain rafraîchissement
(450 s pour celle du scénario), donc encadrer sa LECTURE par deux mesures d'un
autre canal n'encadre pas sa REQUÊTE. La logique (fraîcheur des réponses, lien
au corps) vit dans ``sapfx_common.flp_tiles``, les sondes dans ``_flp_js``.
"""

from typing import TYPE_CHECKING, Any

import json

from robot.utils import is_truthy, timestr_to_secs

from sapfx_common import flp_tiles
from sapfx_common.polling import poll_until

from .._flp_js import (
    FLP_TILE_REFRESH_CLEANUP_JS,
    FLP_TILE_REFRESH_PROBE_JS,
    PAGE_RESOURCE_RESPONSES_PROBE_JS,
)
from sapfx_common.argument_types import FlpIntentInput

from ._base import PermanentFailure


class FlpTileRefreshKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` (voir ce module). Suppose
    ``self._evaluate``, ``self._flp_result``, ``self.ui5_timeout``,
    ``self.poll_interval`` et les lectures de ``FlpTileKeywords`` disponibles
    par composition."""

    if TYPE_CHECKING:
        # Contrat du composite, pour mypy seulement : les
        # keywords annotés font vérifier leurs corps.
        def _comparable_counter(self, *args: Any, **kwargs: Any) -> Any: ...
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _flp_result(self, *args: Any, **kwargs: Any) -> Any: ...
        def _group_tile(self, *args: Any, **kwargs: Any) -> Any: ...
        def _pick_tile(self, *args: Any, **kwargs: Any) -> Any: ...
        def _rendered_tiles(self) -> Any: ...
        def _tile_counter(self, *args: Any, **kwargs: Any) -> Any: ...
        poll_interval: Any
        ui5_timeout: Any

    def _refreshed_tile(self, conf, same_app, intent, ignore_parameters):
        """La tuile RENDUE qui est la tuile des groupes ``conf``.

        ``index`` ne la désigne pas : la page n'affiche pas les tuiles dans l'ordre des groupes, ni
        toujours toutes. Son instance la désigne, sur un launchpad qui la déclare (1.71) ; ailleurs,
        elle doit être la seule, dans les groupes (``same_app``) comme sur la page."""
        seen = self._rendered_tiles()
        matches = flp_tiles.select_tiles(seen, intent, is_truthy(ignore_parameters))
        if not matches:
            self._pick_tile(matches, seen, intent, None, "tuile rendue")    # échoue en listant les vues
        instances = [self._tile_instance(tile) for tile in matches]
        if conf["tile_instance_id"] and conf["tile_instance_id"] in instances:
            return matches[instances.index(conf["tile_instance_id"])]
        if instances == [""] and same_app == 1:
            return matches[0]
        if all(instances):
            raise AssertionError(
                "La tuile rendue (instance %s) n'est pas la tuile rafraîchie (instance %s), que la page "
                "n'affiche pas." % (", ".join(instances), conf["tile_instance_id"]))
        # Une page qui déclare l'instance d'autres tuiles finira par déclarer celle-ci.
        failure = AssertionError if any(map(self._tile_instance, seen)) else PermanentFailure
        raise failure(
            "La tuile '%s' ne peut pas être reconnue sur la page : %d tuile(s) des groupes et %d de la page "
            "ouvrent cette application, et la page ne dit pas laquelle est laquelle. Le nombre rendu serait "
            "peut-être celui d'une autre. Lire l'adresse du service avec `Get Flp Tile Configuration` et "
            "l'interroger directement, ou ne garder qu'une tuile de cette application." % (
                conf["intent"], same_app, len(matches)))

    def _require_recognizable_tile(self, conf, same_app, intent, ignore_parameters) -> None:
        """Refuse AVANT de rien déclencher une tuile qu'on ne saura pas relire. Pas encore dessinée,
        elle passe : la lecture qui suit la réponse l'attend."""
        try:
            self._refreshed_tile(conf, same_app, intent, ignore_parameters)
        except PermanentFailure:
            raise
        except AssertionError:
            return

    @staticmethod
    def _tile_instance(tile) -> str:
        return flp_tiles.parse_debug_info(tile.get("debug")).get("chip_instance_id", "")

    def refresh_flp_tile_counter(self, intent: FlpIntentInput, timeout=None,
                                 accept_truncated: bool = False, index=None,
                                 ignore_parameters: bool = False):
        """Fait recompter une tuile du launchpad par le serveur, attend la réponse et rend le nouveau
        nombre.

        Une tuile garde son nombre plusieurs minutes avant de le redemander. Après une écriture,
        `Wait For Flp Tile Counter` rendrait donc l'ancien. Ce keyword demande au launchpad
        d'interroger de nouveau le service de la tuile et n'accepte que la réponse à une requête
        partie après cette demande. Il n'écrit aucune donnée.

        Arguments :
        - ``intent`` : l'adresse de l'application que la tuile ouvre, ``SalesOrder-manage`` par
          exemple (un objet, un tiret, une action), avec ses paramètres si elle en a.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).
        - ``accept_truncated`` : ``True`` accepte un nombre que la tuile coupe à l'affichage.
        - ``index`` : laquelle prendre quand plusieurs tuiles des groupes de l'utilisateur ouvrent la
          même application, à partir de 0. Sans lui, plusieurs tuiles font échouer.
        - ``ignore_parameters`` : ``True`` ne compare que l'objet et l'action, sans les paramètres.

        Rend le dictionnaire de `Get Flp Tile Counter`, où ``number`` est la valeur à comparer. S'y
        ajoutent ``response_status`` (200), ``response_after_ms`` (le temps de réponse, en
        millisecondes), ``service_path``, les trois instants ``refreshed_at``,
        ``response_started_at`` et ``response_at``, et ``body_check`` : ``matched`` quand la taille
        de la réponse correspond au nombre affiché, ``not_exposed`` quand le navigateur la cache.

        Échoue quand le serveur répond par une erreur, quand rien ne vient à temps, et pour une
        tuile sans service ou absente des groupes de l'utilisateur. Un launchpad récent ne dit pas
        laquelle de deux tuiles de la même application est à l'écran : le keyword refuse alors
        plutôt que de rendre le nombre de l'autre.

        Exemple :
        | ${tile}=    `Refresh Flp Tile Counter`    EPMPurchaseOrder-approve    timeout=60s
        | Should Be Equal As Integers    ${tile}[response_status]    200
        """
        # en 1.71 la tuile relance sa requête SANS repasser par ``...`` : seule la réponse, datée
        # dans le minutage des ressources, prouve la fraîcheur. Un statut autre que 200 est refusé
        # parce que la tuile garde alors son ancienne valeur, qui passerait pour fraîche.
        budget = timestr_to_secs(timeout if timeout is not None else self.ui5_timeout)
        conf, same_app = self._group_tile(intent, index, ignore_parameters)
        if not conf["service_path"]:
            raise AssertionError(
                "La tuile '%s' n'a pas de service (tuile statique) : il n'y a "
                "rien à rafraîchir." % conf["intent"])
        self._require_recognizable_tile(conf, same_app, intent, ignore_parameters)
        declenche = self._flp_result(self._evaluate(
            FLP_TILE_REFRESH_PROBE_JS,
            arg=json.dumps({"tile_instance_id": conf["tile_instance_id"]})),
            service="LaunchPage")
        if not isinstance(declenche, dict):
            raise AssertionError(
                "Le rafraîchissement de la tuile '%s' n'a rien rendu : aucun "
                "runtime sur la portée courante (`Get Ui5 Frame Stack`)."
                % conf["intent"])
        if declenche.get("__no_refresh"):
            raise AssertionError(
                "Le service LaunchPage de ce launchpad n'expose pas "
                "`refreshTile` : la fraîcheur du compteur ne peut pas être "
                "demandée.")
        if "__not_found" in declenche:
            raise AssertionError(
                "La tuile d'instance %s (intent '%s') a disparu des groupes "
                "entre la lecture de sa configuration et son rafraîchissement."
                % (conf["tile_instance_id"], conf["intent"]))
        depuis = declenche.get("triggered_at")
        if not isinstance(depuis, (int, float)):
            raise AssertionError(
                "Le rafraîchissement de la tuile '%s' n'a pas rendu l'instant de "
                "son déclenchement (%r) : la fraîcheur n'est pas mesurable."
                % (conf["intent"], depuis))
        etat = {}

        def _check():
            fraiches = flp_tiles.fresh_responses(self._evaluate(
                PAGE_RESOURCE_RESPONSES_PROBE_JS, arg=conf["service_path"]) or [],
                depuis)
            retenue, refus = flp_tiles.fresh_response_verdict(fraiches)
            if refus:
                etat["refus"] = refus
                return {"__refus": True}
            if retenue is None:
                etat["attente"] = "aucune réponse de %s depuis le déclenchement" % (
                    conf["service_path"])
                return None
            try:
                lu = self._tile_counter(
                    self._refreshed_tile(conf, same_app, intent, ignore_parameters), intent)
            except PermanentFailure:
                raise
            except AssertionError as err:
                etat["attente"] = str(err)
                return None
            precedent = etat.get("lu")
            etat["lu"], etat["reponse"] = lu, retenue
            if not lu["loaded"]:
                etat["attente"] = "compteur %r (%s)" % (lu["value"], lu["reason"])
                return None
            if precedent is None or precedent["value"] != lu["value"]:
                etat["attente"] = "compteur %r lu une fois après la réponse" % lu["value"]
                return None
            etat["corps"] = flp_tiles.response_body_check(
                retenue, lu["number"] if lu["number"] is not None else lu["value"])
            if etat["corps"] == "cached":
                etat["refus"] = ("la réponse retenue vient du cache du navigateur "
                                 "(aucun octet transféré) : le serveur n'a pas été réinterrogé")
                return {"__refus": True}
            if etat["corps"] == "mismatch":
                etat["attente"] = ("corps de %s octets, compteur %r : la tuile n'a pas "
                                   "appliqué la réponse" % (retenue["body"], lu["value"]))
                return None
            return lu

        try:
            result = poll_until(_check, budget, step=self.poll_interval)
        finally:
            try:
                self._evaluate(FLP_TILE_REFRESH_CLEANUP_JS)
            except Exception:      # noqa: BLE001 (nettoyage : jamais d'échec)
                pass
        if result and result.get("__refus"):
            raise AssertionError(
                "Le rafraîchissement de la tuile '%s' n'a pas produit de "
                "compteur frais : %s." % (conf["intent"], etat["refus"]))
        if not result:
            raise AssertionError(
                "La tuile '%s' n'a pas rendu de compteur frais %s s après son "
                "rafraîchissement : %s." % (conf["intent"], budget,
                                            etat.get("attente", "aucune lecture")))
        result = dict(self._comparable_counter(result, accept_truncated))
        reponse = etat["reponse"]
        result.update({
            "refreshed_at": depuis,
            "response_started_at": reponse["start"],
            "response_at": reponse["end"],
            "response_after_ms": round(reponse["end"] - float(depuis), 1),
            "response_status": reponse["status"],
            "body_check": etat["corps"],
            "service_path": conf["service_path"],
        })
        return result
