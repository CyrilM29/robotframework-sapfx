"""Mixin des rôles PFCG de TEST du canal RFC : `Ensure Test Role` et
`Delete Test Role`.

Extrait de ``_rfc_users.py`` le 2026-10-08 (convention #13), quand la
vérification du profil généré l'aurait fait dépasser 500 lignes : les rôles
d'un côté, les utilisateurs et les contrôles d'autorisation de l'autre, qui
héritent d'ici.

Un rôle se crée par ``PRGN_RFC_CREATE_ACTIVITY_GROUP`` et son profil se
génère par ``PRGN_AUTO_GENERATE_PROFILE_NEW``. Ce qu'un rôle ACCORDE n'est
pas ce qu'il DÉCLARE : ses utilisateurs ont les droits du profil généré, et
un rôle modifié sans régénération garde ceux de l'ancien profil. Mesuré le
2026-10-08 sur la 754 : la modification vide ``AGR_1016-PSTATE`` (``A``
après génération), laisse ``GENERATED`` à ``X``, et le profil (``UST12``)
garde ses anciennes valeurs. `Ensure Test Role` confronte donc les valeurs du
rôle (``AGR_1251``) à celles du profil actif, en plus de l'état de génération.
Logique pure dans ``sapfx_common.user_provisioning``.

Typed.
"""
from __future__ import annotations

from typing import Any, Optional

from sapfx_common.robot_args import NameListInput
from sapfx_common.argument_types import TableNameInput
from sapfx_common import user_provisioning
from sapfx_common.rfc_tables import abap_quote

from ._rfc_idoc_profiles import abap_key
from ._rfc_surface import RfcSurfaceKeywords


class RfcRoleKeywords(RfcSurfaceKeywords):
    """Mixin de :class:`SapApiLibrary` : rôles de test."""

    def ensure_test_role(self, role: str, transactions: NameListInput,
                         allowed_prefixes: NameListInput,
                         description: str = "", authorizations: Any = None,
                         alias: str = "default") -> dict[str, Any]:
        """Crée un rôle SAP réservé aux tests avec les seuls droits demandés, ou vérifie que celui qui
        existe les porte.

        Un rôle est un ensemble de droits que l'on attribue à des utilisateurs (transaction
        ``PFCG``). SAP en génère un profil, et c'est ce profil qui donne les droits. Le keyword
        écrit dans SAP : il crée le rôle et génère son profil. Un rôle existant n'est jamais
        modifié. `Delete Test Role` le supprime, avec la même description.

        Arguments :
        - ``role`` : le nom du rôle, 30 caractères au plus.
        - ``transactions`` : les transactions que le rôle autorise à lancer, en liste ou séparées
          par des virgules.
        - ``allowed_prefixes`` : les débuts de nom autorisés, par exemple ``ZSAPFX_``. Tout autre
          nom est refusé, comme les rôles livrés par SAP (``SAP_...``).
        - ``description`` : le titre du rôle, 80 caractères au plus. Obligatoire pour créer un rôle :
          `Delete Test Role` le demande.
        - ``authorizations`` : les autres droits, une liste de dictionnaires. Chacun porte
          ``object``, ``field``, ``low``, et si besoin ``high`` pour un intervalle ou ``auth``
          (``1``, ``2``...) pour séparer deux autorisations d'un même objet.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Le lancement des transactions est ajouté d'office (objet ``S_TCODE``), rien d'autre. Lancer
        SE16 ne suffit donc pas pour lire une table : ajouter aussi ``S_TABU_DIS``.

        Rend un dictionnaire : ``state`` (``created``, ``present``, ou ``completed`` quand une
        création interrompue a été terminée), ``role``, ``transactions`` et ``profile``, le nom du
        profil.

        Échoue si le rôle existe avec d'autres droits ou un profil qui n'est pas à jour, en nommant
        l'écart : le corriger dans ``PFCG``, ou le supprimer et relancer. Rien n'est écrit dans le
        mandant 000.

        Exemple :
        | ${role}=    `Ensure Test Role`    ZSAPFX_EPM_DISPLAY    SE16
        | ...    allowed_prefixes=ZSAPFX_    description=SAPFX test role: EPM tables display only
        | ...    authorizations=${display_only}    alias=abap2023
        """
        name = user_provisioning.require_test_role(role, allowed_prefixes)
        self._require_writable_client(alias)
        tcodes = user_provisioning.normalize_names(transactions, "transactions")
        if not tcodes and authorizations in (None, "", []):
            raise ValueError(
                "Le rôle %s n'aurait ni transaction ni autorisation : il "
                "n'accorderait rien et ne prouverait rien." % name)
        manual = user_provisioning.manual_authorizations(authorizations, tcodes)
        if not self._role_exists(name, alias):
            # refusé avant d'écrire : sans ce titre, `Delete Test Role` ne saurait pas le reprendre
            title = user_provisioning.require_marker(name, description, kind="role")
            self.call_rfc(
                "PRGN_RFC_CREATE_ACTIVITY_GROUP", alias=alias,
                ACTIVITY_GROUP=name, ACTIVITY_GROUP_TEXT=title,
                NO_DIALOG="X", ONLY_TCODE_ASSIGNMENT="X",
                TCODES=[{"TCODE": code} for code in tcodes])
            self._generate_role_profile(name, manual, alias)
            user_provisioning.require_current_profile(
                name, self._role_profile_verdict(name, alias))
            return {"state": "created", "role": name, "transactions": tcodes,
                    "profile": self._role_profile(name, alias)}
        existing = self._role_transactions(name, alias)
        diffs = user_provisioning.transaction_differences(existing, tcodes)
        if not diffs and self._role_profile(name, alias) is None:
            # Un rôle jamais généré est l'état qu'une création interrompue
            # laisse (mesuré : PROFGEN_TABLES_NOT_UPDATED après l'écriture de
            # la définition). Le compléter n'est pas le réécrire, mais c'est
            # une ÉCRITURE sur un objet existant : son titre doit être le
            # marqueur demandé, comme avant une suppression (relevé au rejeu
            # des exemples du 2026-10-14, la vérification manquait ici).
            user_provisioning.require_same_marker(
                name, self._role_title(name, alias), str(description or ""), kind="role")
            self._generate_role_profile(name, manual, alias)
            missing, extra = self._role_value_differences(name, manual, alias)
            if missing or extra:
                raise AssertionError(
                    "Le rôle %s a été complété mais ne porte pas exactement les "
                    "valeurs demandées (absentes : %s ; en trop : %s)."
                    % (name, ", ".join(missing) or "aucune", ", ".join(extra) or "aucune"))
            user_provisioning.require_current_profile(
                name, self._role_profile_verdict(name, alias))
            return {"state": "completed", "role": name, "transactions": sorted(existing),
                    "profile": self._role_profile(name, alias)}
        missing, extra = self._role_value_differences(name, manual, alias)
        if missing:
            diffs.append("valeurs d'autorisation absentes : %s" % ", ".join(missing))
        if extra:
            diffs.append("valeurs d'autorisation EN TROP : %s" % ", ".join(extra))
        if diffs:
            raise AssertionError(
                "Le rôle %s existe déjà et DIFFÈRE de celui demandé (%s) ; il "
                "n'est pas réécrit. Le corriger dans PFCG ou demander le rôle "
                "tel qu'il est." % (name, "; ".join(diffs)))
        user_provisioning.require_current_profile(name, self._role_profile_verdict(name, alias))
        return {"state": "present", "role": name, "transactions": sorted(existing),
                "profile": self._role_profile(name, alias)}

    def _require_writable_client(self, alias: str) -> None:
        """Refuse d'écrire dans le mandant ``000``, lu sur la connexion."""
        attributes = self.get_rfc_connection_attributes(alias)
        user_provisioning.require_writable_client(attributes.get("client"))

    def get_role_authorizations(self, role: str, alias: str = "default") -> dict[str, Any]:
        """Lit les droits que porte un rôle SAP, sans rien modifier.

        Un rôle déclare des droits, et SAP en génère un profil, qui seul les donne aux utilisateurs.
        Quand le rôle change sans que le profil soit régénéré, les deux diffèrent : le keyword
        montre les deux. Pour vérifier une liste de droits exacte, prendre `Role Should Grant
        Exactly`.

        Arguments :
        - ``role`` : le nom du rôle.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire :
        - ``exists`` : faux si le rôle est inconnu ; le keyword n'échoue pas pour autant ;
        - ``role`` et ``title`` : le nom et le titre ;
        - ``values`` : les droits déclarés, une liste de ``object``, ``field``, ``low`` et ``high``
          ;
        - ``profile`` : l'état du profil, vide si le rôle est inconnu. ``current`` est vrai quand le
          profil est à jour ; sinon ``reasons``, ``missing_in_profile`` et ``extra_in_profile``
          disent ce qui diffère.

        Si ``current`` est faux, régénérer le profil dans la transaction ``PFCG`` avant de juger les
        droits d'un utilisateur.

        Exemple :
        | ${role}=    `Get Role Authorizations`    ZSAPFX_TABU_DIS_SC    alias=abap2023
        | Should Be True    ${role}[exists]
        | Should Be True    ${role}[profile][current]
        """
        name = str(role).strip().upper()
        if not self._role_exists(name, alias):
            return {"role": name, "exists": False, "title": "", "values": [],
                    "profile": None}
        values = [{"object": obj, "field": field, "low": low, "high": high}
                  for obj, field, low, high in sorted(self._role_values(name, alias))]
        return {"role": name, "exists": True, "title": self._role_title(name, alias),
                "values": values, "profile": self._role_profile_verdict(name, alias)}

    def get_table_authorization_group(self, table: TableNameInput,
                                      alias: str = "default") -> dict[str, Any]:
        """Dit quel groupe d'autorisation protège une table SAP.

        SAP protège l'affichage et la modification des tables par groupes. L'objet d'autorisation
        ``S_TABU_DIS`` contrôle le groupe de la table, dans son champ ``DICBERCLS``, et l'action,
        dans son champ ``ACTVT``. Ce keyword donne la valeur à mettre dans un rôle de test, ou à
        passer à `Check User Authorization`. Lecture seule.

        Arguments :
        - ``table`` : le nom de la table, ``T000`` par exemple.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire :
        - ``table`` : le nom lu ;
        - ``group`` : le groupe que SAP contrôle ;
        - ``declared`` : vrai si la table a une ligne dans la liste des groupes ;
        - ``class`` : la valeur lue dans cette ligne.

        Une table sans groupe est contrôlée sous ``&NC&``, « non classée ».

        Échoue si la table n'existe pas dans ce système : vérifier son nom dans la transaction SE11.

        Exemple :
        | ${t000}=    `Get Table Authorization Group`    T000    alias=abap2023
        | Should Be Equal    ${t000}[group]    SS
        | ${scarr}=    `Get Table Authorization Group`    SCARR    alias=abap2023
        | Should Be Equal    ${scarr}[group]    &NC&
        """
        name = str(table).strip().upper()
        rows = self.read_rfc_table("TDDAT", ["TABNAME", "CCLASS"], alias=alias,
                                   options="TABNAME = %s" % abap_quote(name))
        # une table absente du dictionnaire passerait sinon pour une table « non classée »
        if not rows and not self.read_rfc_table("DD02L", ["TABNAME"], alias=alias,
                                                options="TABNAME = %s" % abap_quote(name)):
            raise AssertionError(
                "La table %s n'existe pas dans ce système : elle n'a pas de groupe "
                "d'autorisation. Vérifier son nom dans la transaction SE11." % name)
        return user_provisioning.table_authorization_group(name, rows)

    def role_should_grant_exactly(self, role: str, transactions: NameListInput,
                                  authorizations: Any = None,
                                  alias: str = "default") -> dict[str, Any]:
        """Vérifie qu'un rôle SAP donne les droits attendus, ni plus ni moins.

        C'est le contrôle d'un rôle restreint : un droit en trop fait échouer le test autant qu'un
        droit absent. Le keyword vérifie aussi que le profil généré est à jour, puisque c'est lui
        qui donne les droits. Il ne modifie rien. Pour créer le rôle, prendre `Ensure Test Role`.

        Arguments :
        - ``role`` : le nom du rôle.
        - ``transactions`` : toutes les transactions que le rôle doit autoriser, en liste ou
          séparées par des virgules.
        - ``authorizations`` : tous les autres droits attendus, une liste de dictionnaires
          ``object``, ``field``, ``low`` et, pour un intervalle, ``high``. Ne pas y répéter les
          transactions.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend le contenu du rôle, comme `Get Role Authorizations`.

        Échoue si le rôle n'existe pas ou diffère de l'attendu. Le message liste les droits absents,
        les droits en trop et, s'il y a lieu, la raison pour laquelle le profil n'est pas à jour.

        Exemple :
        | ${a1}=    Create Dictionary    object=S_TABU_DIS    field=ACTVT    low=03
        | ${a2}=    Create Dictionary    object=S_TABU_DIS    field=DICBERCLS    low=SC
        | ${auths}=    Create List    ${a1}    ${a2}
        | `Role Should Grant Exactly`    ZSAPFX_TABU_DIS_SC    SE16
        | ...    authorizations=${auths}    alias=abap2023
        """
        name = str(role).strip().upper()
        tcodes = user_provisioning.normalize_names(transactions, "transactions")
        manual = user_provisioning.manual_authorizations(authorizations, tcodes)
        read = self.get_role_authorizations(name, alias)
        if not read["exists"]:
            raise AssertionError("Le rôle %s n'existe pas sur cette cible." % name)
        missing, extra = self._role_value_differences(name, manual, alias)
        reasons = []
        if missing:
            reasons.append("valeurs absentes : %s" % ", ".join(missing))
        if extra:
            reasons.append("valeurs EN TROP : %s" % ", ".join(extra))
        if not read["profile"]["current"]:
            reasons.append("profil : %s" % "; ".join(read["profile"]["reasons"]))
        if reasons:
            raise AssertionError("Le rôle %s n'accorde pas exactement ce qui est "
                                 "attendu (%s)." % (name, " ; ".join(reasons)))
        return read

    def delete_test_role(self, role: str, allowed_prefixes: NameListInput, description: str,
                         alias: str = "default") -> dict[str, Any]:
        """Supprime un rôle SAP réservé aux tests, avec son profil, et vérifie qu'il a disparu.

        La suppression ne se défait pas ; `Ensure Test Role` recrée le rôle à partir de sa
        définition.

        Arguments :
        - ``role`` : le nom du rôle à supprimer.
        - ``allowed_prefixes`` : les débuts de nom autorisés, par exemple ``ZSAPFX_``. Tout autre
          nom est refusé, comme les rôles livrés par SAP.
        - ``description`` : le titre donné au rôle par `Ensure Test Role`, au mot près.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend un dictionnaire : ``role``, et ``deleted``, vrai quand le rôle vient d'être supprimé,
        faux quand il n'existait déjà plus. Le keyword se pose donc sans condition dans un teardown.

        Échoue sans rien supprimer si le titre du rôle est différent, si la connexion est ouverte
        dans le mandant 000, ou si des utilisateurs portent encore le rôle. Le message les nomme :
        les supprimer d'abord par `Delete Test User`, ou leur donner d'autres rôles par `Ensure Test
        User`.

        Exemple :
        | ${removed}=    `Delete Test Role`    ZSAPFX_TMP_DEL    allowed_prefixes=ZSAPFX_
        | ...    description=SAPFX test role: throwaway    alias=abap2023
        | Should Be True    ${removed}[deleted]
        """
        name = user_provisioning.require_test_role(role, allowed_prefixes)
        description = user_provisioning.require_marker(name, description, kind="role")
        self._require_writable_client(alias)
        if not self._role_exists(name, alias):
            return {"deleted": False, "role": name}
        user_provisioning.require_same_marker(name, self._role_title(name, alias), description,
                                             kind="role")
        holders = sorted({str(r.get("UNAME", "")).strip() for r in self.read_rfc_table(
            "AGR_USERS", ["UNAME"], alias=alias, options="AGR_NAME = '%s'" % name)} - {""})
        if holders:
            raise AssertionError(
                "Le rôle %s est encore attribué (%s) : il n'est pas supprimé."
                % (name, ", ".join(holders)))
        answer = self.call_rfc("PRGN_ACTIVITY_GROUP_DELETE", alias=alias,
                               ACTIVITY_GROUP=name, SHOW_DIALOG="",
                               ENQUEUE_AND_TRANSPORT="")
        self.commit_bapi_transaction(alias)
        if str(answer.get("ERROR_FLAG", "")).strip() or self._role_exists(name, alias):
            raise AssertionError(
                "La suppression du rôle %s n'a pas abouti (ERROR_FLAG=%r)."
                % (name, answer.get("ERROR_FLAG", "")))
        return {"deleted": True, "role": name}

    def _generate_role_profile(self, role: str, manual: list[dict[str, str]],
                               alias: str) -> None:
        """Génère le profil du rôle depuis ses seules autorisations
        explicites. ``REBUILD_AUTH_DATA`` vide est ce qui saute le contrôle
        SU25 (``PRGN_CHECK_PROFGEN_TABLES``, lu dans la source du module sur la
        758) : le générateur ne reconstruit rien depuis le menu."""
        self.call_rfc(
            "PRGN_AUTO_GENERATE_PROFILE_NEW", alias=alias,
            ACTIVITY_GROUP=role, NO_DIALOG="X", GENERATE_PROFILE="X",
            REBUILD_AUTH_DATA=" ", FILL_EMPTY_FIELDS_WITH_STAR="",
            ORG_LEVELS_WITH_STAR="", MANUAL_AUTHS=manual)
        self.commit_bapi_transaction(alias)
        if self._role_profile(role, alias) is None:
            raise AssertionError(
                "Le profil du rôle %s n'a pas été généré (aucune ligne AGR_1016) "
                "alors que le générateur n'a rien levé." % role)

    def _role_title(self, role: str, alias: str) -> str:
        """Le titre du rôle (``AGR_TEXTS``, ligne 0), son marquage."""
        rows = self.read_rfc_table("AGR_TEXTS", ["LINE", "TEXT"], alias=alias,
                                   options="AGR_NAME = '%s'" % role)
        titles = [str(r.get("TEXT", "")).strip() for r in rows
                  if str(r.get("LINE", "")).strip().lstrip("0") == ""]
        return titles[0] if titles else ""

    def _role_exists(self, role: str, alias: str) -> bool:
        rows = self.read_rfc_table("AGR_DEFINE", ["AGR_NAME"], alias=alias,
                                   options="AGR_NAME = '%s'" % role)
        return bool(rows)

    def _role_transactions(self, role: str, alias: str) -> list[str]:
        try:
            result = self.call_rfc("PRGN_RFC_READ_TRANSACTIONS", alias=alias,
                                   ACTIVITY_GROUP=role)
        except Exception as err:
            if abap_key(err) == "ACTIVITY_GROUP_DOES_NOT_EXIST":
                return []
            raise
        return sorted({str(r.get("TCODE", "")).strip() for r in result.get("TCODES", [])} - {""})

    def _role_profile(self, role: str, alias: str) -> Optional[str]:
        rows = self.read_rfc_table("AGR_1016", ["PROFILE"], alias=alias,
                                   options="AGR_NAME = '%s'" % role)
        return str(rows[0].get("PROFILE", "")).strip() if rows else None

    def _role_values(self, role: str, alias: str) -> set[tuple[str, str, str, str]]:
        """Les valeurs déclarées du rôle, ``(objet, champ, bas, haut)``
        (``AGR_1251`` hors lignes supprimées)."""
        rows = self.read_rfc_table(
            "AGR_1251", ["OBJECT", "FIELD", "LOW", "HIGH", "DELETED"], alias=alias,
            options="AGR_NAME = '%s'" % role)
        return {(str(r.get("OBJECT", "")).strip(), str(r.get("FIELD", "")).strip(),
                 str(r.get("LOW", "")).strip(), str(r.get("HIGH", "")).strip())
                for r in rows if not str(r.get("DELETED", "")).strip()}

    def _role_value_differences(self, role: str, manual: list[dict[str, str]],
                                alias: str) -> tuple[list[str], list[str]]:
        """Valeurs demandées absentes du rôle, et valeurs du rôle non
        demandées (``AGR_1251`` hors lignes supprimées, bornes comprises)."""
        have = self._role_values(role, alias)
        want = {(m["OBJECT"], m["FIELD"], m["LOW"], m["HIGH"]) for m in manual}
        return (user_provisioning.describe_values(want - have),
                user_provisioning.describe_values(have - want))

    def _role_profile_verdict(self, role: str, alias: str) -> dict[str, Any]:
        """L'état de génération du rôle (``AGR_1016``) et les valeurs que son
        profil actif porte réellement (``UST10S`` puis ``UST12``, version
        ``A``), confrontés à ses valeurs déclarées."""
        rows = self.read_rfc_table("AGR_1016", ["PROFILE", "GENERATED", "PSTATE"],
                                   alias=alias, options="AGR_NAME = '%s'" % role)
        granted: set[tuple[str, str, str, str]] = set()
        for profile in sorted({str(r.get("PROFILE", "")).strip() for r in rows} - {""}):
            for auth in self.read_rfc_table(
                    "UST10S", ["OBJCT", "AUTH"], alias=alias,
                    options="PROFN = '%s' AND AKTPS = 'A'" % profile):
                for value in self.read_rfc_table(
                        "UST12", ["OBJCT", "FIELD", "VON", "BIS"], alias=alias,
                        options=["OBJCT = '%s' AND AKTPS = 'A'"
                                 % str(auth.get("OBJCT", "")).strip(),
                                 "AND AUTH = '%s'" % str(auth.get("AUTH", "")).strip()]):
                    granted.add((str(value.get("OBJCT", "")).strip(),
                                 str(value.get("FIELD", "")).strip(),
                                 str(value.get("VON", "")).strip(),
                                 str(value.get("BIS", "")).strip()))
        return user_provisioning.role_profile_verdict(
            role, rows, self._role_values(role, alias), granted)
