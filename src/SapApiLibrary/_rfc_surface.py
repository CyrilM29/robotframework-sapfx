"""Mixin des lectures de *surface d'attaque* par le canal RFC.

Voisin de `_rfc_security.py` plutôt qu'ajouté dedans (convention #13). Ce que
ces keywords ajoutent : `_rfc_security.py` lit la CONFIGURATION de sécurité
(paramètres de profil, comptes livrés, destinations) ; ici on lit ce qui est
réellement ATTEIGNABLE, et les deux ne coïncident pas.

Trois pièges d'appel mesurés le 2026-09-14 sur ABAP Platform 2023 (release
758) sont encodés ici, et tous trois produisent un résultat plausible plutôt
qu'une erreur visible :

1. ``RSAU_READ_LOG`` rend zéro entrée *sans lever quoi que ce soit* quand on
   ne lui donne pas de vecteur d'événements, même avec son intervalle bien
   formé (source lue le 2026-11-17 sur 754 et 758) : le journal se lit donc
   par ``RSAU_API_GET_LOG_DATA``, qui annonce lui-même le nombre d'entrées
   trouvées. Les deux structures d'intervalle portent ``DAT_FROM`` /
   ``DAT_TO``, pas ``DATE_FROM`` : l'orthographe plausible sort en
   ``RFC_INVALID_PARAMETER`` côté client, donc sans jamais atteindre le
   système.
2. Les services web se lisent dans DEUX tables : ``ICFSERVLOC`` porte le
   drapeau d'activation, ``ICFSERVICE`` porte le nom. Lire la seconde seule
   donne 3410 noeuds dont on ignore lesquels répondent.
3. ``RFCTRUST`` n'a pas de champ ``RFCSYSID`` (ses clés sont ``RFCTRUSTID``,
   ``TLICENSE_NR``, ``RFCTRUSTSY``, ``LLICENSE_NR``). Le demander sort en
   ``TABLE_WITHOUT_DATA``, code qui accuse la TABLE d'être vide : une campagne
   conclurait « aucune relation de confiance » sans avoir rien lu, ce qui est
   d'autant plus traître que la réponse se trouve être la bonne.

Logique pure (classification, verdicts, résumés) dans
``sapfx_common.security_surface``.
"""
from __future__ import annotations

import datetime
from typing import Any, Mapping, Optional

from robot.api import logger

from sapfx_common.robot_args import NameListInput, OptionalNameListInput
from sapfx_common import rfc_reads, robot_args, security_baseline, security_surface, user_provisioning
from sapfx_common.rfc_tables import abap_quote

from ._rfc_security import RfcSecurityKeywords


#: Les motifs de nom qui désignent un service web notoirement sensible. Une
#: aide au rapport, jamais un critère d'échec : ce qui est sensible dépend du
#: site, et le keyword rend l'inventaire complet à côté.
SENSITIVE_ICF_PATTERNS = ("webgui", "its", "soap", "bsp", "nwbc", "public",
                          "ui2", "gui", "wsnavigator", "sldcheck", "ping")

#: La fenêtre de lecture du journal d'audit, par défaut. Large à dessein : une
#: fenêtre courte rendrait zéro entrée sur un système peu sollicité, et ce zéro
#: serait lu comme une absence de couverture alors qu'il ne dirait rien.
DEFAULT_AUDIT_WINDOW_DAYS = 365


def _judged_day(today: Optional[str]) -> str:
    """Le jour ``AAAAMMJJ`` demandé, sinon celui du POSTE : le serveur peut
    vivre à une autre date, que l'appelant lit et donne."""
    return rfc_reads.normalize_date(today or datetime.date.today(), "today")


class RfcSurfaceKeywords(RfcSecurityKeywords):
    """Mixin de :class:`SapApiLibrary` : la surface d'attaque par RFC."""

    # ------------------------------------------------------------------ #
    # Comptes : utilisable n'est pas la même chose que non verrouillé
    # ------------------------------------------------------------------ #
    def read_account_usability(self, alias: str = "default",
                               client: Optional[str] = None,
                               today: Optional[str] = None) -> dict[str, Any]:
        """Dit quels comptes du mandant peuvent se connecter, et pourquoi les autres ne le peuvent pas.

        Un compte sert s'il n'est pas verrouillé et si la date du jour tombe dans sa période de
        validité. Un compte non verrouillé mais échu ne laisse donc entrer personne. Le keyword lit
        tous les comptes du mandant de la connexion, sans rien modifier. Pour les seuls comptes
        livrés par SAP, prendre `Read Standard Users Status`.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``client`` : un numéro de mandant à recopier dans le résultat. Il ne change pas le mandant
          lu, qui reste celui de la connexion.
        - ``today`` : la date à laquelle juger la validité, au format ``AAAAMMJJ``. Sans elle, le
          jour du poste qui joue le test, pas celui du serveur SAP.

        Rend un dictionnaire :
        - ``total`` : le nombre de comptes ;
        - ``usable`` et ``unusable`` : les noms, dans deux listes ;
        - ``by_status`` : les noms par statut, ``active``, ``locked``, ``expired``,
          ``not_yet_valid`` ou ``unknown`` (date illisible) ;
        - ``accounts`` : une fiche par compte, avec son statut et toutes les raisons (``reasons``) ;
        - ``client``, ``as_of`` (la date retenue) et ``hash_versions`` (le nombre de comptes par
          format de stockage du mot de passe).

        Un compte à la fois verrouillé et échu est rangé sous ``locked`` ; ses deux raisons restent
        dans sa fiche.

        Un serveur de test vit parfois des semaines derrière le poste : un compte encore valable
        pour lui est alors dit échu. Donner dans ce cas à ``today`` la ``date`` que rend `Get Abap
        System Time`.

        Exemple :
        | ${accounts}=    `Read Account Usability`    alias=a4h
        | Should Contain    ${accounts}[usable]    DEVELOPER
        """
        rows = self.read_rfc_table(
            "USR02", ["BNAME", "UFLAG", "CLASS", "USTYP", "GLTGV", "GLTGB",
                      "TRDAT", "CODVN"], alias=alias)
        today = _judged_day(today)
        comptes = []
        for row in rows:
            lock = security_baseline.classify_user_lock(row.get("UFLAG"))
            comptes.append({
                "user": str(row.get("BNAME", "")).strip(),
                "locked": lock["locked"],
                "lock_reasons": lock["reasons"],
                "valid_from": str(row.get("GLTGV", "")).strip(),
                "valid_to": str(row.get("GLTGB", "")).strip(),
                "user_group": str(row.get("CLASS", "")).strip(),
                "user_type": str(row.get("USTYP", "")).strip(),
                "hash_version": str(row.get("CODVN", "")).strip(),
                "last_logon": str(row.get("TRDAT", "")).strip(),
            })
        resume = security_surface.summarize_accounts(comptes, today)
        resume["client"] = client
        resume["as_of"] = today
        resume["hash_versions"] = dict(sorted(
            {v: len([c for c in comptes if c["hash_version"] == v])
             for v in {c["hash_version"] for c in comptes}}.items()))
        return resume

    # ------------------------------------------------------------------ #
    # Exposition web : déclaré n'est pas servi
    # ------------------------------------------------------------------ #
    def read_icf_exposure(self, alias: str = "default",
                          sensitive_patterns: OptionalNameListInput = None) -> dict[str, Any]:
        """Compte les adresses web que le système SAP déclare et celles qui sont actives, et signale
        les plus sensibles.

        SAP sert ses adresses web par l'ICF, un arbre de services que l'on voit dans la transaction
        SICF. Le keyword en dresse l'inventaire en lecture seule. Il décrit sans juger : c'est au
        test de dire ce qui est de trop. Pour une adresse précise, prendre `Get Icf Node
        Activation`.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``sensitive_patterns`` : les morceaux de nom à signaler, en liste ou séparés par des
          virgules. Sans eux : ``webgui``, ``soap``, ``ping``, ``public`` et quelques autres.

        Rend un dictionnaire :
        - ``declared``, ``active`` et ``active_without_ssl`` : des nombres de services ;
        - ``exposure_ratio`` : la part des services actifs, de 0 à 1 ;
        - ``with_stored_user`` : les services actifs qui portent un compte enregistré et s'exécutent
          donc sans demander à l'appelant qui il est ;
        - ``sensitive_active`` : les services actifs dont le nom contient un des morceaux ;
        - ``matched`` et ``unmatched`` : les services actifs dont la fiche descriptive a été
          trouvée, ou non ;
        - ``virtual_hosts`` : les hôtes virtuels, avec leur numéro et leur protocole.

        Vérifier que ``unmatched`` vaut 0 avant de conclure : sinon, les listes sont incomplètes. Un
        service actif placé sous un parent inactif est compté, alors que SAP ne le sert pas.

        Exemple :
        | ${exposure}=    `Read Icf Exposure`    alias=a4h
        | Should Be Equal As Integers    ${exposure}[unmatched]    0
        """
        actifs = self.read_rfc_table("ICFSERVLOC", ["ICF_NAME", "ICFPARGUID",
                                                    "ICFACTIVE", "ICFSRVGRP"],
                                     alias=alias)
        fiches_service = self.read_rfc_table(
            "ICFSERVICE", ["ICF_NAME", "ICFPARGUID", "ORIG_NAME", "ICFALTNME",
                           "ICF_USER", "ICF_MANDT", "SSLFLAG"], alias=alias)
        # Jointure sur la clé COMPLÈTE (noeud + parent) et non sur le seul
        # nom : un même nom est porté par plusieurs noeuds de l'arbre (324 sur
        # la cible, dont 18 aux propriétés différentes), donc indexer sur le
        # nom attribue les propriétés du premier à tous les autres. Mesuré le
        # 2026-09-14 : aucun noeud ACTIF n'est concerné sur cette cible, mais
        # la propriété qui diverge ailleurs est justement celle qui compte ici
        # (le compte de service), et elle dépend du parent.
        par_noeud: dict[tuple[str, str], Mapping[str, Any]] = {}
        for row in fiches_service:
            cle_complete = (str(row.get("ICF_NAME", "")).strip(),
                            str(row.get("ICFPARGUID", "")).strip())
            par_noeud.setdefault(cle_complete, row)

        noeuds = []
        for row in actifs:
            cle = (str(row.get("ICF_NAME", "")).strip(),
                   str(row.get("ICFPARGUID", "")).strip())
            trouvee = par_noeud.get(cle)
            fiche: Mapping[str, Any] = trouvee if trouvee is not None else {}
            nom = cle[0]
            if trouvee is not None:
                nom = (str(fiche.get("ORIG_NAME", "")).strip()
                       or str(fiche.get("ICFALTNME", "")).strip() or cle[0])
            noeuds.append({
                "name": nom,
                "active": str(row.get("ICFACTIVE", "")).strip().upper() == "X",
                "ssl": str(fiche.get("SSLFLAG", "")).strip().upper() == "X",
                "stored_user": str(fiche.get("ICF_USER", "")).strip(),
                "client": str(fiche.get("ICF_MANDT", "")).strip(),
                # Le témoin d'appariement : un noeud dont la fiche descriptive
                # manque reste COMPTÉ (le perdre sous-estimerait la surface,
                # mauvais sens de l'erreur) mais il est distingué, sans quoi
                # une jointure cassée rendrait un résumé de système sain.
                "named": trouvee is not None,
            })

        motifs = robot_args.as_name_list(sensitive_patterns, "sensitive_patterns") \
            or SENSITIVE_ICF_PATTERNS
        resume = security_surface.summarize_icf_exposure(noeuds, motifs)
        hotes = self.read_rfc_table("ICFVIRHOST",
                                    ["ICF_NAME", "HOSTNUMBER", "PROTOCOL"],
                                    alias=alias)
        resume["virtual_hosts"] = [
            {"host": str(h.get("ICF_NAME", "")).strip(),
             "number": str(h.get("HOSTNUMBER", "")).strip(),
             "protocol": str(h.get("PROTOCOL", "")).strip()} for h in hotes]
        return resume

    # ------------------------------------------------------------------ #
    # Commandes du système d'exploitation
    # ------------------------------------------------------------------ #
    def read_external_commands(self, alias: str = "default") -> dict[str, Any]:
        """Fait l'inventaire des commandes du système d'exploitation que SAP a le droit de lancer.

        Un administrateur déclare ces commandes dans SAP (transaction SM69), et les autorisations
        disent qui peut les lancer. Une commande figée fait toujours la même chose. Une commande qui
        accepte des arguments supplémentaires exécute en partie ce que l'appelant a écrit : c'est
        elle qu'un audit regarde d'abord. Le keyword lit la liste, il ne lance rien.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire :
        - ``total`` : le nombre de commandes ;
        - ``accepting_additional`` et ``fixed`` : combien acceptent des arguments supplémentaires,
          combien sont figées ;
        - ``customer_defined`` : les noms des commandes ajoutées par l'entreprise, qui commencent
          par ``Z``, ``Y`` ou ``/`` ;
        - ``customer_defined_accepting_additional`` : parmi elles, celles qui acceptent des
          arguments supplémentaires ;
        - ``by_os`` : le nombre de commandes par système d'exploitation.

        Exemple :
        | ${commands}=    `Read External Commands`    alias=a4h
        | Should Be Empty    ${commands}[customer_defined]
        """
        result = self.call_rfc("SXPG_COMMAND_LIST_GET", alias=alias)
        commandes = result.get("COMMAND_LIST") or []
        return security_surface.summarize_external_commands(commandes)

    # ------------------------------------------------------------------ #
    # Journal d'audit : la configuration CROISÉE avec le contenu
    # ------------------------------------------------------------------ #
    def read_audit_log_coverage(self, alias: str = "default",
                                window_days: int = DEFAULT_AUDIT_WINDOW_DAYS,
                                today: Optional[str] = None) -> dict[str, Any]:
        """Dit si le journal d'audit de sécurité enregistre vraiment quelque chose, en lisant son
        contenu.

        Le journal d'audit de SAP garde la trace des connexions et des gestes sensibles. `Get Audit
        Configuration` dit ce qui est réglé ; ce keyword y ajoute ce qui est écrit, et confronte les
        deux. Lecture seule.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``window_days`` : le nombre de jours à lire, 365 par défaut. Trop court, il ne trouve rien
          sur un système peu utilisé.
        - ``today`` : le dernier jour à lire, au format ``AAAAMMJJ``. Sans lui, le jour du poste qui
          joue le test, pas celui du serveur SAP.

        Rend un dictionnaire dont ``verdict`` est la conclusion :
        - ``filtering_and_recording`` : le journal filtre et enregistre ;
        - ``filtering_but_silent`` : des filtres sont actifs, rien n'est écrit ;
        - ``armed_without_filter_and_silent`` : allumé, mais sans filtre et sans entrée ;
        - ``entries_without_filter`` et ``entries_while_disabled`` : des entrées que la
          configuration n'explique pas ;
        - ``disabled_and_silent`` : éteint et vide ;
        - ``not_measured`` : le journal n'a pas pu être lu.

        Le verdict porte sur ``entries``, les entrées dues à un utilisateur ; ``system_entries``
        compte à part les démarrages et arrêts du serveur. ``note`` explique le verdict en une
        phrase, ``configuration`` porte le réglage complet.

        Quand le serveur est en retard sur le poste, une fenêtre courte tombe en entier dans son
        futur et le journal paraît vide, sans avertissement. Donner alors à ``today`` la ``date``
        que rend `Get Abap System Time`.

        Une lecture refusée ne fait pas échouer le keyword : sa cause est dans ``read_error``, vide
        quand le journal a été lu, et dans un avertissement du rapport. Traiter ``not_measured``
        comme un échec, et vérifier d'abord les droits du compte sur le journal.

        Exemple :
        | ${coverage}=    `Read Audit Log Coverage`    alias=a4h    window_days=365    today=20261112
        | Should Be Equal    ${coverage}[verdict]    armed_without_filter_and_silent
        """
        configuration = self.get_audit_configuration(alias=alias)
        try:
            days = int(str(window_days).strip())
        except (TypeError, ValueError):
            raise ValueError(
                f"`window_days` doit être un entier de jours, reçu "
                f"{window_days!r}. Via la frontière MCP tout arrive en chaîne, "
                f"d'où la conversion explicite.") from None

        end = datetime.datetime.strptime(_judged_day(today), "%Y%m%d").date()
        start = end - datetime.timedelta(days=days)
        out: Mapping[str, Any] = {}
        try:
            out = self.call_rfc(
                "RSAU_API_GET_LOG_DATA", alias=alias,
                IS_INTERVAL={"DAT_FROM": start.strftime("%Y%m%d"),
                             "TIM_FROM": "000000",
                             "DAT_TO": end.strftime("%Y%m%d"),
                             "TIM_TO": "235959"})
            # Une réponse vide ou de forme inattendue donnerait zéro entrée et
            # « lecture réussie », exactement le verdict de silence recherché.
            problem = security_surface.audit_read_problem(out)
        except Exception as err:  # noqa: BLE001 - un refus n'est pas un journal vide
            problem = str(err) or type(err).__name__
        counts = None if problem else security_surface.count_audit_log_entries(out["ET_LOG"])
        if problem:
            logger.warn("Le journal d'audit de sécurité n'a pas pu être lu : %s" % problem)

        verdict = security_surface.corroborate_audit_coverage(
            configuration, counts["user"] if counts else None,
            files_seen=None if problem else len(out.get("ET_FSTAT") or []),
            window_days=days, read_succeeded=not problem)
        verdict["read_error"] = problem
        verdict["entries_total"] = counts["total"] if counts else None
        verdict["system_entries"] = counts["system"] if counts else None
        verdict["reported"] = security_surface.reported_audit_count(out.get("ET_RETURN"))[0]
        verdict["configuration"] = configuration
        return verdict

    # ------------------------------------------------------------------ #
    # Relations de confiance RFC
    # ------------------------------------------------------------------ #
    def read_rfc_trust_surface(self, alias: str = "default") -> dict[str, Any]:
        """Relève les relations de confiance RFC du système et sa liste de rappels autorisés.

        Une relation de confiance fait qu'un système SAP accepte les utilisateurs d'un autre sans
        redemander de mot de passe : qui entre dans le second peut entrer dans le premier. La liste
        des rappels dit quelles fonctions un système appelé peut lancer en retour. Lecture seule.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire :
        - ``trusted_systems`` et ``trusted_ids`` : le nombre et les noms des systèmes lus dans la
          table ``RFCTRUST`` ;
        - ``trusting_systems`` et ``trusting_ids`` : la même chose pour la table ``RFCSYSACL`` ;
        - ``callback_allowlist_entries`` et ``callback_destinations`` : le nombre de rappels
          autorisés et les destinations concernées ;
        - ``any_trust_configured`` : vrai dès qu'une des deux premières tables porte une ligne. Les
          rappels n'y comptent pas.

        Un inventaire vide est un résultat : la lecture a eu lieu et n'a rien trouvé. Une lecture
        refusée, elle, fait échouer le keyword. Pour savoir qui fait confiance à qui, ouvrir les
        transactions SMT1 et SMT2.

        Exemple :
        | ${trust}=    `Read Rfc Trust Surface`    alias=a4h
        | Should Not Be True    ${trust}[any_trust_configured]
        """
        entrants = self.read_rfc_table(
            "RFCTRUST", ["RFCTRUSTSY", "RFCTRUSTID", "RFCDEST"], alias=alias)
        sortants = self.read_rfc_table(
            "RFCSYSACL", ["RFCSYSID", "RFCTRUSTSY", "RFCDEST"], alias=alias)
        rappels = self.read_rfc_table(
            "RFCCBWHITELIST", ["DESTINATION", "CALLED_FM", "CALLED_BACK_FM"],
            alias=alias)
        return security_surface.summarize_trust_surface(
            [{"system": r.get("RFCTRUSTSY")} for r in entrants],
            [{"system": r.get("RFCSYSID")} for r in sortants],
            [{"destination": r.get("DESTINATION")} for r in rappels])

    # ------------------------------------------------------------------ #
    # Autorisations : les porteurs d'objets critiques
    # ------------------------------------------------------------------ #
    def count_authorization_object_usage(self, objects: NameListInput,
                                         alias: str = "default"
                                         ) -> dict[str, int]:
        """Compte combien de lignes de rôles portent un objet d'autorisation.

        Un objet d'autorisation est l'unité d'un droit SAP : ``S_TCODE`` contrôle le lancement des
        transactions, ``S_RFC`` les appels à distance. Le nombre rendu dit si un objet sensible est
        présent dans beaucoup de rôles ou dans aucun. Il ne dit pas qui détient le droit : un rôle
        peut n'être attribué à personne. Pour cela, prendre `Check User Authorization` ou `Read Role
        Assignments`.

        Arguments :
        - ``objects`` : les objets à compter, en liste ou séparés par des virgules :
          ``S_TCODE,S_RFC``.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire : le nom de chaque objet, en majuscules et dans l'ordre demandé, et son
        nombre de lignes. 0 veut dire qu'aucun rôle ne porte l'objet. Les lignes supprimées d'un
        rôle ne comptent pas.

        Échoue si aucun objet n'est donné, ou si ce système ne connaît pas l'un d'eux : le message
        nomme les inconnus. Vérifier leur orthographe dans la transaction SU21.

        Exemple :
        | ${usage}=    `Count Authorization Object Usage`    S_TCODE,S_RFC    alias=a4h
        | Should Be True    ${usage}[S_TCODE] > 0
        """
        noms = user_provisioning.normalize_names(objects, "objects")
        if not noms:
            raise ValueError(
                "Count Authorization Object Usage : aucun objet demandé.")
        comptes: dict[str, int] = {}
        for nom in noms:
            rows = self.read_rfc_table("AGR_1251", ["AGR_NAME", "DELETED"], alias=alias,
                                       options="OBJECT = %s" % abap_quote(nom))
            comptes[nom] = len([r for r in rows if not str(r.get("DELETED", "")).strip()])
        # zéro ligne ne distingue pas l'objet que personne n'utilise du nom mal écrit
        inconnus = [nom for nom, compte in comptes.items()
                    if not compte and self._authorization_object_fields(nom, alias) is None]
        if inconnus:
            raise AssertionError(
                "Objet(s) d'autorisation inconnu(s) de ce système : %s. Vérifier leur "
                "orthographe dans la transaction SU21." % ", ".join(inconnus))
        return comptes

    def read_role_assignments(self, alias: str = "default") -> dict[str, Any]:
        """Liste quels utilisateurs portent quels rôles dans le mandant de la connexion, avec les
        dates.

        Un rôle est un ensemble de droits que l'on attribue à des utilisateurs. Le keyword lit
        toutes les attributions, y compris celles qui sont échues ou pas encore commencées :
        comparer ``from`` et ``to`` à la date du jour pour ne garder que les valides. Pour un seul
        utilisateur, `Get User Logon State` fait ce tri.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire :
        - ``total`` : le nombre d'attributions ;
        - ``assignments`` : une fiche par attribution, avec ``role``, ``user``, ``from`` et ``to``,
          les dates au format ``AAAAMMJJ`` ;
        - ``without_end_date`` : les attributions sans date de fin, écrites ``UTILISATEUR:ROLE`` ;
        - ``by_user`` : la liste des rôles de chaque utilisateur.

        Une attribution sans date de fin reste en place après la raison qui l'a justifiée : c'est la
        première liste à relire quand on contrôle les droits d'un système.

        Exemple :
        | ${assignments}=    `Read Role Assignments`    alias=a4h
        | Should Be True    ${assignments}[total] > 0
        """
        rows = self.read_rfc_table(
            "AGR_USERS", ["AGR_NAME", "UNAME", "FROM_DAT", "TO_DAT"],
            alias=alias)
        attributions = [
            {"role": str(r.get("AGR_NAME", "")).strip(),
             "user": str(r.get("UNAME", "")).strip(),
             "from": str(r.get("FROM_DAT", "")).strip(),
             "to": str(r.get("TO_DAT", "")).strip()} for r in rows]
        par_user: dict[str, list[str]] = {}
        for a in attributions:
            par_user.setdefault(a["user"], []).append(a["role"])
        return {
            "total": len(attributions),
            "assignments": sorted(attributions,
                                  key=lambda a: (a["user"], a["role"])),
            "without_end_date": sorted(
                f"{a['user']}:{a['role']}" for a in attributions
                if a["to"] in ("99991231", "", "00000000")),
            "by_user": {u: sorted(r) for u, r in sorted(par_user.items())},
        }

    def read_forbidden_password_count(self, alias: str = "default") -> int:
        """Compte les mots de passe que l'administrateur a interdits dans SAP.

        SAP refuse à un utilisateur de choisir un mot de passe présent dans une liste tenue par
        l'administrateur, la table ``USR40``. Le keyword compte les lignes de cette table et ne
        montre pas leur contenu. Les autres règles, comme la longueur minimale, sont des paramètres
        du serveur : les lire par `Read Profile Parameters`.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un nombre entier. 0 veut dire que la liste est vide : aucun mot de passe n'est refusé
        par cette voie.

        Exemple :
        | ${count}=    `Read Forbidden Password Count`    alias=a4h
        | Should Be Equal As Integers    ${count}    0
        """
        # la table USR40 n'a pas de colonne d'utilisateur, d'où la projection de BCODE ; demander
        # une colonne absente sort en TABLE_WITHOUT_DATA, que l'on lirait « liste vide » sans avoir
        # rien lu.
        return len(self.read_rfc_table("USR40", ["BCODE"], alias=alias))
