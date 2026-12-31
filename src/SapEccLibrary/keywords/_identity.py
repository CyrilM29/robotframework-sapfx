"""Mixin *identité du système* : release, kernel et composants lus à l'écran.

Le miroir SAP GUI de `Get Rfc Connection Attributes` du canal RFC. Le modal « System:
Status » (programme ``SAPLSHSY``, dynpro ``700``) est le seul endroit où un
écran SAP GUI dit à quel système on parle : mandant, utilisateur, serveur
d'application (``hôte_SID_instance``), base de données ; son bouton « Other
Kernel Information » (dynpro ``701``) donne la release et le patch du kernel ;
son bouton « Details » ouvre « Installed Software », dont la grille des
composants porte ``SAP_BASIS`` et sa release. Relevé live le 2026-09-07 sur
A4H (SAP GUI 8.00) : tous ces champs ont des ids TECHNIQUES, et le menu
« System » est l'AVANT-DERNIER menu de la barre sur les six écrans sondés
(SESSION_MANAGER, SE16, SU01, SM37, SE38, SE11). L'entrée « Status... », elle,
est l'AVANT-DERNIÈRE du menu System, « Log Off » fermant la liste : c'est
l'ancre qui tient sur DEUX releases (754 : 13 entrées, Status en 11 ; 758 :
12 entrées, Status en 10, l'entrée « List » ayant disparu), là où l'indice 11
gravé le 2026-09-07 cliquait « Log Off » sur la 758 (mesuré le 2026-09-08 par
le registre de capacités de la seconde release). L'entrée est donc RÉSOLUE
avant d'être cliquée, doit ouvrir un dialogue (points de suspension, une
convention non localisée), et le dialogue atteint est VÉRIFIÉ structurellement
(champ ``txtSYST-MANDT`` présent) ; sinon l'échec nomme la voie manuelle.
Logique pure dans ``sapfx_common.system_identity`` et
``sapfx_common.menu_path``.
"""
from typing import TYPE_CHECKING, Any

from pythoncom import com_error
from robot.api import logger

from sapfx_common.menu_path import dialog_entry_before_last, menu_items_from_elements
from sapfx_common.system_identity import (
    ANCHOR_KEYS,
    COMPONENT_COLUMNS,
    KERNEL_FIELDS,
    STATUS_FIELDS,
    build_identity,
    describe_identity,
    expected_mismatches,
)

_STATUS_ANCHOR = "usr/txtSYST-MANDT"     # présent sur le seul dynpro SAPLSHSY/700
# Le statut RÉDUIT (dynpro SAPLSHSY/750) ne porte que les données du référentiel
# (transaction, programme, dynpro) : mesuré le 2026-10-14 pour un compte au rôle
# restreint sur la 758, sans échec d'autorisation au journal SU53.
_REPOSITORY_ANCHOR = "usr/txtSHKONTEXT-TCODE"
_KERNEL_BUTTON = "tbar[0]/btn[17]"       # « Other Kernel Information » (Shift+F5)
_KERNEL_ANCHOR = "usr/txtKINFOSTRUC-KERNEL_RELEASE"
_DETAILS_BUTTON = "usr/btnPRELINFO"      # « Details » -> « Installed Software »
_COMPONENTS_GRID = ("usr/tabsVERSDETAILS/tabpCOMP_VERS/"
                    "ssubDETAIL_SUBSCREEN:SAPLOCS_UI_CONTROLS:0301/"
                    "cntlSCV_CU_CONTROL/shellcont/shell")
_TRUTHY = ("1", "true", "yes", "on")


def _as_bool(value):
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in _TRUTHY


class SystemIdentityKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Suppose ``self.session`` connectée."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        def dismiss_modal_window(self, *args: Any, **kwargs: Any) -> Any: ...
        session: Any
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...

    def _element(self, element_id):
        try:
            return self.session.findById(element_id, False)
        except (AttributeError, com_error):
            return None

    def _describe_open_modal(self):
        """Titre et premiers textes du modal ``wnd[1]``, lus au mieux : la trace
        qui dit QUEL modal bloque (un avis de licence arrivé en retard n'appelle
        pas le même remède qu'un autre dialogue), jamais au prix du refus."""
        parts = []
        try:
            title = str(getattr(self._element("wnd[1]"), "Text", "") or "").strip()
        except (AttributeError, com_error):
            title = ""
        if title:
            parts.append("titre « %s »" % title)
        texts = []
        try:
            children = self._element("wnd[1]/usr").Children
            for index in range(min(int(children.Count), 12)):
                text = str(getattr(children.ElementAt(index), "Text", "") or "").strip()
                if text:
                    texts.append(text)
                if len(texts) >= 4:
                    break
        except (AttributeError, TypeError, ValueError, com_error):
            pass
        if texts:
            parts.append("textes : " + " | ".join(texts))
        return " ; ".join(parts) or "contenu illisible"

    def _read_fields(self, window, fields):
        """``{suffixe: texte}`` des champs de ``wnd[window]/usr/`` présents."""
        values = {}
        for suffix in fields:
            element = self._element("wnd[%s]/usr/%s" % (window, suffix))
            if element is not None:
                try:
                    values[suffix] = str(getattr(element, "Text", "") or "")
                except (AttributeError, com_error):
                    continue
        return values

    def open_system_status(self):
        """Ouvre la fenêtre « System: Status » de SAP GUI, celle qui dit sur quel système et sous quel
        utilisateur on est.

        Le menu est trouvé par sa position, donc dans toutes les langues de connexion. Pour lire ces
        informations sans s'occuper de la fenêtre, `Get System Identity` l'ouvre, la lit et la
        referme. Prendre `Open System Status` quand le test a besoin de la fenêtre elle-même : la
        photographier, ou y lire un champ que `Get System Identity` ne rend pas.

        Rend l'identifiant de l'entrée de menu choisie, ``wnd[0]/mbar/menu[5]/menu[10]`` par
        exemple. La fenêtre ouverte est ``wnd[1]`` ; elle bloque l'écran principal jusqu'à ce que
        `Dismiss Modal Window` la referme.

        Échoue quand une autre fenêtre est déjà ouverte par-dessus l'écran : la refermer d'abord.
        Échoue aussi quand la barre de menus ne suit pas la disposition standard de SAP ; `Select
        Menu Item`, avec les textes du menu, prend alors le relais. Un compte aux droits réduits
        peut voir une fenêtre sans la partie système : le keyword la referme et le dit.

        Exemple :
        | ${entry}=    `Open System Status`
        | `Element Should Be Present`    wnd[1]/usr/txtSYST-MANDT
        | `Dismiss Modal Window`
        """
        if self._element("wnd[1]") is not None:
            raise AssertionError(
                "Un modal (wnd[1]) est déjà ouvert (%s) : le refermer d'abord "
                "(Dismiss Modal Window) avant d'ouvrir System > Status."
                % self._describe_open_modal())
        items = menu_items_from_elements(self._screen_elements(), "wnd[0]")
        tops = sorted((item for item in items if item.depth == 1),
                      key=lambda item: item.positions[0])
        if len(tops) < 2:
            raise AssertionError(
                "La barre de menus de wnd[0] porte %d menu(s) : impossible d'y "
                "trouver le menu System (attendu avant-dernier)." % len(tops))
        system_menu = tops[-2]
        entries = [item for item in items
                   if item.depth == 2 and item.positions[0] == system_menu.positions[0]]
        candidate, reason = dialog_entry_before_last(entries)
        if candidate is None:
            raise AssertionError(
                "Le menu '%s' (%s) ne porte pas d'entrée « Status » résolvable : %s. "
                "Entrées perçues : %s. Ouvrir le statut par Select Menu Item avec le "
                "chemin de textes de la langue de session (« System > Status » en EN)."
                % (system_menu.text or system_menu.id, system_menu.id, reason,
                   ", ".join("%d=%s" % (e.positions[-1], e.text)
                             for e in sorted(entries, key=lambda e: e.positions[-1]))))
        target = candidate.id
        self.click_element(target)
        self.wait_until_busy_done()
        if self._element("wnd[1]/%s" % _STATUS_ANCHOR) is None:
            opened = self._element("wnd[1]") is not None
            reduced = opened and self._element("wnd[1]/%s" % _REPOSITORY_ANCHOR) is not None
            if opened:
                self.dismiss_modal_window(1)
            self.take_screenshot()
            if reduced:
                raise AssertionError(
                    "L'entrée %s a bien ouvert « System: Status », mais SANS sa section "
                    "système (pas de champ %s) : le dialogue ne montre que les données du "
                    "référentiel, comme pour un compte au rôle restreint (relevé sur la "
                    "758). La barre de menus est standard. Lire l'identité avec un compte "
                    "qui voit cette section, ou par RFC (Get Rfc Connection Attributes de "
                    "SapApiLibrary)." % (target, _STATUS_ANCHOR.split("/")[-1]))
            raise AssertionError(
                "L'entrée %s n'a pas ouvert le dialogue « System: Status » (%s) : "
                "cette barre de menus ne suit pas la disposition standard. Ouvrir "
                "le statut par Select Menu Item avec le chemin de textes de la "
                "langue de session." % (target, "un autre modal s'est ouvert et a "
                                        "été refermé" if opened else "aucun modal"))
        return target

    def _read_kernel(self, window, unread):
        button = self._element("wnd[%s]/%s" % (window, _KERNEL_BUTTON))
        if button is None:
            unread.append("kernel : bouton « Other Kernel Information » absent")
            return None
        try:
            button.press()
        except (AttributeError, com_error) as exc:
            unread.append("kernel : bouton refusé (%s)" % exc)
            return None
        self.wait_until_busy_done()
        popup = window + 1
        if self._element("wnd[%s]/%s" % (popup, _KERNEL_ANCHOR)) is None:
            unread.append("kernel : le popup « Kernel information » n'est pas apparu")
            if self._element("wnd[%s]" % popup) is not None:
                self.dismiss_modal_window(popup)
            return None
        fields = self._read_fields(popup, KERNEL_FIELDS)
        self.dismiss_modal_window(popup)
        return fields

    def _read_components(self, window, unread):
        button = self._element("wnd[%s]/%s" % (window, _DETAILS_BUTTON))
        if button is None:
            unread.append("composants : bouton « Details » absent")
            return None
        try:
            button.press()
        except (AttributeError, com_error) as exc:
            unread.append("composants : bouton refusé (%s)" % exc)
            return None
        self.wait_until_busy_done()
        popup = window + 1
        grid_id = "wnd[%s]/%s" % (popup, _COMPONENTS_GRID)
        if self._element(grid_id) is None:
            unread.append("composants : la grille « Installed Software » n'est pas apparue")
            if self._element("wnd[%s]" % popup) is not None:
                self.dismiss_modal_window(popup)
            return None
        try:
            rows = self.read_grid(grid_id, columns=list(COMPONENT_COLUMNS))
        finally:
            self.dismiss_modal_window(popup)
        return rows

    def get_system_identity(self, kernel: bool = True, components: bool = True):
        """Lit à l'écran l'identité du système SAP : son nom, son mandant, l'utilisateur, sa version.

        De quoi noter dans le journal sur quel système une suite a tourné, ou choisir un chemin
        selon la version. Le keyword ouvre les fenêtres de « System: Status », les lit et les
        referme. Pour faire échouer la suite quand la cible n'est pas la bonne, prendre `System
        Identity Should Be`.

        Arguments :
        - ``kernel`` : lire aussi le noyau, la couche technique sous les programmes ABAP. ``False``
          évite d'ouvrir une fenêtre de plus.
        - ``components`` : lire aussi les composants installés, qui donnent la version. ``False``
          gagne encore du temps, mais ``basis_release`` reste vide.

        Rend un dictionnaire, dont voici les clés les plus utiles :
        - ``system_id``, ``client``, ``user``, ``language`` ;
        - ``server_name``, ``application_host``, ``instance_number`` ;
        - ``product_version_text``, ``basis_release``, ``basis_sp_level`` : la version du système et
          son niveau de correctifs ;
        - ``kernel_release``, ``kernel_patch_level`` ;
        - ``components`` : une liste de dictionnaires, un par composant (``component``, ``release``,
          ``sp_level``) ;
        - ``unread``, ``missing_fields`` : ce qui n'a pas pu être lu.

        Une clé vide n'est donc pas une réponse de SAP : regarder ``unread`` et ``missing_fields``,
        qui disent ce qui manque. Échoue dans les mêmes cas qu'`Open System Status`.

        Exemple :
        | ${identity}=    `Get System Identity`
        | Should Be Equal    ${identity}[system_id]    A4H
        | Should Be Equal    ${identity}[basis_release]    754
        """
        self.open_system_status()
        window = 1
        unread: list[str] = []
        status = self._read_fields(window, STATUS_FIELDS)
        kernel_fields = self._read_kernel(window, unread) if _as_bool(kernel) else None
        rows = self._read_components(window, unread) if _as_bool(components) else None
        self.dismiss_modal_window(window)
        if self._element("wnd[%s]" % window) is not None:
            self.take_screenshot()
            raise AssertionError(
                "Le dialogue « System: Status » est resté ouvert après lecture.")
        try:
            session_system = str(self.session.Info.SystemName or "")
        except (AttributeError, com_error):
            session_system = ""
        identity = build_identity(status, kernel_fields, rows, session_system, unread)
        logger.info("Identité du système : %s" % describe_identity(identity))
        return identity

    def system_identity_should_be(self, identity=None, **expected):
        """Vérifie qu'on est sur le bon système SAP, avant de jouer la suite dessus.

        À placer dans le setup d'une suite qui écrit : deux systèmes peuvent porter le même nom, et
        leur version les départage. Le keyword lit l'identité à l'écran avec `Get System Identity`,
        qui la rend sans la juger.

        Arguments :
        - ``identity`` : un résultat de `Get System Identity` déjà obtenu. Sans lui, l'identité est
          relue, ce qui ouvre et referme trois fenêtres.
        - ``expected`` : les valeurs attendues, en arguments nommés : ``system_id=A4H``,
          ``client=001``, ``basis_release=754``. Il en faut au moins une.

        Les clés acceptées sont celles qui désignent un système : ``system_id``, ``client``,
        ``basis_release``, ``basis_sp_level``, ``kernel_release``, ``kernel_patch_level``,
        ``product_version_text``, ``server_name``, ``database_system`` et ``database_release``.
        Toute autre est refusée, l'utilisateur et l'adresse IP par exemple : elle change sans que le
        système change. Les valeurs se comparent en texte entier : ``basis_sp_level=7`` ne vaut pas
        ``0007``.

        Rend l'identité lue. Échoue en listant chaque écart, avec la valeur attendue et la valeur
        lue.

        Exemple :
        | `System Identity Should Be`    basis_release=754    kernel_release=777    client=001
        """
        if not expected:
            raise ValueError(
                "Aucune attente : passer des clés d'ancre (%s)." % ", ".join(ANCHOR_KEYS))
        volatile = [key for key in expected if key not in ANCHOR_KEYS]
        if volatile:
            raise ValueError(
                "Clé(s) hors ancre refusée(s) : %s (clés comparables : %s)."
                % (", ".join(volatile), ", ".join(ANCHOR_KEYS)))
        if identity is None:
            identity = self.get_system_identity()
        mismatches = expected_mismatches(identity, expected)
        if mismatches:
            self.take_screenshot()
            raise AssertionError(
                "Identité du système différente de l'attendu : %s. Système lu : %s"
                % ("; ".join("%s attendu %r, lu %r" % (m["key"], m["expected"], m["actual"])
                             for m in mismatches),
                   describe_identity(identity)))
        return identity
