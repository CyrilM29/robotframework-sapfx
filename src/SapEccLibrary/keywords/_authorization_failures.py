"""Mixin *journal des échecs d'autorisation* (SU53 pour un autre utilisateur).

Un refus d'autorisation affiché à l'écran ne nomme pas toujours l'objet en
cause : SE16 refuse une table par ``MO/E/419``, sans paramètre, que le droit
manquant soit ``S_TABU_DIS`` (groupe de la table) ou ``S_TABU_NAM`` (nom de
la table), mesuré le 2026-10-12 sur ABAP Platform 2023. Le journal SU53 le
nomme, avec les valeurs contrôlées et le code de retour ; un administrateur
le lit pour un AUTRE utilisateur, ce qui évite de donner SU53 au compte
restreint (qui en serait refusé au lancement).

Lecture seule. Logique pure (appariement des couples champ/valeur, lecture
« avant / après », filtre) dans ``sapfx_common.authorization_failures``.
"""
from robot.api.deco import keyword

from sapfx_common import authorization_failures as journal
from sapfx_common.robot_args import as_optional_int

_SU53 = "SU53"
_OTHER_USER_BUTTON = "wnd[0]/tbar[1]/btn[5]"
_USER_FIELD = "wnd[1]/usr/ctxtG0010_BNAME"
_CONFIRM_BUTTON = "wnd[1]/tbar[0]/btn[0]"
# La grille du journal n'est pas à la même profondeur selon la release (mesuré
# le 2026-10-25, scénario 25) : sur la 758 elle est sous DEUX GuiSplitterShell,
# sur la 754 sous UN seul (la moitié haute est un HTMLViewer, jamais lue). Les
# chemins sont essayés du plus profond au plus court, et seul un GridView est
# retenu : jamais un splitter pris pour la grille.
_JOURNAL_GRIDS = (
    "wnd[0]/usr/cntlGRID1/shellcont/shell/shellcont[1]/shell/shellcont[1]/shell",
    "wnd[0]/usr/cntlGRID1/shellcont/shell/shellcont[1]/shell",
    "wnd[0]/usr/cntlGRID1/shellcont/shell",
)


class AuthorizationFailureKeywords:
    """Mixin ajouté à :class:`SapEccLibrary`. Suppose ``self.session`` connectée
    sous un utilisateur autorisé à lire SU53 pour un autre utilisateur."""

    @keyword(tags=["touches:transaction:SU53"])
    def read_authorization_check_failures(self, user, max_rows=None):
        """Lit dans SU53 les derniers droits que SAP a refusés à un utilisateur, le plus récent en
        premier.

        Quand SAP refuse une action, l'écran ne dit pas toujours quel droit manque. La transaction
        SU53 le dit : l'objet d'autorisation contrôlé, l'unité d'un droit SAP, et les valeurs
        demandées. Le keyword la lit pour un autre utilisateur, depuis la session d'un compte qui en
        a le droit : l'utilisateur restreint n'a pas à lancer SU53.

        Arguments :
        - ``user`` : l'utilisateur dont on lit les refus.
        - ``max_rows`` : le nombre de refus à lire au plus. Sans lui, tous.

        Rend une liste de dictionnaires, vide quand il n'y a aucun refus :
        - ``object`` : l'objet d'autorisation, ``S_TABU_DIS`` par exemple ;
        - ``fields`` : les champs contrôlés et leur valeur ;
        - ``rc`` : ``4`` quand l'utilisateur a l'objet, mais pas avec ces valeurs ; ``12`` quand il
          ne l'a pas du tout ;
        - ``date``, ``time`` et ``instance`` : quand, et sur quel serveur ;
        - ``application``, ``display_name`` et ``for_user`` : des textes de l'écran, à ne pas
          comparer.

        Les anciens refus restent dans la liste. Pour isoler ceux d'une action, lire avant, lire
        après, puis comparer par `Get New Authorization Check Failures`. Un refus n'a pas toujours
        bloqué l'utilisateur : SE16 contrôle deux objets et se contente d'un seul.

        La session quitte son écran et reste dans SU53. Le keyword échoue si l'utilisateur n'existe
        pas, ou si SU53 n'affiche pas les refus de cet utilisateur.

        Exemple :
        | ${before}=    `Read Authorization Check Failures`    SAPFX_TABDIS
        | `Switch Sap Session`    restricted
        | ${refused}=    `Reach Se16 Selection Screen`    T000
        | `Switch Sap Session`    admin
        | ${after}=    `Read Authorization Check Failures`    SAPFX_TABDIS
        | ${fresh}=    `Get New Authorization Check Failures`    ${before}    ${after}
        | `Authorization Check Failures Should Contain`    ${fresh}    S_TABU_DIS
        | ...    rc=4    ACTVT=03    DICBERCLS=SS
        """
        # la colonne de l'utilisateur concerné est vide dans SU53, seul le titre de la fenêtre lie
        # le journal à l'utilisateur : d'où son contrôle avant la lecture.
        # le journal est plafonné à 100 entrées par instance ; plein, chaque nouvel échec chasse le
        # plus ancien, ce que la comparaison avant et après absorbe.
        name = str(user).strip().upper()
        if not name:
            raise ValueError("Read Authorization Check Failures needs a user name.")
        limit = as_optional_int(max_rows, "max_rows")
        self.run_transaction(_SU53)
        self.wait_until_busy_done()
        self.click_element(_OTHER_USER_BUTTON)
        self.wait_until_busy_done()
        self.input_text(_USER_FIELD, name)
        self.click_element(_CONFIRM_BUTTON)
        self.wait_until_busy_done()
        if self.session.findById("wnd[1]", False) is not None:
            # Utilisateur inconnu (mesuré) : la saisie reste ouverte, sans
            # message ; reconnue à sa STRUCTURE (le champ de saisie est encore
            # là). Toute autre modale est nommée, jamais prise pour celle-là.
            unknown_user = self.session.findById(_USER_FIELD, False) is not None
            self.dismiss_modal_window(window=1)
            if unknown_user:
                raise AssertionError(
                    "SU53 did not accept the user '%s' (the user dialog stayed "
                    "open and was cancelled): check that the user exists in this "
                    "client." % name)
            raise AssertionError(
                "SU53 opened an unexpected dialog after the user '%s' was "
                "entered; it was cancelled. Perceive the screen with `Get Screen "
                "Signature` before reading again." % name)
        title = str(getattr(self.session.findById("wnd[0]"), "Text", "") or "")
        if not journal.title_names_user(title, name):
            raise AssertionError(
                "SU53 does not show the journal of '%s': the window title is '%s'. "
                "Reading it would attribute another user's failures." % (name, title))
        rows = self.read_full_grid(self._journal_grid(), max_rows=limit,
                                   columns=list(journal.FAILURE_COLUMNS))
        return journal.parse_failure_rows(rows)

    def _journal_grid(self):
        """L'identifiant de la grille du journal SU53 sur CETTE release : le
        premier chemin connu qui porte une GridView, jamais un conteneur."""
        for grid_id in _JOURNAL_GRIDS:
            element = self.session.findById(grid_id, False)
            if element is not None and self._is_grid_view(element):
                return grid_id
        raise AssertionError(
            "SU53 shows no journal grid at the known places (%s): perceive the "
            "screen with `Get Screen Signature` before reading again."
            % ", ".join(_JOURNAL_GRIDS))

    def get_new_authorization_check_failures(self, before, after):
        """Compare deux lectures de SU53 et rend les seuls refus apparus entre les deux.

        SAP garde les anciens refus d'un utilisateur : une seule lecture ne dit pas lesquels
        viennent du test. Lire donc par `Read Authorization Check Failures` avant l'action, relire
        après, et passer les deux listes ici. Ne pas faire tourner deux tests en même temps avec le
        même utilisateur : leurs refus se mélangeraient.

        Arguments :
        - ``before`` : la liste lue avant l'action.
        - ``after`` : la liste lue après.

        Rend la liste des nouveaux refus, sous la même forme, vide quand rien n'a été refusé. Un
        même refus répété compte autant de fois qu'il s'est produit.

        Le keyword n'échoue pas de lui-même : enchaîner avec `Authorization Check Failures Should
        Contain` ou `Authorization Check Failures Should Not Contain`. Lire les deux listes avec le
        même ``max_rows``, ou mieux sans lui : une première liste coupée ferait passer d'anciens
        refus pour des nouveaux.

        Exemple :
        | ${before}=    `Read Authorization Check Failures`    SAPFX_TABDIS
        | `Switch Sap Session`    restricted
        | ${refused}=    `Reach Se16 Selection Screen`    T000
        | `Switch Sap Session`    admin
        | ${after}=    `Read Authorization Check Failures`    SAPFX_TABDIS
        | ${fresh}=    `Get New Authorization Check Failures`    ${before}    ${after}
        | Should Not Be Empty    ${fresh}
        """
        return journal.new_failures(before or [], after or [])

    def authorization_check_failures_should_contain(self, failures, authorization_object,
                                                    rc=None, **fields):
        """Vérifie que SAP a bien refusé un droit précis, parmi des refus déjà lus.

        À poser après un accès qui doit être interdit : il prouve que le refus vient du droit
        attendu, et non d'une autre cause. Donner la liste de `Get New Authorization Check Failures`
        plutôt que toute la lecture, qui peut contenir le même refus d'un jour passé.

        Arguments :
        - ``failures`` : la liste de refus où chercher.
        - ``authorization_object`` : l'objet d'autorisation attendu, ``S_TABU_DIS`` par exemple.
        - ``rc`` : ``4`` pour exiger que l'utilisateur ait l'objet sans ces valeurs, ``12`` qu'il ne
          l'ait pas du tout. Sans lui, les deux conviennent.
        - ``fields`` : les champs et leur valeur exacte, en arguments nommés : ``ACTVT=03``. Un
          champ non cité n'est pas contrôlé.

        Rend la liste des refus trouvés.

        Échoue si aucun refus ne correspond, en montrant ce qui était attendu et ce que la liste
        contient. Si l'objet attendu n'y est pas mais qu'un autre y figure, l'accès a été refusé
        pour une autre raison que prévu. Échoue aussi sur un nom d'objet ou de champ que SAP ne peut
        pas porter : plus de dix caractères, une espace, une étoile.

        Exemple :
        | ${before}=    `Read Authorization Check Failures`    SAPFX_TABDIS
        | `Authorization Check Failures Should Contain`    ${before}    S_TABU_DIS
        | ...    rc=4    ACTVT=03    DICBERCLS=SS
        """
        entries = list(failures or [])
        found = journal.matching_failures(entries, authorization_object, rc, fields)
        if not found:
            raise AssertionError(journal.format_failure_absence(
                entries, authorization_object, rc, fields))
        return found

    def authorization_check_failures_should_not_contain(self, failures, authorization_object,
                                                        rc=None, **fields):
        """Vérifie qu'un droit précis n'a pas été refusé, parmi des refus déjà lus.

        À poser après une action permise, ou pour prouver qu'un refus vient d'un seul droit. Donner
        la liste de `Get New Authorization Check Failures` : une lecture complète peut contenir un
        refus ancien, sans rapport avec le test.

        Arguments :
        - ``failures`` : la liste de refus où chercher.
        - ``authorization_object`` : l'objet d'autorisation qui ne doit pas y être, ``S_TABU_DIS``
          par exemple.
        - ``rc`` : ne chercher que les refus de code ``4`` (objet présent, autres valeurs) ou ``12``
          (objet absent).
        - ``fields`` : les champs et leur valeur exacte, en arguments nommés : ``ACTVT=03``. Plus on
          en cite, plus la recherche est étroite.

        Échoue en nommant les refus trouvés.

        Un nom d'objet ou de champ que SAP ne peut pas porter est refusé : dix caractères au plus,
        des lettres, des chiffres, ``_``, ``-`` ou ``/``.

        Une liste vide passe, et un nom bien formé mais mal orthographié passe aussi : un refus
        absent ne dit pas si l'objet existe. Contrôler l'objet et ses champs dans la transaction
        SU21, ou l'objet seul par ``Count Authorization Object Usage`` de SapApiLibrary, qui échoue
        quand le système ne le connaît pas.

        Exemple :
        | ${before}=    `Read Authorization Check Failures`    SAPFX_TABDIS
        | `Authorization Check Failures Should Not Contain`    ${before}    S_TABU_DIS
        | ...    ACTVT=03    DICBERCLS=SC
        """
        found = journal.matching_failures(list(failures or []), authorization_object,
                                          rc, fields)
        if found:
            raise AssertionError(
                "Unexpected authorization check failure(s) for %s:\n  %s" % (
                    str(authorization_object).upper(),
                    "\n  ".join(journal.describe_failure(entry) for entry in found)))
