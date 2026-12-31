"""Mixin launchpad, IDP et vocabulaire metier (ports de playwright-praman).

`Open Fiori App` (navigation FLP par *intent* ``SemanticObject-action`` :
le hash stable, cross-catalogue/theme/langue), `Log In Via Identity
Provider` (presets sap-ias/azure-ad/generic, une-page et deux-etapes
detectes dynamiquement, mot de passe jamais journalise) et
`Lookup Business Term` (le vocabulaire partage des trois canaux).

Concepts issus de playwright-praman (Apache-2.0, NOTICE), reimplementes sur
nos moteurs. Extrait de ``SapFioriLibrary.py`` (convention #13).
"""

from urllib.parse import urljoin

from robot.api import logger
from robot.api.types import Secret
from robot.utils import timestr_to_secs

from sapfx_common.auth_flows import resolve_preset
from sapfx_common.polling import poll_until
from sapfx_common.vocabulary import lookup_as_dict

from .._ui5_js import (
    USHELL_CONFIG_PROBE_JS,
)
from .._ui5_runtime import (
    build_intent_hash,
    parse_location,
)

from ._base import FioriBase
from sapfx_common.argument_types import FlpIntentInput
from typing import Literal


def _location_matches(location: dict, target: dict, wanted: dict) -> bool:
    """L'adresse lue remplit chaque critère donné ; les paramètres d'intent en trop dans
    l'adresse ne gênent pas, ceux que l'appelant a donnés doivent y être."""
    if "intent" in wanted and (
            location["intent"] != target["intent"]
            or not target["intent_params"].items() <= location["intent_params"].items()):
        return False
    host = str(location["host"])
    fragment = wanted.get("fragment", "")
    if fragment and not fragment.strip("#/"):
        # « / » est dans presque toutes les adresses : seul, il désigne la première page de l'application.
        route = location["app_route"] if location["intent"] else location["fragment"]
        if route.partition("?")[0].strip("/"):
            return False
        fragment = ""
    return (fragment in location["fragment"]
            and wanted.get("host", host) in (host, host.split(":")[0]))


class FlpKeywords(FioriBase):
    """Mixin compose dans :class:`SapFioriLibrary` (voir ce module).
    Suppose la page active de Browser accessible via ``self._browser()``
    et la plomberie de ``_base.py`` disponible par composition."""

    # -- navigation launchpad, authentification IDP, vocabulaire métier ---------
    # (concepts issus de l'analyse de playwright-praman, Apache-2.0, voir NOTICE ;
    #  réimplémentés sur nos moteurs, jamais portés verbatim)

    def open_fiori_app(self, intent: FlpIntentInput, **params):
        """Ouvre une application du launchpad par son adresse, sans passer par sa tuile.

        Le launchpad est la page d'accueil des applications SAP Fiori ; une tuile y ouvre une
        application. Chaque application y a une adresse, l'intent, qui reste la même quand la tuile
        change de place, de titre ou de langue. C'est donc la façon la plus stable de l'ouvrir. Pour
        tester la tuile elle-même, cliquer dessus avec `Click Ui5 Control`.

        Arguments :
        - ``intent`` : l'adresse de l'application dans le launchpad, ``SalesOrder-manage`` par
          exemple (un objet, un tiret, une action). La copier dans la barre d'adresse, après le
          ``#``.
        - ``params`` : les paramètres de l'application, en arguments nommés : ``SalesOrder=1234``.

        Une adresse copiée avec ses paramètres s'emploie telle quelle, en nommant l'argument :
        ``intent=SalesOrder-manage?SalesOrder=1234``. Sans ``intent=``, Robot Framework prend le
        premier signe ``=`` pour celui d'un argument nommé. Le même paramètre donné des deux façons
        avec deux valeurs est refusé.

        Le navigateur doit déjà être sur le launchpad, session ouverte. Un intent mal formé échoue
        tout de suite ; un intent inconnu du launchpad ne se voit pas ici, mais dans la page qu'il
        affiche.

        Le keyword change l'adresse et rend la main sans attendre l'application. Continuer avec
        `Wait For Page Location`, puis `Push Ui5 App Frame` si le launchpad ouvre ses applications
        dans un cadre, puis `Wait For Ui5 Ready`.

        Exemple :
        | `Open Fiori App`    EPMPurchaseOrder-approve
        | `Wait For Ui5 Idle`    settle=2 s    timeout=60s
        | ${location}=    `Get Page Location`
        | Should Be Equal    ${location}[intent]    EPMPurchaseOrder-approve
        | Should Start With    ${location}[app_route]    /PurchaseOrder/
        """
        hash_ = build_intent_hash(intent, params or None)
        browser = self._browser()
        base = str(browser.get_url()).split("#", 1)[0]
        browser.go_to(base + hash_)
        logger.info("FLP navigation: %s" % hash_)

    def get_page_location(self, url=None, base=None):
        """Lit l'adresse où se trouve le navigateur et la découpe en morceaux faciles à vérifier.

        Sur un launchpad, l'adresse dit quelle application est ouverte, avec quels paramètres.
        Pendant une connexion, elle dit si l'on est sur le portail d'authentification ou déjà revenu
        sur le site. Pour attendre d'y arriver, prendre `Wait For Page Location`.

        Arguments :
        - ``url`` : une adresse à découper à la place de celle du navigateur ; aucune page n'est
          alors lue.
        - ``base`` : l'adresse à laquelle rattacher ``url`` quand elle est incomplète,
          ``#SalesOrder-manage`` par exemple. Elle ne s'emploie pas sans ``url``.

        Rend un dictionnaire :
        - ``url`` (l'adresse entière), ``scheme``, ``host`` (le serveur et son port), ``path``,
          ``query`` et ``fragment`` (ce qui suit le ``#``).
        - ``intent`` : l'application ouverte, ``SalesOrder-manage`` par exemple ; ``None`` quand
          l'adresse n'en désigne aucune.
        - ``intent_params`` : ses paramètres, en dictionnaire.
        - ``app_route`` : l'endroit où l'on est dans l'application, ``/PurchaseOrder/300001997`` par
          exemple ; vide si l'adresse n'en dit rien.

        L'adresse est toujours celle du navigateur, même quand on est entré dans un cadre. La
        lecture n'attend pas.

        Exemple :
        | ${location}=    `Get Page Location`
        | Should Be Equal    ${location}[intent]    Shell-home
        | ${target}=    `Get Page Location`    url=#EPMPurchaseOrder-approve    base=${location}[url]
        | Should Be Equal    ${target}[intent]    EPMPurchaseOrder-approve
        """
        if base is not None and url is None:
            raise ValueError(
                "Get Page Location: base= sans url= n'a pas de sens (base "
                "sert à résoudre une adresse relative fournie via url=).")
        if url is None:
            return parse_location(self._browser().get_url())
        target = urljoin(str(base), str(url)) if base is not None else str(url)
        return parse_location(target)

    def wait_for_page_location(self, intent=None, fragment=None, host=None, timeout=None) -> dict:
        """Attend que le navigateur soit arrivé à une adresse, et la rend découpée.

        À placer après `Open Fiori App`, après un clic sur une tuile, ou pendant une connexion qui
        passe par un autre site.

        Arguments :
        - ``intent`` : l'application attendue, ``SalesOrder-manage`` par exemple. Des paramètres ne
          sont exigés que si on les écrit : ``SalesOrder-manage?SalesOrder=1234``.
        - ``fragment`` : un texte à trouver dans la partie de l'adresse qui suit le ``#``. ``/`` seul
          désigne la première page de l'application, celle où l'on revient après avoir quitté une fiche.
        - ``host`` : le serveur attendu, avec ou sans son port.
        - ``timeout`` : combien de temps attendre au plus ; sans lui, le délai par défaut (voir
          `Attendre la page`).

        Donner au moins un des trois premiers ; quand il y en a plusieurs, tous doivent être vrais.

        Rend le même dictionnaire que `Get Page Location`. L'échec donne l'adresse où le navigateur
        est resté : un portail d'authentification trahit une session expirée.

        L'adresse change avant que la page soit dessinée. Une fois arrivé, attendre encore le
        contenu, avec `Wait For Ui5 Ready` ou `Wait For Ui5 Idle`.

        Exemple :
        | `Open Fiori App`    EPMProduct-manage_st
        | ${location}=    `Wait For Page Location`    intent=EPMProduct-manage_st    timeout=60s
        | Should Be Equal    ${location}[intent]    EPMProduct-manage_st
        """
        wanted = {name: str(value).strip() for name, value in
                  (("intent", intent), ("fragment", fragment), ("host", host))
                  if value is not None and str(value).strip()}
        if not wanted:
            raise ValueError("Wait For Page Location attend au moins un critère : intent=, fragment= ou host=.")
        target = parse_location("#" + wanted.get("intent", "").lstrip("#"))
        if "intent" in wanted and target["intent"] is None:
            raise ValueError("intent=%r est illisible : attendu SemanticObject-action." % intent)
        location: dict = {}

        def reached() -> bool:
            nonlocal location
            try:
                location = self.get_page_location()
            except Exception:  # noqa: BLE001 (navigation en cours : la lecture suivante tranche)
                return False
            return _location_matches(location, target, wanted)

        budget = timestr_to_secs(timeout if timeout is not None else self.ui5_timeout)
        if poll_until(reached, budget, step=self.poll_interval):
            return location
        if not location:
            location = self.get_page_location()     # échoue en disant pourquoi l'adresse ne se lit pas
        raise AssertionError("L'adresse n'a pas atteint %s en %g s : %s" % (
            ", ".join("%s=%s" % item for item in wanted.items()), budget, location["url"]))

    def get_ushell_config(self, path=None):
        """Lit la configuration que le launchpad annonce dans sa page.

        Le ushell est l'enveloppe du launchpad : l'en-tête, le menu et ce qui entoure les
        applications. Sa configuration dit ce qu'il propose avant même de l'afficher : ses services,
        son mode d'affichage, la durée de la session. La lecture sert à comprendre un launchpad, ou
        à vérifier un réglage qui ne se voit pas à l'écran.

        Arguments :
        - ``path`` : l'endroit à lire dans la configuration, les noms séparés par des points,
          ``defaultRenderer`` par exemple. Sans lui, on lit tout.

        Rend un dictionnaire, ou la valeur trouvée à cet endroit : un texte, un nombre, un booléen,
        une liste.

        Un chemin absent échoue en listant les noms du premier niveau. Échoue aussi quand la page
        n'est pas un launchpad, et quand on est entré dans le cadre d'une application : en sortir
        avec `Pop Ui5 Frame`.

        La configuration dit ce qui est réglé, pas ce que l'écran montre. Pour savoir si un service
        répond vraiment, prendre `Flp Service Is Available`.

        Exemple :
        | ${config}=    `Get Ushell Config`
        | Dictionary Should Contain Key    ${config}    services
        | ${renderer}=    `Get Ushell Config`    path=defaultRenderer
        | Should Be Equal    ${renderer}    fiori2
        """
        result = self._browser().evaluate_javascript(
            self._eval_scope(), USHELL_CONFIG_PROBE_JS,
            arg=str(path) if path else None)
        if isinstance(result, dict) and result.get("__no_config"):
            raise AssertionError(
                "Aucune configuration ushell (`window['sap-ushell-config']`) "
                "sur la portée courante : cette page n'est pas un launchpad, "
                "ou la portée de frame est posée sur l'application au lieu du "
                "shell (vérifier avec `Get Ui5 Frame Stack`, revenir au shell "
                "avec `Pop Ui5 Frame`).")
        if isinstance(result, dict) and "__missing_path" in result:
            known = result.get("__known_keys") or []
            raise AssertionError(
                "Chemin '%s' absent de la configuration ushell. Clés de "
                "premier niveau disponibles : %s. Explorer avec "
                "`Get Ushell Config` sans argument."
                % (result["__missing_path"],
                   ", ".join(str(k) for k in known) or "aucune"))
        return result

    def _idp_field_state(self, selector) -> str:
        """``shown`` ou ``hidden`` ; vide quand la page ne se lit pas, ce qui n'est ni l'un ni l'autre.

        Seuls les éléments VISIBLES comptent : un formulaire en deux étapes garde son champ mot de
        passe caché dans la page dès la première."""
        try:
            count = int(self._browser().get_element_count("%s >> visible=true" % selector))
        except Exception:  # noqa: BLE001 (page qui navigue : la lecture suivante tranche)
            return ""
        return "shown" if count else "hidden"

    def _page_is_loading(self) -> bool:
        """Le document n'est pas encore lu en entier ; vrai aussi quand il ne se lit pas."""
        try:
            return bool(self._browser().evaluate_javascript(
                None, "() => document.readyState === 'loading'"))
        except Exception:  # noqa: BLE001 (même raison que ci-dessus)
            return True

    def _await_idp_form_gone(self, idp, budget) -> None:
        """Attend que les DEUX champs aient quitté la page : en deux étapes, celui de l'utilisateur
        est parti avant même l'envoi du mot de passe."""
        fields = (idp.username_selector, idp.password_selector)
        states: list = []
        gone_reads = 0

        def left() -> bool:
            nonlocal states, gone_reads
            # Un refus réaffiche le formulaire, après un instant où la page est vide. Le chargement
            # se lit AVANT les champs : fini entre les deux lectures, il cacherait ce retour.
            loading = self._page_is_loading()
            states = [self._idp_field_state(field) for field in fields]
            gone_reads = gone_reads + 1 if states == ["hidden", "hidden"] else 0
            return gone_reads >= 2 and not loading

        # Un launchpad peut charger plus longtemps que le délai : sans formulaire, ce n'est pas un refus.
        if poll_until(left, budget, step=self.poll_interval, at_least=2) or gone_reads >= 2:
            return
        still_shown = [field for field, state in zip(fields, states, strict=True) if state == "shown"]
        if still_shown:
            raise AssertionError(
                "Toujours sur le formulaire IDP (%s) après soumission, champ encore affiché : %s. "
                "Identifiants refusés, changement de mot de passe exigé ou code de validation, que "
                "ce keyword ne sait pas saisir : regarder la page affichée." % (
                    idp.name, ", ".join(still_shown)))
        raise AssertionError(
            "La page affichée après le formulaire IDP (%s) ne se lit pas au bout de %g s : rien ne "
            "prouve la connexion. Donner un `timeout` plus long, ou lire où l'on est avec "
            "`Get Page Location`." % (idp.name, budget))

    def log_in_via_identity_provider(self, username, password: str | Secret,
                                     preset: Literal["sap-ias", "azure-ad", "generic"] = "sap-ias",
                                     username_selector=None,
                                     password_selector=None,
                                     submit_selector=None, timeout=None):
        """Remplit la page de connexion d'un portail d'authentification, devant un launchpad.

        Beaucoup de launchpads ne demandent pas le mot de passe eux-mêmes : ils envoient vers un
        portail d'entreprise, SAP Cloud Identity Services ou Microsoft Entra. Le keyword s'emploie
        sur cette page, que l'utilisateur et le mot de passe y soient ensemble ou l'un après
        l'autre.

        Arguments :
        - ``username`` : l'utilisateur ou l'adresse à saisir.
        - ``password`` : le mot de passe, jamais écrit dans le journal. Le passer en ligne de
          commande en type ``Secret`` : ``-v "IDP_PASSWORD: Secret:..."``.
        - ``preset`` : le portail : ``sap-ias`` (par défaut), ``azure-ad``, ou ``generic`` pour un
          autre.
        - ``username_selector``, ``password_selector`` et ``submit_selector`` : les sélecteurs
          Browser des deux champs et du bouton, quand la page n'est pas celle que ``preset``
          prévoit.
        - ``timeout`` : combien de temps attendre au plus à chaque étape ; sans lui, le délai par
          défaut (voir `Attendre la page`).

        Échoue quand un champ n'apparaît pas, ou quand l'un des deux reste affiché ou revient après
        l'envoi : identifiants refusés, ou nouveau mot de passe exigé, que le keyword ne sait pas
        saisir. L'échec nomme le champ encore affiché.

        Le keyword s'arrête quand les deux champs ont quitté la page. Le launchpad charge alors
        encore, et le portail peut avoir affiché autre chose à sa place : un code de validation, un
        refus d'accès. Continuer toujours avec `Flp Container Should Be Present` et un ``timeout``.

        Exemple :
        | `Log In Via Identity Provider`    DEVELOPER    ${ABAP_FLP_PASSWORD}    preset=generic
        | ...    username_selector=${ICF_USER_FIELD}    password_selector=${ICF_PASSWORD_FIELD}
        | ...    submit_selector=${ICF_SUBMIT}
        | Wait Until Keyword Succeeds    120s    2s    `Flp Container Should Be Present`
        """
        idp = resolve_preset(preset, username_selector, password_selector,
                             submit_selector)
        browser = self._browser()
        secret = password if isinstance(password, Secret) else Secret(str(password))
        budget = timestr_to_secs(timeout if timeout is not None else self.ui5_timeout)

        if not poll_until(lambda: self._idp_field_state(idp.username_selector) == "shown",
                          budget, step=self.poll_interval):
            raise AssertionError(
                "Formulaire IDP introuvable : aucun élément ne matche %r "
                "(preset %s). Mauvais preset, ou la page n'a pas redirigé "
                "vers l'IDP." % (idp.username_selector, idp.name))
        self._type_into(idp.username_selector, username)
        if poll_until(lambda: self._idp_field_state(idp.password_selector),
                      budget, step=self.poll_interval) != "shown":
            # déroulé en deux étapes : utilisateur → « Suivant » → mot de passe
            browser.click(idp.submit_selector)
            if not poll_until(lambda: self._idp_field_state(idp.password_selector) == "shown",
                              budget, step=self.poll_interval):
                raise AssertionError(
                    "Le champ mot de passe (%r) n'est jamais apparu après "
                    "l'étape utilisateur (preset %s) : utilisateur inconnu de "
                    "l'IDP, ou sélecteur à surcharger."
                    % (idp.password_selector, idp.name))
        self._type_into(idp.password_selector, secret)
        browser.click(idp.submit_selector)
        self._await_idp_form_gone(idp, budget)
        logger.info("IDP login (%s) submitted for user %s." % (idp.name, username))

    def lookup_business_term(self, term, domain=None, threshold: float = 0.8):
        """*DEPRECATED* depuis la version 0.8.6 : employer ``Lookup Business Term`` de la bibliothèque
        ``sapfx_common.vocabulary``.

        Le remplaçant s'importe par ``Library    sapfx_common.vocabulary``. Il a les mêmes arguments
        et le même résultat ; ce keyword-ci disparaîtra d'une prochaine version.

        Il traduit un mot du métier, français ou anglais, en son nom technique SAP : « fournisseur »
        donne le champ ``LIFNR``. Il cherche dans un petit lexique livré avec la bibliothèque, sans
        lire ni la page ni le système SAP.

        Arguments :
        - ``term`` : le mot à chercher, ``fournisseur`` ou ``vendor`` par exemple.
        - ``domain`` : le domaine où chercher : ``MM`` (achats), ``SD`` (ventes), ``FI`` (finance)
          ou ``FLIGHT`` (le modèle de démonstration de SAP). Sans lui, tous.
        - ``threshold`` : la ressemblance exigée, de 0 à 1 ; 0,8 par défaut.

        Rend un dictionnaire : ``canonical``, ``abap_field``, ``table``, ``domain``, ``synonyms``,
        ``description``, ``score`` et ``matched_via``. Échoue quand aucun terme n'est assez proche
        ou quand plusieurs se valent, en listant les candidats : préciser alors ``domain``.

        Exemple :
        | ${term}=    `Lookup Business Term`    fournisseur
        | Should Be Equal    ${term}[abap_field]    LIFNR
        """
        return lookup_as_dict(term, domain=domain, threshold=float(threshold))
