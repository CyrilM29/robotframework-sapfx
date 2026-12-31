"""Planifier un job de fond par XBP : les gardes et l'en-tête, logique pure.
Socle du mixin ``SapApiLibrary._rfc_job_schedule`` (2026-10-12, backlog
§ 2.76 : le collecteur de workload, figé sur les deux images de
démonstration, a été replanifié par des scripts ponctuels ; le geste devient
une capacité).

La séquence XBP qui a marché sur A4H (754) et la 2023 (758), mandant 001 :
``BAPI_XBP_JOB_OPEN`` (le ``JOBCOUNT``), ``BAPI_XBP_JOB_ADD_ABAP_STEP``,
``BAPI_XBP_JOB_CLOSE``, puis ``BAPI_XBP_JOB_START_IMMEDIATELY`` pour un départ
immédiat, ou ``BAPI_XBP_JOB_HEADER_MODIFY`` pour une date de départ ou une
périodicité. Deux faits mesurés : la structure ``BP20HEAD`` porte
``SDLSTRTDT``, ``SDLSTRTTM``, ``PERIODIC`` et ``PRDHOURS``, et son masque
``BP20HMSK`` n'a QUE ``STARTCOND`` (le masque d'un champ ``PERIODIC`` est
refusé côté client, ``RFC_INVALID_PARAMETER``) ; les heures de départ sont en
heure SYSTÈME (``UTC`` sur le banc, ``TTZCU-TZONESYS``), pas celle de
l'utilisateur.

Trois gardes, toutes AVANT le premier appel : la liste blanche de noms
OBLIGATOIRE (une liste vide refuse tout, patron de `validate_job_deletion`),
un départ immédiat ou une date ISO explicite (un job périodique exige sa
date : « tout de suite, puis toutes les heures » n'a pas de module XBP), et
une périodicité en heures entières, au plus 99 (``PRDHOURS`` tient sur deux
caractères). Typed.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Mapping, Optional, Sequence

from .robot_args import as_name_list

#: Longueurs du dictionnaire : ``BTCJOB`` (32), ``BTCPROG`` (40), ``BTCVARIANT`` (14).
JOB_NAME_MAX, PROGRAM_MAX, VARIANT_MAX = 32, 40, 14
#: Statuts d'un run qui attend encore son départ : un second ne s'y ajoute pas.
PLANNED_STATUSES = ("P", "S")
IF_PLANNED = ("refuse", "keep")
IMMEDIATE = "immediate"

__all__ = ["JOB_NAME_MAX", "PROGRAM_MAX", "VARIANT_MAX", "PLANNED_STATUSES", "IF_PLANNED",
           "IMMEDIATE", "parse_start", "validate_job_schedule", "schedule_header",
           "RUN_FIELDS", "STEP_FIELDS", "planned_runs", "planned_refusal", "period_hours_of",
           "planned_start", "planned_gaps", "step_users"]

#: Ce qu'un run relu dans ``TBTCO`` et ses étapes dans ``TBTCP`` confrontent à la demande.
RUN_FIELDS = ("JOBCOUNT", "STATUS", "SDLUNAME", "AUTHCKMAN", "SDLSTRTDT", "SDLSTRTTM", "PERIODIC",
              "PRDMINS", "PRDHOURS", "PRDDAYS", "PRDWEEKS", "PRDMONTHS")
STEP_FIELDS = ("STEPCOUNT", "PROGNAME", "VARIANT", "AUTHCKNAM")


def parse_start(start: Any) -> Optional[datetime]:
    """``None`` pour un départ immédiat, sinon la date et l'heure SYSTÈME
    lues en ISO (``2026-10-13 06:00`` ou ``2026-10-13T06:00:00``)."""
    text = str(start if start is not None else IMMEDIATE).strip()
    if not text or text.lower() == IMMEDIATE:
        return None
    match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?", text)
    if not match:
        raise ValueError("start=%r : attendu %r ou une date ISO en heure système, par exemple "
                         "2026-10-13 06:00." % (start, IMMEDIATE))
    year, month, day, hour, minute, second = (int(g or 0) for g in match.groups())
    return datetime(year, month, day, hour, minute, second)


def validate_job_schedule(jobname: str, program: str, allowed_prefixes: Any, start: Any = IMMEDIATE,
                          period_hours: Any = 0, variant: str = "",
                          if_planned: str = "refuse") -> dict[str, Any]:
    """La garde AVANT tout appel : rend ``{jobname, program, variant, start,
    period_hours, if_planned, prefixes}`` normalisés, ou lève ``ValueError``
    en nommant ce qui manque."""
    prefixes = [p.upper() for p in as_name_list(allowed_prefixes, "allowed_prefixes")]
    if not prefixes:
        raise ValueError("Schedule Background Job refuse une liste blanche VIDE : allowed_prefixes est "
                         "obligatoire (préfixes ou noms des jobs que l'appelant a le droit de planifier).")
    name = str(jobname or "").strip().upper()
    if not name or len(name) > JOB_NAME_MAX:
        raise ValueError("nom de job %r : 1 à %d caractères." % (jobname, JOB_NAME_MAX))
    if not any(name.startswith(prefix) for prefix in prefixes):
        raise ValueError("Le job %r ne porte aucun préfixe de la liste blanche (%s) : planification "
                         "refusée avant tout appel." % (jobname, ", ".join(prefixes)))
    prog = str(program or "").strip().upper()
    if not prog or len(prog) > PROGRAM_MAX:
        raise ValueError("programme %r : 1 à %d caractères." % (program, PROGRAM_MAX))
    var = str(variant or "").strip().upper()
    if len(var) > VARIANT_MAX:
        raise ValueError("variante %r : au plus %d caractères." % (variant, VARIANT_MAX))
    try:
        hours = int(str(period_hours or 0).strip())
    except ValueError:
        raise ValueError("period_hours=%r : un nombre entier d'heures est attendu." % period_hours) from None
    if not 0 <= hours <= 99:
        raise ValueError("period_hours=%d : de 0 (job unique) à 99 heures." % hours)
    when = parse_start(start)
    if hours and when is None:
        raise ValueError("Un job périodique exige une date de départ (start=2026-10-13 06:00, heure "
                         "système) : aucun module XBP ne libère « tout de suite, puis toutes les N heures ».")
    mode = str(if_planned or "refuse").strip().lower()
    if mode not in IF_PLANNED:
        raise ValueError("if_planned=%r : attendu %s." % (if_planned, " ou ".join(IF_PLANNED)))
    return {"jobname": name, "program": prog, "variant": var, "start": when, "period_hours": hours,
            "if_planned": mode, "prefixes": prefixes}


def schedule_header(start: datetime, period_hours: int = 0) -> tuple[dict[str, str], dict[str, str]]:
    """L'en-tête ``BP20HEAD`` et le masque ``BP20HMSK`` de
    ``BAPI_XBP_JOB_HEADER_MODIFY`` : date de départ, et périodicité s'il y
    en a une. Le masque ne porte que ``STARTCOND`` (le seul champ qu'il a)."""
    header = {"SDLSTRTDT": start.strftime("%Y%m%d"), "SDLSTRTTM": start.strftime("%H%M%S")}
    if period_hours:
        header.update({"PERIODIC": "X", "PRDHOURS": "%02d" % int(period_hours)})
    return header, {"STARTCOND": "X"}


def planned_runs(rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Les runs d'un nom qui attendent encore leur départ (``P``, ``S``)."""
    return [{"jobcount": str(r.get("JOBCOUNT", "")).strip(), "status": str(r.get("STATUS", "")).strip(),
             "scheduled_by": str(r.get("SDLUNAME", "")).strip(),
             "client": str(r.get("AUTHCKMAN", "")).strip()}
            for r in rows if str(r.get("STATUS", "")).strip() in PLANNED_STATUSES]


def planned_refusal(jobname: str, planned: list[dict[str, str]]) -> str:
    """Le refus nommé d'un doublon : un second run planifié du même nom
    tournerait deux fois (le collecteur de workload, par exemple)."""
    return ("Le job %s a déjà %d run(s) qui attend(ent) son départ (%s) : planification refusée pour ne "
            "pas le doubler ; if_planned=keep rend le run existant s'il est celui demandé." % (
                jobname, len(planned), ", ".join(
                    "%s/%s par %s, mandant %s" % (p["jobcount"], p["status"], p["scheduled_by"] or "?",
                                                  p["client"] or "?") for p in planned)))


def _number(row: Mapping[str, Any], field: str) -> int:
    return int(str(row.get(field) or "").strip() or 0)


def period_hours_of(row: Mapping[str, Any]) -> Optional[int]:
    """La période d'un run en heures entières : 0 pour un job unique, ``None``
    quand elle ne s'écrit pas ainsi (minutes, mois, événement périodique)."""
    if str(row.get("PERIODIC") or "").strip() != "X":
        return 0
    hours = _number(row, "PRDHOURS") + 24 * (_number(row, "PRDDAYS") + 7 * _number(row, "PRDWEEKS"))
    if not hours or _number(row, "PRDMINS") or _number(row, "PRDMONTHS"):
        return None
    return hours


def planned_start(row: Mapping[str, Any]) -> Optional[datetime]:
    """La date et l'heure système du départ prévu ; ``None`` pour un run sans
    date (il attend un événement ou un autre job)."""
    date, time = (str(row.get(field) or "").strip() for field in ("SDLSTRTDT", "SDLSTRTTM"))
    return datetime.strptime(date + (time or "000000"), "%Y%m%d%H%M%S") if date.strip("0") else None


def _step(program: Any, variant: Any) -> str:
    name, var = str(program or "").strip(), str(variant or "").strip()
    return "%s variante %s" % (name, var) if var else name


def step_users(steps: Sequence[Mapping[str, Any]]) -> list[str]:
    """Les utilisateurs SAP sous lesquels les étapes d'un run s'exécutent (``AUTHCKNAM``)."""
    return sorted({str(step.get("AUTHCKNAM") or "").strip().upper() for step in steps} - {""})


def planned_gaps(row: Mapping[str, Any], steps: Sequence[Mapping[str, Any]],
                 wanted: Mapping[str, Any], now: Optional[datetime] = None,
                 client: str = "", step_user: str = "") -> list[str]:
    """Ce qui empêche un run déjà planifié d'être celui que l'on demande : il ne
    partirait pas, il tourne dans un autre mandant que ``client`` ou sous un autre
    utilisateur que ``step_user`` (l'un et l'autre tus quand ils sont vides), il
    exécute autre chose, ou il part à un autre moment. ``now`` est l'heure du
    serveur, lue pour une demande de départ immédiat.

    Le prochain départ d'un job périodique avance à chaque exécution, et un job gardé
    conserve son rythme : l'écart se dit (`rhythm_difference`), il ne refuse pas."""
    gaps = []
    if str(row.get("STATUS") or "").strip() == "P":
        gaps.append("statut P (sans condition de départ : il ne partirait jamais)")
    owner = str(row.get("AUTHCKMAN") or "").strip()
    if client and owner not in ("", client):
        gaps.append("dans le mandant %s, %s demandé" % (owner, client))
    users = step_users(steps)
    if step_user and users not in ([], [step_user.strip().upper()]):
        gaps.append("exécuté par %s, %s demandé" % (", ".join(users), step_user.strip().upper()))
    asked = _step(wanted["program"], wanted["variant"])
    found = [_step(step.get("PROGNAME"), step.get("VARIANT")) for step in steps]
    if found != [asked]:
        gaps.append("exécute %s, %s demandé" % (" puis ".join(found) or "aucun programme", asked))
    period, start = period_hours_of(row), planned_start(row)
    when: Optional[datetime] = wanted["start"]
    if period is None:
        gaps.append("période qui ne s'écrit pas en heures entières")
    elif start is None:
        gaps.append("sans date de départ (il attend un événement ou un autre job)")
    elif when is None:
        if now is None or start > now:
            gaps.append("départ %s, immédiat demandé" % start)
    elif not (wanted["period_hours"] and period) and start != when:
        gaps.append("départ %s, %s demandé" % (start, when))
    return gaps


def rhythm_difference(row: Mapping[str, Any], wanted: Mapping[str, Any]) -> str:
    """En quoi un run gardé ne se répète pas comme demandé, vide quand il le fait : une
    autre période, ou la même décalée (toutes les heures à 35 au lieu de l'heure pile)."""
    period, asked = period_hours_of(row), wanted["period_hours"]
    start, when = planned_start(row), wanted["start"]
    same = period == asked and not (period and start and when
                                    and (start - when).total_seconds() % (period * 3600))
    return "" if same else "prochain départ %s, période de %s heure(s) ; demandé : %s, %s heure(s)" % (
        start, period, when or "immédiat", asked)
