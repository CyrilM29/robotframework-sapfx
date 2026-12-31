"""Mixin des utilisateurs de TEST du canal RFC : `Ensure Test User`,
`Delete Test User`, `Get User Logon State`, `Check User Authorization`,
`User Should Be Authorized` et `User Should Not Be Authorized`. Les rôles
(`Ensure Test Role`, `Delete Test Role`) vivent dans ``_rfc_roles.py``, dont
ce mixin hérite (découpés le 2026-10-08, convention #13).

Né du scénario 10 (2026-10-07, ABAP Platform 2023) : un test de refus
d'autorisation exige un utilisateur RESTREINT, que les images trial ne livrent
pas (tous leurs comptes portent ``SAP_ALL`` ou sont expirés). L'utilisateur se
crée par ``BAPI_USER_CREATE1`` avec un
mot de passe initial aléatoire, que l'utilisateur change lui-même
(``SUSR_USER_CHANGE_PASSWORD_RFC``) : la seule voie vers un mot de passe
PRODUCTIF sans SNC, ``BAPI_USER_CHANGE`` refusant son drapeau par un simple
avertissement (sans quoi la première connexion exige un changement, un écran
que le test ne veut pas). Aucun geste d'écriture dans le mandant ``000``.
Les objets sont faits pour RESTER : ils se créent une fois, se marquent par
leur description, et les runs suivants les retrouvent.

Le contrôle d'autorisation passe par ``AUTHORITY_CHECK``, qui accepte un
utilisateur en paramètre : le second canal, indépendant de l'écran, qui dit
si un utilisateur DÉTIENT un droit. Il répond par une exception dans tous les
cas, et « autorisé » quand on ne lui donne aucun champ (mesuré) : d'où un
champ exigé. Logique pure dans ``sapfx_common.user_provisioning``.

Typed.
"""
from __future__ import annotations

import time
from typing import Any

from robot.api import logger

from sapfx_common.robot_args import NameListInput, OptionalNameListInput
from sapfx_common import security_baseline, user_provisioning
from sapfx_common.abap_system_time import system_time
from sapfx_common.secrets import reveal_secret

from ._rfc_idoc_profiles import abap_key
from ._rfc_roles import RfcRoleKeywords


class RfcUserKeywords(RfcRoleKeywords):
    """Mixin de :class:`SapApiLibrary` : utilisateurs de test."""

    def ensure_test_user(self, user: str, password: Any, allowed_prefixes: NameListInput,
                         roles: OptionalNameListInput = None, description: str = "",
                         alias: str = "default") -> dict[str, Any]:
        """Crée un utilisateur SAP réservé aux tests, ou remet en état celui qui existe déjà.

        À poser au début d'une suite qui a besoin d'un compte aux droits connus. Le keyword écrit
        dans SAP : il crée le compte, le déverrouille, remplace ses rôles, et le supprime pour le
        recréer quand son mot de passe ne va plus. `Delete Test User` revient en arrière, avec la
        même description.

        Arguments :
        - ``user`` : le nom de l'utilisateur, 12 caractères au plus.
        - ``password`` : le mot de passe voulu, un ``Secret`` de préférence. Il doit respecter les
          règles du système ; l'utilisateur n'aura pas à le changer à sa première connexion.
        - ``allowed_prefixes`` : les débuts de nom autorisés, par exemple ``SAPFX_``. Tout autre nom
          est refusé.
        - ``roles`` : les rôles du compte, qui remplacent les siens ; sans cet argument, il n'en
          garde aucun. Un rôle livré par SAP est refusé.
        - ``description`` : la marque du compte de test, obligatoire, 80 caractères au plus.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Un compte existant n'est touché que si sa description est exactement celle donnée. Les
        comptes livrés, ``SAP*`` ou ``DDIC`` par exemple, sont toujours refusés, de même que le
        mandant 000.

        Rend un dictionnaire : ``state`` (``created``, ``present`` ou ``recreated``, avec alors
        ``reason``), ``user``, ``roles``, ``direct_profiles``, et ce qui a été trouvé en arrivant,
        ``was_locked`` et ``failed_logons_before``.

        Échoue si le compte ne porte pas exactement les rôles demandés, en nommant l'écart ; les
        rôles simples d'un rôle composite demandé sont admis, et rendus dans ``roles``. Échoue si un
        profil, c'est-à-dire un paquet de droits, lui a été donné sans passer par un rôle : le
        retirer dans la transaction SU01. Échoue aussi si SAP refuse le mot de passe, et supprime
        alors le compte qu'il vient de créer : choisir un autre mot de passe et relancer.

        Exemple :
        | ${user}=    `Ensure Test User`    SAPFX_EPM_RO    ${TEST_USER_PASSWORD}
        | ...    allowed_prefixes=SAPFX_    roles=ZSAPFX_EPM_DISPLAY
        | ...    description=SAPFX test user: EPM display only    alias=abap2023
        """
        # le mot de passe d'un compte existant est vérifié et jamais reposé, parce que SAP refuse
        # les derniers mots de passe (00/E/193) et qu'une remise à zéro laisserait un mot de passe
        # temporaire inconnu. Une vérification ratée augmente le compteur d'échecs, d'où le contrôle
        # de la description avant elle.
        # le mot de passe devient définitif parce que l'utilisateur le change lui-même
        # (SUSR_USER_CHANGE_PASSWORD_RFC) ; le drapeau productif de BAPI_USER_CHANGE est refusé sans
        # SNC par un simple avertissement (SUID01/041).
        name = user_provisioning.require_test_user(user, allowed_prefixes)
        description = user_provisioning.require_marker(name, description)
        wanted_roles = user_provisioning.require_assignable_roles(roles)
        self._require_writable_client(alias)
        before = self.get_user_logon_state(name, alias=alias)
        clear = reveal_secret(password)
        if not str(clear or ""):
            raise ValueError("Le mot de passe de l'utilisateur de test %s est vide." % name)
        result: dict[str, Any] = {"user": name, "was_locked": before["locked"],
                                  "failed_logons_before": before["failed_logons"]}
        if before["exists"]:
            self._require_test_marker(name, description, alias)
        result.update(self._ensure_account(name, clear, description, before, alias))
        after = self._assign_exact_roles(name, wanted_roles, alias)
        return {**result, "roles": after["roles"], "direct_profiles": after["direct_profiles"]}

    def _ensure_account(self, name: str, password: str, description: str,
                        before: dict[str, Any], alias: str, user_type: str = "A"
                        ) -> dict[str, Any]:
        """Déverrouille le compte trouvé (``before``) et vérifie son mot de
        passe, le recrée si ce mot de passe ne vaut plus, ou crée le compte
        absent. Le marquage d'un compte existant est contrôlé par l'appelant."""
        if not before["exists"]:
            self._create_user(name, password, description, alias, user_type)
            return {"state": "created"}
        if before["locked"]:
            self.call_bapi("BAPI_USER_UNLOCK", alias=alias, USERNAME=name)
            self.commit_bapi_transaction(alias)
        check = self._check_password(name, password, alias)
        if check == "valid":
            return {"state": "present"}
        self.call_bapi("BAPI_USER_DELETE", alias=alias, USERNAME=name)
        self.commit_bapi_transaction(alias)
        self._create_user(name, password, description, alias, user_type)
        return {"state": "recreated", "reason": check}

    def _assign_exact_roles(self, name: str, wanted_roles: list[str], alias: str
                            ) -> dict[str, Any]:
        """Donne au compte les rôles demandés à la place des siens, et rend son
        état relu ; échoue si les rôles obtenus diffèrent ou si un profil lui a
        été attribué en direct."""
        self.call_bapi(
            "BAPI_USER_ACTGROUPS_ASSIGN", alias=alias, USERNAME=name,
            ACTIVITYGROUPS=[{"AGR_NAME": role} for role in wanted_roles])
        self.commit_bapi_transaction(alias)
        # SAP date l'attribution de SON jour : un serveur déjà au lendemain du poste
        # donnerait un rôle que le poste dirait pas encore valable.
        after = self._logon_state(name, alias, self._server_day(alias))
        children: set[str] = set()
        if set(after["roles"]) - set(wanted_roles):
            # SAP attribue aussi les rôles simples d'un rôle composite demandé
            children = {str(r.get("CHILD_AGR", "")).strip()
                        for role in wanted_roles for r in self.read_rfc_table(
                            "AGR_AGRS", ["CHILD_AGR"], alias=alias, options="AGR_NAME = '%s'" % role)}
        user_provisioning.require_exact_roles(name, after["roles"], wanted_roles, children)
        if after["direct_profiles"]:
            raise AssertionError(
                "L'utilisateur de test %s porte des profils attribués EN DIRECT (%s) : "
                "ses droits ne sont pas ceux de ses rôles. Les retirer dans SU01, ils "
                "ne sont pas retirés d'office." % (name, ", ".join(after["direct_profiles"])))
        return after

    def _server_day(self, alias: str) -> str:
        """Le jour du serveur, ``AAAAMMJJ`` ; celui du poste, en le disant, quand il
        ne se lit pas."""
        try:
            return system_time(self.call_rfc("MSS_GET_SY_DATE_TIME", alias=alias)).strftime("%Y%m%d")
        except Exception as err:  # noqa: BLE001 - l'attribution est faite, la relire reste utile
            logger.warn("Date du serveur non lue (%s) : les rôles sont relus à la date du poste." % err)
            return time.strftime("%Y%m%d")

    def _create_user(self, name: str, password: str, description: str,
                     alias: str, user_type: str = "A") -> None:
        """Crée l'utilisateur avec un mot de passe initial aléatoire, puis le
        fait changer par lui-même vers ``password`` : la seule voie vers un
        mot de passe productif sur une connexion sans SNC. Si le mot de passe
        n'est pas accepté, le compte créé ici est supprimé : personne n'en
        connaîtrait le mot de passe."""
        initial = user_provisioning.temporary_password()
        self.call_bapi(
            "BAPI_USER_CREATE1", alias=alias, USERNAME=name,
            LOGONDATA={"USTYP": user_type}, PASSWORD={"BAPIPWD": initial},
            ADDRESS={"FIRSTNAME": "SAPFX", "LASTNAME": name},
            DESCRIPTION={"TECHDESC": str(description)[:80]})
        self.commit_bapi_transaction(alias)
        try:
            answer = self.call_rfc(
                "SUSR_USER_CHANGE_PASSWORD_RFC", alias=alias, BNAME=name,
                PASSWORD=initial, NEW_PASSWORD=password, USE_BAPI_RETURN=1)
            user_provisioning.require_password_changed(name, answer.get("RETURN", {}))
            check = self._check_password(name, password, alias)
            if check != "valid":
                raise AssertionError("Le mot de passe de %s n'est pas utilisable (%s)." % (name, check))
        except Exception as err:
            outcome = ("Le compte que cet appel venait de créer a été supprimé : choisir un autre "
                       "mot de passe et relancer." if self._discard_created_user(name, alias) else
                       "Le compte que cet appel venait de créer est resté, avec un mot de passe que "
                       "personne ne connaît : le supprimer par `Delete Test User` ou dans SU01.")
            raise AssertionError("%s\n%s" % (err, outcome)) from err

    def _discard_created_user(self, name: str, alias: str) -> bool:
        """Supprime le compte que cet appel vient de créer ; faux s'il est encore
        là. Une erreur ici ne remplace pas celle qui a mené à la suppression."""
        try:
            self.call_bapi("BAPI_USER_DELETE", alias=alias, USERNAME=name)
            self.commit_bapi_transaction(alias)
            return not self.get_user_logon_state(name, alias=alias)["exists"]
        except Exception:  # noqa: BLE001 - l'appelant dit que le compte est resté
            return False

    def _require_test_marker(self, name: str, description: str, alias: str) -> None:
        """Refuse tout geste sur un compte dont la description technique n'est
        pas le marquage attendu."""
        detail = self.call_bapi("BAPI_USER_GET_DETAIL", alias=alias, USERNAME=name)
        found = str((detail.get("DESCRIPTION") or {}).get("TECHDESC", "")).strip()
        user_provisioning.require_same_marker(name, found, description)

    def _check_password(self, name: str, password: str, alias: str) -> str:
        """Le verdict de ``SUSR_LOGIN_CHECK_RFC`` (``valid``,
        ``wrong_password``, ``must_change``…), sans ouvrir de session."""
        try:
            self.call_rfc("SUSR_LOGIN_CHECK_RFC", alias=alias, BNAME=name,
                          PASSWORD=password)
        except Exception as err:
            key = abap_key(err)
            if key:
                return user_provisioning.login_check_verdict(key)
            raise
        return "valid"

    def delete_test_user(self, user: str, allowed_prefixes: NameListInput, description: str,
                         alias: str = "default") -> dict[str, Any]:
        """Supprime un utilisateur SAP réservé aux tests et vérifie qu'il a disparu.

        La suppression ne se défait pas ; `Ensure Test User` crée un nouveau compte du même nom. Les
        données que l'utilisateur a créées restent dans le système.

        Arguments :
        - ``user`` : le nom de l'utilisateur à supprimer.
        - ``allowed_prefixes`` : les débuts de nom autorisés, par exemple ``SAPFX_``. Tout autre nom
          est refusé.
        - ``description`` : la description donnée au compte par `Ensure Test User`, au mot près.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Trois protections évitent de supprimer le mauvais compte : le préfixe, la description, et le
        refus des comptes livrés par SAP comme ``SAP*`` ou ``DDIC``. Le mandant 000 est toujours
        refusé.

        Rend un dictionnaire : ``user``, et ``deleted``, vrai quand le compte vient d'être supprimé,
        faux quand il n'existait déjà plus. Le keyword se pose donc sans condition dans un teardown.

        Échoue si la description du compte est différente : ce n'est sans doute pas un compte de
        test, le regarder dans la transaction SU01.

        Exemple :
        | ${removed}=    `Delete Test User`    SAPFX_TMPDEL    allowed_prefixes=SAPFX_
        | ...    description=SAPFX test user: throwaway    alias=abap2023
        | Should Be True    ${removed}[deleted]
        """
        name = user_provisioning.require_test_user(user, allowed_prefixes)
        description = user_provisioning.require_marker(name, description)
        self._require_writable_client(alias)
        if not self.get_user_logon_state(name, alias=alias)["exists"]:
            return {"deleted": False, "user": name}
        self._require_test_marker(name, description, alias)
        self.call_bapi("BAPI_USER_DELETE", alias=alias, USERNAME=name)
        self.commit_bapi_transaction(alias)
        if self.get_user_logon_state(name, alias=alias)["exists"]:
            raise AssertionError(
                "BAPI_USER_DELETE a répondu sans erreur mais l'utilisateur %s "
                "est toujours dans USR02." % name)
        return {"deleted": True, "user": name}

    def get_user_logon_state(self, user: str, alias: str = "default") -> dict[str, Any]:
        """Dit si un utilisateur SAP existe, s'il est verrouillé et quels rôles il porte.

        À lire avant et après un test qui provoque des refus de connexion : à force d'échecs, SAP
        verrouille le compte, et le test suivant échoue pour cette seule raison. Le keyword ne
        modifie rien.

        Arguments :
        - ``user`` : le nom de l'utilisateur SAP.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire :
        - ``exists`` : faux si l'utilisateur est inconnu ; le keyword n'échoue pas pour autant ;
        - ``locked`` et ``lock_reasons`` : le verrouillage et sa cause, un administrateur
          (``locked_by_admin``, ``locked_globally``) ou trop d'échecs (``locked_by_failed_logons``)
          ;
        - ``failed_logons`` : le nombre d'échecs de connexion en cours ;
        - ``valid_to`` : la fin de validité au format ``AAAAMMJJ``, vide s'il n'y en a pas ;
        - ``user_type`` : le type d'utilisateur, ``A`` pour un utilisateur de dialogue, qui se
          connecte à l'écran ;
        - ``roles`` : les rôles valides au jour du poste qui joue le test ;
        - ``profiles`` et ``direct_profiles`` : ses profils, les paquets de droits, et ceux qui ne
          viennent d'aucun de ces rôles, ``SAP_ALL`` par exemple ;
        - ``uflag`` : le code de verrouillage tel que SAP l'enregistre.

        Un compte échu n'est pas marqué ``locked`` et ne peut pourtant plus se connecter : regarder
        aussi ``valid_to``.

        Un serveur qui vit à une autre date que le poste peut appliquer d'autres rôles que ceux
        rendus ici. Comparer alors les dates de `Read Role Assignments` à la ``date`` que rend `Get
        Abap System Time`.

        Exemple :
        | ${state}=    `Get User Logon State`    DEVELOPER    alias=a4h
        | Should Not Be True    ${state}[locked]
        | Should Be Equal As Integers    ${state}[uflag]    0
        """
        return self._logon_state(str(user).strip().upper(), alias, time.strftime("%Y%m%d"))

    def _logon_state(self, name: str, alias: str, today: str) -> dict[str, Any]:
        """L'état du compte, ses rôles jugés au jour ``today`` (``AAAAMMJJ``)."""
        rows = self.read_rfc_table(
            "USR02", ["BNAME", "UFLAG", "LOCNT", "GLTGB", "USTYP"], alias=alias,
            options="BNAME = '%s'" % name.replace("'", "''"))
        usr02 = rows[0] if rows else None
        roles: list[str] = []
        profiles: list[str] = []
        generated: set[str] = set()
        lock = None
        if usr02 is not None:
            lock = security_baseline.classify_user_lock(usr02.get("UFLAG", "0"))
            assigned = self.read_rfc_table(
                "AGR_USERS", ["AGR_NAME", "FROM_DAT", "TO_DAT"], alias=alias,
                options="UNAME = '%s'" % name.replace("'", "''"))
            roles = user_provisioning.valid_roles(assigned, today)
            profiles = sorted({str(r.get("PROFILE", "")).strip() for r in self.read_rfc_table(
                "UST04", ["PROFILE"], alias=alias,
                options="BNAME = '%s'" % name.replace("'", "''"))} - {""})
            generated = {str(r.get("PROFILE", "")).strip()
                         for role in roles for r in self.read_rfc_table(
                             "AGR_1016", ["PROFILE"], alias=alias,
                             options="AGR_NAME = '%s'" % role)}
        return user_provisioning.user_state(usr02, roles, lock, profiles, generated)

    def check_user_authorization(self, user: str, authorization_object: str,
                                 alias: str = "default", **fields: Any) -> str:
        """Demande au système si un utilisateur SAP possède une autorisation, et rend la réponse sans
        faire échouer le test.

        Dans SAP, un droit est un objet d'autorisation et les valeurs de ses champs : l'objet
        ``S_TCODE`` avec ``TCD=SE16`` autorise à lancer la transaction SE16. Le système répond sur
        les droits réels du compte, sans que l'utilisateur ait à se connecter. Pour que le test
        échoue de lui-même, prendre `User Should Be Authorized` ou `User Should Not Be Authorized`.

        Arguments :
        - ``user`` : le nom de l'utilisateur SAP.
        - ``authorization_object`` : l'objet d'autorisation, ``S_TCODE`` par exemple.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``fields`` : les champs de l'objet et la valeur à vérifier, en arguments nommés :
          ``TCD=SE16``, ``ACTVT=02``. Il en faut un au moins, dix au plus. Écrire les valeurs comme
          SAP les range : seuls un nom de transaction, de table, de groupe d'autorisation ou de
          fonction se donne aussi en minuscules.

        Rend un texte :
        - ``authorized`` ou ``not_authorized`` : la réponse sur le droit ;
        - ``user_missing`` ou ``user_locked`` : le compte n'existe pas, ou il est verrouillé ;
        - ``object_missing`` : ce système ne connaît pas l'objet, ce qui ne dit rien des droits de
          l'utilisateur.

        Seuls les champs donnés sont contrôlés. Échoue si l'un d'eux n'appartient pas à l'objet, en
        listant les vrais : la transaction SU21 les décrit.

        Exemple :
        | ${verdict}=    `Check User Authorization`    DEVELOPER    S_TCODE    TCD=SEPM_SO    alias=abap2023
        | Should Be Equal    ${verdict}    authorized
        | ${absent}=    `Check User Authorization`    DEVELOPER    F_T_TRANSB    ACTVT=01    alias=abap2023
        | Should Be Equal    ${absent}    object_missing
        """
        # le noyau refuse à tout utilisateur, administrateur compris, un objet absent de TOBJ comme un
        # champ que l'objet ne porte pas, sans dire lequel des deux : TOBJ est donc lu avant lui, une
        # fois par objet déclaré et par connexion.
        params = user_provisioning.check_fields(fields)
        checked_object = str(authorization_object).strip().upper()
        declared = self._authorization_object_fields(checked_object, alias)
        if declared is not None:
            user_provisioning.require_declared_fields(checked_object, declared, fields)
        try:
            self.call_rfc("AUTHORITY_CHECK", alias=alias, USER=str(user).strip().upper(),
                          OBJECT=checked_object, **params)
        except Exception as err:
            key = abap_key(err)
            if not key:
                raise
            verdict = user_provisioning.authority_verdict(key)
            if verdict == "not_authorized" and declared is None:
                return user_provisioning.OBJECT_MISSING
            return verdict
        raise AssertionError(
            "AUTHORITY_CHECK est revenu sans exception pour %s, une issue que "
            "le module ne produit pas sur les releases mesurées : aucun "
            "verdict n'en est déduit."
            % user_provisioning.describe_check(user, authorization_object, fields))

    def user_should_be_authorized(self, user: str, authorization_object: str,
                                  alias: str = "default", **fields: Any) -> None:
        """Vérifie qu'un utilisateur SAP possède une autorisation, sans se connecter à sa place.

        Dans SAP, un droit est un objet d'autorisation et les valeurs de ses champs : l'objet
        ``S_TCODE`` avec ``TCD=SE16`` autorise à lancer la transaction SE16. Le keyword pose la
        question au système, qui répond sur les droits réels du compte. Pour un refus attendu,
        prendre `User Should Not Be Authorized` ; pour lire le verdict sans faire échouer le test,
        `Check User Authorization`.

        Arguments :
        - ``user`` : le nom de l'utilisateur SAP.
        - ``authorization_object`` : l'objet d'autorisation, ``S_TCODE`` par exemple.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``fields`` : les champs de l'objet et la valeur à vérifier, en arguments nommés :
          ``TCD=SE16``, ``ACTVT=02``. Il en faut au moins un.

        Échoue en donnant la cause : droit absent, utilisateur inconnu ou verrouillé, objet que ce
        système ne connaît pas, ou champ que l'objet ne porte pas, avec la liste des vrais.

        Exemple :
        | `User Should Be Authorized`    DEVELOPER    S_TCODE    TCD=SEPM_SO    alias=abap2023
        """
        verdict = self.check_user_authorization(user, authorization_object,
                                                alias=alias, **fields)
        if verdict != "authorized":
            raise AssertionError(
                "Autorisation attendue, verdict %s : %s."
                % (verdict, user_provisioning.describe_check(user, authorization_object, fields)))

    def user_should_not_be_authorized(self, user: str, authorization_object: str,
                                      alias: str = "default", **fields: Any) -> None:
        """Vérifie qu'un utilisateur SAP ne possède pas une autorisation.

        À poser à côté d'un refus constaté à l'écran, ou pour prouver qu'un rôle ne donne rien de
        trop. Une autorisation se nomme par un objet et la valeur de ses champs : ``S_TABU_DIS``
        avec ``ACTVT=02`` donne le droit de modifier des tables. Le système répond sur les droits
        réels du compte, sans que l'utilisateur ait à se connecter.

        Arguments :
        - ``user`` : le nom de l'utilisateur SAP.
        - ``authorization_object`` : l'objet d'autorisation, ``S_TABU_DIS`` par exemple.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``fields`` : les champs de l'objet et la valeur à vérifier, en arguments nommés :
          ``ACTVT=02``. Il en faut au moins un.

        Échoue quand l'utilisateur a le droit, mais aussi quand il est inconnu ou verrouillé, ou
        quand le système ne connaît pas l'objet ou l'un des champs donnés : dans tous ces cas, le
        refus ne prouve rien sur ses droits. Le message dit lequel. Pour l'inverse, prendre `User
        Should Be Authorized`.

        Exemple :
        | `User Should Not Be Authorized`    SAPFX_EPM_RO    S_TCODE    TCD=SEPM_SO    alias=abap2023
        """
        verdict = self.check_user_authorization(user, authorization_object,
                                                alias=alias, **fields)
        if verdict != "not_authorized":
            raise AssertionError(
                "Refus attendu, verdict %s : %s. Un utilisateur absent ou "
                "verrouillé ne prouve rien sur ses droits, ni un objet que la "
                "cible ne déclare pas (object_missing), refusé à tout utilisateur."
                % (verdict, user_provisioning.describe_check(user, authorization_object, fields)))
