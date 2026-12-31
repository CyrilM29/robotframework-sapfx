"""Mixin contexte de frame : apps Work Zone / cFLP dans des iframes.

`Set Ui5 Frame` (remplace toute la pile, selecteurs prefixes ``>>>``),
`Push/Pop Ui5 Frame` (frames IMBRIQUEES, portee chainee ``a >>> b``),
`Get Ui5 App Frame` / `Push Ui5 App Frame` (la frame APPLICATIVE d'un
launchpad reconnue par ce qu'elle est, jamais par un id genere
``__container<N>``), `List Page Iframes` (l'inventaire brut) et
`Get Ui5 Frame Stack`.

Extrait de ``SapFioriLibrary.py`` (convention #13).
"""

from typing import TYPE_CHECKING, Any

from robot.api import logger
from robot.utils import timestr_to_secs

from sapfx_common.polling import poll_until

from .._ui5_js import IFRAMES_PROBE_JS
from .._ui5_runtime import choose_app_frame

_APP_FRAMES_JS = ("() => [...document.querySelectorAll('iframe')].map(f => ("
                  "{src: f.src || '', width: f.clientWidth, height: f.clientHeight}))")


class FrameKeywords:
    """Mixin compose dans :class:`SapFioriLibrary` (voir ce module).
    Suppose la page active de Browser accessible via ``self._browser()``
    et la plomberie de ``_base.py`` disponible par composition."""

    if TYPE_CHECKING:
        # Contrat du composite (SapFioriLibrary), pour mypy seulement.
        poll_interval: Any
        def _browser(self, *args: Any, **kwargs: Any) -> Any: ...
        def _eval_scope(self) -> Any: ...

    # -- contexte de frame (Work Zone / cFLP : apps dans des iframes) ----------

    def set_ui5_frame(self, frame_selector=None):
        """Fait chercher la bibliothèque dans un cadre de la page, ou de nouveau dans la page
        principale.

        Un cadre (``iframe``) est une page posée dans la page : un launchpad y ouvre souvent ses
        applications. Tant que la bibliothèque n'y est pas entrée, les keywords ne trouvent aucun
        contrôle de l'application. Pour l'application ouverte par un launchpad, prendre `Push Ui5
        App Frame`, qui trouve le cadre seul. Celui-ci sert pour un cadre qu'on désigne soi-même.

        Arguments :
        - ``frame_selector`` : le sélecteur du cadre, écrit comme pour la bibliothèque Browser,
          ``iframe#content`` par exemple. Sans lui, on revient à la page principale.

        Le cadre remplace tous ceux où l'on était entré ; pour descendre d'un niveau de plus,
        prendre `Push Ui5 Frame`. Le keyword ne vérifie pas que le cadre existe : une erreur de
        sélecteur se voit au keyword suivant. Ne pas recopier un identifiant comme ``__container1``
        : la page le fabrique, et il change d'une exécution à l'autre.

        Exemple :
        | ${frame}=    `Get Ui5 App Frame`
        | `Set Ui5 Frame`    ${frame}
        | `Ui5 Control Should Be Visible`    controlType=sap.m.Button    properties={'text': 'Dialog'}
        | `Set Ui5 Frame`    ${EMPTY}
        """
        self._ui5_frame = str(frame_selector).strip() if frame_selector else None
        logger.info("UI5 resolution scope: %s"
                    % (self._ui5_frame or "main page (no frame)"))

    def push_ui5_frame(self, frame_selector):
        """Entre dans un cadre placé à l'intérieur de celui où l'on se trouve déjà.

        Un cadre (``iframe``) est une page posée dans la page. Quand une application en contient un
        second, chaque appel descend d'un niveau, et `Pop Ui5 Frame` remonte d'un seul. Depuis la
        page principale, le keyword entre dans le premier niveau.

        Arguments :
        - ``frame_selector`` : le sélecteur du cadre, écrit comme pour la bibliothèque Browser et
          cherché dans le cadre courant.

        Un sélecteur vide échoue. Un sélecteur qui ne correspond à rien n'échoue pas ici, mais au
        keyword suivant : faire suivre d'une vérification, `Ui5 Control Should Be Visible` par
        exemple. Pour l'application ouverte par un launchpad, `Push Ui5 App Frame` trouve le cadre
        sans sélecteur.

        Exemple :
        | `Push Ui5 Frame`    iframe[id="sampleFrame"]
        | `Ui5 Control Should Be Visible`    controlType=sap.m.Button    properties={'text': 'Dialog'}
        | `Pop Ui5 Frame`
        """
        selector = str(frame_selector).strip() if frame_selector else ""
        if not selector:
            raise ValueError("Push Ui5 Frame needs a non-empty frame selector "
                             "(use Set Ui5 Frame with no argument to reset).")
        self._frame_stack.append(selector)
        logger.info("UI5 resolution scope: %s" % self._ui5_frame)

    def get_ui5_app_frame(self, timeout=None) -> str:
        """Trouve le cadre dans lequel le launchpad a ouvert l'application, et rend son sélecteur.

        SAP Build Work Zone ouvre chaque application dans un cadre (``iframe``), une page posée dans
        la page, dont l'identifiant change d'une exécution à l'autre. Le keyword le reconnaît
        autrement : c'est le plus grand cadre visible de la page. Pour y entrer dans la foulée,
        `Push Ui5 App Frame` fait les deux gestes ; celui-ci sert quand on veut le sélecteur, pour
        la bibliothèque Browser par exemple.

        Arguments :
        - ``timeout`` : combien de temps attendre que l'application s'ouvre et que son cadre ne
          change plus. Sans lui, la page est lue une seule fois : à donner après un clic sur une
          tuile.

        Rend un sélecteur, ``iframe >> nth=0`` par exemple. Échoue quand le cadre change encore à la
        fin du délai, et quand aucun cadre ne peut être celui d'une application, en donnant ceux de
        la page. C'est le cas sur l'accueil d'un launchpad, et avec un launchpad qui ouvre ses
        applications sans cadre : il n'y a alors rien à faire, les contrôles se trouvent depuis la
        page principale.

        Exemple :
        | ${frame}=    `Get Ui5 App Frame`    timeout=30s
        | Should Start With    ${frame}    iframe >> nth=
        """
        frames: list = []
        index: Any = None

        def read() -> bool:
            nonlocal frames, index
            found = self._browser().evaluate_javascript(self._eval_scope(), _APP_FRAMES_JS, arg=None)
            frames, previous = found if isinstance(found, list) else [], index
            index = choose_app_frame(frames)
            return index is not None and index == previous

        def awaited() -> bool:
            nonlocal index
            try:
                return read()
            except Exception:  # noqa: BLE001 (page qui navigue : relue, et rien n'est encore vu)
                index = None
                return False

        settled = timeout is None or poll_until(
            awaited, timestr_to_secs(timeout), step=self.poll_interval, at_least=2)
        if index is None:
            read()      # la lecture unique, ou celle qui dit pourquoi l'attente a échoué
        if index is not None and not settled:
            raise AssertionError(
                "Le cadre de l'application n'est pas stable au bout de %s : il change encore d'une "
                "lecture à l'autre, et le launchpad n'a pas fini d'ouvrir l'application. Donner un "
                "délai plus long (`timeout=`)." % timeout)
        if index is None:
            raise AssertionError(
                "Aucune iframe d'application dans cette page (%d iframe(s) "
                "présente(s) : %s). Une application est-elle ouverte ? Sur "
                "l'accueil d'un launchpad il n'y en a aucune : naviguer par "
                "`Open Fiori App` ou cliquer une tuile d'abord."
                % (len(frames),
                   ", ".join("%sx%s %s" % (f.get("width"), f.get("height"),
                                           str(f.get("src") or "")[:60])
                             for f in frames) or "aucune"))
        return "iframe >> nth=%d" % index

    def push_ui5_app_frame(self, timeout=None):
        """Entre dans l'application que le launchpad vient d'ouvrir dans un cadre.

        SAP Build Work Zone ouvre chaque application dans un cadre (``iframe``), une page posée dans
        la page. Après ce keyword, tous les autres cherchent dans l'application. `Pop Ui5 Frame`
        ramène au launchpad, ce qu'il faut faire avant de toucher à l'en-tête, au menu ou à une
        tuile.

        Arguments :
        - ``timeout`` : combien de temps attendre que l'application s'ouvre et que son cadre ne
          change plus. Sans lui, la page est lue une seule fois : à donner après un clic sur une
          tuile.

        Rend le sélecteur du cadre. Échoue quand le cadre change encore à la fin du délai, et quand
        la page n'a aucun cadre d'application, en donnant ceux qu'elle a : une application qui
        s'affiche sans cadre se teste depuis la page principale.

        Entrer dans le cadre ne dit pas que l'application est dessinée : continuer avec `Wait For
        Ui5 Ready`.

        Exemple :
        | `Push Ui5 App Frame`    timeout=30s
        | `Ui5 Control Should Be Visible`    controlType=sap.m.Button    properties={'text': 'Dialog'}
        | `Pop Ui5 Frame`
        """
        selector = self.get_ui5_app_frame(timeout=timeout)
        self.push_ui5_frame(selector)
        return selector

    def pop_ui5_frame(self):
        """Sort du cadre où l'on se trouve et remonte d'un niveau.

        C'est le pendant de `Push Ui5 Frame` et de `Push Ui5 App Frame` : un appel pour chaque cadre
        où l'on est entré. Après être sorti du dernier, les keywords cherchent de nouveau dans la
        page principale, celle du launchpad. Pour revenir d'un coup à la page principale, quel que
        soit le niveau, appeler `Set Ui5 Frame` sans argument : c'est la forme à préférer dans un
        teardown.

        Rend le sélecteur du cadre quitté. Échoue quand on est déjà sur la page principale. Le
        navigateur, lui, ne bouge pas : l'application reste ouverte, seul change l'endroit où la
        bibliothèque cherche.

        Exemple :
        | `Push Ui5 App Frame`
        | `Pop Ui5 Frame`
        | ${stack}=    `Get Ui5 Frame Stack`
        | Should Be Empty    ${stack}
        """
        stack = self._frame_stack
        if not stack:
            raise AssertionError(
                "Pop Ui5 Frame: the frame stack is empty (already on the main "
                "page). Pair each Pop with a Push Ui5 Frame.")
        popped = stack.pop()
        logger.info("UI5 resolution scope: %s"
                    % (self._ui5_frame or "main page (no frame)"))
        return popped

    def list_page_iframes(self):
        """Liste les cadres de la page, c'est-à-dire les pages posées à l'intérieur de la page.

        La liste sert à vérifier la structure d'un launchpad SAP Build Work Zone : aucun cadre sur
        l'accueil, un par application ouverte. Elle aide aussi à comprendre pourquoi un contrôle
        reste introuvable. Pour entrer dans l'application affichée, prendre plutôt `Push Ui5 App
        Frame`, qui choisit le bon cadre.

        Rend une liste, dans l'ordre de la page. Chaque entrée porte ``id`` (l'identifiant du cadre)
        et ``src`` (l'adresse qu'il charge). La liste est vide quand la page n'a aucun cadre.

        Ne pas écrire un ``id`` lu ici dans un test : le launchpad le fabrique et il change d'une
        exécution à l'autre. Seuls les cadres du niveau courant sont lus, pas ceux qu'ils
        contiennent. La lecture n'attend pas.

        Exemple :
        | ${iframes}=    `List Page Iframes`
        | Length Should Be    ${iframes}    1
        """
        frames = self._evaluate(IFRAMES_PROBE_JS)
        return list(frames) if isinstance(frames, list) else []

    def get_ui5_frame_stack(self):
        """Dit dans quels cadres de la page la bibliothèque est entrée.

        Quand un contrôle bien visible à l'écran reste introuvable, la cause est souvent là : un
        cadre oublié, ou un cadre où l'on est resté. La réponse vient de la bibliothèque, pas du
        navigateur : aucune page n'est lue.

        Rend la liste des sélecteurs, du cadre le plus grand au plus petit. Une liste vide signifie
        que les keywords cherchent dans la page principale.

        Pour changer d'endroit : `Push Ui5 App Frame` entre dans l'application, `Pop Ui5 Frame`
        remonte d'un niveau, et `Set Ui5 Frame` sans argument revient à la page principale. Pour
        voir les cadres que la page contient, prendre `List Page Iframes`.

        Exemple :
        | `Push Ui5 App Frame`
        | ${stack}=    `Get Ui5 Frame Stack`
        | Length Should Be    ${stack}    1
        | `Pop Ui5 Frame`
        """
        return list(self._frame_stack)
