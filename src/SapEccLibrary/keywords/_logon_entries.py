"""Mixin *connexions enregistrées dans SAP Logon* : les lister, et nommer les voisines d'une
description refusée par `Open Connection`.

La lecture se fait dans les fichiers de configuration de SAP Logon, jamais dans sa fenêtre :
elle marche avant qu'il soit lancé. Logique pure dans ``sapfx_common.sap_logon_entries``.
"""
import os
from typing import Any

from robot.api import logger

from sapfx_common.sap_logon_entries import (
    landscape_files,
    read_landscape,
    select_entries,
    unknown_entry_hint,
)

_OPTIONS = r"Software\SAP\SAPLogon\Options"


def _logon_option(name: str) -> str:
    """Une option de SAP Logon, vide quand elle n'est pas posée. SAP Logon lit la ruche de
    l'utilisateur, puis celle du poste (Administration Guide § 10.2.36), où un SAP GUI 32 bits
    a la sienne."""
    try:
        import winreg  # absent hors de Windows, où la bibliothèque s'importe pour sa documentation
    except ImportError:
        return ""
    for hive, view in ((winreg.HKEY_CURRENT_USER, 0), (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY),
                       (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY)):
        try:
            with winreg.OpenKey(hive, _OPTIONS, 0, winreg.KEY_READ | view) as key:
                value = os.path.expandvars(str(winreg.QueryValueEx(key, name)[0])).strip()
        except OSError:
            continue
        if value:
            return value
    return ""


def _read_file(path: str) -> bytes:
    with open(path, "rb") as handle:
        return handle.read()


class LogonEntryKeywords:
    """Mixin composé dans :class:`SapEccLibrary` : les connexions enregistrées du poste."""

    def list_sap_logon_connections(self, name: str = "*") -> list[dict[str, Any]]:
        """Liste les systèmes enregistrés dans SAP Logon sur ce poste, avec le nom exact que demande
        `Open Connection`.

        À prendre quand `Open Connection` ne trouve pas une entrée, ou pour écrire une suite qui
        s'adapte au poste. La liste vient des fichiers de configuration de SAP Logon, elle s'obtient
        donc sans le lancer. Pour savoir ce qui est ouvert, et non ce qui est enregistré, prendre
        `Get Open Sap Gui Connections`.

        Arguments :
        - ``name`` : un filtre sur le nom de l'entrée, sans tenir compte des majuscules. ``*``
          remplace une suite de caractères, ``?`` un seul : ``A4H*`` garde tout ce qui commence par
          ``A4H``. Sans lui, toutes les entrées.

        Rend une liste de dictionnaires, un par entrée, avec toujours les mêmes clés, vides quand
        elles sont sans objet :
        - ``name`` : le nom à donner à `Open Connection` ;
        - ``system_id`` : l'identifiant du système, trois caractères ;
        - ``server`` : l'hôte et le port, pour une connexion directe ;
        - ``logon_group`` et ``message_server`` : pour une connexion par groupe, où SAP choisit le
          serveur ;
        - ``router`` : la route par un routeur SAP, son mot de passe masqué ;
        - ``snc`` : vrai quand la connexion est chiffrée par SNC, la sécurité réseau de SAP ;
        - ``file`` : le fichier qui porte l'entrée.

        La liste est vide quand rien n'est enregistré : `Open Connection By String` se passe
        d'entrée. Un fichier de configuration servi par un serveur web n'est pas lu ; ses entrées
        manquent, et un avertissement le nomme.

        Exemple :
        | ${connections}=    `List Sap Logon Connections`    name=A4H*
        | `Open Connection`    ${connections}[0][name]
        | `Element Should Be Present`    wnd[0]/usr/txtRSYST-BNAME
        """
        landscape = self._logon_landscape()
        if landscape["unread"]:
            logger.warn("Fichier(s) de connexions SAP Logon non lu(s), leurs entrées manquent à la "
                        "liste : %s." % ", ".join(landscape["unread"]))
        return select_entries(landscape["entries"], name)

    def _logon_landscape(self) -> dict[str, Any]:
        return read_landscape(landscape_files(dict(os.environ), _logon_option), _read_file)

    def _unknown_logon_entry_hint(self, name: str) -> str:
        """Complète un refus d'`Open Connection` ; n'en est jamais la cause."""
        try:
            return unknown_entry_hint(name, self._logon_landscape())
        except Exception:  # noqa: BLE001 (indice de confort : le refus d'origine doit sortir)
            return ""
