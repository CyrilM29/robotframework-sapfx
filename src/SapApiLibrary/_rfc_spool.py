"""Mixin du *spool* d'un job de fond par le canal RFC : du pas de job à la
demande de spool, puis au contenu, par deux voies XBP indépendantes.

Né de la fiche scénario 9 (A4H, 2026-10-01) : la bibliothèque savait
attendre un job et lire son journal, rien de ce qu'il IMPRIME. Les modules
qui le lisent à l'écran (``RSPO_RETURN_ABAP_SPOOLJOB``) ne sont pas
appelables à distance ; l'interface XBP, elle, l'est, et offre deux lectures
qui ne partagent ni leur clé ni leur format :

- `Read Job Spool` : par le pas de job (``BAPI_XBP_JOB_SPOOLLIST_READ``),
  lignes CADRÉES ;
- `Read Spool Request` : par le numéro de spool
  (``BAPI_XBP_GET_SPOOL_AS_DAT``), lignes TABULÉES.

`Get Job Spool Requests` fait le lien (``TBTCP-LISTIDENT`` puis ``TSP01``).
Un pas qui n'a rien imprimé n'a PAS de spool (``XM/E/063``), ce qui n'est
pas un spool vide : `Read Job Spool` lève alors une exception dédiée et
`Job Step Should Have No Spool` le constate par deux sources. Logique pure
dans ``sapfx_common.spool``. Typed.
"""
from __future__ import annotations

from typing import Any, Optional

from robot.api import logger

from sapfx_common.argument_types import SpoolIdInput
from sapfx_common import background_jobs, bapi_return, rfc_reads, spool
from sapfx_common.robot_args import as_optional_int

from ._rfc_job_schedule import RfcJobScheduleKeywords


class RfcSpoolKeywords(RfcJobScheduleKeywords):
    """Mixin de :class:`SapApiLibrary` : le spool d'un job, lu par RFC."""

    def get_job_spool_requests(self, jobname: str, jobcount: str,
                               alias: str = "default") -> list[dict[str, Any]]:
        """Liste les étapes d'un job de fond et ce que chacune a imprimé.

        Un programme lancé en job n'affiche rien : sa liste part dans le spool, la file d'impression
        de SAP (transaction SP01), sous un numéro. Ce keyword donne ces numéros. Pour lire le
        contenu, `Read Job Spool` ou `Read Spool Request`.

        Arguments :
        - ``jobname`` : le nom du job.
        - ``jobcount`` : le numéro de l'exécution, que rendent `Schedule Background Job` et `Get
          Background Job Run`.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).

        Rend une liste, un dictionnaire par étape, dans l'ordre : ``step`` (à partir de 1),
        ``program``, ``variant``, ``user``, ``spool_id``, ``owner``, ``client``, ``created_at`` et
        ``title``. ``spool_id`` vaut ``None`` quand l'étape n'a rien imprimé.

        ``created_at`` est à l'heure du serveur, alors que SP01 affiche celle du fuseau de
        l'utilisateur : ne pas les comparer. ``title`` coupe le nom du programme ; c'est ``program``
        qui fait foi.

        Échoue quand l'exécution n'existe pas, et quand une liste a été imprimée puis supprimée de
        SAP.

        Exemple :
        | ${run}=    `Get Background Job Run`    SAPFX_JOB_20261001_130542    alias=a4h
        | ${steps}=    `Get Job Spool Requests`    ${run}[jobname]    ${run}[jobcount]    alias=a4h
        | Should Be Equal    ${steps}[0][program]    SHOWCOLO
        """
        jobname = background_jobs.job_name(jobname)
        options = rfc_reads.build_options([("JOBNAME", jobname), ("JOBCOUNT", str(jobcount))])
        steps = self.read_rfc_table("TBTCP", list(spool.STEP_FIELDS),
                                    alias=alias, options=options)
        if not steps:
            raise AssertionError(
                "Aucun pas pour le job %s/%s dans TBTCP : run inexistant "
                "(vérifier le JOBCOUNT par Get Background Job Run)."
                % (jobname, jobcount))
        entries = []
        for step in sorted(steps, key=lambda row: int(str(row.get("STEPCOUNT", "0")).strip() or 0)):
            spool_id = spool.spool_id_of(step.get("LISTIDENT"))
            spool_row = None
            if spool_id is not None:
                rows = self.read_rfc_table(
                    "TSP01", list(spool.SPOOL_FIELDS), alias=alias,
                    options=["RQIDENT EQ %d" % spool_id])
                if not rows:
                    raise AssertionError(spool.missing_spool_message(
                        jobname, str(jobcount), step))
                spool_row = rows[0]
            entries.append(spool.describe_step_spool(step, spool_row))
        return entries

    def read_job_spool(self, jobname: str, jobcount: str, step: int = 1,
                       alias: str = "default",
                       external_user: Optional[str] = None) -> dict[str, Any]:
        """Lit la liste qu'une étape de job de fond a imprimée.

        Le moyen de vérifier ce qu'un programme a vraiment fait : un job terminé peut très bien
        avoir imprimé une erreur. Quand on connaît le numéro de la liste plutôt que le job, prendre
        `Read Spool Request`.

        Arguments :
        - ``jobname`` : le nom du job.
        - ``jobcount`` : le numéro de l'exécution, que rendent `Schedule Background Job` et `Get
          Background Job Run`.
        - ``step`` : l'étape à lire, comptée à partir de 1 (la première par défaut).
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``external_user`` : le demandeur annoncé à l'interface des jobs ; par défaut,
          l'utilisateur de la connexion.

        Rend un dictionnaire : ``lines`` (les lignes telles qu'elles s'impriment, cadres compris),
        ``line_count`` et ``non_blank_lines``, le nombre de lignes qui portent du texte. `Lines
        Should Contain In Order` vérifie leur contenu.

        Échoue quand l'étape n'a rien imprimé : une liste vide ferait croire à une liste sans
        contenu. Pour vérifier qu'il n'y a rien, prendre `Job Step Should Have No Spool`. Échoue
        aussi quand l'étape n'existe pas, en donnant celles du job.

        Exemple :
        | ${run}=    `Get Background Job Run`    SAPFX_JOB_20261001_130542    alias=a4h
        | ${spool}=    `Read Job Spool`    ${run}[jobname]    ${run}[jobcount]    step=1    alias=a4h
        | Should Be True    ${spool}[non_blank_lines] > 0
        """
        step_number = spool.step_number(step)
        jobname = background_jobs.job_name(jobname)
        user = self._xbp_external_user(alias, external_user)
        with self._xbp_session(alias):
            result, failing = self._call_xbp(
                "BAPI_XBP_JOB_SPOOLLIST_READ", alias, JOBNAME=jobname,
                JOBCOUNT=str(jobcount), STEP_NUMBER=step_number,
                EXTERNAL_USER_NAME=user)
        identities = {bapi_return.message_identity(m) for m in failing}
        if spool.XM_NO_SPOOL_FOR_STEP in identities:
            raise spool.JobStepWithoutSpoolError(
                "Le pas %d du job %s/%s n'a produit AUCUN spool (%s) : ce n'est "
                "pas un spool vide, le programme n'a rien imprimé."
                % (step_number, jobname, jobcount, spool.XM_NO_SPOOL_FOR_STEP))
        if spool.XM_STEP_NOT_IN_JOB in identities:
            steps = [str(row.get("STEPCOUNT", "")).strip() for row in self.read_rfc_table(
                "TBTCP", ["STEPCOUNT"], alias=alias, options=rfc_reads.build_options(
                    [("JOBNAME", jobname), ("JOBCOUNT", str(jobcount))]))]
            raise spool.JobStepNotFoundError(
                "Le job %s/%s n'a pas de pas %d (%s) ; pas existants : %s."
                % (jobname, jobcount, step_number, spool.XM_STEP_NOT_IN_JOB,
                   ", ".join(sorted(steps, key=lambda v: int(v or 0))) or "aucun"))
        if failing:
            raise AssertionError(bapi_return.format_bapi_failure(
                "BAPI_XBP_JOB_SPOOLLIST_READ", failing, rollback_hint=False))
        lines = spool.normalize_spool_lines(result.get("SPOOL_LIST"))
        return spool.spool_summary(lines)

    def get_spool_request_attributes(self, spool_id: SpoolIdInput, alias: str = "default",
                                     external_user: Optional[str] = None
                                     ) -> dict[str, Any]:
        """Lit la fiche d'une liste imprimée dans SAP : propriétaire, titre, nombre de pages, date.

        Le spool est la file d'impression de SAP (transaction SP01), où chaque liste porte un
        numéro. `Get Job Spool Requests` donne ceux d'un job. Pour le contenu, prendre `Read Spool
        Request`.

        Arguments :
        - ``spool_id`` : le numéro de la liste.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``external_user`` : le demandeur annoncé à l'interface des jobs ; par défaut,
          l'utilisateur de la connexion.

        Rend un dictionnaire : ``spool_id``, ``client``, ``owner``, ``title``, ``pages`` (le nombre
        de pages que SAP déclare), ``created_at`` (à l'heure du serveur), ``device`` (l'imprimante),
        ``doc_type``, ``size`` (en octets) et ``language``.

        Échoue quand aucune liste ne porte ce numéro. SAP supprime les listes anciennes : lire celle
        d'un test pendant le test.

        Exemple :
        | ${attributes}=    `Get Spool Request Attributes`    ${steps}[0][spool_id]    alias=a4h
        | Should Be Equal As Integers    ${attributes}[pages]    1
        """
        # `TSP01-RQAPPRULE` portait aussi le nombre de pages, mais son libellé au dictionnaire est «
        # Number of add protection rule » : ce n'est pas une source, `SPOPAGES` l'est.
        number = spool.spool_id_argument(spool_id)
        user = self._xbp_external_user(alias, external_user)
        with self._xbp_session(alias):
            result, failing = self._call_xbp(
                "BAPI_XBP_GET_SPOOL_ATTRIBUTES", alias, SPOOL_REQUEST=number,
                EXTERNAL_USER_NAME=user)
        self._raise_spool_refusal(number, failing, "BAPI_XBP_GET_SPOOL_ATTRIBUTES")
        return spool.describe_spool_attributes(result.get("SPOOL_ATTR") or {})

    def _raise_spool_refusal(self, number: int, failing: list[dict[str, Any]],
                             function_name: str, declared: int = 0) -> None:
        identities = {bapi_return.message_identity(m) for m in failing}
        if spool.XM_INVALID_SPOOL in identities:
            raise spool.InvalidSpoolRequestError(
                "Le spool %d n'existe pas (%s)." % (number, spool.XM_INVALID_SPOOL))
        if spool.XM_PAGE_OUT_OF_RANGE in identities:
            raise spool.SpoolPageOutOfRangeError(
                "La plage demandée du spool %d commence après sa dernière page "
                "(%s) ; pages déclarées : %s." % (number, spool.XM_PAGE_OUT_OF_RANGE,
                                                  declared or "?"))
        if failing:
            raise AssertionError(bapi_return.format_bapi_failure(
                function_name, failing, rollback_hint=False))

    def read_spool_request(self, spool_id: SpoolIdInput, first_page: int = 1,
                           last_page: int = 0, alias: str = "default",
                           external_user: Optional[str] = None,
                           verify_complete: bool = False
                           ) -> dict[str, Any]:
        """Lit une liste imprimée dans SAP, par son numéro.

        Le spool est la file d'impression de SAP (transaction SP01). `Get Job Spool Requests` donne
        les numéros d'un job ; `Read Job Spool` lit la même liste à partir du job, avec ses cadres.

        Arguments :
        - ``spool_id`` : le numéro de la liste.
        - ``first_page``, ``last_page`` : les pages à lire, comptées à partir de 1. Par défaut, de
          la première à la dernière (``last_page=0``).
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``external_user`` : le demandeur annoncé à l'interface des jobs ; par défaut,
          l'utilisateur de la connexion.
        - ``verify_complete`` : ``True`` échoue si la liste n'a pas été lue en entier. Le keyword
          relit alors la dernière page et la compare à la fin de ce qu'il a reçu.

        Rend un dictionnaire :
        - ``lines`` : les lignes, dont les colonnes sont séparées par des tabulations ;
        - ``cells`` : les mêmes lignes découpées en cellules, sans les lignes vides ;
        - ``line_count`` et ``non_blank_lines`` : le nombre de lignes, et de celles qui portent du
          texte ;
        - ``declared_pages``, ``first_page``, ``last_page`` : les pages que SAP déclare, et celles
          qui ont été lues ;
        - ``complete`` : vrai quand on a demandé toutes les pages ;
        - ``content_verified`` : vrai quand ``verify_complete`` a prouvé la lecture, ``None`` sans
          lui ;
        - ``spool_id`` : le numéro.

        Échoue quand le numéro n'existe pas, et quand les pages demandées sont inversées ou
        dépassent la dernière.

        Exemple :
        | ${spool}=    `Read Spool Request`    ${steps}[0][spool_id]    alias=a4h    verify_complete=True
        | Should Be True    ${spool}[complete]
        """
        number = spool.spool_id_argument(spool_id)
        first = as_optional_int(first_page, "first_page")
        first = 1 if first is None else first
        last = as_optional_int(last_page, "last_page") or 0
        spool.validate_page_range(first, last)
        user = self._xbp_external_user(alias, external_user)
        verify = str(verify_complete).strip().lower() in ("1", "true", "yes", "on")
        with self._xbp_session(alias):
            declared = self.get_spool_request_attributes(number, alias, user)["pages"]
            spool.check_page_range_against_declared(first, last, declared)
            result, failing = self._call_xbp(
                "BAPI_XBP_GET_SPOOL_AS_DAT", alias, SPOOL_REQUEST=number,
                FIRST_PAGE=first, LAST_PAGE=last, EXTERNAL_USER_NAME=user)
            self._raise_spool_refusal(number, failing, "BAPI_XBP_GET_SPOOL_AS_DAT", declared)
            lines = spool.normalize_spool_lines(result.get("SPOOL_LIST"))
            summary = spool.spool_summary(lines)
            summary.update(spool_id=number, cells=spool.split_dat_cells(lines))
            summary.update(spool.page_coverage(first, last, declared))
            summary["content_verified"] = None
            if verify:
                if not summary["complete"]:
                    raise AssertionError(
                        "Lecture du spool %d NON complète : pages %d à %d sur %d "
                        "déclarées." % (number, first, summary["last_page"], declared))
                tail_result, tail_failing = self._call_xbp(
                    "BAPI_XBP_GET_SPOOL_AS_DAT", alias, SPOOL_REQUEST=number,
                    FIRST_PAGE=declared, LAST_PAGE=declared, EXTERNAL_USER_NAME=user)
                self._raise_spool_refusal(number, tail_failing,
                                          "BAPI_XBP_GET_SPOOL_AS_DAT", declared)
                tail = spool.normalize_spool_lines(tail_result.get("SPOOL_LIST"))
                if not spool.last_page_is_suffix(lines, tail):
                    raise AssertionError(
                        "Lecture du spool %d NON complète : la page %d relue seule "
                        "(%d lignes) ne termine pas la lecture entière (%d lignes), "
                        "la réponse a été amputée." % (number, declared, len(tail),
                                                       len(lines)))
                summary["content_verified"] = True
        return summary

    def job_step_should_have_no_spool(self, jobname: str, jobcount: str,
                                      step: int = 1, alias: str = "default",
                                      external_user: Optional[str] = None
                                      ) -> dict[str, Any]:
        """Vérifie qu'une étape de job de fond n'a rien imprimé.

        Utile pour un programme qui ne doit rien signaler, ou pour distinguer « rien imprimé » d'une
        lecture ratée. La réponse vient de deux endroits, le journal des jobs et l'interface de
        lecture du spool (la file d'impression de SAP), qui doivent être d'accord.

        Arguments :
        - ``jobname`` : le nom du job.
        - ``jobcount`` : le numéro de l'exécution, que rendent `Schedule Background Job` et `Get
          Background Job Run`.
        - ``step`` : l'étape à vérifier, comptée à partir de 1 (la première par défaut).
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``external_user`` : le demandeur annoncé à l'interface des jobs ; par défaut,
          l'utilisateur de la connexion.

        Rend un dictionnaire : ``step``, ``program`` et ``message_id``, l'identifiant du message par
        lequel SAP confirme.

        Échoue quand l'étape a imprimé une liste, en donnant son numéro (à lire avec `Read Job
        Spool`), quand elle n'existe pas, et quand les deux sources se contredisent. Attendre la fin
        du job avant de vérifier : jusque-là, l'étape peut encore imprimer.

        Exemple :
        | ${run}=    `Get Background Job Run`    SAPFX_JOB_20261001_131002    alias=a4h
        | `Job Step Should Have No Spool`    ${run}[jobname]    ${run}[jobcount]    step=1    alias=a4h
        """
        step_number = spool.step_number(step)
        entries = self.get_job_spool_requests(jobname, jobcount, alias)
        entry = next((e for e in entries if e["step"] == step_number), None)
        if entry is None:
            raise AssertionError("Le job %s/%s n'a pas de pas %d (pas : %s)."
                                 % (jobname, jobcount, step_number,
                                    [e["step"] for e in entries]))
        if entry["spool_id"] is not None:
            raise AssertionError("Le pas %d du job %s/%s porte le spool %d."
                                 % (step_number, jobname, jobcount, entry["spool_id"]))
        try:
            content = self.read_job_spool(jobname, jobcount, step_number,
                                          alias, external_user)
        except spool.JobStepWithoutSpoolError:
            return {"step": step_number, "program": entry["program"],
                    "message_id": spool.XM_NO_SPOOL_FOR_STEP}
        raise AssertionError(
            "TBTCP ne porte aucun spool pour le pas %d du job %s/%s, mais XBP "
            "en a rendu %d lignes : les deux sources se contredisent."
            % (step_number, jobname, jobcount, content["line_count"]))

    def spool_request_should_not_exist(self, spool_id: SpoolIdInput,
                                       alias: str = "default",
                                       external_user: Optional[str] = None
                                       ) -> dict[str, Any]:
        """Vérifie qu'aucune liste imprimée ne porte ce numéro dans SAP.

        Sert à prouver qu'une liste a bien été supprimée. La réponse vient de deux endroits, la
        table du spool (la file d'impression de SAP, transaction SP01) et l'interface qui le lit,
        qui doivent être d'accord.

        Arguments :
        - ``spool_id`` : le numéro de la liste.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``external_user`` : le demandeur annoncé à l'interface des jobs ; par défaut,
          l'utilisateur de la connexion.

        Rend un dictionnaire : ``spool_id`` et ``message_id``, l'identifiant du message par lequel
        SAP confirme.

        Échoue quand la liste existe, et quand les deux sources se contredisent.

        Exemple :
        | `Spool Request Should Not Exist`    999999999    alias=a4h
        """
        number = spool.spool_id_argument(spool_id)
        if self.read_rfc_table("TSP01", ["RQIDENT"], alias=alias,
                               options=["RQIDENT EQ %d" % number]):
            raise AssertionError("Le spool %d existe dans TSP01." % number)
        try:
            self.read_spool_request(number, alias=alias, external_user=external_user)
        except spool.InvalidSpoolRequestError:
            return {"spool_id": number, "message_id": spool.XM_INVALID_SPOOL}
        raise AssertionError("Le spool %d est absent de TSP01 mais XBP l'a lu : "
                             "les deux sources se contredisent." % number)

    def lines_should_contain_in_order(self, lines: Any, *markers: Any,
                                      same_line: bool = False) -> list[dict[str, Any]]:
        """Vérifie que des textes apparaissent dans des lignes, dans l'ordre donné.

        Pour contrôler une liste imprimée sans dépendre du nombre exact de lignes. Le keyword
        travaille sur ce qu'on lui donne et n'appelle pas SAP.

        Arguments :
        - ``lines`` : le résultat de `Read Job Spool` ou de `Read Spool Request`, ou une liste de
          textes. Les lignes que ``Read Abap List`` et ``Read Abap List Rows`` rendent dans
          SapEccLibrary conviennent aussi.
        - ``markers`` : les textes à trouver, au moins un, majuscules et minuscules comprises. Une
          partie de ligne suffit.
        - ``same_line`` : par défaut, chaque texte doit être sur une ligne plus basse que le
          précédent. ``True`` accepte aussi la même ligne, plus à droite.

        Rend une liste, un dictionnaire par texte trouvé : ``marker``, ``line`` et ``column``,
        comptés à partir de 0.

        Échoue sur le premier texte qui manque, et dit s'il est absent ou présent au mauvais
        endroit. Choisir des noms techniques, de programme ou de champ : un titre change avec la
        langue de l'utilisateur.

        Exemple :
        | ${spool}=    `Read Job Spool`    ${run}[jobname]    ${run}[jobcount]    alias=a4h
        | `Lines Should Contain In Order`    ${spool}[lines]    COL_BACKGROUND    COL_HEADING    COL_NORMAL
        """
        source = lines.get("lines", []) if isinstance(lines, dict) else lines
        wanted: list[str] = []
        for marker in markers:
            if isinstance(marker, (list, tuple)):
                wanted.extend(str(m) for m in marker)
            else:
                wanted.append(str(marker))
        if not wanted:
            raise ValueError("Lines Should Contain In Order : aucun marqueur donné.")
        texts = spool.lines_text(source)
        result = spool.find_in_order(texts, wanted,
                                     same_line=str(same_line).strip().lower()
                                     in ("1", "true", "yes", "on"))
        if result["missing"]:
            raise AssertionError(spool.format_order_failure(result, len(texts)))
        logger.info("%d marqueurs trouvés dans l'ordre sur %d lignes."
                    % (len(wanted), len(texts)))
        return result["found"]
