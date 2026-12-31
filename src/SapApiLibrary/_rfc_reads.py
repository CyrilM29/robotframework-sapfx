"""Mixin des lectures de PREUVES d'exploitation par le canal RFC.

La famille que `Read Rfc Table` débloque (backlog 2.2, ouverte le
2026-08-29) : `Read Change Documents` (CDHDR/CDPOS, l'assertion d'audit
qu'aucun OSS SAP ne propose), `Get Idoc Status` (EDIDC/EDIDS),
`Read Application Log` (BALHDR, comptes par sévérité) et `Get Job Log`
(chaîne XBP). Logique pure dans ``sapfx_common.rfc_reads``.

Caveat commun, à écrire une fois : ``RFC_READ_TABLE`` n'est pas officiellement
libéré par SAP, sa ligne est bornée à 512 octets, et l'autorisation ``S_RFC``
est souvent restreinte en production ; le repli est toujours l'écran (SE16,
SLG1, WE02, SM37), que ce dépôt sait déjà piloter.

Extrait de ``_rfc.py`` avant d'y entrer (convention #13).
"""
from __future__ import annotations

from typing import Any, Optional

from sapfx_common.argument_types import OptionalIdocNumberInput
from sapfx_common import idoc_status, rfc_reads
from sapfx_common.robot_args import OptionalNameListInput, as_name_list

from ._http import _as_bool
from ._xbp import XbpSessionMixin


class RfcReadKeywords(XbpSessionMixin):
    """Mixin de :class:`SapApiLibrary` : les lectures de preuves du canal RFC."""

    def read_change_documents(self, object_class: str,
                              object_id: Optional[str] = None,
                              alias: str = "default",
                              username: Optional[str] = None,
                              date_from: Optional[str] = None,
                              tcode: Optional[str] = None,
                              include_items: bool = True,
                              rowcount: int = 0) -> list[dict[str, Any]]:
        """Lit l'historique des modifications d'un objet SAP : qui a changé quoi, quand et par quelle
        transaction.

        SAP écrit un document de modification quand on change certains objets, un partenaire ou un
        article par exemple. À prendre pour prouver qu'une modification a laissé sa trace. `Filter
        Change Documents` filtre ensuite le résultat.

        Arguments :
        - ``object_class`` : la famille d'objets : ``BUPA_BUP`` pour un partenaire, ``MATERIAL``
          pour un article.
        - ``object_id`` : l'objet, avec ses zéros de tête : ``0000000001``. Toujours le donner quand
          on le connaît : sans lui ni aucun autre critère, toute la famille est lue. Respecter ses
          majuscules et ses minuscules.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``username`` et ``tcode`` : ne garder qu'un utilisateur ou une transaction.
        - ``date_from`` : ne rien lire avant cette date, ``AAAAMMJJ`` ou ``AAAA-MM-JJ``.
        - ``include_items`` : faux pour se passer du détail des champs.
        - ``rowcount`` : le nombre de documents au plus ; 0 les lit tous.

        Rend une liste de documents, vide quand rien ne correspond. Chacun porte ``CHANGENR`` (son
        numéro), ``USERNAME``, ``UDATE``, ``UTIME``, ``TCODE``, ``OBJECTCLAS``, ``OBJECTID``,
        ``CHANGE_IND`` et ``items``, le détail. Un élément du détail porte la table (``TABNAME``),
        la clé de la ligne (``TABKEY``), le champ (``FNAME``), le geste (``CHNGIND``) et les deux
        valeurs (``VALUE_OLD``, ``VALUE_NEW``).

        Sur un SAP ECC, le détail est rangé dans une table que ce canal ne sait pas lire : si la
        lecture échoue, passer ``include_items=False``.

        Exemple :
        | ${documents}=    `Read Change Documents`    BUPA_BUP    object_id=0000000001    alias=a4h
        | Should Not Be Empty    ${documents}
        """
        # les postes sont lus en deux projections parce que VALUE_NEW et VALUE_OLD ensemble
        # dépassent le tampon de 512 octets de RFC_READ_TABLE (DATA_BUFFER_EXCEEDED, AD/E/559), un
        # code qui ne nomme pas la cause.
        family = str(object_class).strip().upper()
        options = rfc_reads.build_options([
            ("OBJECTCLAS", family), ("OBJECTID", object_id),
            ("USERNAME", rfc_reads.sap_name(username)), ("TCODE", rfc_reads.sap_name(tcode))])
        if date_from is not None:
            rfc_reads.append_clause(options, "UDATE GE '%s'"
                                    % rfc_reads.normalize_date(date_from, "date_from"))
        headers = self.read_rfc_table(
            "CDHDR", ["OBJECTCLAS", "OBJECTID", "CHANGENR", "USERNAME",
                      "UDATE", "UTIME", "TCODE", "CHANGE_IND"],
            alias=alias, options=options, rowcount=int(rowcount))
        if not _as_bool(include_items) or not headers:
            return rfc_reads.attach_change_items(headers, [])
        # sans l'objet mais avec un autre critère, seuls les postes des documents retenus : lire
        # ceux de toute la famille pour n'en garder que quelques-uns peut durer des minutes
        narrowed = object_id is None and (len(options) > 1 or int(rowcount) > 0)
        numbers = list(dict.fromkeys(h["CHANGENR"] for h in headers)) if narrowed else None
        key_fields = list(rfc_reads.CHANGE_ITEM_KEY)
        items: list[dict[str, str]] = []
        for item_options in rfc_reads.change_item_options(family, object_id, numbers):
            new_rows, old_rows = (
                self.read_rfc_table("CDPOS", [*key_fields, value], alias=alias, options=item_options)
                for value in ("VALUE_NEW", "VALUE_OLD"))
            items += rfc_reads.merge_change_items(new_rows, old_rows)
        return rfc_reads.attach_change_items(headers, items)

    def filter_change_documents(self, documents: Any, since: Any = None,
                                tcode: Any = None, change_ind: Any = None,
                                table: Any = None, key_suffix: Any = None,
                                fields: OptionalNameListInput = None, indicator: Any = None,
                                all_fields: bool = False) -> list[dict[str, Any]]:
        """Ne garde, parmi des documents de modification déjà lus, que ceux qui portent le changement
        cherché.

        À poser après `Read Change Documents`. Le filtrage se fait dans le test, sans nouvel appel à
        SAP.

        Arguments :
        - ``documents`` : la liste rendue par `Read Change Documents`.
        - ``since`` : un numéro de document ; seuls les suivants sont gardés. `Latest Change Number`
          le donne avant le geste.
        - ``tcode`` : la transaction qui a fait le changement.
        - ``change_ind`` : l'indicateur du document lui-même (``CHANGE_IND``), ``U`` pour une mise à
          jour.
        - ``table`` : la table modifiée, ``BUT000`` par exemple.
        - ``key_suffix`` : la fin de la clé de la ligne modifiée. La clé commence par le mandant,
          donc on compare sa fin.
        - ``fields`` : les champs modifiés, en liste ou séparés par des virgules ; un seul d'entre
          eux suffit.
        - ``indicator`` : le geste sur la ligne : ``I`` pour un ajout, ``U`` pour une modification,
          ``D`` ou ``E`` pour une suppression.
        - ``all_fields`` : vrai pour exiger que tous les champs de ``fields`` aient été modifiés.

        Rend la liste des documents retenus, chacun avec son détail complet. ``table``,
        ``key_suffix``, ``fields`` et ``indicator`` doivent être vrais pour une même ligne du
        détail.

        Le keyword n'échoue pas quand rien ne correspond : il rend une liste vide, à vérifier par
        ``Should Not Be Empty``. Des documents lus avec ``include_items=False`` n'ont pas de détail,
        et ces quatre critères ne trouvent alors rien.

        Exemple :
        | ${documents}=    `Read Change Documents`    BUPA_BUP    object_id=0000000001    alias=a4h
        | ${roles_added}=    `Filter Change Documents`    ${documents}    table=BUT100    indicator=I
        | Should Not Be Empty    ${roles_added}
        """
        return rfc_reads.select_change_documents(
            documents, since=since, tcode=tcode, change_ind=change_ind,
            table=table, key_suffix=key_suffix,
            fields=as_name_list(fields, "fields"), indicator=indicator,
            all_fields=_as_bool(all_fields))

    def latest_change_number(self, documents: Any) -> int:
        """Rend le numéro du document de modification le plus récent d'une liste.

        SAP numérote ses documents de modification dans l'ordre. Prendre ce numéro avant le geste à
        vérifier, relire les documents après, puis le passer à `Filter Change Documents` dans
        ``since`` : il ne reste que ce que le geste a produit. Comparer des heures obligerait à
        tenir compte de l'écart entre l'horloge du poste et celle du serveur.

        Arguments :
        - ``documents`` : la liste rendue par `Read Change Documents`. Elle peut être vide.

        Rend un nombre entier, 0 quand la liste est vide : dans ce cas, tous les documents lus
        ensuite seront nouveaux.

        Exemple :
        | ${documents}=    `Read Change Documents`    BUPA_BUP    object_id=0000000001    alias=a4h
        | ${latest}=    `Latest Change Number`    ${documents}
        | Should Be True    ${latest} > 0
        """
        return rfc_reads.latest_change_number(documents)

    def get_idoc_status(self, alias: str = "default",
                        docnum: OptionalIdocNumberInput = None,
                        message_type: Optional[str] = None,
                        idoc_type: Optional[str] = None,
                        direction: Optional[str] = None,
                        date_from: Optional[str] = None,
                        include_history: bool = False,
                        rowcount: int = 0) -> dict[str, Any]:
        """Dit où en sont des IDocs : partis, reçus, en erreur ou en cours.

        Un IDoc est un message que SAP échange avec un autre système, une commande ou une facture
        par exemple. Son avancement est un code à deux chiffres, que le keyword lit et classe. Pour
        attendre qu'un IDoc arrive à destination, prendre `Wait For Idoc Status`.

        Arguments :
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`). C'est le
          premier argument : nommer tous les autres, ``docnum=5`` par exemple.
        - ``docnum`` : le numéro d'un IDoc, avec ou sans ses zéros de tête.
        - ``message_type`` et ``idoc_type`` : le type de message et le type d'IDoc.
        - ``direction`` : ``1`` pour les IDocs sortants, ``2`` pour les entrants.
        - ``date_from`` : ne rien lire avant cette date, ``AAAAMMJJ`` ou ``AAAA-MM-JJ``.
        - ``include_history`` : vrai pour ajouter à chaque IDoc la suite de ses statuts, sous
          ``history``.
        - ``rowcount`` : le nombre d'IDocs au plus ; 0 les lit tous.

        Rend un dictionnaire à deux entrées. ``idocs`` est la liste trouvée : numéro (``DOCNUM``),
        statut (``STATUS``), sens, type, partenaires, date, et ``category``. ``counts`` donne le
        nombre d'IDocs par catégorie : ``success``, ``error``, ``in_progress``, ou ``unmapped`` pour
        un code que la bibliothèque ne connaît pas et ne compte donc jamais comme un succès.

        Quand aucun IDoc ne correspond, le keyword n'échoue pas : vérifier que ``idocs`` n'est pas
        vide avant de conclure que ``counts`` ne porte aucune erreur.

        Exemple :
        | ${status}=    `Get Idoc Status`    alias=a4h    docnum=5    include_history=True
        | Should Be Equal    ${status}[idocs][0][STATUS]    03
        """
        options = rfc_reads.build_options([
            ("DOCNUM", docnum), ("MESTYP", rfc_reads.sap_name(message_type)),
            ("IDOCTP", rfc_reads.sap_name(idoc_type)), ("DIRECT", direction)])
        if date_from is not None:
            rfc_reads.append_clause(options, "CREDAT GE '%s'"
                                    % rfc_reads.normalize_date(date_from, "date_from"))
        rows = self.read_rfc_table(
            "EDIDC", ["DOCNUM", "STATUS", "DIRECT", "MESTYP", "IDOCTP",
                      "SNDPRN", "RCVPRN", "CREDAT", "CRETIM"],
            alias=alias, options=options, rowcount=int(rowcount))
        idocs: list[dict[str, Any]] = []
        for row in rows:
            idoc: dict[str, Any] = dict(row)
            idoc["category"] = rfc_reads.classify_idoc_status(row.get("STATUS", ""))
            idocs.append(idoc)
        if _as_bool(include_history) and idocs:
            history_options: list[str] = []
            for idoc in idocs:
                clause = "DOCNUM EQ '%s'" % str(idoc["DOCNUM"]).strip()
                history_options.append(
                    clause if not history_options else "OR " + clause)
            history = self.read_rfc_table(
                "EDIDS", list(idoc_status.HISTORY_FIELDS),
                alias=alias, options=history_options)
            by_docnum: dict[str, list[dict[str, str]]] = {}
            for entry in history:
                by_docnum.setdefault(str(entry.get("DOCNUM", "")), []).append(entry)
            for idoc in idocs:
                idoc["history"] = by_docnum.get(str(idoc["DOCNUM"]), [])
        return {"idocs": idocs,
                "counts": rfc_reads.summarize_idoc_statuses(rows)}

    def read_application_log(self, log_object: Optional[str] = None,
                             subobject: Optional[str] = None,
                             external_number: Optional[str] = None,
                             alias: str = "default",
                             user: Optional[str] = None,
                             date_from: Optional[str] = None,
                             with_problems_only: bool = False,
                             rowcount: int = 0) -> dict[str, Any]:
        """Compte les erreurs et les avertissements que des traitements SAP ont écrits dans le journal
        d'application.

        Beaucoup de programmes SAP y rangent leurs messages ; on le lit à l'écran par la transaction
        SLG1. À prendre après un traitement pour vérifier qu'il n'a rien signalé. Le keyword donne
        le nombre de messages par gravité, pas leur texte : pour le lire, ouvrir SLG1 avec le numéro
        du journal.

        Arguments :
        - ``log_object`` et ``subobject`` : le domaine du journal et son sous-domaine, comme dans
          SLG1.
        - ``external_number`` : l'identifiant que le programme donne à son journal, avec ses
          majuscules et ses minuscules.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``user`` : l'utilisateur qui a lancé le traitement.
        - ``date_from`` : ne rien lire avant cette date, ``AAAAMMJJ`` ou ``AAAA-MM-JJ``.
        - ``with_problems_only`` : vrai pour ne garder que les journaux avec une erreur ou un
          abandon.
        - ``rowcount`` : le nombre de journaux au plus ; 0 les lit tous.

        Rend un dictionnaire à deux entrées. ``headers`` est la liste des journaux : numéro
        (``LOGNUMBER``), domaine, date, heure, auteur, programme, et ses nombres de messages
        ``total``, ``abort``, ``error``, ``warning``, ``info`` et ``success``. ``totals`` additionne
        ces nombres.

        Zéro erreur peut aussi vouloir dire qu'aucun journal n'a été trouvé : vérifier d'abord que
        ``headers`` n'est pas vide.

        Exemple :
        | ${logs}=    `Read Application Log`    log_object=RSTT    alias=a4h    rowcount=3
        | Should Not Be Empty    ${logs}[headers]
        """
        # les textes des messages sont compressés dans BALDAT, illisibles par RFC_READ_TABLE ; le
        # keyword ne rend donc que des comptes.
        options = rfc_reads.build_options([
            ("OBJECT", rfc_reads.sap_name(log_object)), ("SUBOBJECT", rfc_reads.sap_name(subobject)),
            ("EXTNUMBER", external_number), ("ALUSER", rfc_reads.sap_name(user))])
        if date_from is not None:
            rfc_reads.append_clause(options, "ALDATE GE '%s'"
                                    % rfc_reads.normalize_date(date_from, "date_from"))
        if _as_bool(with_problems_only):
            rfc_reads.append_clause(options,
                                    "( MSG_CNT_E GT 0 OR MSG_CNT_A GT 0 )")
        rows = self.read_rfc_table(
            "BALHDR", ["LOGNUMBER", "OBJECT", "SUBOBJECT", "EXTNUMBER",
                       "ALDATE", "ALTIME", "ALUSER", "ALPROG", "MSG_CNT_AL",
                       "MSG_CNT_A", "MSG_CNT_E", "MSG_CNT_W", "MSG_CNT_I",
                       "MSG_CNT_S"],
            alias=alias, options=options, rowcount=int(rowcount))
        headers = [rfc_reads.normalize_log_header(row) for row in rows]
        return {"headers": headers,
                "totals": rfc_reads.summarize_log_headers(headers)}

    def get_job_log(self, jobname: str, jobcount: str,
                    alias: str = "default",
                    external_user: Optional[str] = None) -> list[dict[str, str]]:
        """Lit le journal d'un job de fond : les messages écrits pendant son exécution.

        Un job de fond est un programme que SAP exécute sans écran (transaction SM37). Son journal
        dit comment l'exécution s'est passée, et pourquoi elle a échoué. Le résultat imprimé du
        programme est ailleurs : `Read Job Spool`. Pour attendre la fin du job, prendre `Wait For
        Background Job`.

        Arguments :
        - ``jobname`` : le nom du job.
        - ``jobcount`` : le numéro de l'exécution. Un même nom de job a souvent tourné plusieurs
          fois ; `Get Background Job Run` donne ce numéro.
        - ``alias`` : la connexion RFC à utiliser (voir `Donner un nom à une connexion`).
        - ``external_user`` : le nom que SAP note comme demandeur de la lecture. Sans lui,
          l'utilisateur de la connexion.

        Rend une liste de dictionnaires, un par message, dans l'ordre du journal, avec la date,
        l'heure, le texte et l'identifiant du message. Vérifier cet identifiant (``MSGID`` et
        ``MSGNO``) : le texte change avec la langue.

        Échoue si cette exécution n'existe pas.

        Exemple :
        | ${run}=    `Get Background Job Run`    SAPFX_JOB_20261001_130542    alias=a4h
        | ${log}=    `Get Job Log`    ${run}[jobname]    ${run}[jobcount]    alias=a4h
        | Should Not Be Empty    ${log}
        """
        # BP_JOBLOG_READ n'est pas appelable à distance (CALL_FUNCTION_NOT_REMOTE), d'où la chaîne
        # XBP.
        external_user = self._xbp_external_user(alias, external_user)
        with self._xbp_session(alias):
            result = self.call_bapi(
                "BAPI_XBP_JOB_JOBLOG_READ", alias=alias,
                JOBNAME=str(jobname), JOBCOUNT=str(jobcount),
                EXTERNAL_USER_NAME=str(external_user))
        return rfc_reads.normalize_job_log_lines(result.get("JOB_PROTOCOL", []))
