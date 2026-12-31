"""Mixin du mode *Espaces et Pages* d'un launchpad et de l'histogramme des
types de contrôles rendus (fiche scénario 14, 2026-10-13).

`Get Flp Menu State` lit l'état EFFECTIF du shell (service ``Menu``),
`Get Ui5 Control Types` l'histogramme des types PLEINS rendus, et
`Get Flp Spaces Mode` / `Flp Spaces Mode Should Be` croisent ces deux
lectures avec la configuration DÉCLARÉE. Toutes sont des lectures pures : le
bundle ``__SAPFX`` n'est pas injecté. La règle vit dans
``sapfx_common.flp_spaces``, les sondes dans ``_flp_spaces_js``.
"""

import json

from sapfx_common import flp_spaces
from sapfx_common.robot_args import OptionalNameListInput, as_name_list

from .._flp_spaces_js import (
    FLP_MENU_STATE_PROBE_JS,
    PAGE_HASH_PROBE_JS,
    UI5_CONTROL_TYPES_PROBE_JS,
)
from .._ui5_js import USHELL_CONFIG_PROBE_JS


class FlpSpacesKeywords:
    """Mixin composé dans :class:`SapFioriLibrary` (voir ce module). Suppose
    ``self._evaluate`` et ``self._flp_result`` disponibles par composition."""

    def get_flp_menu_state(self):
        """Lit les espaces et les pages que le launchpad propose à l'utilisateur connecté.

        Dans un launchpad récent, l'accueil peut s'organiser en espaces, des onglets en haut de
        l'écran, chacun contenant des pages de tuiles. Le keyword rend ce que le launchpad a retenu
        pour cet utilisateur. Pour savoir si ce mode est actif, `Get Flp Spaces Mode` donne un
        verdict.

        Rend un dictionnaire :
        - ``menu_enabled`` : le menu des espaces est-il actif ; ``entries`` : combien d'entrées il
          porte.
        - ``spaces`` : la liste des espaces, chacun avec ``id``, ``title`` et ``pages`` ; une page a
          un ``id`` et un ``title``.
        - ``default_space`` et ``my_home_space`` : l'espace ouvert au départ et l'espace personnel,
          chacun avec ``id`` et ``title``, ou ``None``.
        - ``show_my_home`` : l'espace personnel est-il montré.
        - ``available`` et ``errors`` : le service a-t-il répondu, et ce qui n'a pas pu se lire. Une
          valeur illisible vaut ``None``.

        Les titres sont traduits : vérifier plutôt les ``id``. Échoue quand la page n'est pas un
        launchpad, ou quand ce launchpad n'a pas le service ``Menu``.

        Exemple :
        | ${menu}=    `Get Flp Menu State`
        | Should Not Be True    ${menu}[menu_enabled]
        | Should Be Equal As Integers    ${menu}[entries]    0
        """
        return self._flp_result(self._evaluate(FLP_MENU_STATE_PROBE_JS),
                                service="Menu")

    def get_ui5_control_types(self, namespace=None, container_id=None):
        """Compte les contrôles SAPUI5 dessinés dans la page, type par type.

        La réponse montre de quoi un écran est fait : tant de boutons, tant de lignes, tant de
        tuiles. Elle sert à découvrir le type d'un contrôle, ou à vérifier la structure d'une page
        sans dépendre des textes. Quand on connaît déjà le type, `Get Ui5 Match Count` le compte ;
        pour les identifiants et les textes, prendre `Get Ui5 Page Tree`.

        Arguments :
        - ``namespace`` : le début du type, pour ne garder qu'une famille : ``sap.ushell.`` pour les
          contrôles du launchpad, ``sap.m.`` pour les plus courants.
        - ``container_id`` : l'identifiant d'un élément de la page ; seuls les contrôles dessinés à
          l'intérieur sont comptés.

        Rend un dictionnaire, le type entier et le nombre de contrôles : ``{'sap.m.Button': 12,
        'sap.m.Title': 3}``. Un type absent de la page n'y figure pas.

        La lecture n'attend pas : sur une page qui se dessine encore, les nombres sont provisoires.
        Échoue sur une page sans SAPUI5, ou quand l'élément donné n'existe pas.

        Exemple :
        | ${types}=    `Get Ui5 Control Types`    namespace=sap.ushell.
        | Should Be Equal As Integers    ${types}[sap.ushell.ui.launchpad.TileContainer]    2
        | Dictionary Should Not Contain Key    ${types}    sap.ushell.ui.launchpad.Section
        """
        opts = {"namespace": str(namespace) if namespace else "",
                "container_id": str(container_id) if container_id else ""}
        result = self._evaluate(UI5_CONTROL_TYPES_PROBE_JS, arg=json.dumps(opts))
        if not isinstance(result, dict) or result.get("__no_runtime"):
            raise AssertionError(
                "Aucun runtime UI5 sur la portée courante : pas de types de "
                "contrôles à compter (vérifier `Ui5 Runtime Is Present` et la "
                "portée de frame avec `Get Ui5 Frame Stack`).")
        if result.get("errors"):
            raise AssertionError(
                "%d contrôle(s) rendu(s) illisible(s) pendant l'inventaire des "
                "types : l'histogramme serait amputé, il n'est pas rendu."
                % int(result["errors"]))
        if "__no_container" in result:
            raise AssertionError(
                "Conteneur '%s' absent du DOM : aucun périmètre à compter, "
                "jamais un périmètre élargi à toute la page."
                % result["__no_container"])
        types = result.get("types") or {}
        return {k: int(types[k]) for k in sorted(types)}

    def get_flp_spaces_mode(self, ignored_keys: OptionalNameListInput = None):
        """Dit si le launchpad affiche ses tuiles en espaces et pages, ou en groupes comme avant.

        L'accueil d'un launchpad servi par un système ABAP existe en deux formes : des groupes de
        tuiles sur une seule page, ou des espaces qui contiennent des pages. Un test écrit pour
        l'une ne marche pas sur l'autre. Le keyword croise trois lectures : le réglage, le menu et
        ce que l'accueil a dessiné. Pour faire échouer le test, prendre `Flp Spaces Mode Should Be`.

        Arguments :
        - ``ignored_keys`` : les réglages du mode qui ne comptent pas dans le verdict, en liste ou
          en texte séparé par des virgules ; ``myHome`` par défaut, aucun si la liste est vide. À
          compléter quand ``reasons`` nomme un réglage inconnu.

        Rend un dictionnaire :
        - ``state`` : ``active``, ``inactive``, ``unreadable`` (une lecture a manqué) ou
          ``inconsistent`` (les lectures se contredisent).
        - ``declared``, ``effective`` et ``rendered`` : le réglage, le menu, l'écran, chacun avec
          son propre ``state``.
        - ``reasons`` : l'explication de chacun.

        Se placer sur l'accueil et le laisser se dessiner, avec `Wait For Ui5 Ready`. Dans une
        application, ou trop tôt, la réponse est ``unreadable`` : elle ne veut pas dire que le mode
        est inactif.

        Exemple :
        | ${mode}=    `Get Flp Spaces Mode`
        | Should Be Equal    ${mode}[state]    inactive
        | Should Be Equal    ${mode}[declared][state]    inactive
        """
        ignored = (list(flp_spaces.DEFAULT_IGNORED_KEYS) if ignored_keys is None
                   else as_name_list(ignored_keys, argument="ignored_keys"))
        declared = self._read_declared_spaces(ignored)
        try:
            menu = self.get_flp_menu_state()
        except AssertionError as error:
            menu = {"available": False, "errors": [str(error)]}
        try:
            types = self.get_ui5_control_types()
        except AssertionError:
            types = {}
        location, on_home = self._read_home_location()
        return flp_spaces.classify_spaces_mode(
            declared, flp_spaces.classify_effective(menu),
            flp_spaces.classify_rendered(types, on_home=on_home, location=location))

    def flp_spaces_mode_should_be(self, expected, ignored_keys: OptionalNameListInput = None):
        """Vérifie que le launchpad affiche ses tuiles en espaces et pages, ou au contraire en groupes.

        À placer au début d'une suite écrite pour l'une des deux formes d'accueil : le test s'arrête
        avec la bonne raison, au lieu de chercher des tuiles qui n'existent pas. Trois lectures
        doivent être d'accord : le réglage, le menu et ce que l'accueil a dessiné. Pour lire la
        réponse sans faire échouer le test, prendre `Get Flp Spaces Mode`.

        Arguments :
        - ``expected`` : ``active`` pour les espaces et pages, ``inactive`` pour les groupes de
          tuiles.
        - ``ignored_keys`` : les réglages du mode qui ne comptent pas dans le verdict, en liste ou
          en texte séparé par des virgules ; ``myHome`` par défaut, aucun si la liste est vide.

        Rend le même dictionnaire que `Get Flp Spaces Mode`.

        L'échec donne les trois lectures. Il survient aussi quand l'une d'elles n'a pas pu se faire
        : la page n'est pas l'accueil, ou elle n'est pas encore dessinée. Le keyword n'attend pas :
        placer `Wait For Ui5 Ready` avant.

        Exemple :
        | ${mode}=    `Flp Spaces Mode Should Be`    inactive
        | Should Be Equal As Integers    ${mode}[rendered][sections]    0
        """
        wanted = str(expected).strip().lower()
        if wanted not in (flp_spaces.ACTIVE, flp_spaces.INACTIVE):
            raise ValueError("expected vaut 'active' ou 'inactive', pas '%s'." % expected)
        verdict = self.get_flp_spaces_mode(ignored_keys=ignored_keys)
        if verdict["state"] != wanted:
            raise AssertionError("Attendu %s, constaté %s." % (
                wanted, flp_spaces.describe_spaces_mode(verdict)))
        return verdict

    def _read_home_location(self):
        """Fragment courant et réponse à « est-ce l'accueil ? », l'intent
        racine étant lu dans la configuration (``Shell-home`` à défaut)."""
        try:
            location = str(self._evaluate(PAGE_HASH_PROBE_JS) or "")
        except Exception:      # noqa: BLE001 (lecture : jamais d'échec ici)
            return "?", False
        root = None
        try:
            root = self._evaluate(USHELL_CONFIG_PROBE_JS,
                                  arg="renderers.fiori2.componentData.config.rootIntent")
        except Exception:      # noqa: BLE001
            root = None
        if not isinstance(root, str) or not root:
            root = flp_spaces.DEFAULT_ROOT_INTENT
        return location, flp_spaces.is_home_hash(location, root)

    def _read_declared_spaces(self, ignored):
        """Lit ``ushell.spaces`` sans échouer et le classe."""
        try:
            raw = self._evaluate(USHELL_CONFIG_PROBE_JS, arg="ushell.spaces")
        except Exception as error:      # noqa: BLE001 (lecture : jamais d'échec ici)
            return {"state": flp_spaces.UNREADABLE,
                    "reason": "configuration illisible : %s" % error}
        if isinstance(raw, dict) and raw.get("__no_config"):
            return flp_spaces.classify_declared(None, config_present=False)
        if isinstance(raw, dict) and "__missing_path" in raw:
            return flp_spaces.classify_declared(None, ignored_keys=ignored)
        return flp_spaces.classify_declared(raw, ignored_keys=ignored)
