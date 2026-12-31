"""Mixin actions et lectures de controles UI5.

`Click Ui5 Control` / `Click Ui5 By Xpath` / `Fill Ui5 Input` (l'element
INTERACTIF interne vise, jamais la racine composite), `Fill Ui5 Date` (date
ISO rendue au format du champ, relue apres saisie), `Read Ui5 Table`
(miroir de `Read Grid` cote ECC), `Upload File Via Ui5`, et les lectures :
`Get Ui5 Text` (ce que le navigateur AFFICHE, exige la visibilite) face a
`Get Ui5 Property`/`Get Ui5 Properties` (la propriete au registre :
propriete inconnue = echec listant les proprietes disponibles) et
`Ui5 Text Should Be`.

Extrait de ``SapFioriLibrary.py`` (convention #13).
"""
from typing import TYPE_CHECKING, Any

import json

from robot.api import logger

from robot.utils import timestr_to_secs

from sapfx_common.polling import error_headline, poll_until
from sapfx_common.ui5_dates import (
    date_not_retained_message,
    date_retained,
    date_text_error,
    iso_date,
)

from .._ui5_js import (
    DATE_TEXT_JS,
    DATE_VALUE_JS,
    READ_PROPERTY_JS,
    READ_TABLE_JS,
)
from .._ui5_runtime import (
    build_control_selector,
    selector_to_json,
    table_read_verdict,
)
from sapfx_common.argument_types import Ui5XpathInput

from ._base import PermanentFailure




class UnknownUi5Property(AssertionError):
    """La propriété demandée n'existe pas sur le contrôle : relire n'y changera rien."""


class ActionKeywords:
    """Mixin compose dans :class:`SapFioriLibrary` (voir ce module).
    Suppose la page active de Browser accessible via ``self._browser()``
    et la plomberie de ``_base.py`` disponible par composition."""

    if TYPE_CHECKING:
        # Contrat du composite, pour mypy seulement : les
        # keywords annotés font vérifier leurs corps.
        def _act_with_retry(self, *args: Any, **kwargs: Any) -> Any: ...
        def _browser(self, *args: Any, **kwargs: Any) -> Any: ...
        def _type_into(self, *args: Any, **kwargs: Any) -> Any: ...
        def _evaluate(self, *args: Any, **kwargs: Any) -> Any: ...
        def _refuse_an_ambiguous_name(self, selector: dict, ids: list) -> None: ...
        def _relaxed_hint(self, *args: Any, **kwargs: Any) -> Any: ...
        def _resolve_one(self, *args: Any, **kwargs: Any) -> str: ...
        def _within_reach(self, target: str) -> str: ...
        def get_ui5_ids(self, **selector_parts: Any) -> list: ...
        def _scoped_selector(self, *args: Any, **kwargs: Any) -> Any: ...
        poll_interval: Any
        def resolve_ui5_by_xpath(self, *args: Any, **kwargs: Any) -> Any: ...
        def resolve_ui5_control(self, *args: Any, **kwargs: Any) -> Any: ...
        ui5_timeout: Any

    # -- raccourcis d'interaction ---------------------------------------------

    def click_ui5_control(self, index: int = 0, **selector_parts):
        """Clique sur un contrôle UI5 : un bouton, un lien, une ligne de liste.

        Le contrôle est attendu, puis cliqué ; si la page se redessine à ce moment, il est cherché
        de nouveau. Le keyword rend la main dès le clic, sans attendre son effet : enchaîner avec
        `Wait For Ui5 Idle`. Des keywords plus sûrs existent pour une case à cocher (`Set Ui5
        Checked State`), une ligne de table (`Click Ui5 Table Row`), un onglet (`Select Ui5 Tab By
        Key`), une liste déroulante (`Select Ui5 Dropdown Entry By Key`) ou un bouton de dialogue
        (`Click Ui5 Dialog Button`).

        Arguments :
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``selector_parts`` : ce qui désigne le contrôle, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Échoue quand rien ne correspond : le message dit si des contrôles de ce type sont dessinés
        sur la page. Échoue aussi quand le clic n'aboutit pas, parce que le contrôle est désactivé
        ou couvert par un dialogue. Quand plusieurs correspondent, leur nombre est écrit dans le
        journal : un sélecteur trop large clique le premier sans erreur.

        Exemple :
        | `Click Ui5 Control`    idSuffix=fe::FilterBar::Travel-btnSearch
        """
        self._act_with_retry(
            lambda: self._browser().click(self._within_reach(
                self.resolve_ui5_control(index=index, **selector_parts))),
            "click %s" % (selector_parts or "index %s" % index))

    def click_ui5_by_xpath(self, xpath: Ui5XpathInput, index: int = 0):
        """Clique sur un contrôle UI5, désigné par un chemin XPath dans l'arbre des contrôles.

        XPath est un langage de chemins : ``//Dialog//Button[@text='OK']`` désigne le bouton OK d'un
        dialogue. Il sert quand c'est la place du contrôle qui le distingue. Quand son type et ses
        propriétés suffisent, `Click Ui5 Control` est plus lisible. `Resolve Ui5 By Xpath` dit ce
        qu'un chemin peut contenir, et `Get Ui5 Page Tree` montre l'arbre.

        Arguments :
        - ``xpath`` : le chemin. Les noms sont les types courts des contrôles (``Button``), jamais
          des balises HTML.
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).

        Le contrôle est attendu, puis cliqué ; l'effet du clic ne l'est pas : enchaîner avec
        `Wait For Ui5 Idle`. Échoue quand rien ne correspond à la fin du délai. Un chemin mal écrit,
        ou qui porte sur un attribut inconnu de l'arbre, échoue tout de suite.

        Exemple :
        | `Click Ui5 By Xpath`    //Button[contains(@id, 'FilterBar::Travel-btnSearch')]
        """
        self._act_with_retry(
            lambda: self._browser().click(self._within_reach(self.resolve_ui5_by_xpath(xpath, index=index))),
            "click xpath %s" % xpath)

    def fill_ui5_input(self, text, index: int = 0, *, commit=None, **selector_parts):
        """Remplit un champ de saisie UI5.

        Le champ est attendu, vidé, puis rempli. Des keywords dédiés existent pour une date (`Fill
        Ui5 Date`), une valeur à choisir dans une aide à la saisie (`Pick Ui5 Value Help`) et une
        liste déroulante (`Select Ui5 Dropdown Entry By Key`).

        Arguments :
        - ``text`` : le texte à saisir. Il remplace le contenu du champ ; ``${EMPTY}`` le vide. Un
          mot de passe se donne avec le type ``Secret`` de Robot Framework, qui le garde hors du
          journal.
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``commit`` : la touche pressée après la saisie, ``Tab`` ou ``Enter``. Sans lui, aucune ne
          l'est.
        - ``selector_parts`` : ce qui désigne le contrôle, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        En général, UI5 ne prend la valeur en compte que quand on quitte le champ. Sans ``commit``,
        l'application garde donc l'ancienne valeur jusqu'au geste suivant, et le champ n'est ni
        contrôlé ni enregistré : donner ``commit=Tab`` avant de vérifier une erreur de saisie. Pour
        cette vérification, lire la propriété ``valueState`` avec `Ui5 Property Should Be`. Échoue
        quand le champ est introuvable, ou quand le contrôle désigné n'accepte pas de saisie. Un
        bloc qui porte plusieurs champs échoue tout de suite : le message donne leurs identifiants,
        à passer à `Fill Dom Input`.

        Exemple :
        | `Fill Ui5 Input`    Aussie    commit=Enter    idSuffix=fe::FilterBar::Travel::BasicSearchField-inner
        | `Ui5 Property Should Be`    value    Aussie    idSuffix=fe::FilterBar::Travel::BasicSearchField-inner
        """
        def _fill():
            attr = '[id="%s"]' % self._within_reach(self._resolve_one(selector_parts, index))
            field = self._scoped_selector("css=%s input, %s textarea" % (attr, attr))
            self._type_into(field, text)
            key = str(commit or "").strip()
            if key and key.upper() != "NONE":
                self._press_once(field, key)
        self._act_with_retry(_fill, "fill %s" % (selector_parts or "index %s" % index))

    def _press_once(self, field, key):
        """Presse une touche qui peut enregistrer. Une fois partie, elle ne repart pas : son échec
        traverse les relances. Seul un champ que le navigateur n'a pas trouvé la laisse à refaire."""
        try:
            self._browser().press_keys(field, key)
        except Exception as error:  # noqa: BLE001 (une erreur de la bibliothèque Browser)
            text = str(error)
            if "waiting for locator" in text and "resolved to" not in text:
                raise
            raise PermanentFailure(
                "La touche %s a été envoyée au champ, puis la page a rendu une erreur : %s. Elle n'est "
                "pas renvoyée, l'application l'a peut-être reçue. Vérifier l'écran avant de recommencer."
                % (key, error_headline(error))) from error

    def fill_ui5_date(self, date, index: int = 0, commit="Tab", **selector_parts):
        """Saisit une date dans un champ de date UI5, au format que ce champ attend.

        Un champ de date affiche ``31.12.2026`` dans une langue et ``12/31/2026`` dans une autre :
        un texte tapé tel quel est refusé, ou compris de travers. Ce keyword reçoit toujours la même
        écriture, lit le format du champ, tape la date et vérifie que l'application l'a retenue.

        Arguments :
        - ``date`` : la date, année d'abord, ``AAAA-MM-JJ``. Aucune autre écriture n'est acceptée.
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``commit`` : la touche qui valide la saisie, ``Tab`` par défaut. ``NONE`` tape la date
          sans la valider ni la vérifier.
        - ``selector_parts`` : ce qui désigne le contrôle, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend le texte tapé, tel qu'il s'affiche dans le champ. Convient à ``sap.m.DatePicker`` et
        aux champs de date des applications SAP Fiori elements. Échoue quand la date n'existe pas,
        quand le champ n'est pas un champ de date, porte aussi une heure ou n'est pas modifiable, et
        quand l'application refuse la date. Un refus vient parfois d'un autre champ, à remplir
        d'abord.

        Exemple :
        | ${typed}=    `Fill Ui5 Date`    2026-11-20    idSuffix=--DP1
        | Should Be Equal    ${typed}    Nov 20, 2026
        """
        iso = iso_date(date)
        description = str(selector_parts or "index %s" % index)
        dom_id = self._within_reach(self._resolve_one(selector_parts, index))
        payload = json.dumps({"id": dom_id, "iso": iso})
        info = self._evaluate(DATE_TEXT_JS, arg=payload)
        if info is None:
            raise AssertionError(
                "Aucun runtime UI5 sur la portée courante : Fill Ui5 Date ne peut "
                "pas calculer le format du champ. Sonder avec `Ui5 Runtime Is Present`.")
        info = dict(info)
        if info.get("error"):
            raise AssertionError(date_text_error(info, iso, description))
        text = str(info["text"])
        if info.get("before") == iso:
            logger.info("Fill Ui5 Date %s : le champ porte DÉJÀ %s ; la valeur relue ne "
                        "prouvera rien, et un état Error y sera tenu pour un refus."
                        % (description, iso))
        attr = '[id="%s"]' % dom_id
        target = self._scoped_selector("css=%s input, %s textarea" % (attr, attr))
        self._act_with_retry(lambda: self._type_into(target, text),
                             "fill date %s" % description)
        key = str(commit or "").strip()
        if not key or key.upper() == "NONE":
            return text
        self._browser().press_keys(target, key)

        def _read():
            try:
                readback = self._evaluate(DATE_VALUE_JS, arg=payload)
            except Exception:
                return None
            return readback if date_retained(readback, iso, info.get("before")) else None

        if not poll_until(_read, timestr_to_secs(self.ui5_timeout), step=self.poll_interval):
            try:
                last = self._evaluate(DATE_VALUE_JS, arg=payload)
            except Exception:
                last = None
            raise AssertionError(date_not_retained_message(last, iso, text, description))
        logger.info("Fill Ui5 Date %s : %s saisi comme %r (%s)."
                    % (description, iso, text, info.get("source")))
        return text

    def read_ui5_table(self, index: int = 0, **selector_parts):
        """Lit les lignes affichées d'une table UI5.

        La table est attendue, ses lignes ne le sont pas : elles arrivent souvent après elle.
        Appeler d'abord `Wait For Ui5 Table Rows`. Pour toutes les lignes d'une longue liste, prendre
        `Read Full Ui5 Table` ; pour une seule, cherchée par sa valeur, `Find Ui5 Table Row`.

        Arguments :
        - ``index`` : quelle table prendre quand plusieurs correspondent, à partir de 0 (la première
          par défaut).
        - ``selector_parts`` : ce qui désigne la table, en arguments nommés : ``controlType=``,
          ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend une liste, un dictionnaire par ligne : ``{'Product': 'Notebook', 'Price': '956.00'}``.
        Les clés sont les en-têtes affichés, donc traduits ; une colonne sans en-tête s'appelle
        ``col0``, ``col1``... Les valeurs sont des textes, ``true`` ou ``false`` pour une case à
        cocher. Une cellule qui affiche un titre au-dessus d'une clé (``sap.m.ObjectIdentifier``)
        rend les deux, séparés par un retour à la ligne ; un montant (``sap.m.ObjectNumber``) rend
        le nombre sans son unité. Une cellule en cours d'édition rend ce que son champ montre, comme
        `Read Ui5 Fields`. Une table vide rend une liste vide ; les lignes de groupe et de total ne
        sont pas rendues.

        Seules les lignes chargées dans la page sont lues. Une longue table n'en charge qu'une
        partie, et le journal porte alors un avertissement : `Get Ui5 Table Info` donne le total,
        `Read Full Ui5 Table` lit le reste.

        Échoue quand la table annonce des lignes et n'en affiche encore aucune : elles sont en
        route, `Wait For Ui5 Table Rows` les attend. Échoue aussi quand le contrôle n'est pas une
        table dont les lignes se lisent. Dans une application SAP Fiori elements, désigner la table
        intérieure, dont l'identifiant finit par ``-innerTable``.

        Exemple :
        | ${rows}=    `Read Ui5 Table`    idSuffix=fe::table::Travel::LineItem-innerTable
        | Length Should Be    ${rows}    30
        """
        # une table vide et un contrôle dont les lignes ne se lisent pas rendraient la même liste
        # vide, et le test passerait sans rien affirmer : le second cas échoue.
        selector = build_control_selector(**selector_parts)
        dom_id = self._resolve_one(selector_parts, index, noun="table")
        # En édition, une cellule est dessinée avant sa zone de saisie : elle se lirait vide.
        brut: Any = None

        def drawn() -> bool:
            nonlocal brut
            brut = self._evaluate(READ_TABLE_JS, arg=dom_id)
            return not (brut or {}).get("pending")

        poll_until(drawn, timestr_to_secs(self.ui5_timeout), step=self.poll_interval)
        lignes = table_read_verdict(brut, str(selector))
        _warn_partial_read(brut, lignes, str(selector))
        return lignes


    def upload_file_via_ui5(self, file_path, index: int = 0, **selector_parts):
        """Dépose un fichier dans un contrôle UI5 d'envoi de fichier.

        Le fichier est donné au contrôle sans passer par la fenêtre de Windows, qu'un test web ne
        peut pas conduire. Le contrôle est en général un ``sap.ui.unified.FileUploader``. Pour un
        composant UI5 Web Components, prendre le sélecteur rendu par `Resolve Wc Control`, y ajouter
        ``input[type=file]`` et le donner à ``Upload File By Selector`` de la bibliothèque Browser.

        Arguments :
        - ``file_path`` : le chemin du fichier sur le poste qui joue le test.
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``selector_parts`` : ce qui désigne le contrôle, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Le keyword n'attend pas que le serveur ait reçu le fichier : enchaîner avec `Wait For Ui5
        Idle`, puis vérifier ce que l'application affiche. Certaines n'envoient le fichier qu'au
        clic sur un bouton. Échoue quand le fichier n'existe pas, ou quand le contrôle est
        introuvable ou ne reçoit pas de fichier.

        Exemple :
        | `Upload File Via Ui5`    ${OUTPUT DIR}/travels.csv    controlType=sap.ui.unified.FileUploader
        | ${name}=    `Get Ui5 Property`    value    controlType=sap.ui.unified.FileUploader
        | Should Be Equal    ${name}    travels.csv
        """
        def _upload():
            dom_id = self._resolve_one(selector_parts, index)
            target = self._scoped_selector(
                'css=[id="%s"] input[type="file"]' % dom_id)
            self._browser().upload_file_by_selector(target, file_path)
        self._act_with_retry(
            _upload, "upload %s" % (selector_parts or "index %s" % index))

    def get_ui5_text(self, index: int = 0, **selector_parts):
        """Lit le texte qu'un contrôle UI5 affiche à l'écran.

        Le contrôle est attendu, et doit être visible. Son texte est lu une seule fois : pour
        vérifier un texte qui va changer, prendre `Ui5 Text Should Be`, qui attend. Pour une
        propriété seule (``title``, ``value``) ou pour un contrôle masqué, prendre `Get Ui5
        Property`.

        Arguments :
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``selector_parts`` : ce qui désigne le contrôle, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend un texte, avec tout ce que le contrôle dessine : une ligne de liste qui porte un
        compteur rend ``Accessories``, un retour à la ligne, puis ``34``. Le contenu d'un champ de
        saisie n'en fait pas partie : c'est sa propriété ``value``. Échoue quand rien ne correspond,
        ou quand le contrôle trouvé reste masqué.

        Exemple :
        | ${title}=    `Get Ui5 Text`    idSuffix=fe::table::Travel::LineItem-title
        | Should Contain    ${title}    (
        """
        return self._browser().get_text(self._within_reach(self.resolve_ui5_control(index=index, **selector_parts)))

    def get_ui5_properties(self, property_name, **selector_parts):
        """Lit une même propriété sur tous les contrôles UI5 qui correspondent à une description.

        Une seule lecture donne par exemple les titres de toutes les lignes d'une liste. Les
        contrôles dessinés mais masqués sont lus aussi. La page est lue telle qu'elle est à cet
        instant : le keyword n'attend pas. Pour attendre que la liste soit complète, appeler d'abord
        `Wait For Ui5 Match Count`. Pour un seul contrôle, prendre `Get Ui5 Property`.

        Arguments :
        - ``property_name`` : le nom de la propriété, ``title`` ou ``enabled`` par exemple. `Get Ui5
          Control Metadata` donne celles d'un contrôle.
        - ``selector_parts`` : ce qui désigne les contrôles, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend une liste de valeurs, une par contrôle, vide quand rien ne correspond. Un nombre reste
        un nombre, un booléen reste un booléen. Échoue quand la page n'a pas UI5, et quand un des
        contrôles n'a pas cette propriété : le message liste celles qu'il a. Un sélecteur trop large
        qui mélange les types échoue donc souvent : donner ``controlType=``.

        Exemple :
        | ${types}=    `Get Ui5 Properties`    type    controlType=sap.m.ColumnListItem
        | Should Contain    ${types}    Navigation
        """
        selector = build_control_selector(**selector_parts)
        payload = '{"property": %s, "selector": %s}' % (
            json.dumps(str(property_name)), selector_to_json(selector))
        result = self._evaluate(READ_PROPERTY_JS, arg=payload)
        if result is None:
            raise AssertionError(
                "Aucun runtime UI5 sur la portée courante : impossible de lire la "
                "propriété '%s'. Sonder d'abord avec `Ui5 Runtime Is Present`, et "
                "vérifier la portée de frame avec `Get Ui5 Frame Stack`."
                % property_name)
        if result.get("unknown"):
            available = ", ".join(result.get("available") or []) or "aucune"
            raise UnknownUi5Property(
                "La propriété '%s' n'existe pas sur le(s) contrôle(s) matché(s) par "
                "%s. Propriétés disponibles : %s."
                % (property_name, selector, available))
        return list(result.get("values") or [])

    def get_ui5_property(self, property_name, index: int = 0, **selector_parts):
        """Lit une propriété d'un contrôle UI5 : ``value``, ``enabled``, ``selected``...

        C'est la valeur que l'application connaît, pas le dessin à l'écran : elle se lit même sur un
        contrôle masqué, et ne porte rien d'autre. Pour ce que l'écran montre, prendre `Get Ui5
        Text`. La page est lue telle qu'elle est à cet instant : le keyword n'attend pas. Pour
        vérifier une valeur qui va changer, prendre `Ui5 Property Should Be`, qui attend.

        Arguments :
        - ``property_name`` : le nom de la propriété. `Get Ui5 Control Metadata` donne celles d'un
          contrôle.
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``selector_parts`` : ce qui désigne le contrôle, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        Rend la valeur dans son type : un texte, un nombre, un booléen, une liste. Échoue tout de
        suite quand rien ne correspond, quand ``index`` dépasse le nombre trouvé, ou quand la
        propriété n'existe pas : le message liste alors celles du contrôle.

        Exemple :
        | ${threshold}=    `Get Ui5 Property`    growingThreshold    idSuffix=fe::table::Travel::LineItem-innerTable
        | Should Be Equal As Integers    ${threshold}    30
        """
        selector = build_control_selector(**selector_parts)
        values = self.get_ui5_properties(property_name, **selector_parts)
        if not values:
            raise AssertionError(
                "No UI5 control matched %s on the current page.%s"
                % (selector, self._relaxed_hint(selector_parts)))
        if len(values) > 1 and "label" in selector and not int(index):
            self._refuse_an_ambiguous_name(selector, self.get_ui5_ids(**selector_parts))
        if len(values) > 1:
            logger.info("%s matched %s controls; using index %s."
                        % (selector, len(values), index))
        try:
            return values[int(index)]
        except IndexError:
            raise AssertionError(
                "%s matched %s control(s); index %s is out of range."
                % (selector, len(values), index))

    def ui5_text_should_be(self, expected, index: int = 0, **selector_parts):
        """Attend qu'un contrôle UI5 affiche un texte, et échoue s'il en affiche un autre à la fin du
        délai.

        Le texte est relu jusqu'à être le bon : inutile d'écrire une boucle après un geste qui
        recharge la page. La comparaison porte sur tout ce que le contrôle affiche, majuscules
        comprises ; seuls les espaces du début et de la fin sont ignorés. Pour une seule propriété,
        prendre `Ui5 Property Should Be`.

        Arguments :
        - ``expected`` : le texte attendu, en entier.
        - ``index`` : lequel prendre quand plusieurs correspondent, à partir de 0 (le premier par
          défaut).
        - ``selector_parts`` : ce qui désigne le contrôle, en arguments nommés : ``controlType=``,
          ``properties=``, ``idSuffix=``... (voir `Désigner un contrôle UI5`).

        L'attente dure au plus le délai par défaut, que `Set Ui5 Timeout` change. L'échec donne le
        dernier texte lu. Un texte affiché est traduit dans la langue du navigateur : le même test
        échoue sous une autre langue. Un état ou une clé se vérifie mieux par sa propriété.

        Exemple :
        | `Ui5 Text Should Be`    Travels (4,133)    idSuffix=fe::table::Travel::LineItem-title
        """
        # une seule lecture, juste après un filtre, rendait le titre d'avant le rechargement de la
        # table ; le texte est donc relu jusqu'au délai.
        wanted = str(expected).strip()
        last = {}

        def _read():
            try:
                last["text"] = self.get_ui5_text(index=index, **selector_parts)
            except Exception as err:
                # contrôle pas encore rendu, ou redessiné entre résolution et
                # lecture : on relit (contrat de poll_until, la sonde ne lève pas)
                last["error"] = err
                return False
            return str(last["text"]).strip() == wanted

        if poll_until(_read, timestr_to_secs(self.ui5_timeout), step=self.poll_interval):
            return
        if "text" not in last:
            raise last["error"]
        raise AssertionError(
            "UI5 control %s text is %r, expected %r (read again for %s)."
            % (selector_parts or ("index %s" % index), last["text"], expected,
               self.ui5_timeout))


def _warn_partial_read(payload, rows, description):
    """Journalise l'écart entre ce qu'une table DÉCLARE et ce qu'elle a rendu.

    `Read Ui5 Table` garde son contrat : il rend les lignes INSTANCIÉES, et des
    suites légitimes lisent ce que l'écran montre. Mais une lecture partielle
    ne doit pas être MUETTE. Mesuré le 2026-09-15 : une List Report rendait 30
    lignes quand son binding en déclarait 4133, toutes les 30 parfaitement
    remplies, donc rien dans le retour ne permettait de s'en apercevoir.

    Best-effort et jamais bloquant : un canal qui n'expose pas de total
    n'apprend rien ici, et ce n'est pas la place du refus (voir
    `Table Extract Should Be Complete`).
    """
    if not isinstance(payload, dict):
        return
    if payload.get("hidden"):
        logger.warn("Read Ui5 Table %s : colonne(s) %s non affichée(s) à cette largeur d'écran, "
                    "leurs cellules sont rendues vides." % (description, ", ".join(payload["hidden"])))
    if payload.get("pending"):
        logger.warn("Read Ui5 Table %s : des cellules n'ont toujours pas reçu leur zone de saisie, elles sont "
                    "rendues vides." % description)
    declare = payload.get("declared")
    if declare is None:
        return
    try:
        declare = int(declare)
    except (TypeError, ValueError):
        return
    lues = len(rows)
    if declare > lues:
        logger.warn(
            "Read Ui5 Table %s : %d ligne(s) rendues pour %d DÉCLARÉES par le "
            "binding. La table n'a matérialisé qu'une partie de son contenu "
            "(seuil de croissance, virtualisation) et les lignes rendues ne le "
            "montrent en rien. Read Full Ui5 Table les lit toutes, Get Ui5 "
            "Table Info donne le total, et Table Extract Should Be Complete "
            "refuse l'écart avant toute écriture."
            % (description, lues, declare))
