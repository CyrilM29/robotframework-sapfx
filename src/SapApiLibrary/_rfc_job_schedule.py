"""Mixin de la *planification* d'un job de fond par XBP (2026-10-12).

Le collecteur de workload (``RSCOLL00``), figé depuis 2017 sur les deux
images de démonstration, a été replanifié pour la cartographie des
interfaces (backlog § 2.76) par des scripts ponctuels : la séquence XBP qui
a marché devient `Schedule Background Job`, dans ce module à part plutôt que
dans ``_rfc_jobs.py`` (une capacité nouvelle a son module, convention n°13).

Le geste ÉCRIT sur le système : liste blanche de noms obligatoire, jamais le
mandant ``000``, pas de doublon d'un run qui attend son départ, et un job à
moitié créé (un appel refusé entre l'ouverture et la libération) est
supprimé avant de lever, parce qu'un run ``P`` orphelin ne part jamais et
encombre le journal. Sous une politique ``read_only`` les modules XBP
d'écriture sont refusés avant l'appel, comme toute écriture RFC.

Logique pure dans ``sapfx_common.job_schedule``. Typed.
"""
from __future__ import annotations

from typing import Any, Optional, Literal

from robot.api import logger

from sapfx_common.robot_args import NameListInput
from sapfx_common import bapi_return, job_schedule, rfc_reads
from sapfx_common.abap_system_time import system_time

from ._rfc_jobs import RfcJobKeywords


class RfcJobScheduleKeywords(RfcJobKeywords):
    """Mixin de :class:`SapApiLibrary` : planifier un job de fond."""

    def schedule_background_job(self, jobname: str, program: str, allowed_prefixes: NameListInput,
                                alias: str = "default", start: str = job_schedule.IMMEDIATE,
                                period_hours: int = 0, variant: str = "",
                                if_planned: Literal["refuse", "keep"] = "refuse",
                                step_user: Optional[str] = None,
                                external_user: Optional[str] = None) -> dict[str, Any]:
        """Planifie un job de fond qui exécute un programme ABAP, tout de suite ou à une date donnée.

        Un job de fond tourne dans SAP sans écran, pendant que le test continue. `Wait For
        Background Job` attend sa fin, `Read Job Spool` lit ce qu'il a imprimé.

        Arguments :
        - ``jobname`` : le nom du job, 32 caractères au plus, unique.
        - ``program`` : le programme à exécuter.
        - ``allowed_prefixes`` : les débuts de nom autorisés, en liste ou séparés par des virgules.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``start`` : ``immediate``, par défaut, ou ``AAAA-MM-JJ hh:mm`` à l'heure du serveur (`Get
          Abap System Time`).
        - ``period_hours`` : répéter toutes les N heures, de 1 à 99, avec une date de départ. 0, par
          défaut : une fois.
        - ``variant`` : la variante du programme, ses critères de sélection enregistrés dans SAP.
        - ``if_planned`` : quand un job de ce nom attend déjà son départ, ``refuse`` échoue (par
          défaut) ; ``keep`` rend ce job s'il exécute le même programme dans le mandant de la
          connexion, à la date demandée s'il ne tourne qu'une fois. Sinon, il échoue.
        - ``step_user`` : l'utilisateur SAP qui exécute le programme ; par défaut, celui de la
          connexion.
        - ``external_user`` : le demandeur inscrit par l'interface des jobs ; par défaut, le même.

        Rend un dictionnaire : ``created``, ``jobname``, ``jobcount`` (le numéro de l'exécution),
        ``status``, ``start``, ``period_hours`` et ``planned`` (les jobs déjà en attente,
        avec ``keep``).

        Un job périodique gardé conserve son rythme : comparer ``start`` et ``period_hours``. Sans
        ``step_user``, l'utilisateur n'est pas comparé. Le journal avertit de ces deux écarts.

        Échoue avant toute écriture sur un nom hors préfixes ou dans le mandant ``000``. Le job
        est relu : un écart avec la demande fait échouer et le retire.

        Pour revenir en arrière, `Delete Background Job`, tant que le job n'a pas démarré.

        Exemple :
        | ${job}=    `Schedule Background Job`    SAPFX_SCHED_I172525    BTCTEST    SAPFX_SCHED_
        | ...    alias=a4h
        | Should Be True    ${job}[created]
        """
        guard = job_schedule.validate_job_schedule(jobname, program, allowed_prefixes, start,
                                                   period_hours, variant, if_planned)
        name = guard["jobname"]
        attributes = self.get_rfc_connection_attributes(alias)
        client = str(attributes.get("client", "")).strip()
        if not client or client == "000":
            raise ValueError("Schedule Background Job refuse le mandant %r : jamais le mandant 000, et "
                             "un mandant illisible ne se devine pas." % client)
        waiting = [row for row in self._job_rows(name, alias, job_schedule.RUN_FIELDS)
                   if job_schedule.planned_runs([row])]
        if waiting:
            if guard["if_planned"] == "keep":
                return self._keep_planned_job(alias, name, waiting, guard, client,
                                              str(step_user or "").strip().upper(),
                                              str(attributes.get("user", "")).strip().upper())
            raise AssertionError(job_schedule.planned_refusal(name, job_schedule.planned_runs(waiting)))
        user = self._xbp_external_user(alias, external_user)
        step = str(step_user or attributes.get("user", "")).strip()
        with self._xbp_session(alias):
            opened, failing = self._call_xbp("BAPI_XBP_JOB_OPEN", alias, JOBNAME=name, EXTERNAL_USER_NAME=user)
            if failing:
                raise AssertionError(bapi_return.format_bapi_failure("BAPI_XBP_JOB_OPEN", failing))
            count = str(opened.get("JOBCOUNT", "")).strip()
            try:
                self._release_job(alias, name, count, user, step, guard)
            except Exception:
                refusal = self._withdraw_job(alias, name, count, user)
                if refusal:
                    logger.warn("Run %s/%s commencé puis refusé, et non retiré : %s" % (name, count, refusal))
                raise
        try:
            return self._schedule_readback(alias, name, count, guard)
        except Exception as error:
            # Personne n'a encore reçu son numéro : laissé là, il partirait sans que nul ne le sache.
            refusal = self._withdraw_job(alias, name, count, user)
            outcome = ("Le run %s/%s a été retiré." % (name, count) if not refusal else
                       "Le run %s/%s reste dans SAP, son retrait a échoué (%s) : le supprimer par "
                       "Delete Background Job." % (name, count, refusal))
            raise AssertionError("%s %s" % (error, outcome)) from error

    def _keep_planned_job(self, alias: str, name: str, waiting: list[dict[str, str]],
                          guard: dict[str, Any], client: str, step_user: str,
                          connected: str) -> dict[str, Any]:
        """Le run déjà planifié qui EST celui demandé ; aucun ne l'est, un échec
        nomme l'écart de chacun. Son rythme et, sans ``step_user``, l'utilisateur de
        ses étapes sont les siens : un avertissement dit l'écart."""
        now = None
        if guard["start"] is None:
            now = system_time(self.call_rfc("MSS_GET_SY_DATE_TIME", alias=alias))
        refused = []
        for row in waiting:
            count = str(row["JOBCOUNT"]).strip()
            steps = self.read_rfc_table(
                "TBTCP", list(job_schedule.STEP_FIELDS), alias=alias,
                options=rfc_reads.build_options([("JOBNAME", name), ("JOBCOUNT", count)]))
            gaps = job_schedule.planned_gaps(row, steps, guard, now, client, step_user)
            if gaps:
                refused.append("%s : %s" % (count, "; ".join(gaps)))
                continue
            rhythm = job_schedule.rhythm_difference(row, guard)
            if rhythm:
                logger.warn("Job %s/%s gardé avec son propre rythme : %s." % (name, count, rhythm))
            others = [user for user in job_schedule.step_users(steps)
                      if user not in (step_user, connected)]
            if others:
                logger.warn("Job %s/%s gardé avec son propre utilisateur : ses étapes s'exécutent sous %s, "
                            "pas sous %s." % (name, count, ", ".join(others), connected))
            logger.info("Job %s/%s déjà planifié comme demandé : rendu, rien créé." % (name, count))
            return {"created": False, "jobname": name, "jobcount": count,
                    "status": str(row["STATUS"]).strip(), "start": str(job_schedule.planned_start(row)),
                    "period_hours": job_schedule.period_hours_of(row),
                    "planned": job_schedule.planned_runs(waiting)}
        raise AssertionError(
            "Le job %s est déjà planifié, mais pas comme demandé : %s. Rien n'a été créé. Le retirer "
            "par Delete Background Job, ou demander ce qu'il est." % (name, " | ".join(refused)))

    def _release_job(self, alias: str, name: str, count: str, user: str, step: str,
                     guard: dict[str, Any]) -> None:
        """Étape, clôture, puis départ immédiat ou daté : la séquence mesurée."""
        step_params: dict[str, Any] = {"JOBNAME": name, "JOBCOUNT": count, "EXTERNAL_USER_NAME": user,
                                       "ABAP_PROGRAM_NAME": guard["program"], "SAP_USER_NAME": step}
        if guard["variant"]:
            step_params["ABAP_VARIANT_NAME"] = guard["variant"]
        calls: list[tuple[str, dict[str, Any]]] = [
            ("BAPI_XBP_JOB_ADD_ABAP_STEP", step_params),
            ("BAPI_XBP_JOB_CLOSE", {"JOBNAME": name, "JOBCOUNT": count, "EXTERNAL_USER_NAME": user})]
        if guard["start"] is None:
            calls.append(("BAPI_XBP_JOB_START_IMMEDIATELY",
                          {"JOBNAME": name, "JOBCOUNT": count, "EXTERNAL_USER_NAME": user}))
        else:
            header, mask = job_schedule.schedule_header(guard["start"], guard["period_hours"])
            calls.append(("BAPI_XBP_JOB_HEADER_MODIFY", {"JOBNAME": name, "JOBCOUNT": count,
                                                         "EXTERNAL_USER_NAME": user, "JOB_HEADER": header,
                                                         "MASK": mask}))
        for function, params in calls:
            _, failing = self._call_xbp(function, alias, **params)
            if failing:
                raise AssertionError(bapi_return.format_bapi_failure(function, failing))

    def _withdraw_job(self, alias: str, name: str, count: str, user: str) -> str:
        """Retire le run que cet appel a créé, absence relue ; rend la raison d'un
        retrait qui n'a pas eu lieu, vide sinon. Ne lève jamais : l'erreur qui y a
        conduit prime."""
        try:
            with self._xbp_session(alias):
                _, failing = self._call_xbp("BAPI_XBP_JOB_DELETE", alias, JOBNAME=name, JOBCOUNT=count,
                                            EXTERNAL_USER_NAME=user)
            if failing:
                return bapi_return.format_bapi_failure("BAPI_XBP_JOB_DELETE", failing, rollback_hint=False)
            return "toujours dans TBTCO" if self._job_rows(name, alias, ("JOBCOUNT",), count) else ""
        except Exception as error:   # noqa: BLE001 : rendu à l'appelant, qui le dit
            return str(error)

    def _schedule_readback(self, alias: str, name: str, count: str, guard: dict[str, Any]) -> dict[str, Any]:
        """Relit le run et le confronte à la demande ; un écart lève en le nommant."""
        rows = self._job_rows(name, alias, job_schedule.RUN_FIELDS, count)
        if not rows:
            raise AssertionError("XBP a répondu sans erreur, mais le run %s/%s est absent de TBTCO : "
                                 "planification NON constatée." % (name, count))
        row = {k: str(v).strip() for k, v in rows[0].items()}
        gaps = []
        if row.get("STATUS") == "P":
            gaps.append("statut P (planifié sans condition de départ : il ne partirait jamais)")
        start = ""
        if guard["start"] is not None:
            header, _ = job_schedule.schedule_header(guard["start"], guard["period_hours"])
            start = guard["start"].strftime("%Y-%m-%d %H:%M:%S")
            for field in ("SDLSTRTDT", "SDLSTRTTM"):
                if row.get(field) != header[field]:
                    gaps.append("%s %s lu, %s demandé" % (field, row.get(field), header[field]))
            if job_schedule.period_hours_of(row) != guard["period_hours"]:
                gaps.append("période de %s heure(s) lue, %d demandée(s)"
                            % (job_schedule.period_hours_of(row), guard["period_hours"]))
        if gaps:
            raise AssertionError("Run %s/%s relu dans TBTCO, mais il ne porte pas ce qui a été demandé : %s."
                                 % (name, count, "; ".join(gaps)))
        logger.info("Job %s/%s planifié (%s), relu dans TBTCO." % (name, count, row.get("STATUS")))
        return {"created": True, "jobname": name, "jobcount": count, "status": row.get("STATUS", ""),
                "start": start or job_schedule.IMMEDIATE, "period_hours": guard["period_hours"], "planned": []}
