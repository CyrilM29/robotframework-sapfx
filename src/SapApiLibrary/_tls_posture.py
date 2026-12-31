"""Mixin de la *posture TLS* d'un système ABAP : le certificat que STRUST
déclare, les services que l'ICM sert, et le certificat présenté sur le fil.

Né du scénario 12 (2026-10-08, ABAP Platform 2023, release 758). Trois canaux
disent trois choses différentes, et seule leur confrontation répond à la
question « le certificat serveur est-il valide et réellement servi ? » :

- le canal RFC lit le certificat propre d'une identité STRUST
  (``SSFR_GET_OWNCERTIFICATE`` puis ``SSFR_PARSE_CERTIFICATE`` : dates en temps
  ASN.1 UTC, indépendantes du format de date de l'utilisateur) et l'état des
  services de l'ICM (``ICM_GET_INFO``, drapeau ``ACTIVE``) ;
- le fil montre le certificat que l'ICM PRÉSENTE pendant la poignée de main
  TLS, comparé à celui de STRUST par son empreinte SHA-256.

Deux pièges mesurés : une identité STRUST sans PSE ne lève RIEN (un DER vide
et un message ``1S/E/406`` dans la table de retour), donc chaque lecture juge
la table de retour avant le résultat ; et les deux conteneurs du banc portent
le même certificat et les mêmes services, donc rien ici ne prouve la cible.

Logique pure dans ``sapfx_common.tls_certificates``. Ajouté à côté de
``_http_security.py`` plutôt que dedans (convention #13) : celui-là observe
les cookies et en-têtes, celui-ci le certificat et les services.
"""
from __future__ import annotations

import socket
import ssl
from datetime import datetime, timezone
from typing import Any, Optional

from robot.utils import timestr_to_secs

from sapfx_common import tls_certificates as tls

from ._rfc_gateway import RfcGatewayKeywords


class TlsPostureKeywords(RfcGatewayKeywords):
    """Mixin de :class:`SapApiLibrary` : certificat STRUST, services ICM, fil TLS."""

    def list_strust_identities(self, alias: str = "default") -> list[dict[str, str]]:
        """Donne les emplacements de certificats que le système SAP connaît, ceux de la transaction
        STRUST.

        STRUST range les certificats du système dans des *PSE*, des coffres qui contiennent une clé
        privée et son certificat. Chacun a une identité, ``SSLS/DFAULT`` par exemple pour le
        certificat que le serveur présente en HTTPS. Les autres keywords STRUST demandent cette
        identité.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend une liste de dictionnaires, dans l'ordre de l'écran :
        - ``identity`` : ``SSLS/DFAULT``, la forme à donner aux autres keywords ;
        - ``context`` et ``application`` : ses deux moitiés ;
        - ``tree_key`` : la même identité sans la barre, ``SSLSDFAULT`` ;
        - ``description`` : son libellé.

        Une identité de la liste n'a pas forcément de certificat : `Strust Identity Exists` le dit.
        Échoue quand SAP refuse la lecture, en donnant l'identité du message.

        Exemple :
        | ${identities}=    `List Strust Identities`    alias=tls12
        | ${keys}=    Evaluate    [i['identity'] for i in $identities]
        | Should Contain    ${keys}    SSLS/DFAULT
        """
        result = self.call_rfc("SSFR_GET_ALL_STRUST_IDENTITIES", alias=alias)
        errors = tls.bapiret_errors(result.get("ET_BAPIRET2"))
        if errors:
            raise AssertionError("Lecture des identités STRUST refusée : %s"
                                 % ", ".join(e["identity"] for e in errors))
        return tls.normalize_strust_identities(result.get("ET_STRUST_IDENTITIES"))

    def _own_certificate_der(self, identity: str, alias: str) -> tuple[str, bytes, list]:
        context, application = tls.strust_identity(identity)
        name = "%s/%s" % (context, application)
        result = self.call_rfc("SSFR_GET_OWNCERTIFICATE", alias=alias,
                               IS_STRUST_IDENTITY={"PSE_CONTEXT": context,
                                                   "PSE_APPLIC": application})
        der = result.get("EV_CERTIFICATE") or b""
        return name, bytes(der), tls.bapiret_errors(result.get("ET_BAPIRET2"))

    def strust_identity_exists(self, identity: str, alias: str = "default") -> bool:
        """Dit si une identité de STRUST possède un certificat.

        STRUST, la transaction SAP des certificats, affiche des emplacements dont certains sont
        vides. Pour les lister, prendre `List Strust Identities` ; pour lire le certificat, `Get
        Strust Own Certificate`.

        Arguments :
        - ``identity`` : l'identité, ``SSLS/DFAULT`` ou ``SSLSDFAULT``.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend ``True`` ou ``False``. Un ``True`` ne dit rien de l'échéance du certificat ni de son
        usage, seulement qu'il y en a un.

        Échoue quand SAP refuse la lecture pour une autre raison, un droit absent par exemple, et
        quand l'identité n'a pas la bonne forme : quatre lettres, puis un nom.

        Exemple :
        | ${exists}=    `Strust Identity Exists`    SSLS/ANONYM    alias=tls12
        | Should Not Be True    ${exists}
        """
        _, der, errors = self._own_certificate_der(identity, alias)
        if any(e["identity"] == "1S/E/406" for e in errors):
            return False
        if errors:
            raise AssertionError("Lecture du certificat STRUST %s refusée : %s"
                                 % (identity, ", ".join(e["identity"] for e in errors)))
        return bool(der)

    def get_strust_own_certificate(self, identity: str, alias: str = "default") -> dict[str, Any]:
        """Lit le certificat qu'une identité de STRUST présente aux autres, avec ses dates.

        STRUST est la transaction SAP des certificats. Pour juger directement l'échéance, prendre
        `Strust Certificate Should Be Valid`.

        Arguments :
        - ``identity`` : l'identité, ``SSLS/DFAULT`` pour le certificat HTTPS habituel du serveur.
          `List Strust Identities` donne les autres.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire :
        - ``subject`` et ``issuer`` : à qui le certificat appartient, qui l'a signé ;
        - ``self_signed`` : ``True`` quand ce sont les mêmes ;
        - ``valid_from`` et ``valid_to`` : les dates, en temps universel (UTC), la même forme pour
          tous les utilisateurs ;
        - ``valid_from_raw`` et ``valid_to_raw`` : les mêmes, comme SAP les écrit
          (``20380101000001Z``) ;
        - ``der_sha256`` : son empreinte, à comparer à celle de `Get Served Tls Certificate` ;
        - ``der_sha1`` : l'empreinte que STRUST affiche, sans ses deux-points ;
        - ``identity``, ``serial``, ``algorithm`` et ``der_length``.

        Échoue quand l'identité n'a pas de certificat, en citant celles du système, et quand le
        certificat est illisible.

        Exemple :
        | ${cert}=    `Get Strust Own Certificate`    SSLS/DFAULT    alias=tls12
        | Should Be Equal    ${cert}[valid_to]    2038-01-01T00:00:01+00:00
        | Should Be True    ${cert}[self_signed]
        """
        name, der, errors = self._own_certificate_der(identity, alias)
        if errors or not der:
            known = ", ".join(i["identity"] for i in self.list_strust_identities(alias=alias))
            cause = (", ".join(e["identity"] for e in errors) if errors
                     else "certificat vide sans message")
            raise tls.StrustIdentityNotFoundError(
                "L'identité STRUST %s n'a pas de certificat propre lisible (%s). Identités "
                "configurées : %s." % (name, cause, known))
        parsed = self.call_rfc("SSFR_PARSE_CERTIFICATE", alias=alias, IV_CERTIFICATE=der)
        parse_errors = tls.bapiret_errors(parsed.get("ET_BAPIRET2"))
        if parse_errors:
            raise tls.StrustIdentityNotFoundError(
                "Le certificat de l'identité STRUST %s ne s'analyse pas : %s."
                % (name, ", ".join(e["identity"] for e in parse_errors)))
        return tls.describe_certificate(name, der, parsed)

    def get_certificate_expiry_verdict(self, valid_to: str, valid_from: Optional[str] = None,
                                       warning_days: int = 30,
                                       now: Optional[str] = None) -> dict[str, Any]:
        """Dit si un certificat est encore valide, à partir de ses dates, sans faire échouer le test.

        Rien n'est lu dans SAP : le keyword calcule. Il sert surtout à éprouver un seuil d'alerte à
        une date choisie. Pour faire échouer le test sur un certificat périmé, prendre `Certificate
        Expiry Should Be Valid`.

        Arguments :
        - ``valid_to`` : la date de fin, comme SAP l'écrit (``20380101000001Z``) ou en ISO
          (``AAAA-MM-JJ``).
        - ``valid_from`` : la date de début. Sans elle, un certificat qui n'est pas encore valide
          passe pour valide.
        - ``warning_days`` : à combien de jours de la fin donner l'alerte (30 par défaut).
        - ``now`` : la date à laquelle juger, en ISO. Sans elle, l'heure du poste qui lance le test.

        Rend un dictionnaire : ``verdict``, ``days_remaining`` (un nombre de jours, négatif une fois
        la date passée), ``valid_to``, ``valid_from``, ``now`` et ``warning_days``. ``verdict`` vaut
        :
        - ``valid`` ;
        - ``expiring`` : il reste moins de ``warning_days`` jours ;
        - ``expired`` : la date est passée ;
        - ``not_yet_valid`` : la date de début est à venir ;
        - ``unknown`` : ``valid_to`` est vide.

        Échoue quand une date est illisible ou ``warning_days`` négatif.

        Exemple :
        | ${verdict}=    `Get Certificate Expiry Verdict`    20380101000001Z    valid_from=20170404065301Z    warning_days=30    now=2037-12-02T00:00:01Z
        | Should Be Equal    ${verdict}[verdict]    valid
        | ${verdict}=    `Get Certificate Expiry Verdict`    20380101000001Z    valid_from=20170404065301Z    warning_days=30    now=2037-12-02T00:00:02Z
        | Should Be Equal    ${verdict}[verdict]    expiring
        """
        return tls.certificate_expiry_verdict(_asn1(valid_to), _asn1(valid_from), warning_days, now)

    def certificate_expiry_should_be_valid(self, valid_to: str, valid_from: Optional[str] = None,
                                           warning_days: int = 30, now: Optional[str] = None,
                                           subject: str = "le certificat") -> dict[str, Any]:
        """Vérifie qu'un certificat est valide et qu'il le reste assez longtemps.

        Le keyword juge des dates qu'on lui donne. Pour un certificat rangé dans STRUST, `Strust
        Certificate Should Be Valid` lit et juge d'un coup ; pour connaître l'état sans échouer,
        prendre `Get Certificate Expiry Verdict`.

        Arguments :
        - ``valid_to`` : la date de fin, comme SAP l'écrit (``20380101000001Z``) ou en ISO
          (``AAAA-MM-JJ``).
        - ``valid_from`` : la date de début. Sans elle, un certificat qui n'est pas encore valide
          passe pour valide.
        - ``warning_days`` : combien de jours le certificat doit encore durer (30 par défaut).
        - ``now`` : la date à laquelle juger, en ISO. Sans elle, l'heure du poste qui lance le test.
          Une date après la fin montre que la vérification sait échouer.
        - ``subject`` : comment nommer le certificat dans le message d'échec.

        Rend le dictionnaire de `Get Certificate Expiry Verdict`, dont ``days_remaining``.

        Échoue quand le certificat est périmé, bientôt périmé ou pas encore valide, en donnant
        l'échéance, la date du jugement et le seuil. Une date de fin vide échoue aussi.

        Exemple :
        | ${verdict}=    `Certificate Expiry Should Be Valid`    20380101000001Z    valid_from=20170404065301Z    warning_days=30
        | Should Be True    ${verdict}[days_remaining] > 30
        | Run Keyword And Expect Error    STARTS: Le certificat est EXPIRÉ    `Certificate Expiry Should Be Valid`    20380101000001Z    now=2038-01-02
        """
        verdict = self.get_certificate_expiry_verdict(valid_to, valid_from, warning_days, now)
        if verdict["verdict"] != "valid":
            raise AssertionError(tls.describe_expiry_failure(subject, verdict))
        return verdict

    def strust_certificate_should_be_valid(self, identity: str, warning_days: int = 30,
                                           now: Optional[str] = None,
                                           alias: str = "default") -> dict[str, Any]:
        """Vérifie que le certificat d'une identité de STRUST est valide et le reste assez longtemps.

        STRUST est la transaction SAP des certificats. Un certificat HTTPS périmé coupe les
        navigateurs et les systèmes partenaires : ce test prévient avant. Il juge le certificat
        rangé dans STRUST ; `Get Served Tls Certificate` montre celui que le serveur présente
        réellement.

        Arguments :
        - ``identity`` : l'identité, ``SSLS/DFAULT`` pour le certificat HTTPS habituel du serveur.
          `List Strust Identities` donne les autres.
        - ``warning_days`` : combien de jours le certificat doit encore durer (30 par défaut).
        - ``now`` : la date à laquelle juger, en ISO (``AAAA-MM-JJ``). Sans elle, l'heure du poste
          qui lance le test.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire à deux clés : ``certificate``, celui de `Get Strust Own Certificate`,
        et ``verdict``, celui de `Get Certificate Expiry Verdict`. Les jours restants se lisent donc
        dans ``${checked}[verdict][days_remaining]``.

        Échoue quand le certificat est périmé, bientôt périmé ou pas encore valide, avec l'échéance
        et le seuil, et quand l'identité n'a pas de certificat.

        Exemple :
        | ${checked}=    `Strust Certificate Should Be Valid`    SSLS/DFAULT    warning_days=30    alias=tls12
        | Should Be Equal    ${checked}[verdict][verdict]    valid
        """
        certificate = self.get_strust_own_certificate(identity, alias=alias)
        verdict = self.certificate_expiry_should_be_valid(
            certificate["valid_to_raw"], certificate["valid_from_raw"], warning_days, now,
            subject="le certificat STRUST %s (%s)" % (certificate["identity"],
                                                       certificate["subject"]))
        return {"certificate": certificate, "verdict": verdict}

    def read_icm_services(self, alias: str = "default") -> dict[str, Any]:
        """Donne les ports que le serveur SAP ouvre pour HTTP, HTTPS et SMTP, avec leur état.

        L'ICM est le composant d'un système ABAP qui reçoit ces requêtes ; la transaction ``SMICM``
        affiche la même liste. Pour vérifier un seul port, prendre `Icm Service Should Be Active`.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire : ``status_code``, l'état de l'ICM tel que SAP le code, et
        ``services``, une liste de dictionnaires :
        - ``protocol`` : ``HTTP``, ``HTTPS``, ``SMTP``, ou ``unmapped`` pour un autre, dont
          ``protocol_code`` donne le numéro ;
        - ``port`` : le port, en texte (``0`` quand le service n'en a pas) ;
        - ``active`` : ``True`` ou ``False`` ;
        - ``host``, ``keep_alive``, ``processing_timeout`` et ``external_bind``.

        Le port est celui que SAP connaît. Quand un conteneur ou un relais le publie sous un autre
        numéro, ce numéro n'apparaît pas ici.

        Exemple :
        | ${icm}=    `Read Icm Services`    alias=tls12
        | ${https}=    Evaluate    [s for s in $icm['services'] if s['protocol'] == 'HTTPS']
        | Should Be Equal    ${https}[0][port]    50001
        """
        return tls.normalize_icm_services(self.call_rfc("ICM_GET_INFO", alias=alias))

    def icm_service_should_be_active(self, protocol: str, port: Optional[str] = None,
                                     alias: str = "default") -> dict[str, Any]:
        """Vérifie que le serveur SAP écoute en HTTP, HTTPS ou SMTP, sur un port donné au besoin.

        La réponse vient de l'ICM, le composant d'un système ABAP qui reçoit ces requêtes. Pour voir
        toute la liste, prendre `Read Icm Services`.

        Arguments :
        - ``protocol`` : ``HTTP``, ``HTTPS`` ou ``SMTP``.
        - ``port`` : le port attendu, ``50001`` par exemple. Sans lui, n'importe quel port convient.
          Donner celui que SAP connaît, même si un conteneur ou un relais le publie sous un autre
          numéro.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend le service trouvé, un dictionnaire comme ceux de `Read Icm Services`. Quand plusieurs
        conviennent, c'est le premier qui est actif.

        Échoue dans deux cas, que le message distingue : le service est déclaré mais éteint, ou il
        n'est pas déclaré du tout. Les services du système y sont listés avec leur état. Un service
        actif prouve que SAP écoute ; un pare-feu peut encore bloquer le port.

        Exemple :
        | ${service}=    `Icm Service Should Be Active`    HTTPS    port=50001    alias=tls12
        | Should Be True    ${service}[active]
        | Run Keyword And Expect Error    STARTS: Service ICM HTTP sur le port 8101 déclaré mais INACTIF    `Icm Service Should Be Active`    HTTP    port=8101    alias=tls12
        """
        services = self.read_icm_services(alias=alias)["services"]
        verdict = tls.icm_service_verdict(services, protocol, port)
        if verdict["verdict"] != "active":
            raise AssertionError(tls.describe_icm_service_failure(verdict, services))
        return next(s for s in verdict["matches"] if s.get("active"))

    def get_served_tls_certificate(self, host: str, port: Any, server_name: Optional[str] = None,
                                   timeout: str = "10s") -> dict[str, Any]:
        """Se connecte à un port HTTPS et rend l'empreinte du certificat que le serveur présente.

        Comparée à celle de `Get Strust Own Certificate`, l'empreinte dit si le serveur utilise bien
        le certificat rangé dans STRUST. Aucune session n'est nécessaire, et aucun identifiant n'est
        envoyé.

        Arguments :
        - ``host`` : le nom du serveur seul, ``my-sap-host``, sans ``https://``.
        - ``port`` : le port HTTPS, tel qu'on le joint depuis le poste du test.
        - ``server_name`` : le nom à demander, quand un même port sert plusieurs certificats. Sans
          lui, ``host``.
        - ``timeout`` : combien de temps attendre au plus, 10 secondes par défaut.

        Rend un dictionnaire : ``der_sha256`` (l'empreinte), ``der_length``, ``tls_version`` et
        ``cipher`` (la version et la suite de chiffrement employées), ``host`` et ``port``.

        Le certificat est lu sans être jugé : un certificat périmé ou auto-signé passe. Pour
        l'échéance, prendre `Strust Certificate Should Be Valid`.

        Échoue en donnant la cause : rien n'écoute sur ce port, délai dépassé, port qui ne parle pas
        TLS ou refuse l'échange, serveur introuvable.

        Exemple :
        | ${served}=    `Get Served Tls Certificate`    localhost    50001
        | ${cert}=    `Get Strust Own Certificate`    SSLS/DFAULT    alias=a4h
        | Should Be Equal    ${served}[der_sha256]    ${cert}[der_sha256]
        """
        number = int(str(port).strip())
        seconds = timestr_to_secs(timeout)
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        where = "%s:%d" % (host, number)
        try:
            with socket.create_connection((host, number), timeout=seconds) as raw:
                with context.wrap_socket(raw, server_hostname=server_name or host) as wrapped:
                    der = wrapped.getpeercert(binary_form=True) or b""
                    version = wrapped.version()
                    cipher = (wrapped.cipher() or ("",))[0]
        except ConnectionRefusedError as exc:
            raise AssertionError("Connexion TLS refusée par %s : rien n'écoute sur ce port." % where) from exc
        except (socket.timeout, TimeoutError) as exc:
            raise AssertionError("Poignée de main TLS avec %s : délai de %s dépassé." % (where, timeout)) from exc
        except ssl.SSLError as exc:
            raise AssertionError("%s ne parle pas TLS (ou refuse la poignée de main) : %s" % (where, exc)) from exc
        except OSError as exc:
            raise AssertionError("Connexion TLS impossible vers %s : %s" % (where, exc)) from exc
        if not der:
            raise AssertionError("%s n'a présenté aucun certificat pendant la poignée de main." % where)
        return {"host": host, "port": number, "der_sha256": tls.certificate_fingerprint(der),
                "der_length": len(der), "tls_version": version, "cipher": cipher}


def _asn1(value: Any) -> Any:
    """Une date ISO (``2038-01-01T00:00:01+00:00``) ramenée au temps ASN.1 ;
    le temps ASN.1 et le vide passent tels quels."""
    text = "" if value is None else str(value).strip()
    if ("-" in text and "T" in text) or (len(text) == 10 and text.count("-") == 2):
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
        moment = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone.utc).strftime("%Y%m%d%H%M%SZ")
    return value
