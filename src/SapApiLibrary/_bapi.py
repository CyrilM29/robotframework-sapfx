"""Mixin du pattern *BAPI* au-dessus du canal RFC : `Call Bapi` jugé par
TYPE de BAPIRET2 (convention #3), `Commit/Rollback Bapi Transaction` qui
ferment la LUW, et le refus asserté ou toléré par IDENTIFIANT de message.

Extrait de ``_rfc.py`` (convention #13) le 2026-09-28, quand la campagne du
rôle Business Partner (A4H 1909) a eu besoin de nommer des refus précis :
``R11/E/657`` (rôle déjà absent : le nettoyage idempotent le TOLÈRE),
``R11/E/579`` (partenaire sans rôle : la BAPI de lecture REFUSE au lieu de
rendre une liste vide), ``R1/E/206`` (rôle inexistant), ``R1/E/084``
(partenaire tenu en modification par l'écran). `Rfc Should Fail With
Message Id` ne voit que les exceptions RFC, pas la table ``RETURN`` : un
refus de BAPI ne s'y exprimait que par son TEXTE, donc de façon localisée.
Logique pure dans ``sapfx_common.bapi_return``.
"""
from __future__ import annotations

from typing import Any

from robot.api import logger

from sapfx_common.robot_args import OptionalNameListInput
from sapfx_common.argument_types import RfcFunctionNameInput
from sapfx_common import bapi_return

from ._http import _as_bool
from ._rfc import RfcKeywords


class BapiKeywords(RfcKeywords):
    """Mixin de :class:`SapApiLibrary` : le pattern BAPI du canal RFC."""

    def call_bapi(self, function_name: RfcFunctionNameInput, alias: str = "default",
                  return_key: str = "RETURN", accept: OptionalNameListInput = None,
                  **params: Any) -> Any:
        """Appelle une BAPI et échoue si l'un de ses messages est une erreur.

        Une BAPI est un module fonction que SAP publie pour un objet de gestion : créer une
        commande, lire un utilisateur. Elle ne signale pas ses erreurs en échouant, elle les écrit
        dans une table de messages, d'ordinaire ``RETURN``. Le keyword lit cette table et juge
        chaque message sur son type (``E``, ``A`` ou ``X`` pour un refus), jamais sur son texte.
        Pour vérifier un refus attendu, prendre `Bapi Should Fail With Message Id`.

        Arguments :
        - ``function_name`` : le nom de la BAPI, ``BAPI_FLIGHT_GETLIST`` par exemple.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``return_key`` : le nom de la table de messages, ``RETURN`` par défaut. Un autre nom, que
          la BAPI ne rend pas, fait échouer l'appel en listant ce qu'elle rend.
        - ``accept`` : les refus à tolérer, par identifiant (``R11/E/657``), en liste ou séparés par
          des virgules. Utile à un nettoyage qui retire un objet peut-être déjà absent.
        - ``params`` : les paramètres de la BAPI, en arguments nommés. Un nombre s'écrit ``${3}``.

        Rend tout ce que la BAPI renvoie, dans un dictionnaire.

        Rien n'est encore enregistré : les modifications attendent `Commit Bapi Transaction`, et
        `Rollback Bapi Transaction` les abandonne. C'est aussi le geste à faire après un échec.

        Deux pièges. Une BAPI sans table ``RETURN`` passe avec un avertissement : rien n'a été jugé,
        et ``return_key`` attend le vrai nom de sa table. Une BAPI qui modifie un objet déjà lu sur
        la même connexion peut le réécrire tel qu'elle l'avait en mémoire, en effaçant ce qu'un
        écran a changé depuis : appeler `Rollback Bapi Transaction` juste avant.

        Exemple :
        | ${detail}=    `Call Bapi`    BAPI_USER_GET_DETAIL    alias=a4h    USERNAME=DEVELOPER
        | Should Not Be Empty    ${detail}[LOGONDATA]
        | ${flights}=    `Call Bapi`    BAPI_FLIGHT_GETLIST    alias=a4h    AIRLINE=LH    MAX_ROWS=${3}
        | Log    ${flights}[FLIGHT_LIST][0][PRICE]
        """
        accepted = bapi_return.expected_message_ids(accept) if accept else []
        result = self.call_rfc(function_name, alias=alias, **params)
        unjudged = bapi_return.missing_return_table(function_name, return_key, result)
        if unjudged and return_key != "RETURN":
            raise AssertionError(unjudged + " Rollback Bapi Transaction abandonne ce que l'appel a pu "
                                            "préparer.")
        if unjudged:
            logger.warn(unjudged)
        messages = bapi_return.iter_bapi_messages(result, return_key)
        tolerated, blocking = bapi_return.split_by_identity(
            bapi_return.failing_messages(messages), accepted)
        if blocking:
            raise AssertionError(
                bapi_return.format_bapi_failure(function_name, blocking))
        if tolerated:
            logger.info("La BAPI %s a refusé avec %s, refus toléré (accept)."
                        % (function_name, ", ".join(
                            bapi_return.message_identity(m) for m in tolerated)))
        return result

    def bapi_should_fail_with_message_id(self, expected_message_id: str,
                                         function_name: RfcFunctionNameInput,
                                         alias: str = "default",
                                         return_key: str = "RETURN",
                                         rollback: bool = True,
                                         **params: Any) -> dict[str, Any]:
        """Appelle une BAPI qui doit refuser, et vérifie l'identifiant du message de refus.

        Sert à vérifier qu'une règle tient : une BAPI (un module fonction publié pour un objet de
        gestion) doit refuser un partenaire inconnu ou une valeur interdite. L'identifiant réunit la
        classe, le type et le numéro du message, ``R1/E/201`` par exemple, et ne dépend pas de la
        langue.

        Arguments :
        - ``expected_message_id`` : l'identifiant attendu, un seul, de type ``E``, ``A`` ou ``X``.
        - ``function_name`` : le nom de la BAPI.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``return_key`` : le nom de la table de messages de la BAPI, ``RETURN`` par défaut.
        - ``rollback`` : vrai par défaut : tout est annulé après l'appel, pour qu'une BAPI qui
          réussirait par erreur n'écrive rien.
        - ``params`` : les paramètres de la BAPI, en arguments nommés. Un nombre s'écrit ``${3}``.

        Rend un dictionnaire : ``function``, ``message_id`` et ``messages``, la liste de tous les
        messages de la BAPI avec leurs clés ``type``, ``id``, ``number``, ``message`` et
        ``message_id``.

        Échoue quand la BAPI ne refuse rien, quand elle refuse avec un autre message, en donnant les
        deux, et quand elle ne rend pas la table de messages nommée.

        L'annulation porte sur toute la connexion : une modification faite par un `Call Bapi`
        précédent et pas encore enregistrée est perdue aussi. L'enregistrer avant, ou passer
        ``rollback=False``.

        Exemple :
        | ${refusal}=    `Bapi Should Fail With Message Id`    R1/E/201    BAPI_BUPA_ROLES_GET_2
        | ...    alias=a4h    BUSINESSPARTNER=9999999999
        | Log    ${refusal}
        """
        expected = bapi_return.expected_message_ids(
            expected_message_id, "expected_message_id")
        if len(expected) != 1:
            raise ValueError("Bapi Should Fail With Message Id attend UN "
                             "identifiant, reçu %r." % (expected_message_id,))
        try:
            result = self.call_rfc(function_name, alias=alias, **params)
        except Exception:
            # Le refus d'origine prime : un rollback qui échoue à son tour ne
            # doit pas le masquer (revue indépendante du 2026-09-28).
            if _as_bool(rollback):
                try:
                    self.rollback_bapi_transaction(alias)
                except Exception as rollback_error:   # noqa: BLE001
                    logger.warn("Rollback après l'échec de %s impossible : %s"
                                % (function_name, rollback_error))
            raise
        if _as_bool(rollback):
            self.rollback_bapi_transaction(alias)
        unjudged = bapi_return.missing_return_table(function_name, return_key, result)
        if unjudged:
            raise AssertionError(unjudged)
        messages = bapi_return.iter_bapi_messages(result, return_key)
        failing = bapi_return.failing_messages(messages)
        if not failing:
            raise AssertionError(bapi_return.format_bapi_missing_failure(
                function_name, expected[0], messages))
        if expected[0] not in (bapi_return.message_identity(m) for m in failing):
            raise AssertionError(bapi_return.format_bapi_message_id_mismatch(
                function_name, expected[0], failing))
        return {"function": function_name, "message_id": expected[0],
                "messages": bapi_return.describe_bapi_messages(messages)}

    def commit_bapi_transaction(self, alias: str = "default",
                                wait: bool = True) -> Any:
        """Enregistre dans SAP les modifications des BAPI appelées sur cette connexion.

        SAP garde les modifications d'une BAPI en attente, dans une unité de travail (LUW), jusqu'à
        cet appel. Sans lui, la commande qu'on croit avoir créée n'existe pas dans la base.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser, la même que pour `Call Bapi` (voir `Donner un nom
          à une connexion`).
        - ``wait`` : vrai par défaut : le keyword attend que la base soit à jour, et une relecture
          aussitôt après est fiable. ``False`` rend la main sans attendre.

        Rend le dictionnaire que SAP renvoie. Échoue si l'enregistrement signale une erreur.

        Il n'y a pas de retour en arrière : `Rollback Bapi Transaction` n'annule plus rien ensuite.
        Pour défaire, il faut appeler la BAPI inverse, celle qui supprime ou qui remet l'ancienne
        valeur.

        Exemple :
        | `Commit Bapi Transaction`    alias=a4h
        """
        params = {"WAIT": "X"} if _as_bool(wait) else {}
        return self.call_bapi("BAPI_TRANSACTION_COMMIT", alias=alias, **params)

    def rollback_bapi_transaction(self, alias: str = "default") -> Any:
        """Abandonne les modifications de BAPI qui n'ont pas encore été enregistrées sur cette
        connexion.

        Trois moments où l'appeler : après un `Call Bapi` qui a échoué, dans un teardown pour ne
        rien laisser en attente, et juste avant une BAPI qui modifie un objet déjà lu sur la même
        connexion, pour qu'elle reparte de l'état réel de la base.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser, la même que pour `Call Bapi` (voir `Donner un nom
          à une connexion`).

        Rend le dictionnaire que SAP renvoie.

        Ce que `Commit Bapi Transaction` a enregistré n'est pas défait. Pour le retirer, il faut la
        BAPI inverse.

        Exemple :
        | `Rollback Bapi Transaction`    alias=a4h
        """
        return self.call_rfc("BAPI_TRANSACTION_ROLLBACK", alias=alias)
