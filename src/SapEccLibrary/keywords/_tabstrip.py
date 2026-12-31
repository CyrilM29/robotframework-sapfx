"""Mixin *onglets* (``GuiTabStrip`` / ``GuiTab``) : lister, lire l'onglet actif,
en choisir un par CLÉ technique ou par libellé.

Avant ce mixin, une suite cliquait un id d'onglet gravé ; or le jeu d'onglets
DIVERGE d'une release à l'autre (SU01 : douze onglets sur ABAP 2023, onze sur
la 754, ``tabpUSAT`` nouveau, mesuré le 2026-09-08) et rien ne relisait
l'onglet actif. Chemins API vérifiés live : ``GuiTabStrip.SelectedTab`` (objet
COM, ``Id`` absolu), ``GuiTab.Select()``, ``GuiTab.Text`` (localisé). La liste
des onglets vient de la perception (le même parcours structuré que tout le
reste), la CLÉ technique est le suffixe ``tabp<CLÉ>`` de l'id ; la sélection
est VÉRIFIÉE en relisant l'onglet actif. Logique pure dans
``sapfx_common.tab_strip``.
"""
from typing import TYPE_CHECKING, Any

from pythoncom import com_error

from sapfx_common.tab_strip import (
    describe_tabs,
    find_tab_by_key,
    find_tabs_by_label,
    format_tabs,
    relative_id,
)
from sapfx_common.gui_element_id import GuiElementIdInput

_TRUTHY = ("1", "true", "yes", "on")


def _as_bool(value):
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in _TRUTHY


class TabStripKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Suppose ``self.session`` connectée."""

    if TYPE_CHECKING:
        # Contrat du composite (SapEccLibrary), pour mypy seulement : les
        # keywords annotés (type GuiElementId) font vérifier leurs corps.
        def _fail_if_a_modal_covers(self, *args: Any, **kwargs: Any) -> None: ...
        def _screen_elements(self, *args: Any, **kwargs: Any) -> Any: ...
        def take_screenshot(self, *args: Any, **kwargs: Any) -> Any: ...

    def _tabstrip(self, tabstrip_id):
        element_type = self.get_element_type(tabstrip_id)
        if element_type != "GuiTabStrip":
            self.take_screenshot()
            raise ValueError(
                "Element '%s' est un %s, pas un GuiTabStrip." % (tabstrip_id, element_type))
        return self.session.findById(tabstrip_id)

    def _selected_tab_id(self, strip):
        try:
            selected = strip.SelectedTab
            return relative_id(getattr(selected, "Id", "") if selected is not None else "")
        except (AttributeError, com_error):
            return ""

    def list_tabs(self, tabstrip_id: GuiElementIdInput):
        """Liste les onglets d'une barre d'onglets, et dit lequel est actif.

        Sert à trouver la clé à donner à `Select Tab`. Cette clé est la fin de l'identifiant de
        l'onglet : ``LOGO`` pour ``tabpLOGO``. Elle est la même dans toutes les langues, alors que
        le texte de l'onglet est traduit.

        Arguments :
        - ``tabstrip_id`` : l'identifiant de la barre d'onglets, ``wnd[0]/usr/tabsTABSTRIP1`` par
          exemple (voir `Trouver l'identifiant d'un élément`).

        Rend une liste de dictionnaires, un par onglet, avec les clés ``id``, ``key``, ``text`` et
        ``selected`` (vrai pour l'onglet actif). Une barre placée à l'intérieur d'un onglet n'est
        pas mêlée à celle-ci : la lire avec son propre identifiant. Échoue quand l'élément est
        absent, n'est pas une barre d'onglets ou n'a aucun onglet, et quand une fenêtre modale le
        recouvre.

        Exemple :
        | ${tabs}=    `List Tabs`    wnd[0]/usr/tabsTABSTRIP1
        | Should Be Equal    ${tabs}[2][key]    LOGO
        """
        strip = self._tabstrip(tabstrip_id)
        tabs = describe_tabs(self._screen_elements(), tabstrip_id, self._selected_tab_id(strip))
        if not tabs:
            self._fail_if_a_modal_covers(tabstrip_id, "La barre d'onglets")
            self.take_screenshot()
            raise ValueError(
                "Aucun onglet perçu sous '%s' : percevoir avec Get Screen Signature."
                % tabstrip_id)
        return tabs

    def get_selected_tab(self, tabstrip_id: GuiElementIdInput):
        """Donne l'onglet actif d'une barre d'onglets.

        Pour vérifier l'onglet affiché, comparer sa ``key`` : elle ne change pas avec la langue.
        Pour les avoir tous, prendre `List Tabs`.

        Arguments :
        - ``tabstrip_id`` : l'identifiant de la barre d'onglets, ``wnd[0]/usr/tabsTABSTRIP1`` par
          exemple (voir `Trouver l'identifiant d'un élément`).

        Rend un dictionnaire avec les clés ``id``, ``key``, ``text`` et ``selected``. Échoue quand
        l'élément est absent ou n'est pas une barre d'onglets, et quand SAP ne désigne pas d'onglet
        actif.

        Exemple :
        | `Select Tab`    wnd[0]/usr/tabsTABSTRIP1    DEFA
        | ${tab}=    `Get Selected Tab`    wnd[0]/usr/tabsTABSTRIP1
        | Should Be Equal    ${tab}[key]    DEFA
        """
        tabs = self.list_tabs(tabstrip_id)
        selected = [tab for tab in tabs if tab["selected"]]
        if len(selected) != 1:
            self.take_screenshot()
            raise AssertionError(
                "Le tabstrip '%s' ne désigne pas UN onglet actif (%d) : %s"
                % (tabstrip_id, len(selected), format_tabs(tabs)))
        return selected[0]

    def _activate(self, tabstrip_id, tab):
        self.session.findById(tab["id"]).Select()
        self.wait_until_busy_done()
        active = self.get_selected_tab(tabstrip_id)
        if active["key"] != tab["key"]:
            self.take_screenshot()
            raise AssertionError(
                "L'onglet '%s' n'est pas devenu actif (actif : '%s'). Onglets : %s"
                % (tab["key"], active["key"], format_tabs(self.list_tabs(tabstrip_id))))
        return active

    def select_tab(self, tabstrip_id: GuiElementIdInput, key):
        """Ouvre un onglet par sa clé, et vérifie qu'il est devenu l'onglet actif.

        La clé est la fin de l'identifiant de l'onglet : ``LOGO`` pour ``tabpLOGO``. `List Tabs`
        donne celles d'un écran. Elle est la même dans toutes les langues ; pour ouvrir un onglet
        par le texte affiché, prendre `Select Tab By Label`.

        Arguments :
        - ``tabstrip_id`` : l'identifiant de la barre d'onglets, ``wnd[0]/usr/tabsTABSTRIP1`` par
          exemple (voir `Trouver l'identifiant d'un élément`).
        - ``key`` : la clé de l'onglet. Majuscules ou minuscules, peu importe.

        Le keyword attend la réponse de SAP. Rend l'onglet ouvert, un dictionnaire avec les clés
        ``id``, ``key``, ``text`` et ``selected``. Échoue quand aucun onglet n'a cette clé, en les
        listant tous, et quand SAP est resté sur un autre onglet. La barre de statut peut alors dire
        pourquoi : `Get Status Message` la lit.

        Exemple :
        | ${tab}=    `Select Tab`    wnd[0]/usr/tabsTABSTRIP1    LOGO
        | Should Be True    ${tab}[selected]
        """
        tabs = self.list_tabs(tabstrip_id)
        tab = find_tab_by_key(tabs, key)
        if tab is None:
            self.take_screenshot()
            raise ValueError(
                "Aucun onglet de clé %r sous '%s'. Onglets : %s"
                % (key, tabstrip_id, format_tabs(tabs)))
        return self._activate(tabstrip_id, tab)

    def select_tab_by_label(self, tabstrip_id: GuiElementIdInput, label, exact: bool = False):
        """Ouvre un onglet par le texte qu'il affiche, et vérifie qu'il est devenu l'onglet actif.

        Le texte est traduit selon la langue de connexion. Pour une suite qui tourne dans plusieurs
        langues, prendre `Select Tab`, qui se sert de la clé.

        Arguments :
        - ``tabstrip_id`` : l'identifiant de la barre d'onglets, ``wnd[0]/usr/tabsTABSTRIP1`` par
          exemple (voir `Trouver l'identifiant d'un élément`).
        - ``label`` : le texte de l'onglet, sans distinction de majuscules.
        - ``exact`` : par défaut, le début du texte suffit. ``True`` exige le texte entier.

        Le keyword attend la réponse de SAP. Rend l'onglet ouvert, un dictionnaire avec les clés
        ``id``, ``key``, ``text`` et ``selected``. Échoue quand aucun onglet ne correspond et quand
        plusieurs correspondent, en les listant. Si l'un d'eux porte exactement le texte demandé,
        ``exact=True`` le départage.

        Exemple :
        | ${tab}=    `Select Tab By Label`    wnd[0]/usr/tabsTABSTRIP1    Logon
        | Should Be Equal    ${tab}[key]    LOGO
        """
        tabs = self.list_tabs(tabstrip_id)
        matches = find_tabs_by_label(tabs, label, exact=_as_bool(exact))
        if len(matches) != 1:
            self.take_screenshot()
            if not matches:
                raise ValueError(
                    "Aucun onglet au libellé %r sous '%s' (libellé LOCALISÉ : préférer "
                    "Select Tab par clé). Onglets : %s" % (label, tabstrip_id, format_tabs(tabs)))
            raise ValueError(
                "Libellé %r ambigu sous '%s' : %s" % (label, tabstrip_id, format_tabs(matches)))
        return self._activate(tabstrip_id, matches[0])
