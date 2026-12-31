"""Mixin des observations de *sécurité du transport* du canal API.

Ce que ces keywords ajoutent, et pourquoi ils ne font pas doublon avec les
lectures de configuration : les autres canaux LISENT ce que le système
déclare, celui-ci OBSERVE ce que le système fait sur le fil. La différence
n'est pas théorique.

Mesuré le 2026-09-14 sur ABAP Platform 2023 (release 758) : le paramètre qui
pilote le drapeau ``HttpOnly`` des cookies vaut ``3``, ce que le canal RFC lit
et ce que l'écran confirme venir du noyau. Aucun des trois cookies de session
ne porte le drapeau, ticket d'authentification compris, et aucun ne porte
``Secure`` même servi en HTTPS. Un audit qui s'arrête à la valeur du paramètre
conclut à une protection qui n'existe pas.

L'enseignement transposable dépasse ce paramètre : *la valeur d'un paramètre
de sécurité n'est pas un curseur*. Lire ``3`` comme « plus durci que ``0`` »
est un réflexe, et l'observation le dément. Un contrôle « au moins 3 » serait
vert et faux.

Logique pure dans ``sapfx_common.http_security``. Ajouté à côté de
``_rfc_surface.py`` plutôt que dedans (convention #13) : ce mixin parle HTTP,
son voisin parle RFC.
"""
from __future__ import annotations

from typing import Any, Optional

from sapfx_common import http_security
from sapfx_common.robot_args import OptionalNameListInput, as_name_list

from ._service_nature import ServiceNatureKeywords


class HttpSecurityKeywords(ServiceNatureKeywords):
    """Mixin de :class:`SapApiLibrary` : la sécurité observée du transport."""

    def get_api_cookie_security(self, alias: str = "default",
                                probe_path: Optional[str] = None
                                ) -> dict[str, Any]:
        """Regarde comment les cookies posés par SAP sont protégés, sans jamais lire leur valeur.

        Un cookie de session volé ouvre la session de l'utilisateur. Trois marques le protègent dans
        le navigateur : ``HttpOnly`` (aucun script ne peut le lire), ``Secure`` (il ne voyage qu'en
        HTTPS) et ``SameSite`` (il ne suit pas les requêtes venues d'autres sites).

        Arguments :
        - ``alias`` : la session dont on regarde les cookies (voir `Donner un nom à une connexion`).
        - ``probe_path`` : une adresse à lire d'abord, pour que SAP pose ses cookies. À donner sur
          une session qui n'a encore rien lu.

        Rend un dictionnaire :
        - ``total`` et ``names`` : le nombre de cookies et leurs noms ;
        - ``without_httponly``, ``without_secure``, ``without_samesite`` : les noms de ceux à qui la
          marque manque ;
        - ``over_https`` : ``True`` quand la session est en HTTPS ;
        - ``all_protected`` : ``True`` quand il y a au moins un cookie et que tous portent
          ``HttpOnly``, et aussi ``Secure`` sur une session HTTPS ;
        - ``cookies`` : le détail de chacun (``name``, ``httponly``, ``secure``, ``samesite``,
          ``path``, ``domain``).

        Sans aucun cookie, toutes les listes sont vides, ce qui rassure à tort : vérifier ``total``.
        ``SameSite`` ne compte pas dans ``all_protected``.

        Échoue quand ``probe_path`` répond par une erreur HTTP.

        Exemple :
        | ${cookies}=    `Get Api Cookie Security`    alias=a4h    probe_path=/sap/opu/odata/iwfnd/catalogservice;v=2/ServiceCollection/$count
        | Should Be True    ${cookies}[total] > 0
        | Log    ${cookies}[without_httponly]
        """
        session = self._session(alias)
        if probe_path:
            self._request(alias, "GET", str(probe_path), None)
        fiches = []
        for cookie in session.cookies:
            # `http.cookiejar` range les attributs non standard à part
            # (HttpOnly en fait partie, sans accesseur dédié) et les conserve
            # TELS QU'ÉCRITS par le serveur. Un en-tête HTTP étant insensible
            # à la casse, deviner une ou deux orthographes laisse passer les
            # autres, et chaque oubli produit un faux « non protégé » : c'est
            # exactement la conclusion que cette campagne publie, donc le
            # lecteur doit être insensible à la casse. Verrouillé par un test
            # hors SAP qui éprouve cinq orthographes ET le cas positif, sans
            # lequel un lecteur aveugle rendrait le résultat attendu.
            # L'API publique (`has_nonstandard_attr`) exige de NOMMER une
            # casse ; seule la table brute permet de comparer sans en
            # présumer. D'où l'accès défensif plutôt que l'attribut direct.
            attributs = {str(k).lower(): v for k, v in
                         (getattr(cookie, "_rest", None) or {}).items()}
            fiches.append({
                "name": cookie.name,
                "secure": bool(cookie.secure),
                "httponly": "httponly" in attributs,
                "samesite": attributs.get("samesite"),
                "path": cookie.path,
                "domain": cookie.domain,
            })
        return http_security.summarize_cookie_security(
            fiches, over_https=str(session.base_url).lower().startswith("https"))

    def get_api_security_headers(self, path: str, alias: str = "default",
                                 expected: OptionalNameListInput = None) -> dict[str, Any]:
        """Dit quels en-têtes de sécurité le serveur envoie avec une réponse, et lesquels manquent.

        Ces en-têtes demandent au navigateur une protection de plus, contre l'affichage de la page
        dans un autre site par exemple. Aucun n'est obligatoire, et leur absence se discute : un
        serveur placé devant SAP peut les ajouter.

        Arguments :
        - ``path`` : l'adresse à lire. Elle doit répondre sans erreur.
        - ``alias`` : la session à utiliser (voir `Donner un nom à une connexion`).
        - ``expected`` : les en-têtes à chercher, séparés par des virgules
          (``x-frame-options,referrer-policy``) ou dans une liste Robot. Sans lui :
          ``strict-transport-security``, ``content-security-policy``, ``x-frame-options``,
          ``x-content-type-options`` et ``referrer-policy``.

        Rend un dictionnaire : ``present`` et ``missing`` (les noms, en minuscules), ``values`` (la
        valeur de chaque en-tête présent), ``count_present`` et ``count_expected``. La casse du
        serveur ne compte pas.

        Échoue quand l'adresse répond par une erreur HTTP.

        Exemple :
        | ${headers}=    `Get Api Security Headers`    /sap/opu/odata/iwfnd/catalogservice;v=2/ServiceCollection/$count    alias=a4h
        | Log    ${headers}[missing]
        """
        _, headers, _ = self._request(alias, "GET", str(path), None)
        return http_security.assess_security_headers(
            headers, as_name_list(expected, "expected") or None)

    def confront_security_control(self, control: str, declared: Any,
                                  observed: Any,
                                  expectation: bool = True) -> dict[str, Any]:
        """Compare ce qu'un réglage de sécurité annonce avec ce que le système fait vraiment.

        Un paramètre SAP peut être posé sans que la protection existe. Le keyword ne lit rien
        lui-même : on lui donne le réglage, lu par `Read Profile Parameters` par exemple, et l'effet
        constaté, avec `Get Api Cookie Security` ou un autre.

        Arguments :
        - ``control`` : le nom du contrôle, au choix. Il sert à reconnaître le résultat.
        - ``declared`` : la valeur du réglage, vide quand il n'existe pas. Elle est recopiée dans le
          résultat, et son niveau n'est jamais interprété.
        - ``observed`` : l'effet constaté, ``True`` ou ``False``. Laisser vide quand on n'a pas pu
          regarder.
        - ``expectation`` : l'effet que ce réglage devrait produire, ``True`` par défaut. Donner
          ``False`` quand le réglage est éteint.

        Rend un dictionnaire : ``control``, ``declared``, ``observed``, ``note`` (l'explication) et
        ``verdict`` :
        - ``confirmed`` : l'effet constaté est celui qu'on attendait ;
        - ``declared_without_effect`` : la protection attendue n'est pas là ;
        - ``effect_without_declaration`` : la protection est là, sans venir de ce réglage ;
        - ``undetermined`` : rien n'a été constaté, ou bien ni le réglage ni la protection n'existent.
          Rien n'est prouvé.

        La valeur du réglage ne dit pas s'il est allumé ou éteint. Avec un réglage éteint et
        ``expectation`` oublié, le verdict accuserait à tort un réglage sans effet. Le test n'échoue
        pas de lui-même : vérifier ``verdict``. Un ``control`` vide fait échouer.

        Exemple :
        | ${cookies}=    `Get Api Cookie Security`    alias=a4h    probe_path=/sap/opu/odata/iwfnd/catalogservice;v=2/ServiceCollection/$count
        | ${verdict}=    `Confront Security Control`    cookies.httponly    1    ${cookies}[all_protected]
        | Should Be Equal    ${verdict}[verdict]    declared_without_effect
        """
        vu: Optional[bool]
        if observed is None or str(observed).strip() == "":
            vu = None
        elif isinstance(observed, bool):
            vu = observed
        else:
            vu = str(observed).strip().lower() in ("true", "yes", "1", "x")
        attendu = expectation
        if not isinstance(attendu, bool):
            attendu = str(attendu).strip().lower() in ("true", "yes", "1", "x")
        return http_security.confront_declared_and_observed(
            control, declared, vu, attendu)
