"""Mixin des *jobs de fond* au-delà de l'attente : retrouver le run d'un
nom unique, constater son état d'un coup, supprimer un job non démarré.

Né de la fiche scénario 9 (A4H, 2026-10-01), où un job planifié par SM36
devait être attendu puis suivi jusqu'à son spool. `Wait For Background Job`
existait ; manquaient les trois gestes qui l'entourent :

- `Get Background Job Run` : SM36 ne rend jamais le ``JOBCOUNT`` (le message
  ``BT/S/112`` porte le nom et un statut en texte localisé), donc le run se
  retrouve dans ``TBTCO`` par son nom, et seul un nom UNIQUE suffit : zéro
  run comme plusieurs échouent en nommant ce qui est vu ;
- `Get Background Job Status` / `Background Job State Should Be` : le constat
  ponctuel, sans attente ni exception, où ``pipeline`` (``P`` / ``S`` / ``Y``/
  ``R``) et ``unmapped`` (statut hors carte comme ``Z``) restent distincts ;
- `Delete Background Job` : un job laissé en ``S`` part tout seul plus tard,
  un job en ``P`` ne part jamais. Liste blanche de préfixes OBLIGATOIRE,
  statuts non démarrés seulement, absence RELUE dans ``TBTCO``.

`Wait For Background Job`, `Get Background Job Status Model` et
`Find Background Job Cases` vivent ici depuis le 2026-10-06 (extraits de
``_rfc.py``, convention n°13) : l'attente rejoint les gestes qui l'entourent.

Logique pure dans ``sapfx_common.background_jobs``. Typed.
"""
from __future__ import annotations

import time
from typing import Any, Optional, Literal

from robot.api import logger
from robot.utils import timestr_to_secs

from sapfx_common.robot_args import NameListInput, OptionalNameListInput
from sapfx_common import background_jobs, bapi_return, rfc_channel, rfc_reads, rfc_tables
from sapfx_common.background_jobs import JOB_RUN_FIELDS

from ._rfc_idoc_wait import RfcIdocWaitKeywords


class RfcJobKeywords(RfcIdocWaitKeywords):
    """Mixin de :class:`SapApiLibrary` : un job de fond désigné et jugé."""

    def _job_rows(self, jobname: str, alias: str, fields: Any,
                  jobcount: Optional[str] = None) -> list[dict[str, str]]:
        options = rfc_reads.build_options([("JOBNAME", background_jobs.job_name(jobname)),
                                           ("JOBCOUNT", jobcount or None)])
        return self.read_rfc_table("TBTCO", list(fields), alias=alias,
                                   options=options)

    def _run_client(self, jobcount: Optional[str], client: Optional[str], alias: str) -> str:
        """Le mandant dont les runs comptent, vide pour tous : celui de la connexion
        quand ``client`` ne dit rien. Un ``jobcount`` désigne un run entier avec son
        nom : son mandant ne le cache pas."""
        connected = ""
        if client is None and not jobcount:
            try:
                connected = self.get_rfc_connection_attributes(alias).get("client", "")
            except Exception as error:   # noqa: BLE001 : dit ici, la lecture qui suit peut réussir
                logger.warn("Mandant de la connexion '%s' non lu (%s) : les runs de TOUS les mandants "
                            "comptent. Donner client= pour n'en juger qu'un." % (alias, error))
        return background_jobs.judged_client(client, connected)

    def get_background_job_run(self, jobname: str, alias: str = "default",
                               owner: Optional[str] = None,
                               scheduled_after: Optional[str] = None,
                               client: Optional[str] = None) -> dict[str, Any]:
        """Trouve l'exécution d'un job de fond par son nom, et rend son numéro et son état.

        Un job de fond est un programme que SAP exécute sans écran, tout de suite ou à une heure
        prévue. Son nom peut servir plusieurs fois : chaque exécution a son numéro, le ``jobcount``,
        que les autres keywords de job demandent et que la transaction SM36 n'affiche pas. `Schedule
        Background Job` le rend directement.

        Arguments :
        - ``jobname`` : le nom exact du job. Majuscules et minuscules se valent.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``owner`` : ne garder que les exécutions planifiées par cet utilisateur.
        - ``scheduled_after`` : ne garder que celles planifiées à partir de cet instant, à l'heure
          du serveur, ``AAAAMMJJhhmmss`` ou ``AAAA-MM-JJ hh:mm:ss``.
        - ``client`` : le mandant où chercher, ``000`` par exemple, ou ``*`` pour tous ; par défaut,
          celui de la connexion.

        Rend un dictionnaire : ``jobname``, ``jobcount``, ``status``, ``status_label`` (son sens, en
        anglais), ``scheduled_by``, ``client``, ``job_class``, puis ``scheduled_at``,
        ``planned_start_at``, ``started_at`` et ``ended_at``, à l'heure du serveur et vides quand
        l'étape n'a pas eu lieu.

        Échoue quand aucune exécution ne correspond, en disant s'il y en a une dans un autre mandant,
        et quand plusieurs correspondent, en les listant. Un nom de job unique, daté par exemple, évite ce cas ; sinon, ``owner`` et
        ``scheduled_after`` restreignent la recherche.

        Exemple :
        | ${run}=    `Get Background Job Run`    SAPFX_JOB_20261001_130542    alias=a4h
        | Should Be Equal    ${run}[status]    F
        """
        judged = self._run_client(None, client, alias)
        rows = self._job_rows(jobname, alias, JOB_RUN_FIELDS)
        return background_jobs.select_job_run(
            rows, background_jobs.job_name(jobname), owner=owner, scheduled_after=scheduled_after,
            client=judged)

    def get_background_job_status(self, jobname: str,
                                  jobcount: Optional[str] = None,
                                  alias: str = "default",
                                  client: Optional[str] = None) -> dict[str, Any]:
        """Lit l'état d'un job de fond à cet instant, sans attendre.

        Pour attendre la fin du job, prendre `Wait For Background Job` ; pour échouer si l'état
        n'est pas le bon, `Background Job State Should Be`.

        Arguments :
        - ``jobname`` : le nom du job. Majuscules et minuscules se valent.
        - ``jobcount`` : le numéro de l'exécution, que rend `Get Background Job Run`. Sans lui,
          toutes celles de ce nom comptent ensemble.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``client`` : le mandant dont les exécutions comptent, ``000`` par exemple, ou ``*`` pour
          tous ; par défaut, celui de la connexion. Il n'écarte rien quand ``jobcount`` est donné
          seul.

        Rend un dictionnaire dont la clé ``state`` vaut :
        - ``done`` : terminé ;
        - ``aborted`` : au moins une exécution annulée ;
        - ``pipeline`` : en attente ou en cours ;
        - ``unmapped`` : un statut que la bibliothèque ne connaît pas, à regarder dans la
          transaction SM37 ;
        - ``missing`` : aucun job de ce nom ; ``detail`` dit s'il y en a un dans un autre mandant.

        Les autres clés donnent le détail : ``detail`` (une phrase), ``client`` (le mandant jugé,
        vide pour tous), ``statuses`` (le nombre d'exécutions par statut SAP) et ``runs`` (une
        entrée par exécution : ``jobcount``, ``status``, ``label``, ``client``).

        Aucun de ces états ne fait échouer le keyword. ``done`` dit que le programme est allé au
        bout, pas qu'il a fait le bon travail : lire ce qu'il a imprimé avec `Read Job Spool`.

        Exemple :
        | ${status}=    `Get Background Job Status`    SAPFX_JOB_20261001_130542    alias=a4h
        | Should Be Equal    ${status}[state]    done
        """
        name = background_jobs.job_name(jobname)
        judged = self._run_client(jobcount, client, alias)
        rows = self._job_rows(name, alias, background_jobs.JOB_STATUS_FIELDS, jobcount)
        report = background_jobs.job_status_report(rows, judged)
        logger.info("Job %s%s : %s" % (name, "/%s" % jobcount if jobcount else "",
                                       report["detail"]))
        return report

    def background_job_state_should_be(self, jobname: str,
                                       state: Literal["done", "aborted", "pipeline", "unmapped", "missing"],
                                       jobcount: Optional[str] = None,
                                       alias: str = "default",
                                       client: Optional[str] = None) -> dict[str, Any]:
        """Vérifie l'état d'un job de fond à cet instant, et échoue s'il est différent.

        La vérification est immédiate. Un job qui vient d'être lancé est encore en cours : attendre
        sa fin avec `Wait For Background Job`.

        Arguments :
        - ``jobname`` : le nom du job.
        - ``state`` : l'état attendu : ``done`` (terminé), ``aborted`` (annulé), ``pipeline`` (en
          attente ou en cours), ``unmapped`` (statut inconnu de la bibliothèque) ou ``missing``
          (aucun job de ce nom).
        - ``jobcount`` : le numéro de l'exécution. Sans lui, toutes celles de ce nom comptent
          ensemble.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``client`` : le mandant dont les exécutions comptent, ``000`` par exemple, ou ``*`` pour
          tous ; par défaut, celui de la connexion. Il n'écarte rien quand ``jobcount`` est donné
          seul.

        Rend le même dictionnaire que `Get Background Job Status`.

        L'échec donne l'état réel et le nombre d'exécutions par statut. Attendre ``missing`` sert à
        prouver qu'un job a bien été supprimé.

        Exemple :
        | `Background Job State Should Be`    SAPFX_JOB_20261001_130542    done    alias=a4h
        """
        expected = background_jobs.expected_job_state(state)
        report = self.get_background_job_status(jobname, jobcount, alias, client)
        if report["state"] != expected:
            raise AssertionError(
                "Le job %s%s est %r, pas %r : %s"
                % (jobname, "/%s" % jobcount if jobcount else "",
                   report["state"], expected, report["detail"]))
        return report

    def delete_background_job(self, jobname: str, jobcount: str,
                              allowed_prefixes: NameListInput, alias: str = "default",
                              allowed_statuses: OptionalNameListInput = None,
                              external_user: Optional[str] = None,
                              owner: Optional[str] = None
                              ) -> dict[str, Any]:
        """Supprime de SAP une exécution de job de fond qui n'a pas encore démarré.

        À mettre dans le teardown d'une suite qui planifie des jobs : un job libéré à une date
        future partirait tout seul, longtemps après le test.

        Arguments :
        - ``jobname`` : le nom du job. Majuscules et minuscules se valent.
        - ``jobcount`` : le numéro de l'exécution, que rendent `Schedule Background Job` et `Get
          Background Job Run`.
        - ``allowed_prefixes`` : les débuts de nom autorisés, en liste ou séparés par des virgules.
          Le nom du job doit commencer par l'un d'eux ; une liste vide refuse tout.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``allowed_statuses`` : les statuts qu'on accepte de supprimer, ``P,S`` par défaut
          (planifié, libéré).
        - ``external_user`` : le nom que l'interface des jobs inscrit comme demandeur ; par défaut,
          l'utilisateur de la connexion.
        - ``owner`` : qui doit avoir planifié le job ; par défaut, l'utilisateur de la connexion.

        Rend un dictionnaire : ``deleted``, ``jobname``, ``jobcount`` et ``previous_status``.
        ``deleted`` est faux quand l'exécution n'existe pas : le keyword n'échoue pas, et une faute
        de frappe donne la même réponse.

        Échoue, sans rien supprimer, sur un job planifié par quelqu'un d'autre, d'un autre mandant,
        en cours, ou d'un statut non accepté. La suppression est relue ensuite.

        Il n'y a pas de retour en arrière. Accepter un job terminé (``F``) efface aussi son journal,
        la trace de ce qu'il a fait.

        Exemple :
        | ${run}=    `Get Background Job Run`    SAPFX_JOB_20261001_150000    alias=a4h
        | ${deletion}=    `Delete Background Job`    ${run}[jobname]    ${run}[jobcount]    SAPFX_JOB_
        | ...    alias=a4h
        """
        name = background_jobs.job_name(jobname)
        guard = background_jobs.validate_job_deletion(name, allowed_prefixes, allowed_statuses)
        if not str(jobcount or "").strip():
            raise ValueError("Delete Background Job exige un jobcount : vide, il "
                             "désignerait TOUS les runs du nom %r." % name)
        attributes = self.get_rfc_connection_attributes(alias)
        expected_owner = str(owner or attributes.get("user", "")).strip()
        expected_client = str(attributes.get("client", "")).strip()
        if not expected_owner or not expected_client:
            # Une garde qui se saute faute de valeur attendue ne garde rien
            # (contre-revue indépendante du 2026-10-01).
            raise ValueError(
                "Delete Background Job ne sait pas qui doit avoir planifié le run "
                "(utilisateur %r) ni dans quel mandant (%r) : attributs de la "
                "connexion RFC %r illisibles ; passer owner= ou rouvrir la "
                "connexion." % (expected_owner, expected_client, alias))
        rows = self._job_rows(name, alias, JOB_RUN_FIELDS, str(jobcount))
        if not rows:
            logger.info("Job %s/%s déjà absent de TBTCO : rien à supprimer."
                        % (name, jobcount))
            return {"deleted": False, "jobname": name,
                    "jobcount": str(jobcount), "previous_status": ""}
        run = background_jobs.describe_job_run(rows[0])
        refusal = background_jobs.deletion_refusal(
            run, guard["statuses"], owner=expected_owner, client=expected_client)
        if refusal:
            raise AssertionError(refusal)
        user = self._xbp_external_user(alias, external_user)
        with self._xbp_session(alias):
            _, failing = self._call_xbp(
                "BAPI_XBP_JOB_DELETE", alias, JOBNAME=name,
                JOBCOUNT=str(jobcount), EXTERNAL_USER_NAME=user)
        if failing:
            raise AssertionError(
                bapi_return.format_bapi_failure("BAPI_XBP_JOB_DELETE", failing))
        if self._job_rows(name, alias, ("JOBCOUNT",), str(jobcount)):
            raise AssertionError(
                "BAPI_XBP_JOB_DELETE a répondu sans erreur, mais le run %s/%s "
                "est toujours dans TBTCO : suppression NON constatée."
                % (name, jobcount))
        logger.info("Job %s/%s (%s) supprimé, absence relue dans TBTCO."
                    % (name, jobcount, run["status"]))
        return {"deleted": True, "jobname": name,
                "jobcount": str(jobcount), "previous_status": run["status"]}

    def wait_for_background_job(self, jobname: str, alias: str = "default",
                                timeout: str = "10m", poll: str = "5s",
                                jobcount: Optional[str] = None,
                                client: Optional[str] = None) -> dict[str, Any]:
        """Attend qu'un job de fond soit terminé, et échoue s'il est annulé.

        Un job de fond est un programme que SAP exécute sans écran, pendant que le test continue.
        Pour lire son état sans attendre, prendre `Get Background Job Status`.

        Arguments :
        - ``jobname`` : le nom exact du job. Majuscules et minuscules se valent.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``timeout`` : combien de temps attendre au plus, 10 minutes par défaut.
        - ``poll`` : le temps entre deux lectures, 5 secondes par défaut.
        - ``jobcount`` : le numéro de l'exécution à attendre, que rendent `Schedule Background Job`
          et `Get Background Job Run`.
        - ``client`` : le mandant dont les exécutions comptent, ``000`` par exemple, ou ``*`` pour
          tous ; par défaut, celui de la connexion. Il n'écarte rien quand ``jobcount`` est donné
          seul.

        Rend un dictionnaire : ``state`` (``done``), ``statuses`` (le nombre d'exécutions par statut
        SAP), ``client`` (le mandant jugé) et ``waited_seconds``.

        Donner ``jobcount`` dès que le nom a déjà servi. Sans lui, toutes les exécutions de ce nom
        comptent : une ancienne, terminée, ferait réussir l'attente aussitôt, et une ancienne
        annulée la ferait échouer.

        Échoue tout de suite quand une exécution est annulée, et quand SAP refuse la lecture, faute
        de droit par exemple ; une liaison réseau coupée est retentée. Sinon, échoue au bout du
        délai avec les statuts vus. Regarder le journal du job dans la transaction SM37, ou avec
        `Get Job Log`.

        Exemple :
        | ${run}=    `Get Background Job Run`    SAPFX_JOB_20261001_130542    alias=a4h
        | ${outcome}=    `Wait For Background Job`    ${run}[jobname]    alias=a4h
        | ...    timeout=2m    poll=5s    jobcount=${run}[jobcount]
        | Should Be Equal    ${outcome}[state]    done
        """
        if self._rfc_connections().get(alias) is None:
            raise RuntimeError(
                "Aucune connexion RFC '%s' : appeler Open Rfc Connection "
                "d'abord (Wait For Background Job lit TBTCO via "
                "RFC_READ_TABLE)." % alias)
        name = background_jobs.job_name(jobname)
        judged = self._run_client(jobcount, client, alias)
        started = time.monotonic()
        state: dict[str, Any] = {"verdict": None, "counts": {}, "elsewhere": ""}

        def probe() -> bool:
            rows, state["elsewhere"] = background_jobs.split_by_client(
                self._job_rows(name, alias, background_jobs.JOB_STATUS_FIELDS, jobcount), judged)
            state["counts"] = rfc_tables.summarize_job_statuses(rows)
            state["verdict"] = rfc_tables.job_wait_verdict(state["counts"])
            return state["verdict"]["state"] in ("done", "aborted")

        lost = rfc_channel.poll_rfc(probe, timestr_to_secs(timeout), timestr_to_secs(poll))
        verdict = state["verdict"]
        waited = round(time.monotonic() - started, 2)
        network = " Dernière erreur RFC : %s." % lost if lost else ""
        if verdict is None:
            raise AssertionError("Le job de fond '%s' n'a pas pu être lu une seule fois en %s "
                                 "(issue=unreadable).%s" % (name, timeout, network))
        if verdict["state"] == "done":
            return {"state": "done", "statuses": state["counts"],
                    "waited_seconds": waited, "client": judged}
        # La marque `issue=<état>` est STABLE (les cinq états de
        # `Get Background Job Status`, jamais traduits, et `unreadable`) : une
        # suite juge l'issue sur elle, pas sur la prose.
        issue = background_jobs.job_state(state["counts"])["state"]
        if verdict["state"] == "aborted":
            raise AssertionError(
                "Le job de fond '%s' a été annulé (statut A, issue=aborted). %s "
                "Journal détaillé : SM37." % (name, verdict["detail"]))
        detail = " ".join(filter(None, (verdict["detail"], state["elsewhere"])))
        raise AssertionError(
            "Le job de fond '%s' n'a pas fini après %s (issue=%s) : %s%s Préciser "
            "jobcount= si plusieurs runs portent ce nom ; journal : SM37."
            % (name, timeout, issue, detail, network))

    def get_background_job_status_model(self) -> dict[str, Any]:
        """Donne les statuts de job de fond que la bibliothèque connaît, et leur sens.

        Sert à comprendre ou à vérifier un verdict de `Wait For Background Job` sans recopier ces
        lettres dans la suite. SAP écrit le statut d'un job en une lettre : ``F`` pour terminé,
        ``A`` pour annulé.

        Rend un dictionnaire à deux clés :
        - ``labels`` : le sens de chaque lettre, en anglais : ``P`` scheduled, ``S`` released, ``Y``
          ready, ``R`` active, ``F`` finished, ``A`` cancelled ;
        - ``pending`` : les lettres d'un job qui n'est pas encore fini, ``P``, ``S``, ``Y`` et
          ``R``.

        Le keyword n'appelle pas SAP : la réponse est la même sur tous les systèmes. Une lettre
        absente de cette liste n'est jamais prise pour une réussite ; `Get Background Job Status` la
        range sous ``unmapped``.

        Exemple :
        | ${model}=    `Get Background Job Status Model`
        | Should Be Equal    ${model}[labels][F]    finished
        """
        # le domaine `BTCSTATUS` est un CHAR1 sans liste de valeurs au dictionnaire, d'où la carte
        # portée par la bibliothèque.
        return {"labels": dict(rfc_tables.JOB_STATUS_LABELS),
                "pending": list(rfc_tables.PENDING_JOB_STATUSES)}

    def find_background_job_cases(self, alias: str = "default",
                                  rowcount: int = 0,
                                  client: Optional[str] = None) -> dict[str, Any]:
        """Classe les jobs de fond déjà présents dans le système selon la façon dont ils ont fini.

        Sert à essayer une suite de supervision sur de vrais jobs, sans en créer : un job terminé,
        un job annulé, un job en attente. Rien n'est modifié.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``rowcount`` : le nombre maximal d'exécutions à lire ; 0, par défaut, les prend toutes.
        - ``client`` : le mandant à lire, ``000`` par exemple, ou ``*`` pour tous ; par défaut,
          celui de la connexion.

        Rend un dictionnaire :
        - ``cases`` : les noms de job par cas : ``done`` (terminés), ``aborted`` (au moins une
          exécution annulée), ``aborted_with_finished`` (des annulées et des terminées sous le même
          nom), ``pipeline`` (en attente ou en cours) et ``unmapped`` (statut inconnu de la
          bibliothèque) ;
        - ``jobs`` : pour chaque nom, le nombre d'exécutions par statut ;
        - ``statuses`` : le même compte, tous jobs confondus ;
        - ``rows`` : le nombre d'exécutions lues ;
        - ``client`` : le mandant lu, vide pour tous.

        Avec un ``rowcount``, un job dont les exécutions annulées n'ont pas été lues passe pour
        réussi : garder 0 pour un classement juste.

        Exemple :
        | ${catalogue}=    `Find Background Job Cases`    alias=a4h
        | Log    ${catalogue}[cases]
        """
        # `rowcount` vaut 0 exprès : un plafond fausse le classement (les 200 premières lignes d'un
        # journal de 4719 étaient toutes `F` et cachaient les annulés).
        judged = self._run_client(None, client, alias)
        rows = self.read_rfc_table("TBTCO", ["JOBNAME", "STATUS"], alias=alias,
                                   options=background_jobs.client_clauses(judged),
                                   rowcount=int(rowcount))
        grouped = rfc_tables.group_job_statuses(rows)
        return {"rows": len(rows), "client": judged,
                "statuses": rfc_tables.summarize_job_statuses(rows),
                "jobs": grouped,
                "cases": rfc_tables.job_wait_cases(grouped)}
