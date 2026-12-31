"""Mixin services launchpad (ushell) : catalogue, groupes, intents, compte.

Les lectures des SERVICES d'un launchpad (`sap.ushell.Container`) : `Get Flp
User`, `List Flp Apps` (SearchableContent), `List Flp Catalogs` / `List Flp
Groups` (LaunchPage), `Get Flp Intent Support` (CrossApplicationNavigation),
plus les deux prédicats `Flp Container Is Present` et `Flp Service Is
Available`. Toutes sont des lectures PURES (aucune injection du bundle,
comme `Get Ushell Config`) : une observation ne modifie rien.

Promues de page objects où le même JS inline vivait en double (convention
#12 : une capacité générique n'a rien à faire dans la couche métier).
Extrait au format des autres mixins (convention #13).
"""

import json
from typing import TYPE_CHECKING, Any

from robot.utils import timestr_to_secs

from .._ui5_js import (
    FLP_APPS_PROBE_JS,
    FLP_CATALOGS_PROBE_JS,
    FLP_CONTAINER_PROBE_JS,
    FLP_GROUPS_PROBE_JS,
    FLP_INTENT_SUPPORT_PROBE_JS,
    FLP_SERVICE_PROBE_JS,
    FLP_USER_PROBE_JS,
)

from sapfx_common.polling import poll_until
from sapfx_common.robot_args import NameListInput, as_name_list


class FlpServiceKeywords:
    """Mixin compose dans :class:`SapFioriLibrary` (voir ce module).
    Suppose la page active de Browser accessible via ``self._browser()``
    et la plomberie de ``_base.py`` disponible par composition."""

    if TYPE_CHECKING:
        # Contrat du composite, pour mypy seulement : `Get Flp Intent
        # Support` est annoté (type NameList), donc son corps est vérifié.
        poll_interval: Any
        def _evaluate(self, js: str, arg: Any = None) -> Any: ...
        def _served_document(self) -> str: ...

    def _flp_result(self, result, service=None):
        """Traduit les sentinelles des sondes ushell en échec actionnable."""
        if isinstance(result, dict) and result.get("__no_container"):
            raise AssertionError(
                "Aucun conteneur ushell (`sap.ushell.Container`) sur la "
                "portée courante : cette page n'est pas un launchpad, ou la "
                "portée de frame est posée sur l'application au lieu du "
                "shell (vérifier avec `Get Ui5 Frame Stack`, revenir au "
                "shell avec `Pop Ui5 Frame`). `Flp Container Is Present` "
                "répond sans échouer.")
        if isinstance(result, dict) and "__no_service" in result:
            raise AssertionError(
                "Le service ushell '%s' n'est pas disponible sur ce "
                "launchpad (%s). Certains services n'existent que sur les "
                "ushell récents (SearchableContent est absent en 1.71, son "
                "module répond 404) : brancher avec `Flp Service Is "
                "Available` avant d'en dépendre."
                % (service or "?", result.get("__no_service") or "cause inconnue"))
        if result is None:
            raise AssertionError(
                "La page n'a rien rendu à la lecture du launchpad%s : ce n'est pas un "
                "inventaire vide. Attendre le shell (`Flp Container Should Be Present`, "
                "`Wait For Ui5 Idle`), puis relire."
                % (" (service '%s')" % service if service else ""))
        return result

    def flp_container_is_present(self):
        """Dit si la page est un launchpad SAP Fiori, sans attendre et sans faire échouer le test.

        Le launchpad est la page d'accueil des applications SAP Fiori, avec ses tuiles et son
        en-tête. La question se pose après une connexion, quand on peut arriver au launchpad ou être
        resté sur la page de connexion.

        Rend ``True`` ou ``False``. Un ``False`` a trois causes : la page n'est pas un launchpad, il
        n'a pas fini de se charger, ou l'on est entré dans le cadre d'une application, d'où il ne se
        voit pas (`Pop Ui5 Frame` en sort).

        Un ``True`` arrive bien avant que les tuiles soient dessinées : continuer avec `Wait For Ui5
        Ready`. Pour attendre le launchpad et faire échouer le test s'il ne vient pas, prendre `Flp
        Container Should Be Present` avec un ``timeout``.

        Exemple :
        | ${shell}=    `Flp Container Is Present`
        | Should Be True    ${shell}
        """
        try:
            return bool(self._evaluate(FLP_CONTAINER_PROBE_JS))
        except Exception:      # noqa: BLE001 (sonde : jamais d'échec)
            return False

    def flp_container_should_be_present(self, timeout=None):
        """Vérifie que la page est un launchpad SAP Fiori, en l'attendant au besoin.

        C'est la preuve qu'une connexion a réussi : le launchpad est là, et non plus la page de
        connexion. À placer après `Log In Via Identity Provider` ou après l'ouverture de l'adresse
        du launchpad.

        Arguments :
        - ``timeout`` : combien de temps attendre au plus, ``60s`` par exemple. Sans lui, la page
          est lue une seule fois, et un launchpad encore en chargement fait échouer.

        L'échec donne le titre de la page affichée et l'erreur du serveur s'il en a rendu une : une
        page de connexion ou une page d'erreur se reconnaît tout de suite. Échoue aussi quand on est
        entré dans le cadre d'une application.

        Le launchpad est présent avant d'être dessiné. Continuer avec `Wait For Ui5 Ready` avant le
        premier clic.

        Exemple :
        | `Flp Container Should Be Present`    timeout=60s
        """
        budget = timestr_to_secs(timeout) if timeout is not None else 0
        if not poll_until(self.flp_container_is_present, budget, step=self.poll_interval):
            raise AssertionError(
                "Aucun conteneur ushell (`sap.ushell.Container`) sur la "
                "portée courante : pas (encore) un launchpad chargé, ou "
                "portée de frame posée sur l'application (`Get Ui5 Frame "
                "Stack`)." + self._served_document())

    def flp_service_is_available(self, service):
        """Dit si le launchpad propose un de ses services, sans faire échouer le test.

        Un service du launchpad est une fonction que sa version offre ou non : la liste des
        applications, les groupes de tuiles, le menu. Poser la question évite d'écrire un test par
        version : on prend un chemin ou l'autre selon la réponse.

        Arguments :
        - ``service`` : le nom du service. Ceux dont les autres keywords ont besoin sont
          ``SearchableContent`` (`List Flp Apps`), ``LaunchPage`` (`List Flp Catalogs`, `List Flp
          Groups`), ``Menu`` (`Get Flp Menu State`) et ``CrossApplicationNavigation`` (`Get Flp
          Intent Support`).

        Rend ``True`` ou ``False``. ``SearchableContent``, par exemple, manque sur les launchpads en
        SAPUI5 1.71.

        Un nom mal écrit rend ``False``, tout comme une page qui n'est pas un launchpad ou un
        launchpad encore en chargement. Vérifier d'abord avec `Flp Container Should Be Present`.

        Exemple :
        | ${searchable}=    `Flp Service Is Available`    SearchableContent
        | ${inventory}=    IF    ${searchable}    `List Flp Apps`    ELSE    `List Flp Catalogs`
        | Should Not Be Empty    ${inventory}
        """
        # un prédicat de service, pas un test de version : ``SearchableContent`` manque au ushell
        # 1.71 et n'est en 1.120 qu'une façade sur ``LaunchPage``.
        try:
            return bool(self._evaluate(FLP_SERVICE_PROBE_JS,
                                       arg=str(service)))
        except Exception:      # noqa: BLE001 (sonde : jamais d'échec)
            return False

    def get_flp_user(self):
        """Lit qui est connecté au launchpad, avec sa langue, son thème et son mandant.

        Utile au début d'un test pour vérifier qu'on est sur le bon système et avec le bon compte,
        avant toute écriture. Le mandant est la division d'un système SAP où vivent ses données ;
        celui rendu ici est celui de la session, alors que l'adresse du launchpad ne montre que
        celui qu'on a demandé.

        Rend un dictionnaire :
        - ``id`` : le nom de l'utilisateur.
        - ``language`` et ``theme`` : la langue et le thème réglés pour lui, ``EN`` et
          ``sap_horizon`` par exemple.
        - ``client`` et ``system`` : le mandant et le nom du système. Ils sont vides quand le
          launchpad n'est pas servi par un système ABAP, SAP Build Work Zone par exemple.

        Échoue quand la page n'est pas un launchpad, ou quand on est entré dans le cadre d'une
        application.

        Exemple :
        | ${user}=    `Get Flp User`
        | Should Be Equal    ${user}[id]    DEVELOPER
        | Should Be Equal    ${user}[client]    001
        """
        # le mandant vient de ``getLogonSystem``, donc celui que le serveur a servi ; l'adresse du
        # launchpad ne dit que celui qu'on a demandé.
        return self._flp_result(self._evaluate(FLP_USER_PROBE_JS))

    def list_flp_apps(self):
        """Liste les applications que l'utilisateur connecté a le droit d'ouvrir dans le launchpad.

        La liste vient des rôles de l'utilisateur, pas de la page d'accueil : une application sans
        tuile affichée y figure. Elle sert à vérifier un rôle, ou à trouver l'adresse à donner à
        `Open Fiori App`.

        Rend une liste d'un dictionnaire par application :
        - ``title`` : le titre de l'application, traduit.
        - ``viz_title`` : le titre que porte sa tuile.
        - ``intent`` : son adresse dans le launchpad, ``SalesOrder-manage`` par exemple, sans ses
          paramètres.
        - ``target_url`` : la même adresse, avec ses paramètres.

        Une application présentée par plusieurs tuiles n'apparaît qu'une fois, avec le titre et
        l'adresse de la première : les autres ne sont pas dans la liste.

        Échoue quand la page n'est pas un launchpad, ou quand ce launchpad n'a pas le service
        ``SearchableContent`` : c'est le cas en SAPUI5 1.71. `Flp Service Is Available` le dit
        d'avance, et `List Flp Catalogs` donne alors les adresses.

        Exemple :
        | ${apps}=    `List Flp Apps`
        | Length Should Be    ${apps}    66
        """
        return self._flp_result(self._evaluate(FLP_APPS_PROBE_JS),
                                service="SearchableContent")

    def list_flp_catalogs(self, include_tiles: bool = True):
        """Liste les catalogues du launchpad donnés à l'utilisateur connecté, avec leurs applications.

        Un catalogue est un lot d'applications qu'un administrateur donne à un rôle. La liste montre
        donc ce que l'utilisateur a le droit d'ouvrir, pas ce que la page d'accueil affiche. Elle
        vaut pour un launchpad servi par un système ABAP ; quand le launchpad est récent, `List Flp
        Apps` donne aussi les titres.

        Arguments :
        - ``include_tiles`` : ``True`` (par défaut) lit aussi les applications de chaque catalogue.
          ``False`` ne rend que les catalogues, plus vite.

        Rend une liste d'un dictionnaire par catalogue : ``id``, son nom technique, et ``tiles``, la
        liste de ses applications, chacune avec ``intent`` (l'adresse sans paramètres) et
        ``target_url`` (l'adresse entière). Avec ``include_tiles=False``, ``tiles`` est vide : ce
        n'est pas un catalogue sans application.

        Échoue quand la page n'est pas un launchpad, ou quand ce launchpad n'a pas le service
        ``LaunchPage``.

        Exemple :
        | ${catalogs}=    `List Flp Catalogs`
        | Length Should Be    ${catalogs}    2
        """
        include = str(include_tiles).strip().lower() not in ("false", "no", "0", "")
        return self._flp_result(
            self._evaluate(FLP_CATALOGS_PROBE_JS,
                           arg="tiles" if include else "no_tiles"),
            service="LaunchPage")

    def list_flp_groups(self):
        """Liste les groupes de tuiles de la page d'accueil du launchpad, avec le nombre de tuiles de
        chacun.

        Un groupe est une rubrique de l'accueil, où l'utilisateur trouve ses tuiles. Compter ses
        tuiles sert à vérifier un rôle, ou à attendre un accueil dont on connaît le contenu.

        Rend une liste d'un dictionnaire par groupe : ``id``, son nom technique, et ``tile_count``,
        le nombre de tuiles. Ce nombre vient du launchpad et non de l'écran : il compte aussi une
        tuile que la page n'a pas encore dessinée.

        Un launchpad en mode Espaces et Pages range ses tuiles autrement, dans des pages : `Get Flp
        Menu State` liste ces pages. Échoue quand la page n'est pas un launchpad, ou quand ce
        launchpad n'a pas le service ``LaunchPage``.

        Exemple :
        | ${groups}=    `List Flp Groups`
        | Length Should Be    ${groups}    2
        """
        return self._flp_result(self._evaluate(FLP_GROUPS_PROBE_JS),
                                service="LaunchPage")

    def get_flp_intent_support(self, intents: NameListInput):
        """Demande au launchpad s'il sait ouvrir une liste d'applications pour l'utilisateur connecté.

        Sert à vérifier des droits sans ouvrir chaque application : celles d'un rôle doivent
        s'ouvrir, celles d'un autre non. L'adresse d'une application dans le launchpad s'appelle
        l'intent, ``SalesOrder-manage`` par exemple (un objet, un tiret, une action).

        Arguments :
        - ``intents`` : les adresses à vérifier, en liste ou en texte séparé par des virgules, sans
          le ``#``.

        Rend une liste d'un dictionnaire par adresse, dans l'ordre donné : ``intent``, et
        ``supported``, ``True`` ou ``False``.

        Un ``False`` n'est pas un échec : le keyword rend la réponse et le test juge. Il échoue
        quand la page n'est pas un launchpad, et quand le launchpad ne répond rien pour une des
        adresses, plutôt que de la dire interdite.

        Un ``True`` dit que le launchpad connaît le chemin, pas que l'application fonctionne : pour
        cela, l'ouvrir avec `Open Fiori App`.

        Exemple :
        | ${verdicts}=    `Get Flp Intent Support`    EPMPurchaseOrder-approve,ApplicationJob-show
        | Should Be True    ${verdicts}[0][supported]
        | Should Not Be True    ${verdicts}[1][supported]
        """
        wanted = as_name_list(intents, argument="intents")
        verdicts = self._flp_result(
            self._evaluate(FLP_INTENT_SUPPORT_PROBE_JS,
                           arg=json.dumps(wanted)),
            service="CrossApplicationNavigation")
        answered = [verdict["intent"] for verdict in verdicts
                    if isinstance(verdict.get("supported"), bool)]
        if answered != wanted:
            raise AssertionError(
                "Le shell n'a pas rendu un verdict par intent demandé, dans l'ordre : "
                "sans réponse %s, reçu %s. Une absence de réponse n'est pas un intent non "
                "ouvrable : attendre le shell (`Flp Container Should Be Present`, `Wait For "
                "Ui5 Idle`), puis relire."
                % (", ".join(i for i in wanted if i not in answered) or "aucun", verdicts))
        return verdicts
