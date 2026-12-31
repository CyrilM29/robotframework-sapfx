"""Mixin de la *nature d'un service OData* : RAP natif, Gateway ABAP, CAP.

Né de la fiche scénario 15 (2026-10-13, ABAP Platform 2023, release 758). Le
nom d'un service ne dit pas qui l'a construit : ce mixin lit son
``$metadata`` (canal HTTP) et, en OData v2 où aucun marqueur du document ne
prouve un binding RAP, le registre des bindings de service (canal RFC,
``SRVB_BIND_TYPE`` et ``SRVB_SERVICES``, lecture seule). La règle de
classement vit dans ``sapfx_common.odata_service_nature`` ; ce module n'en
fait que les E/S.

Un service dont le ``$metadata`` ne se lit pas (statut d'erreur, page de
connexion) ÉCHOUE en nommant le statut : il ne reçoit jamais de nature (sur
la cible, 27 des 58 services du catalogue v2 répondent 404 ou 500).

Ajouté à côté de ``_discovery.py`` plutôt que dedans (convention #13 : une
capacité nouvelle va dans son propre module).
"""
from __future__ import annotations

from typing import Any, Literal

from sapfx_common import odata_error
from sapfx_common.argument_types import ODataServicePathInput
from sapfx_common import odata_service_nature as nature_logic
from sapfx_common.rfc_tables import abap_quote

from ._tls_posture import TlsPostureKeywords

_ERROR_STATUSES = tuple(range(400, 600))


class ServiceNatureKeywords(TlsPostureKeywords):
    """Mixin de :class:`SapApiLibrary` : nature d'un service OData."""

    def get_odata_service_nature(self, service_path: ODataServicePathInput, alias: str = "default",
                                 binding: Any = None) -> dict[str, Any]:
        """Dit avec quelle technique SAP un service OData a été construit, d'après sa description.

        Utile avant de choisir ses tests : un service à brouillons ne s'écrit pas comme un service
        sans, et le nom d'un service ne le dit pas. Le keyword lit le ``$metadata`` du service et
        cherche les marques que chaque technique y laisse.

        Arguments :
        - ``service_path`` : le chemin du service, ``/sap/opu/odata/sap/SEPMRA_PROD_MAN`` par
          exemple.
        - ``alias`` : la session HTTP à utiliser (voir `Donner un nom à une connexion`).
        - ``binding`` : ce que rend `Get Service Binding`. Presque toujours nécessaire en version 2,
          où la description seule ne prouve pas qu'un service est en RAP.

        Rend un dictionnaire. ``nature`` y vaut :
        - ``rap_draft`` ou ``rap`` : RAP, le modèle de développement ABAP actuel de SAP, avec ou
          sans brouillons ;
        - ``abap_bopf_draft`` : un service SAP Gateway plus ancien, avec brouillons ;
        - ``abap_gateway`` : un service SAP Gateway sans brouillons ;
        - ``cap`` : CAP, le cadre de SAP pour les applications cloud ;
        - ``unknown`` : rien ne le prouve.

        Les autres clés expliquent la réponse : ``evidence`` (les preuves), ``missing_proof`` (ce
        qui manque), ``conflicts``, ``candidates`` (les natures encore possibles),
        ``ambiguous_markers``, ``odata_version``, ``schema_namespace``, ``repository``,
        ``draft_flavour`` et ``service_path``.

        Échoue quand la description ne se lit pas, avec le statut HTTP. Un ``unknown`` ne fait pas
        échouer : regarder ``missing_proof``.

        Exemple :
        | ${nature}=    `Get Odata Service Nature`
        | ...    /sap/opu/odata4/dmo/ui_supplement_04/srvd/dmo/ui_supplement/0001    alias=rap15
        | Should Be Equal    ${nature}[nature]    rap_draft
        | ${binding}=    `Get Service Binding`    /DMO/UI_TRAVEL_D_D_O2    alias=rap15rfc
        | ${v2}=    `Get Odata Service Nature`    /sap/opu/odata/dmo/UI_TRAVEL_D_D_O2
        | ...    alias=rap15    binding=${binding}
        | Should Be Equal    ${v2}[nature]    rap_draft
        """
        key = service_path.rstrip("/")
        status, headers, body = self._request(
            alias, "GET", key + "/$metadata", None,
            headers={"Accept": "application/xml"},
            allowed_errors=_ERROR_STATUSES)
        text = body.decode("utf-8-sig", errors="replace")
        if status >= 400:
            try:
                error = odata_error.parse_odata_error({"status": status, "body": text})
                detail = "%s %s" % (error.get("code", ""), error.get("message", ""))
            except AssertionError:
                detail = text[:160]
            raise AssertionError(
                "Le $metadata de '%s' ne se lit pas (statut %d : %s) : aucune "
                "nature n'est rendue pour un service illisible."
                % (service_path, status, detail.strip()))
        try:
            verdict = nature_logic.classify_service_nature(
                text, headers=headers, binding=binding)
        except ValueError as err:
            raise AssertionError("%s (service '%s', statut %d)."
                                 % (err, service_path, status)) from None
        verdict["service_path"] = key
        return verdict

    def odata_service_nature_should_be(self, service_path: ODataServicePathInput,
                                       expected: Literal["rap_draft", "rap", "abap_bopf_draft",
                                                         "abap_gateway", "cap", "unknown"],
                                       alias: str = "default",
                                       binding: Any = None) -> dict[str, Any]:
        """Vérifie qu'un service OData a été construit avec la technique attendue.

        Même lecture que `Get Odata Service Nature`, qui explique les natures et rend le résultat
        sans juger.

        Arguments :
        - ``service_path`` : le chemin du service, ``/sap/opu/odata/sap/SEPMRA_PROD_MAN`` par
          exemple.
        - ``expected`` : la nature attendue : ``rap_draft``, ``rap``, ``abap_bopf_draft``,
          ``abap_gateway``, ``cap`` ou ``unknown``.
        - ``alias`` : la session HTTP à utiliser (voir `Donner un nom à une connexion`).
        - ``binding`` : ce que rend `Get Service Binding`, presque toujours nécessaire pour un
          service en version 2.

        Rend le même dictionnaire que `Get Odata Service Nature`.

        Échoue quand la nature est différente, en donnant celle qui a été lue, les preuves trouvées
        et celles qui manquent. Un service en version 2 lu comme ``unknown`` demande le plus souvent
        ``binding``.

        Exemple :
        | `Odata Service Nature Should Be`    /sap/opu/odata/sap/SEPMRA_PROD_MAN
        | ...    abap_bopf_draft    alias=rap15
        """
        if expected not in nature_logic.NATURES:
            raise ValueError("Nature attendue inconnue %r : valeurs admises %s."
                             % (expected, ", ".join(nature_logic.NATURES)))
        verdict = self.get_odata_service_nature(service_path, alias=alias,
                                                binding=binding)
        if verdict["nature"] != expected:
            raise AssertionError(
                "Service '%s' : nature %s attendue, %s lue. Marqueurs : %s ; "
                "preuve manquante : %s ; contradictions : %s ; candidats : %s."
                % (service_path, expected, verdict["nature"],
                   "; ".join(verdict["evidence"]) or "aucun",
                   "; ".join(verdict["missing_proof"]) or "aucune",
                   "; ".join(verdict["conflicts"]) or "aucune",
                   ", ".join(verdict["candidates"]) or "aucun"))
        return verdict

    def get_service_binding(self, binding: str, alias: str = "default"
                            ) -> dict[str, Any]:
        """Cherche un service binding dans le système : l'objet ABAP qui publie un service RAP en
        OData.

        Il complète `Get Odata Service Nature` pour un service en version 2. La lecture passe par
        RFC, à la différence de celle du service lui-même, et ne change rien.

        Arguments :
        - ``binding`` : le nom du binding, ``/DMO/UI_TRAVEL_D_D_O2`` par exemple, ou l'adresse OData
          du service, dont le nom est alors déduit.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire :
        - ``found`` : ``True`` quand le binding existe et qu'il est actif ;
        - ``binding`` : le nom cherché ;
        - ``odata_version`` : ``V2`` ou ``V4`` ;
        - ``category`` : ``ui`` (pour une application) ou ``web_api`` ;
        - ``bind_type`` : son type, tel que SAP l'écrit ;
        - ``services`` : une liste de dictionnaires ``service_name``, ``service_version`` et
          ``service_definition``.

        Un binding absent ne fait pas échouer : ``found`` vaut ``False`` et les autres valeurs sont
        vides. Échoue quand l'adresse donnée n'est pas celle d'un service SAP, ou quand la connexion
        RFC refuse la lecture.

        Exemple :
        | ${binding}=    `Get Service Binding`    /DMO/UI_TRAVEL_D_D_O2    alias=rap15rfc
        | Should Be True    ${binding}[found]
        | Should Be Equal    ${binding}[odata_version]    V2
        """
        name = binding.strip()
        if "/opu/" in name.lower():
            name = nature_logic.binding_name_from_path(name)
        name = name.upper()
        clauses = ["SRVB_NAME = %s" % abap_quote(name), "AND VERSION = 'A'"]
        rows = self.read_rfc_table(
            "SRVB_BIND_TYPE",
            "SRVB_NAME,BIND_TYPE,BIND_TYPE_VERSION,BIND_TYPE_CATEGORY",
            alias=alias, options=clauses)
        services: list[dict[str, str]] = []
        if rows:
            services = self.read_rfc_table(
                "SRVB_SERVICES", "SRVB_NAME,SERVICE_NAME,SERVICE_VERSION,SRVDNAME",
                alias=alias, options=clauses)
        return nature_logic.describe_binding(rows, services, name)

    def get_service_binding_name(self, service_path: str) -> str:
        """Déduit le nom d'un service binding de l'adresse OData de son service.

        Un service binding est l'objet ABAP qui publie un service RAP. L'adresse
        ``/sap/opu/odata4/dmo/ui_supplement_04/srvd/dmo/ui_supplement/0001`` donne
        ``/DMO/UI_SUPPLEMENT_04``. Le keyword n'interroge pas SAP : pour savoir si le binding
        existe, prendre `Get Service Binding`, qui accepte directement l'adresse.

        Arguments :
        - ``service_path`` : l'adresse du service, sous ``/sap/opu/odata/`` ou ``/sap/opu/odata4/``.

        Rend le nom, en majuscules. Cette correspondance a été vérifiée sur les services de
        démonstration ``/DMO/`` ; ailleurs, la confirmer dans le système. Une adresse d'une autre
        forme fait échouer.

        Exemple :
        | ${name}=    `Get Service Binding Name`
        | ...    /sap/opu/odata4/dmo/ui_supplement_04/srvd/dmo/ui_supplement/0001
        | Should Be Equal    ${name}    /DMO/UI_SUPPLEMENT_04
        """
        try:
            return nature_logic.binding_name_from_path(service_path)
        except ValueError as err:
            raise AssertionError(str(err)) from None
