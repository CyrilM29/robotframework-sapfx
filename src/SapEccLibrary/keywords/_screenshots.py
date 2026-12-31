"""Mixin captures d'écran : la fenêtre SAP active en image.

Le canal VISUEL de la perception, sans fichier intermédiaire (MCP-safe) :
`Get Screenshot As Base64` (``HardCopyToMemory``, MIME re-vérifié par magic
bytes) et `Log Screenshot` (data-URI inline dans le log Robot autoporteur).

Aussi la capture SUR ERREUR (`Take Screenshot`, `Enable/Disable Screenshots
On Error`), dérivée de robotframework-sapguilibrary 1.2.1 (Copyright Frank
van der Kuur, Apache License 2.0, voir NOTICE), absorbée et réécrite pour
SAPFX le 2026-10-06, noms et signatures inchangés. L'amont passait par la
bibliothèque Screenshot de Robot Framework, qui photographie l'ÉCRAN
ENTIER : tout ce que le bureau affichait partait dans le log, et la fenêtre
SAP n'y était pas forcément. La capture vise désormais la fenêtre SAP
active (`SapWindowScreenshot`), et une capture impossible ne masque jamais
l'erreur qu'elle accompagne.

Extrait de ``_perception.py`` (convention #13) : la perception texte
(signature, carte, fenêtres) reste là-bas, les assertions visuelles dans
``_visual.py``, la sentinelle dans ``_watch.py``.
"""
import base64
import os
import re
from typing import TYPE_CHECKING, Any, Literal

from pythoncom import com_error
from robot.api import logger
from robot.libraries.BuiltIn import BuiltIn, RobotNotRunningError
from robot.utils import get_link_path

from sapfx_common.caller_context import current_keyword_frames, is_direct_call, swallowing_wrapper

# Codes de l'énumération GuiImageType de l'API SAP GUI Scripting. Le format
# RÉEL du buffer retourné est re-vérifié par magic bytes (_sniff_mime) : le
# MIME annoncé ne dépend jamais du seul code demandé.
_IMAGE_TYPE_CODES = {"bmp": 0, "jpeg": 1, "jpg": 1, "png": 2, "gif": 3}

_MAGIC_MIMES = (
    (b"\x89PNG", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"BM", "image/bmp"),
    (b"GIF8", "image/gif"),
)
_MIME_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/bmp": "bmp",
                    "image/gif": "gif"}


def _sniff_mime(data, fallback="image/png"):
    """MIME réel d'un buffer image par ses magic bytes (l'énumération
    GuiImageType a varié selon les versions, on ne lui fait pas confiance)."""
    for magic, mime in _MAGIC_MIMES:
        if data[:len(magic)] == magic:
            return mime
    return fallback


def _as_bytes(raw):
    """Buffer COM -> bytes : l'API retourne selon les versions un ``bytes``
    direct ou un SAFEARRAY (tuple d'entiers, parfois signés)."""
    if isinstance(raw, (bytes, bytearray, memoryview)):
        return bytes(raw)
    return bytes(b & 0xFF for b in raw)


def _robot_variable(name):
    """Valeur d'une variable Robot, ``None`` hors exécution Robot (tests
    unitaires, ``--replay`` du recorder)."""
    try:
        return BuiltIn().get_variable_value(name)
    except RobotNotRunningError:
        return None


class SapWindowScreenshot:
    """La capture sur erreur : la fenêtre SAP ACTIVE (modal compris) écrite en
    PNG dans le dossier des captures (``screenshot_directory`` à l'import, à
    défaut ``${OUTPUT DIR}``) et jointe au log. Jamais une exception : une
    capture impossible (aucune session, SAP GUI sans ``HardCopyToMemory``,
    disque plein) est journalisée et rend ``None``, parce qu'elle accompagne
    toujours une autre erreur, qu'elle ne doit pas remplacer."""

    def __init__(self, window_provider, directory=None):
        self._window_provider = window_provider
        self.directory = None
        if directory is not None:
            self.set_screenshot_directory(directory)

    def set_screenshot_directory(self, path):
        """Fixe (et crée au besoin) le dossier des captures ; retourne
        l'ancien, ``None`` pour le dossier de sortie de Robot."""
        previous = self.directory
        self.directory = os.path.abspath(str(path))
        os.makedirs(self.directory, exist_ok=True)
        return previous

    def take_screenshot(self, name="sap-screenshot"):
        """Capture la fenêtre active ; chemin du fichier écrit, ou ``None``."""
        try:
            raw = self._window_provider().HardCopyToMemory(_IMAGE_TYPE_CODES["png"])
            data = _as_bytes(raw)
        except Exception as exc:                # noqa: BLE001 (accompagne une erreur)
            logger.info("Capture de la fenêtre SAP impossible (%s) : aucune image "
                        "jointe." % exc)
            return None
        extension = _MIME_EXTENSIONS.get(_sniff_mime(data), "png")
        directory = self.directory or _robot_variable("${OUTPUT DIR}") or os.getcwd()
        try:
            path = self._free_path(directory, name, extension)
            with open(path, "wb") as handle:
                handle.write(data)
        except OSError as exc:
            logger.info("Capture de la fenêtre SAP non écrite (%s)." % exc)
            return None
        log_file = _robot_variable("${LOG FILE}")
        base = os.path.dirname(log_file) if log_file and log_file != "NONE" else directory
        link = get_link_path(path, base)
        logger.info('<a href="%s"><img src="%s" width="800px"></a>' % (link, link),
                    html=True)
        return path

    @staticmethod
    def _free_path(directory, name, extension):
        """``<dossier>/<nom>_<n>.<ext>`` au premier ``n`` libre ; le nom est
        réduit à des caractères sûrs (aucun chemin ne passe par lui)."""
        stem = re.sub(r"[^\w.-]", "_", os.path.basename(str(name))).strip("._")
        stem = stem or "sap-screenshot"
        os.makedirs(directory, exist_ok=True)
        index = 1
        while True:
            path = os.path.join(directory, "%s_%d.%s" % (stem, index, extension))
            if not os.path.exists(path):
                return path
            index += 1


class ScreenshotKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Lecture seule : capture la
    fenêtre active en mémoire, ne modifie aucun écran."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        session: Any

    def get_screenshot_as_base64(self, image_format: Literal["png", "jpeg", "jpg", "bmp", "gif"] = "png"):
        """Photographie la fenêtre SAP active et rend l'image sous forme de texte, sans écrire de
        fichier.

        Le base64 est une façon d'écrire une image avec des lettres et des chiffres, pour la glisser
        dans un rapport HTML, un message ou un appel d'API. Pour voir l'image dans le journal de
        Robot Framework, `Log Screenshot` est plus direct ; pour un fichier, prendre `Take
        Screenshot`.

        Arguments :
        - ``image_format`` : ``png`` par défaut, sinon ``jpeg``, ``jpg``, ``bmp`` ou ``gif``.

        Rend un texte long, le contenu de l'image en base64. Seule la fenêtre SAP est photographiée,
        jamais le reste du bureau, et elle peut être cachée derrière une autre. Quand une fenêtre
        est ouverte par-dessus l'écran SAP, c'est elle.

        Échoue quand aucune session n'est ouverte, ou quand SAP GUI est trop ancien pour rendre
        l'image.

        Exemple :
        | ${image}=    `Get Screenshot As Base64`
        | Should Start With    ${image}    iVBORw0KGgo
        """
        fmt = str(image_format).strip().lower()
        type_code = _IMAGE_TYPE_CODES.get(fmt, _IMAGE_TYPE_CODES["png"])
        try:
            raw = self.session.ActiveWindow.HardCopyToMemory(type_code)
        except (AttributeError, com_error) as exc:
            raise AssertionError(
                "HardCopyToMemory indisponible (aucune session ouverte, ou SAP GUI "
                "trop ancien) : %s" % exc) from exc
        return base64.b64encode(_as_bytes(raw)).decode("ascii")

    def log_screenshot(self, message=""):
        """Ajoute au journal de Robot Framework une image de la fenêtre SAP active.

        L'image est écrite dans ``log.html`` même : le journal s'envoie seul, sans dossier d'images
        à côté. Pratique pour garder une preuve à un moment choisi du test. Pour un fichier à part,
        prendre `Take Screenshot`.

        Arguments :
        - ``message`` : un texte affiché au-dessus de l'image ; rien par défaut.

        Rend le type de l'image, ``image/png``. L'écran part tel quel dans le journal, avec les
        données qu'il affiche : y penser avant de le partager. Échoue quand aucune session n'est
        ouverte.

        Exemple :
        | ${mime}=    `Log Screenshot`    SE16 initial screen
        | Should Be Equal    ${mime}    image/png
        """
        b64 = self.get_screenshot_as_base64()
        mime = _sniff_mime(base64.b64decode(b64))
        html = '<img src="data:%s;base64,%s" style="max-width:100%%;">' % (mime, b64)
        if message:
            html = "%s<br>%s" % (message, html)
        logger.info(html, html=True)
        return mime

    # -- capture sur erreur ------------------------------------------------------

    def take_screenshot(self, screenshot_name="sap-screenshot"):
        """Enregistre une image de la fenêtre SAP active dans un fichier, et la montre dans le journal.

        C'est aussi ce que font les keywords de la bibliothèque quand ils échouent. Pour une image
        dans le journal sans fichier à côté, prendre `Log Screenshot`.

        Arguments :
        - ``screenshot_name`` : le début du nom du fichier, ``sap-screenshot`` par défaut. Un numéro
          s'ajoute, pour ne jamais écraser une image : ``sap-screenshot_1.png``.

        Rend le chemin du fichier. Il est écrit dans le dossier de sortie de Robot Framework, sauf
        choix contraire à l'import de la bibliothèque (``screenshot_directory``) ou par `Set
        Screenshot Directory`.

        Ce keyword n'échoue jamais, même quand il n'a rien enregistré : il rend alors ``None``. Cela
        arrive après `Disable Screenshots On Error`, qui coupe aussi les images demandées ici, et
        quand aucune session n'est ouverte. Pour une preuve dont le test dépend, vérifier le chemin
        rendu ou prendre `Log Screenshot`, qui échoue.

        Exemple :
        | `Enable Screenshots On Error`
        | ${path}=    `Take Screenshot`    se16-initial
        | Should End With    ${path}    .png
        """
        if not getattr(self, "take_screenshots", False):
            return None
        frames = current_keyword_frames()
        on_error = not is_direct_call(frames, "Take Screenshot")
        if on_error:
            wrapper = swallowing_wrapper(frames or [])
            if wrapper:
                logger.debug("Capture sur erreur omise : l'échec est attendu par "
                             "`%s`." % wrapper)
                return None
        path = self.screenshot.take_screenshot(screenshot_name)
        if path and on_error:
            self._error_screenshot_paths().append(path)
        return path

    def _error_screenshot_paths(self):
        paths = getattr(self, "_error_screenshots", None)
        if paths is None:
            paths = self._error_screenshots = []
        return paths

    def get_error_screenshots(self):
        """Liste les images que la bibliothèque a enregistrées parce qu'un keyword a échoué.

        Dans une suite toute verte, la liste devrait être vide. Une image y signale un échec
        rattrapé quelque part, dans un ``TRY`` par exemple : un keyword échoue pour rien, et le
        journal montre une erreur que personne n'attend. `Element Is Present`, qui répond vrai ou
        faux sans échouer, est souvent la correction.

        Rend la liste des chemins, dans l'ordre, depuis le début de la suite. N'y sont pas : les
        images demandées par `Take Screenshot`, et les échecs attendus sous ``Run Keyword And Return
        Status``, ``Run Keyword And Ignore Error`` ou ``Run Keyword And Expect Error``, qui
        n'enregistrent rien.

        La liste est vide aussi quand les images sont coupées par `Disable Screenshots On Error` :
        elle ne prouve alors rien.

        Exemple :
        | ${captures}=    `Get Error Screenshots`
        | Should Be Empty    ${captures}
        """
        # garde d'une campagne verte ; un registre de capacités passait 21/21 en laissant 9 captures
        # d'échecs rattrapés.
        return list(self._error_screenshot_paths())

    def set_screenshot_directory(self, path):
        """Choisit le dossier où la bibliothèque enregistre ses images de l'écran SAP.

        Vaut pour `Take Screenshot` et pour les images prises quand un keyword échoue. Le même
        réglage existe à l'import de la bibliothèque, sous le nom ``screenshot_directory`` ; ce
        keyword le change en cours de suite.

        Arguments :
        - ``path`` : le dossier, créé s'il n'existe pas. Un texte vide (``${EMPTY}``) revient au
          dossier de sortie de Robot Framework.

        Rend l'ancien dossier, ou un texte vide si c'était celui de Robot Framework : le garder dans
        une variable et le redonner au keyword suffit à remettre le réglage. Échoue quand le dossier
        ne peut pas être créé.

        Exemple :
        | ${previous}=    `Set Screenshot Directory`    ${OUTPUT DIR}/captures
        | `Enable Screenshots On Error`
        | ${path}=    `Take Screenshot`    se16-initial
        | `Set Screenshot Directory`    ${previous}
        """
        # sous rf-mcp, le dossier de sortie de Robot est un dossier temporaire du serveur ;
        # l'argument d'import, figé pour la session, ne suffisait pas.
        if not str(path or "").strip():
            previous = self.screenshot.directory
            self.screenshot.directory = None
            return previous or ""
        return self.screenshot.set_screenshot_directory(path) or ""

    def enable_screenshots_on_error(self):
        """Demande une image de la fenêtre SAP à chaque keyword de la bibliothèque qui échoue.

        C'est déjà le réglage de départ, sauf si la bibliothèque a été importée avec
        ``screenshots_on_error`` à faux. Le keyword sert donc à rétablir les images après `Disable
        Screenshots On Error`.

        L'image montre l'écran au moment de l'échec, souvent un message ou une fenêtre que le test
        n'attendait pas. Elle apparaît dans le journal, à côté de l'erreur, et son fichier va dans
        le dossier choisi par `Set Screenshot Directory`. `Get Error Screenshots` liste celles de la
        suite.

        Exemple :
        | `Disable Screenshots On Error`
        | ${absent}=    Run Keyword And Return Status    `Element Should Be Present`    wnd[0]/usr/txtABSENT
        | `Enable Screenshots On Error`
        """
        self.take_screenshots = True

    def disable_screenshots_on_error(self):
        """Arrête d'enregistrer une image de l'écran SAP quand un keyword échoue.

        Utile autour d'un passage où l'échec est prévu et rattrapé par un ``TRY``. C'est inutile
        sous ``Run Keyword And Return Status``, ``Run Keyword And Ignore Error`` et ``Run Keyword
        And Expect Error``, qui n'enregistrent déjà rien. Pour savoir seulement si un élément est
        là, `Element Is Present` évite l'échec lui-même.

        Le réglage dure jusqu'à `Enable Screenshots On Error` ou la fin de la suite. Il coupe aussi
        `Take Screenshot`, qui ne fait alors plus rien et ne le dit pas. `Log Screenshot` et `Get
        Screenshot As Base64` continuent de marcher.

        Exemple :
        | `Disable Screenshots On Error`
        | ${absent}=    Run Keyword And Return Status    `Element Should Be Present`    wnd[0]/usr/txtABSENT
        | `Enable Screenshots On Error`
        """
        self.take_screenshots = False

    def _active_window_for_capture(self):
        """La fenêtre que photographie la capture sur erreur (la plus haute de
        la pile : un modal ouvert est ce qu'il faut voir)."""
        return self.session.ActiveWindow

    # -- screenshot annoté (Set-of-Mark : boîtes numérotées + légende) ---------


