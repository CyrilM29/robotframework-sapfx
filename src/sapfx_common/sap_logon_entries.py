"""Les connexions enregistrées dans SAP Logon, lues dans ses fichiers de configuration.

`Open Connection` désigne une entrée par sa description exacte, et SAP GUI refuse une
description inconnue par une erreur COM muette : ni la liste, ni l'entrée voisine. L'API
Scripting n'expose pas cette liste ; les fichiers « SAP UI Landscape » (XML), eux, la portent.
Où SAP Logon les cherche et ce qu'ils contiennent : SAP Frontend Installation Guide § 2.4,
SAP GUI Administration Guide § 10.2.36, SAP UI Landscape Configuration Guide § 3.2.

Ce que SAP Logon 8.00 en fait, mesuré le 2026-12-29 en ouvrant chaque entrée :

* une entrée n'existe que si un élément d'espace de travail (``Item``) du MÊME fichier la
  désigne ; un service seul est refusé, et ne figure donc pas dans la liste ;
* une inclusion est suivie, celle d'un fichier inclus aussi ; une adresse RELATIVE ne l'est pas ;
* le ``SAPUILandscapeGlobal.xml`` voisin n'est pas lu d'office, contrairement au guide.

Limites écrites : un fichier servi par HTTP n'est pas lu (il est NOMMÉ dans ``unread``), ni
l'ancien ``saplogon.ini`` d'un SAP GUI antérieur à la 7.40. Lecture seule.
"""
from __future__ import annotations

import difflib
import fnmatch
import os
import re
import xml.etree.ElementTree as ET
from typing import Any, Callable
from urllib.parse import unquote, urlparse, urlsplit, urlunsplit

LOCAL_FILE = "SAPUILandscape.xml"
ENVIRONMENT_VARIABLE = "SAPLOGON_LSXML_FILE"
_REMOTE = re.compile(r"(?i)^https?:")
_ROUTER_PASSWORD = re.compile(r"(?i)(/[PW]/)[^/]*")


def landscape_files(environ: dict, registry: Callable[[str], str]) -> list[str]:
    """Les fichiers de tête, dans l'ordre où SAP Logon les prend. ``registry`` rend une valeur
    des options de SAP Logon, ou une chaîne vide."""
    named = environ.get(ENVIRONMENT_VARIABLE, "").strip().strip('"')
    if named:
        return [named]
    folder = registry("PathConfigFilesLocal") or os.path.join(environ.get("APPDATA", ""), "SAP", "Common")
    files = [os.path.join(folder, LOCAL_FILE)]
    server = registry("LandscapeFileOnServer") or registry("CoreLandscapeFileOnServer")
    return files + ([server] if server else [])


def read_landscape(files: list[str], read: Callable[[str], bytes]) -> dict[str, Any]:
    """``{'entries': [...], 'files': [...], 'unread': [...]}`` : les connexions SAP GUI des
    fichiers et de leurs inclusions, chacun lu une fois, et ceux qui n'ont pas pu l'être."""
    queue = [_local_path(name) for name in files]
    seen: list[str] = []
    unread: list[str] = []
    services: dict[str, tuple[ET.Element, str]] = {}
    known: dict[str, ET.Element] = {}
    while queue:
        path = queue.pop(0)
        if os.path.normcase(path) in (os.path.normcase(done) for done in seen + unread):
            continue
        try:
            if _REMOTE.match(path) or not os.path.isabs(path):
                raise OSError("SAP Logon lit une adresse HTTP à notre place, et ignore un chemin relatif")
            root = ET.fromstring(read(path))
        except (OSError, ET.ParseError):
            unread.append(path)
            continue
        seen.append(path)
        queue.extend(_local_path(str(node.get("url"))) for node in root.iter("Include") if node.get("url"))
        for node in list(root.iter("Messageserver")) + list(root.iter("Router")):
            known.setdefault(str(node.get("uuid")), node)
        offered = {node.get("serviceid") for node in root.iter("Item")}
        for node in root.iter("Service"):
            if node.get("type") == "SAPGUI" and node.get("name") and node.get("uuid") in offered:
                services.setdefault(str(node.get("uuid")), (node, path))
    return {"entries": [_entry(node, path, known) for node, path in services.values()],
            "files": seen, "unread": [readable_address(address) for address in unread]}


def select_entries(entries: list[dict], pattern: str) -> list[dict]:
    """Les entrées dont la description répond au motif (``*`` et ``?``, casse ignorée). Les
    crochets d'une description (« A4H [PUBLIC] ») sont des caractères comme les autres."""
    wanted = pattern.replace("[", "[[]").casefold()
    return [entry for entry in entries if fnmatch.fnmatchcase(entry["name"].casefold(), wanted)]


def unknown_entry_hint(name: str, landscape: dict[str, Any]) -> str:
    """Ce qu'il faut ajouter au refus d'une description. Bien enregistrée, elle est refusée par
    un SAP Logon qui tournait déjà : il ne lit ses fichiers qu'à son lancement (mesuré le
    2026-12-29, SAP GUI 8.00), et la liste, elle, lit ceux d'aujourd'hui."""
    names = [entry["name"] for entry in landscape["entries"]]
    if name in names:
        return (" It is saved in %s, but the SAP Logon that is running does not know it: it reads its files "
                "only when it starts. Close it and start it again."
                % landscape["entries"][names.index(name)].get("file", "a connection file"))
    if not names:
        return " No SAP GUI connection is saved for this user: use `Open Connection By String`."
    words = set(re.findall(r"\w+", name.casefold()))

    def likeness(saved: str) -> tuple[int, float]:
        folded = saved.casefold()
        return (len(words & set(re.findall(r"\w+", folded))),
                difflib.SequenceMatcher(None, name.casefold(), folded).ratio())

    close = [saved for saved in sorted(names, key=likeness, reverse=True)
             if likeness(saved)[0] or likeness(saved)[1] >= 0.5]
    return " %s: %s (%d saved, see `List Sap Logon Connections`)." % (
        "Closest saved descriptions" if close else "Saved descriptions",
        ", ".join("'%s'" % saved for saved in (close or names)[:3]), len(names))


def readable_address(address: str) -> str:
    """L'adresse d'un fichier de connexions, sans l'identifiant ni la requête qu'une adresse HTTP
    peut porter (``https://user:secret@hôte/f.xml?token=...``)."""
    parts = urlsplit(address)
    if parts.scheme.lower() not in ("http", "https"):
        return address
    return urlunsplit((parts.scheme, parts.netloc.rpartition("@")[2], parts.path, "", ""))


# Le code que SAP Logon rend quand le serveur d'une connexion ne répond pas (port fermé après
# deux secondes, hôte muet après dix ; mesuré le 2026-12-29, SAP GUI 8.00). Une description
# inconnue rend 1000, « SAP Logon connection entry not found ».
SERVER_DID_NOT_ANSWER = 605
UNKNOWN_ENTRY = 1000


def mask_router_password(text: Any) -> str:
    """Une chaîne de connexion sans le mot de passe de routeur qu'elle peut porter (``/P/...``)."""
    return _ROUTER_PASSWORD.sub(r"\1***", str(text))


def server_refusal(error: Any) -> str:
    """Ce que SAP Logon reproche à une connexion, vide quand il ne la connaît pas (code 1000) ou
    n'en dit rien. ``error`` : l'erreur COM, dont le détail porte le code et le texte de SAP."""
    details = next((part for part in getattr(error, "args", ()) if isinstance(part, tuple)), ())
    if not details or details[0] == UNKNOWN_ENTRY:
        return ""
    if details[0] == SERVER_DID_NOT_ANSWER:
        return ("the server did not answer. Check that the system is started and that its address and port "
                "are right.")
    return "SAP Logon refused it with code %s: %s" % (
        details[0], mask_router_password(next((part for part in details[2:3] if part), "no text")))


def _entry(node: ET.Element, path: str, known: dict[str, ET.Element]) -> dict[str, Any]:
    server = known.get(str(node.get("msid")))
    router = known.get(str(node.get("routerid")))
    balanced = node.get("mode", "0") == "0" and server is not None
    return {
        "name": str(node.get("name")),
        "system_id": node.get("systemid") or (server.get("name") if server is not None else "") or "",
        "server": "" if balanced else node.get("server", ""),
        "logon_group": node.get("server", "") if balanced else "",
        "message_server": server.get("host", "") if balanced and server is not None else "",
        "router": mask_router_password(router.get("router", "")) if router is not None else "",
        "snc": (node.get("sncop") or "0") not in ("0", "-1"),
        "file": path,
    }


def _local_path(name: str) -> str:
    """Le chemin de fichier d'une adresse ``file:`` ; une adresse HTTP reste telle quelle."""
    if _REMOTE.match(name):
        return name
    if name.casefold().startswith("file:"):
        parsed = urlparse(name)
        name = unquote(parsed.path)
        name = "//" + parsed.netloc + name if parsed.netloc else re.sub(r"^/(?=[A-Za-z]:)", "", name)
    return os.path.normpath(os.path.expandvars(name))
