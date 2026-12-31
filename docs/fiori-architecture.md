> **🇬🇧 English** · [🇫🇷 Français](fiori-architecture.fr.md)

# Fiori / web side (phase 2)

> The `tests/`, `resources/`, `scripts/` and `tools/` folders cited here belong to
> the maintainer's workbench and are not part of the public repository.

The web half of the project. It automates SAP Fiori / S/4HANA (SAPUI5) apps and
plugs into the **same** Robot Framework business vocabulary as the ECC side, so
tests read identically across channels (see [architecture.md](architecture.md)).

## The core problem: dynamic UI5 ids

SAPUI5 generates DOM ids like `__xmlview0--__button12` that change between builds,
views, and even renders. CSS/XPath built on them is brittle. The fix is to stop
addressing the **DOM** and address the **UI5 control** instead.

## How it works

```text
  test  ──▶  fiori_keywords.resource  ──▶  Browser library (Playwright)  ──▶  page
                       │                              ▲
                       └──▶ SapFioriLibrary ──────────┘
                              injects the __SAPFX bundle (_ui5_js.py) which
                              resolves a control selector → stable control DOM id
```

- **Browser library** (Playwright) owns the page, the clicking and the typing.
- **`SapFioriLibrary`** turns a *UI5 control selector* into a selector Browser can
  use, via an injected JS bundle (`src/SapFioriLibrary/_ui5_js.py`) offering four
  engines (a fifth, `sid`, addresses SAP GUI for HTML pages, see below). The
  bundle is idempotent **per version** (a fingerprint derived from its content,
  exposed as `window.__SAPFX.__v`): a page already carrying the current version
  reinstalls nothing, and a newer version replaces an older one at the next
  keyword call without a page reload, preserving the hooks posed at injection
  (network instrumentation, MessageToast capture) instead of stacking or losing
  them. The engines:
  - **role**: scan the control registry, matching `controlType` (short *or* full
    name), `properties` (case-insensitive substring, or `/regex/`), `id`,
    `bindingPath`, `viewId`. → `Resolve Ui5 Control`. Returns
    `css=[id="<controlId>"]` (the *control* id, e.g.
    `sdk---app--searchControl-searchField`: stable, not the churny generated DOM id).
  - **xpath**: build an XML tree mirroring the **control hierarchy** (tag = control
    short type, attributes = its properties) and evaluate XPath over it, so you can
    express ancestry and predicates. → `Resolve Ui5 By Xpath`. Same return shape.
  - **wc**: scan of `ui5-*` custom elements, light DOM **and open shadow
    roots**, for **UI5 Web Components** pages with no classic UI5 runtime
    (see below). → `Resolve Wc Control`.
  - **dom**: generic scan (CSS + text + computed ARIA role +
    accessible name + attributes) for the **non-SAP regions** of a hybrid page
    (see below). → `Resolve Dom Element`.
- Apps render views asynchronously, so resolution **polls** until a control appears
  or `ui5_timeout` elapses, never a fixed sleep (the web twin of the ECC
  `Wait Until Element Present`). Right after a load,
  `Wait For Ui5 Idle    load_state=networkidle` also waits for the requests started
  before the bundle was injected; a rest that does not come names the requests
  still in flight.
- **Waiting for a state** needs no `Wait Until Keyword Succeeds` loop in the
  suite:

  | What the test waits for | Keyword |
  | --- | --- |
  | the page loaded, idle and drawn; its theme applied | `Wait For Ui5 Ready`, `Wait For Ui5 Theme` |
  | a dialog or a popover, open then closed | `Wait For Ui5 Popup`, `Wait For Ui5 Popup To Close` |
  | a toast, which lasts three seconds | `Wait For Ui5 Toast` |
  | a property, a number of controls, table rows | `Ui5 Property Should Be`, `Wait For Ui5 Match Count`, `Wait For Ui5 Table Rows` |
  | an element gone, per engine | `Ui5 Control Should Not Be Visible`, `Sid ...`, `Wc Control ...`, `Dom Element Should Not Be Visible` |
  | an address reached | `Wait For Page Location` |

  They share one rule: a page that cannot be read (still loading, without the
  expected engine, session lost) is neither an absence nor a count of zero. The
  wait goes on, then fails saying so.
- **Choosing a value** goes through the key or the value, never the position:
  `Select Ui5 Dropdown Entry By Key` for a list, `Pick Ui5 Value Help` for a
  value help (`F4`), which searches the value when the dialog draws only part of
  its rows and reads the field back. `Find Ui5 Table Row`, `Click Ui5 Table Row`
  and `Select Ui5 Table Row` designate a table row by the value of a column,
  scrolling a long table down to it, and `Select Ui5 Tab By Key` opens a tab.
- **Filling a form** goes through the names on the screen: `Fill Ui5 Fields` takes
  `Label=value` pairs and picks the gesture each field asks for (text, date,
  checkbox, list, several values), `Read Ui5 Fields` returns them all and `Ui5
  Fields Should Be` waits for them. The same name works in every other keyword,
  with `label=`: UI5 itself says which label belongs to which field.
- **Reading a whole list**: a page has loaded only its first rows, thirty out of
  4,133 for instance. `Read Full Ui5 Table` goes down, waits for each page of rows,
  reads it twice alike and checks the final count against the announced total. A
  `sap.ui.table` recycles its rows: each one is filed at its own place, never in the
  order it is seen.
- **Typing in a table** goes through the headers of the columns: `Add Ui5 Table
  Rows` clicks the button that adds a row, recognizes the new row by its data,
  wherever the application puts it, and fills it; `Fill Ui5 Table Row` corrects an
  existing row. A table redraws and recycles its rows: the row is looked for again
  before each cell.
- **Setting a state** says what the screen must show, not how many clicks:
  `Set Ui5 Checked State` checks or unchecks a checkbox, a switch, a radio
  button or a toggle button, does nothing when it is already so, and waits for
  the screen to show it.
- **The answer of the application to a gesture**: `Wait For Ui5 Message` waits
  for the message that was not there before, by type, field or code. An SAP
  Fiori elements page keeps its messages back while its error dialog is open:
  close it first.

```robotframework
Click Ui5 Control    controlType=Button    properties={'text': 'Create'}
Resolve Ui5 By Xpath    //Table//ColumnListItem//Button[@text='Edit']
Resolve Ui5 By Xpath    //*[@controlType='sap.m.SearchField']
${xpath}=    Get Ui5 Xpath    controlType=SearchField    # -> shortest unique //SearchField
```

### Shortest unique XPath (`Get Ui5 Xpath`)

Ported from playwright-sap `getShortestXPath`: given a resolved control, return the
shortest ``//suffix`` of its positional tree path that still resolves to exactly that
control. Useful for codegen and for turning a found control into a stable, readable
hierarchical locator.

### SAP WebGUI / SAP GUI for HTML: the `sid` engine

Classic ABAP WebGUI (SAP GUI for HTML) pages are **not** UI5. Their elements carry an
``lsdata`` attribute whose JSON holds a stable ``"SID"``: the same id space as SAP
GUI scripting (``wnd[0]/usr/ctxtVBAK-VBELN``). `Resolve Sid` matches it with a
``contains()`` XPath on ``@lsdata`` and returns an ``xpath=`` selector; `Click Sid` /
`Fill Sid Input` / `Sid Should Be Visible` build on it. The Spy captures SIDs too
(parsing ``lsdata``). This complements the UI5 engines for hybrid landscapes. The
OpenUI5 Demo Kit has no WebGUI, so this engine is proven live on an ABAP system; the
SID-XPath builder and the capture logic are also unit-tested.

**Moving and judging**: `Run Webgui Transaction` changes the transaction inside the
open session (the `~transaction=` address opens a new one on the server each time) and
judges the transaction really active. `Get Webgui Status Message` and
`Webgui Status Message Should Be` read the message type, the same in every language.
`Dismiss Webgui Windows` closes the windows above the screen without accepting anything,
and `Log Off Webgui Session` ends the session. After a gesture, the previous screen stays displayed
until SAP answers: these keywords, and `Sid Should Not Be Visible`, wait for that answer
before judging.

**Filling a screen by its labels**: `Fill Webgui Fields`, `Read Webgui Fields` and `Webgui
Fields Should Be` name each field as `Fill Screen Fields` does on SAP GUI, with the same
names: the page publishes the SAP GUI type of every element and the label SAP attaches to
it, so one resolver serves both channels. `Send Webgui Vkey` sends a key and fails when the
page does not pass it on to SAP, which is how the browser stays silent about a function that
is not active. `Pick Webgui F4 Value` picks a value in the input help of a field: the help shows
ten or twenty rows and the page receives the others on the way down, so it is read to its end first.

The channel also **reads tables**: `Read Webgui Grid` / `Get Webgui Grid Info` turn
an ALV rendered as HTML into rows keyed by the TECHNICAL column ids, and
`Get Webgui Session Identity` reads the system behind the session (the WebGUI mirror
of `Get System Identity` and `Get Rfc Connection Attributes`); right after a logon
or a navigation, give it a `timeout=`, because the header renders after the first
elements of the page. Two rendering facts drive the grid reader. The DOM SPLITS a
frozen-column grid into two HTML tables (`<id>-mrss-cont-left-content` and
`-none-content`) while each cell's SID reunifies it (`.../row[N]/cell[M]`, M
indexing the grid's own ``ColumnIDs``), so the reader addresses by SID and never by
DOM structure. And the grid PUBLISHES its contract in its ``lsdata``: column ids,
``totalRows``, ``visibleRows``, ``scrolling``, ``clientCellThreshold``. That last
point matters more than it looks: the server sends only the FIRST rows (43 to 200
measured against 2000 declared), so a grid reading is often partial and nothing in
the rows shows it. `Read Full Webgui Grid` goes down by the scroll bar and files each
row under its number, which is absolute: the page drops the oldest rows on the way.
`Find Webgui Grid Row`, `Double Click Webgui Grid Row` and `Select Webgui Grid Row` take
one row by the value of a column, and go down to it when it is not on screen.
`declared_rows` is returned for the partial case, and `Table Extract Should Be Complete` (`sapfx_common.table_extract`)
is the refusal rule the three channels share.

### UI5 Web Components: the `wc` engine

Pages built on **UI5 Web Components** (the SuccessFactors home page,
ui5-webcomponents apps) have **no classic UI5 runtime at all**: no
`window.sap`, an empty element registry: the role and xpath engines are
structurally blind there. The `wc` engine looks for `ui5-*` custom elements in
the **light DOM and in every open shadow root** (closed shadow roots stay out
of reach, as they do for Playwright). That deep traversal dates from
2026-08-26: the earlier description, "application content stays in the light
DOM via slots, only component internals live in shadow roots", was disproved
by a SAP Build Work Zone shell, which nests components INSIDE the shadow roots
of other components (6 hosts in light DOM, 16 in depth, three `ui5-button`
among them that the engine could not see):

- `tag=Button` (short type) matches `ui5-button` **and scoped tags**
  `ui5-button-<suffix>` (UI5 WC scoping); a full tag (`tag=ui5-button`) works too.
  It designates that component alone, never a sibling of its family
  (`ui5-button-badge`): each UI5 Web Component carries its pure name as an
  attribute, and the engine compares that name. A host without the attribute is
  compared by its tag, a scoping suffix allowed;
- `properties=` matches host attributes/properties with the *same* matcher as
  the role engine (case-insensitive substring, bounded `/regex/`: shared
  `valueMatches` implementation); `text=` matches the trimmed `textContent`;
- `name=` matches the host's **accessible name** (what a screen reader would
  announce): `aria-labelledby`/`aria-label`, then the UI5 Web Components
  convention `accessible-name` (attribute) / `accessibleName` (non-reflected
  JS property), then label/visible text. The user-intent locator for an
  icon-only `ui5-button` or an unlabelled `ui5-input`;
- WC hosts often have no id, so matches come back as **CSS paths** anchored at
  the closest ancestor with an id; a shadow root boundary becomes a DESCENDANT
  combinator (a space), the only form Playwright's CSS can pierce for the actual
  click and fill (`Click Wc Control`, `Fill Wc Input` targets the internal
  `<input>`).

The web recorder captures/records WC hosts on registry-less pages too
(`Click Wc Control`, Alt+click assertions). Proven live
(`tests/robot/fiori_wc_smoke.robot`) on the OpenUI5 Demo Kit shell, built in
UI5 Web Components with genuine scoped tags, and on a registry-less UI5 Web
Components for React story page.

### Launchpad iframes: `Set Ui5 Frame` (Work Zone / cFLP)

SAP Build Work Zone and the classic cFLP embed each app in an **iframe**, often
cross-origin: the UI5 runtime the bundle needs lives *inside* the frame, not in
the shell. `Set Ui5 Frame    iframe#application-...` switches the library: the
bundle is injected and evaluated **in the frame's context**, and every returned
selector is prefixed with the frame + Playwright's `>>>` piercing combinator
(which crosses origins). `Set Ui5 Frame` without argument switches back to the
main page. Proven live on the OpenUI5 Demo Kit sample iframe, which carries its
own UI5 runtime (`tests/robot/fiori_frame_smoke.robot`: scoping, actions,
frame reload, frame navigation); it was also exercised on a real SAP Build
Work Zone cFLP on 2026-08-23. Not re-verified live: two app frames at once.

### Hybrid pages: composition probe, frame stack, `dom` engine

A real composite screen (Work Zone shell + a UI5 app in one iframe + a WebGUI
transaction in another + a React/vanilla widget in a portlet) mixes technologies
**per region of the same page**. Three keywords make that first-class:

- **`Get Page Composition`**, the hybrid perception probe: reports, per region,
  which technologies are present (classic UI5 runtime / `ui5-*` WC hosts /
  WebGUI `lsdata` elements / React-Angular-Vue hints), the **recommended
  engines** in fallback order, and every iframe with a reusable Browser
  selector plus its own probed composition (one level deep, best-effort; an
  unreachable frame carries an `error` field, never a failed perception).
  Call it first on an unknown screen to know *which engine to aim where*.
- **`Push Ui5 Frame` / `Pop Ui5 Frame` / `Get Ui5 Frame Stack`**, nested-frame
  scoping on top of `Set Ui5 Frame` (which replaces the whole stack): each
  level stacks, the effective scope is Browser's `level1 >>> level2` chaining.
  A surplus `Pop` fails loudly, never a silently wrong scope.
- **the `dom` engine** (`Resolve/Click/Fill Dom …`, `Get Dom Text`,
  `Get Dom Match Count`, `Dom Element Should Be Visible`): generic matching
  on CSS, text, ARIA role and attributes (same `valueMatches` rules as role/wc,
  same CSS paths as wc, open shadow roots included: a path that crosses a
  boundary is resolved segment by segment, the way Playwright's CSS pierces)
  so the non-SAP regions enter the *same grammar*
  (polling, fallback chain and healing telemetry included) instead of falling
  back to raw Browser selectors outside the library. `role=` is the
  **computed** ARIA role: the explicit `role` attribute *or* the implicit
  HTML semantics (a bare `<button>`, `a[href]` → `link`,
  `input[type=checkbox]` → `checkbox`, `h1`-`h6` → `heading`…, a pragmatic
  HTML-AAM subset). `name=` is the **accessible name** (simplified
  accname in W3C precedence order: `aria-labelledby`, `aria-label`,
  `label[for]`/wrapping label, `alt`, button `value`, visible text, `title`,
  `placeholder`). Together they give **user-intent locators** à la
  Playwright `getByRole(name=…)`: `role=button    name=Fermer la
  notification` survives any DOM/CSS refactoring that keeps the widget
  accessible. On a SAP region, the dedicated engine always wins; `dom` is
  the last resort by design.

Proven live on the OpenUI5 Demo Kit sample page (UI5 runtime, UI5 Web
Components shell, a non-SAP consent banner, a sample iframe with its own
runtime; `tests/robot/fiori_hybrid_smoke.robot`). Not verified live: a WebGUI
`lsdata` element in the same page and two nested frame levels, which no
public target carries.

### Selector fallback chain: `Resolve Ui5 With Fallback`

One keyword, five engines: tries **role**, then **xpath**, then **sid**, then
**wc** (`wc={'tag': 'Button', 'text': '…'}`, e.g. an app re-platformed to UI5
Web Components whose registry disappeared), then **dom**
(`dom={'role': 'button', 'text': '…'}`: the last resort, a region
re-platformed outside any SAP framework), each
with its own short timeout, and logs a WARNING whenever it succeeds on anything
but the first engine: a healed locator is never silent (the log tells you which
selector to fix, and the repair is appended to the cumulative
`SAPFX_HEALING_LOG` journal when configured; see
`sapfx_common.healing_telemetry`). Failures list what *each* engine tried; role
failures add a type-level hint (« N control(s) of that type ARE rendered » vs
« none at all ») so a wrong property is distinguishable from a wrong control type.
Since 0.8.7 a fallback form that designates SEVERAL controls is refused as an
« ambiguous repair » and the next form is tried: `//Button` used to « repair »
the Go button of a Fiori Elements list into the variant selector, the first of
nine buttons. The journal line names the control retained (`resolved`).

### Fiori Elements: stable `idSuffix`

Fiori Elements v4 generates stable, semantic control ids ending in patterns like
`fe::table::Travel::LineItem-innerTable`. The `idSuffix` selector key matches on
that suffix (role engine + capture); the recorder emits it automatically when a
control id carries an `fe::` marker: the most robust locator for FE apps.

### Ported from playwright-sap

The control-tree + XPath engine, own+inherited property extraction, the property
matcher, interactable-element drilling, and the Spy's priority property allowlist
are derived from **playwright-sap** (Apache-2.0; see the project NOTICE),
re-implemented as a single injected bundle (no Playwright fork) for Robot Framework.

> **Why not `RecordReplay.findDOMElementByControlSelector`?** SAP's
> `sap.ui.test.RecordReplay` works, and wdi5 is built on it. This page used to say
> that it threw internally (`reading 'ancestor'`) outside the OPA5 pipeline: that
> was our mistake. Our first design passed the selector bare, where the API expects
> it wrapped, `{selector: {...}}`. Measured on 2026-12-27 on UI5 1.71, 1.149 and
> 1.154: wrapped, it resolves; bare, the same error comes back. We keep our own
> engines because they also count matches, resolve XPath and DOM containment, and
> load no test module into the application (`findAllDOMElementsByControlSelector`,
> for one, does not exist in 1.71).
>
> **Composite inputs.** `sap.m.Input` / `SearchField` render an inner
> `<input>`/`<textarea>` inside the control root `<div>`; you cannot type into the
> div. `Fill Ui5 Input` drills to the inner field automatically.

## Validation

`tests/robot/fiori_smoke.robot` passes end-to-end against the live OpenUI5 Demo Kit
(Robot Framework 7.4.2, Browser 20.0.0): resolve a control by type to its stable id,
fill its inner input, and confirm a missing control fails with a clear message.

Version coverage beyond the current runtime:

- **UI5 < 1.67** (pre-`Element.registry`): the `registryForEach` DOM fallback
  is still in the bundle and locked by `tests/unit/test_ui5_compat.py`, but it
  is **no longer proven live**: its smoke ran a 1.60 runtime inside a
  synthetic page and was retired on 2026-10-13 (live validation only, and no
  live target serves a runtime older than 1.67 any more).
- **UI5 2.0 nightly**: `fiori_ui5v2_smoke.robot` proves the `ElementRegistry`
  module branch and zero dependency on APIs removed in 2.x (`sap.ui.getCore()`,
  `Element.registry`, `sap.ui.version`). NB: at UI5con (July 2026) SAP
  announced that no UI5 2.0 release is planned: the official modernization
  path is the legacy-free 1.x line. This smoke therefore remains a
  non-blocking sentinel for as long as the nightly/2 CDN is served (it may
  disappear); the 1.136-legacy-free smoke is the forward-looking target.
- **Cross-origin iframes**: `fiori_frame_smoke.robot` (see `Set Ui5 Frame` above).
- **Fiori Elements v4**: `fiori_sflight_smoke.robot` vs a local cap-sflight.

## Why not Selenium / raw CSS / wdi5

- **Raw CSS/XPath**: breaks on id churn, the exact problem we're avoiding.
- **wdi5**: excellent and UI5-native, but it is WebdriverIO-based and lives outside
  Robot Framework. Our stack is Robot, so the Browser library plus the injected
  `__SAPFX` bundle keeps everything in one runner and one report alongside the ECC
  suites.

## Testing without SAP

Zero access needed: point `FIORI_BASE_URL` at the **OpenUI5 Demo Kit**
(`https://sdk.openui5.org/`). Its controls are the same SAPUI5 controls as a real
S/4HANA, so the locator strategy, `SapFioriLibrary`, and the web Spy can all be
built and tested against public demo pages. See
[testing-without-sap.md](testing-without-sap.md).

## Capture tooling

The web Recorder captures locators from a live page: **hover** highlights the
control under the cursor (blue box + label chip); **click** captures it into a
**floating panel** with per-row `role` / `xpath` / `sid` / `all` **copy** buttons
(and copies the latest to the clipboard). It picks the best property from the
priority allowlist and emits `Resolve Ui5 Control` + `Resolve Ui5 By Xpath`
(shortest unique) lines, with `idSuffix` for Fiori Elements controls, plus
`Resolve Sid` on classic WebGUI pages. **Record mode** (`rec`) transcribes a whole
flow: clicks → `Click Ui5 Control`, typed fields → `Fill Ui5 Input`, Alt+click →
visibility assertion, **Shift+Alt+click → `Ui5 Text Should Be` value assertion**;
`export` downloads a runnable `.robot` file. Works inside launchpad iframes too
(the panel titles show `[iframe]`; the extension injects into all frames).
Two front-ends, one program:

- `tools/recorder_web/recorder_snippet.js`: paste into the DevTools console.
- `tools/recorder_web/extension/`: MV3 browser extension; click the icon → Start.
  It injects `recorder.js` into the page's MAIN world (to reach `window.sap`) via
  `chrome.scripting` + `activeTab` (no broad host permissions). Generated icons
  (`gen_icons.py`) and a store-ready zip builder (`package.py` + `PUBLISHING.md`).

Both JS files are **generated from the bundle**
(`python -m SapFioriLibrary.regen_recorder`) so capture never drifts from
resolution; a unit test guards the sync. SAP's built-in **UI5 Test Recorder**
(Ctrl+Shift+Alt+T) is a complementary heavier option.

## Status

- [x] `SapFioriLibrary` role + **XPath** engines, interaction convenience keywords.
- [x] Ported playwright-sap locator engine (tree/XPath/matcher/drill/allowlist).
- [x] **Shortest unique XPath** generation (`Get Ui5 Xpath`).
- [x] **WebGUI `sid` engine** (`Resolve/Click/Fill Sid…`) for SAP GUI for HTML.
- [x] `fiori_keywords.resource` mirroring the ECC vocabulary.
- [x] Off-browser unit tests for the selector + bundle + sid + recorder-sync logic.
- [x] **Smoke suite passes end-to-end** vs the live OpenUI5 Demo Kit (RF 7.4.2 /
      Browser 20.0.0): role short/full, XPath tree + `@controlType` predicate, fill
      inner input, match count, shortest-xpath round-trip, both engines fail clearly.
- [x] Web Recorder: hover-highlight, in-app panel, record mode + `.robot` export,
      generated from the bundle (snippet + MV3 extension).
- [x] **Multi-version**: UI5 1.71 → 2.0 nightly proven live (registry fallback
      chain; the < 1.67 DOM fallback stays in the bundle, unit-locked, no longer proven live), `Get Ui5 Page Tree mode=diff`, perception for rf-mcp.
- [x] **0.2.0**: `Set Ui5 Frame` (Work Zone/cFLP iframes), `Resolve Ui5 With
      Fallback` (role→xpath→sid, logged healing), Fiori Elements `idSuffix`,
      `Ui5 Text Should Be` (+ recorder assertion capture).
- [x] **0.2.5**: **`wc` engine** for UI5 Web Components pages without a classic
      runtime (light-DOM `ui5-*` scan, scoped tags, shadow-piercing click/fill,
      recorder capture; offline fixture smoke 6/6), fallback chain extended to
      role→xpath→sid→wc, healing telemetry journal (`SAPFX_HEALING_LOG`).
- [x] **Visual channel** (perceptual-hash baselines over a page capture,
      for what the UI5 tree does not say): moved to the workshop tools with
      version 0.8.6.

## Trademarks

SAP, SAP ECC, SAP S/4HANA, SAP Fiori, SAP BTP, SAP Business AI Platform, SAP HANA, SAP NetWeaver, SAP
GUI, SAPUI5, ABAP and the other SAP products and services mentioned are
trademarks or registered trademarks of SAP SE or its affiliates in Germany and
in other countries. SAPFX is an independent open-source project, not affiliated
with, sponsored or endorsed by SAP SE.
