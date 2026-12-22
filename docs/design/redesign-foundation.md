# Redesign foundation

This is the base the page redesigns build on. It covers the colour tokens, the
shell, the log page frame and the components in `frontend/src/components/ui`.
The artboards live outside the repo, in `.design-handoff/` (gitignored).

Read this before you restyle a page. Then open the page's artboard and match it
with the pieces below. If you need a colour or a component that isn't here,
add it here rather than inline.

## Rules

- No hex values and no raw Tailwind palette classes (`bg-red-500`) in `.tsx`.
  `node scripts/check-design-tokens.mjs` fails the build on the second.
- Numbers in tables, metadata lines and filter bars are Geist Mono
  (`font-mono`). Big headline numbers in a StatCard stay in Geist, with
  `tabular-nums`.
- File names and ids are mono too: `orders.csv`, case ids.
- Sentence case for every heading, button and label. "New project", not "New
  Project".
- Copy is plain. Say what the thing does. No em dashes, no colons joining two
  sentences, straight quotes.
- One primary (ink) button per view. Everything else is secondary or ghost.
- The accent marks findings (a bad number, a critical step), not actions.
- Every icon-only button has an `aria-label`. Nav links set
  `aria-current="page"` (SectionTabs and the sidebar do this for you).

## Tokens

The CSS variables are in `frontend/src/index.css` (`:root` for light, `.dark`
for dark), mapped to Tailwind classes in `tailwind.config.js`. Old token names
still work, so pages that were never touched follow the new palette.

| Design hex | What it is | Class |
| --- | --- | --- |
| `#F7F7F5` | page ground | `bg-surface-0` |
| `#FFFFFF` | cards, sidebar | `bg-surface-2` |
| `#FBFBFA` | inset areas, menus | `bg-surface-1` |
| `#F3F4F1` | nav and button hover | `bg-surface-3` |
| `#ECEDE9` | muted segmented group | `bg-surface-4` |
| `#F2F2EE` | muted fill: active nav row, neutral pill, meter track | `bg-tint` |
| `#FAFAF8` | table row hover | `bg-row-hover` |
| `#E3E4E0` | card and sidebar border | `border-line` |
| `#D9DBD6` | control border (secondary button, input) | `border-line-strong` |
| `#ECEDE9` | rules inside a card, table rows | `border-line-divider` |
| `#111312` | primary text | `text-fg` |
| `#474C49` | secondary text | `text-fg-secondary` |
| `#5A5F5C` | muted text, table headers, breadcrumb | `text-fg-muted` |
| `#111312` fill + white text | primary button, active segment | `bg-ink text-ink-fg` |
| `#D9480F` | accent fill: bars, dots, underline marks | `bg-accent`, `fill-accent` |
| `#B83D0D` | accent as text, link hover | `text-accent-strong` (or `text-accent`) |
| `#FFF4EE` | soft accent background | `bg-accent-soft` |
| `#1F6B45` on `#E8F4EC` | good | `text-success bg-success/10` |
| `#2F6FB0` / `#1E3F6E` on `#EAF1FA` | info, object-centric | `text-info bg-info/10` |
| `#7A4F00` | warning text, small warning pill | `text-warning`, `<Pill tone="warning">` |
| `#5C3D00` on `#FFF8E8`, `#F0D9A8` rule | warning surface: callout, "worth checking" tile | `text-warning-strong bg-warning-soft border-warning-line` |
| `#A9AEAA`, `#C9CCC7` | target ticks, dashed borders | `bg-fg-faint`, `border-line-strong` |

Notes:

- `text-accent` renders in the strong shade in both themes, because the fill
  shade is 4.3:1 on white. Use `text-accent-strong` in new code so the intent
  is clear.
- `bg-accent text-white` gets the strong shade as its fill in light mode and
  dark text in dark mode, for contrast. A solid critical label should use
  `<Pill tone="critical">`.
- Dark theme keeps the order. Ground `#121311`, cards `#1B1C1A`, hover
  `#242522`, text `#EDEDEA`, accent `#E0561C` (text `#F2884F`). Ink inverts to
  a light fill with dark text. Every text tier is 4.5:1 or better on the
  ground, cards, hover and tint in both themes.
- Don't build a warning surface from `bg-warning/10`. A tint of the amber text
  colour comes out tan. `Callout tone="warning"` and `VizNotice tone="warning"`
  already use the soft tokens.
- Chart colours for ECharts and Recharts read `--chart-grid`, `--chart-tick`
  and the `--chart-tooltip-*` variables.
- Shared CSS classes (`.btn-primary`, `.btn-secondary`, `.card`, `.badge-*`,
  `.segment-*`, `.page-title`, `.fm-table`) match the redesign. The old
  button, card, badge and select classes are deleted; use the components
  below. `.input` stays only until the OCPM and AI files move to `Input`.
  `npm run check:legacy-ui` fails on any of them, on raw `<select>`, on
  Recharts imports and on literal hex colours in `.tsx`.

## Shell

`components/Layout`:

- `Layout.tsx` is the frame. The sidebar is fixed at 232px; `<main>` has
  padding `28px clamp(16px,3vw,36px) 48px` and no max width. Wrap page content
  in `<Page>` to get the design's width.
- `Sidebar.tsx` follows Main.dc.html. Groups come from `navConfig.ts` by
  `placement`: `workspace`, `improve`, `footer` (Settings & connectors) and
  `more` (pages in the account menu: alerts, connectors, object-centric,
  governance, templates, admin). Recent logs come from
  `useUIStore().recentLogs`, which `useActiveContext` fills as logs are
  opened.
- Under 768px the sidebar is a drawer and `Header.tsx` is a slim top bar with
  a menu button and search. The design stacks at 760px; md (768px) is the
  nearest breakpoint.
- `RouteBreadcrumb` shows a breadcrumb on deep pages that draw no header of
  their own. It hides itself while any `PageHeader`, `LogPageHeader` or the
  legacy `common/PageHeader` is mounted. A page with a hand-built header can
  call `usePageHeader()` to hide it.
- One scroller per page, the document. No page section gets a height from
  the viewport (`calc(100vh - ...)`, `h-screen`, `max-h-[..vh]`) together with
  `overflow-auto`. Canvases take `.h-canvas` (fits the viewport, 420px to
  720px) and side panels next to them grow with the page. Inner scrolling is
  for bounded widgets only, such as a list in a card with a fixed pixel
  max height, a dialog, a drawer or the command palette. The log tab bar is
  sticky and shows the log name once the header has scrolled away.
  `frontend/scripts/check-single-scroll.mjs` checks this in a real browser.
- `useActiveContextStore` has the current project and log (resolved once by
  the sidebar). Read it instead of fetching the project again.
- Every route must stay reachable. `npm run check:nav-coverage` checks
  App.tsx against `navConfig.ts` and the analysis palette.

## Log page frame

`components/Layout/LogFrame.tsx` is a layout route in `App.tsx`. These routes
sit inside it: `/process`, `/variants`, `/bottlenecks`, `/rework`,
`/root-cause`, `/conformance`, `/cases-at-risk`. It renders, in order:

1. Breadcrumb `Projects / project name`.
2. The log name as a 22px mono h1, then `events · activities · ingested date`.
3. Actions, ending in the primary "Ask about this log" (`data-tour="ask-ai"`).
4. The log tabs: Map, Variants, Performance, Conformance, Cases, and All
   analyses on the right.
5. Sub-view pills on Performance (Bottlenecks, Rework, Root cause, Timing,
   Automation candidates) and Cases (All cases, At risk, Outliers, Tagged).
   Timing and Automation candidates are `/bottlenecks/:id?view=timing` and
   `?view=automation`. Outliers and Tagged open the hub analyses
   `density-clusters` and `case-tags`, and `logTabFor` lights up Cases for
   them.
6. The page.

Tabs map to routes like this. Map is `/process/:id?tab=map`, Variants is
`/variants/:id`, Performance is `/bottlenecks/:id`, Conformance is
`/conformance/:id`, Cases is `/process/:id?tab=cases` and All analyses is
`/process/:id?tab=analysis`. `logTabFor(pathname, search)` decides which tab
is current; any log route it doesn't know counts as All analyses.

To put a page in the frame, move its `<Route>` inside the `<LogFrame />`
block. Use `<LogFrame fill />` for a page that needs a fixed-height canvas.
The page itself then starts below the tabs, so drop its own title row, back
link and log name. Start with the filter bar or the page's own sub-heading.

Every log tab shows the same header actions: Export, Share, then Ask about
this log. `components/Filters/LogExportShare.tsx` draws Export and Share.
Share copies the page link (filters included); there is no share backend.
A page that sets nothing gets the plain pair, whose Export menu offers the
event log file. A page with its own downloads passes them to the Export menu
through `useLogHeaderActions(node, deps, badges)`, exported from
`LogFrame.tsx`; the slot clears when the page unmounts. Other page actions
(Track as initiative, Rescore) go in the page body, next to what they act on,
not in the log header.
`useLogHeaderActions(<LogExportShare eventLogId={id} analysis="variants" filters={filters} items={[{ label: 'PDF report', icon: Download, onSelect: exportPdf }]} />, [filters])`

`LogPageHeader` is exported too, for a page that needs the header outside the
layout route. Props are `logId`, `active`, `meta`, `actions` (buttons before
Ask), `badges` and `hideTabs`.

Single-analysis pages with their own route (Drift, Case timelines) use a
different header. That is a `PageHeader level="sub"` with the breadcrumb
`orders.csv / All analyses` and width `narrow`.

### Analysis header and its actions slot

The analyses that open inside the All analyses tab (`?tab=analysis&analysis=<id>`,
`components/AnalysisHub`) sit under the log header, so their header has no
breadcrumb. `AnalysisView` in `AnalysisHub.tsx` draws a 24px h2 title, the
subtitle, and an empty actions slot on the right of the title. The title is
the item's `label` and the subtitle its `subtitle` (falling back to
`description`, the shorter line on the catalogue card). Both use the
artboard's wording: Workload, Timing variability, Eventually-follows, Case
clusters, Performance map, Calendar.

A module puts its controls into the slot with `AnalysisHeaderActions` from
`components/AnalysisHub/analysisHeader.tsx`:

```tsx
import { AnalysisHeaderActions } from './analysisHeader';

return (
  <div className="flex flex-col gap-4">
    <AnalysisHeaderActions>
      <SegmentedControl label="Clock" variant="muted" ... />
    </AnalysisHeaderActions>
    ...
  </div>
);
```

The children render through a portal, so they keep the module's state and
handlers. Outside the hub (no slot provider) they render in place as a
right-aligned row, so a module still works when something else mounts it.
Render `AnalysisHeaderActions` once per module, in every state that should
show controls (it is fine to leave it out while loading). CalendarHeatmap and
CaseOverlap use it.

`subtitleInModule: true` on an item hides the header subtitle while a module
still prints its own line. PerformanceDFG has it; remove the flag once its
line moves out.

## Components

Import from `@/components/ui`.

**Page** sets the max width and the gap between blocks. Widths are
`default` (1240px), `wide` (1320px, log pages), `narrow` (1140px) and `full`.
`<Page width="default" gap="lg">...</Page>`

**PageHeader** is the h1 row. `level="page"` is 28px, `level="sub"` is 24px.
`<PageHeader title="Projects" subtitle="5 projects" actions={<Button variant="primary" size="lg">New project</Button>} />`

**Breadcrumb** is a muted trail with `/` separators. Mark file names `mono`.
`<Breadcrumb items={[{ label: 'orders.csv', to: `/process/${id}`, mono: true }, { label: 'All analyses', to: '...' }]} />`

**Button** comes in `primary` (ink), `secondary` (white, bordered) and `ghost`.
Sizes are `sm` 32px, `md` 36px and `lg` 38px. Add `iconOnly` plus an
`aria-label` for a square icon button. `ButtonLink` is the router-link
version and `buttonClasses()` gives the classes alone.
`<Button variant="secondary" size="sm" icon={<Download size={14} />}>Export</Button>`

**Card** is white with a 1px border and 12px radius. Add **CardHeader**
(16px h2, 12px subtitle, action on the right, divider) and **CardBody**.
`<Card aria-labelledby="logs-h"><CardHeader id="logs-h" title="Event logs" subtitle="Worst health first." action={<Link to="/projects">All logs →</Link>} /><Table>...</Table></Card>`

**StatCard** is the headline tile: label, 34px value, unit, optional pill,
optional meter, footnote. `emphasis` colours a bad value with the accent.
**StatBar** is a 6px meter with an optional target tick. **StatRange** is a
range line with a marker.
`<StatCard label="Health score" value="41" unit="/ 100" pill={<Pill tone="accent">Poor</Pill>} meter={<StatBar value={0.41} target={0.75} />} footnote="Target 75+." />`

**Pill** (also exported as `Badge`) has tones `neutral`, `accent`, `critical`
(solid), `success`, `info` and `warning`. Shapes are `pill` (round status),
`tag` (square severity label) and `count` (tab badge). **Dot** is the 7px
status dot.
`<Pill tone="critical" shape="tag">Critical</Pill>`

**SegmentedControl** is a group of `aria-pressed` buttons. `solid` is a white
group with an ink active segment (Overview SLA). `muted` is a tinted group
with a white active segment (map toolbar, viz pages). Sizes are `md` 30px and
`sm` 26px.
`<SegmentedControl label="SLA target" showLabel value={sla} onChange={setSla} options={[{ value: '7d', label: '7d' }, { value: '14d', label: '14d' }]} />`

**Table** wraps a `<table className="fm-table">` in a sideways scroller. Rows
get 1px rules, a 12px muted header and hover. Use `<th scope="row">` for the
name cell and the `num` class string for number cells. When the box is
narrower than `minWidth`, a fade on the right edge shows there is more, and
the first column stays in view if it takes less than half the box
(`pinFirst={false}` turns that off). Use `Table` rather than a bare
`fm-table` so narrow screens get both.
`<Table minWidth={660}><thead>...</thead><tbody><tr><th scope="row">...</th><td className={num}>1,050</td></tr></tbody></Table>`

**SectionTabs** is link navigation between sibling views. `underline` is the
log tab bar style and `pills` the sub-view row. The underline bar scrolls
sideways on narrow screens, with a fade on the cut-off side, and scrolls the
current tab into view.

**ScrollFade** and `useScrollEdges(ref)` are the fades Table and SectionTabs
use, for any other sideways scroller.
`<SectionTabs label="Case views" variant="pills" active="all" tabs={[...]} />`

**FilterBar** is the scope bar under the log tabs: funnel, "Scope", your
chips, mono stats on the right, an action. **AddFilterButton** is the dashed
"+ Add filter" chip.
`<FilterBar stats={[{ label: 'Median', value: '5d 8h' }]} actions={<Button size="sm">Save view</Button>}><Pill>All 1,050 cases</Pill><AddFilterButton onClick={...} /></FilterBar>`

**EmptyState** says what is missing and what to do. `card` draws a dashed
box and `inline` sits inside a card.
`<EmptyState title="No sources yet" description="Connect a system or upload a file." action={<Button variant="primary">Add data</Button>} />`

**Input**, **Select** and **Textarea** are form controls with an optional
label, a help line and an error line. The label is 13px secondary text above
the control; the control is 36px (`size="sm"` is 32px) with the
`border-line-strong` border and the accent focus ring. `error` turns the border
red, shows the message in place of the help line and sets `aria-invalid`.
`hideLabel` keeps the label for screen readers only. A control without a label
needs an `aria-label`. Disabled controls keep their `title`, so a demo lock
(`useWriteLock`) still explains itself on hover. Select is the native element
(keyboard and phone pickers work) and takes `options` or `<option>` children,
plus `placeholder` for an empty first option. `className` goes on the wrapper,
`controlClassName` on the control. **Field** labels any other control, and
`controlClasses()` gives the control look alone.
`<Select label="Metric" value={m} onChange={(e) => setM(e.target.value)} options={[{ value: 'count', label: 'Case count' }]} />`

**Dialog** is the modal: 16px title, optional 13px description, a Close
button, a scrolling body and a footer bar for buttons (one primary at most).
Sizes are `sm` 400px, `md` 520px, `lg` 680px and `xl` 900px. Under 640px it
sits at the bottom of the screen at full width. Escape and Close close it, Tab
stays inside, the first field gets focus (or the element with `autoFocus`),
the page behind doesn't scroll and focus goes back to the trigger. Nested
dialogs work: Escape closes only the top one. `disableBackdropClose` keeps a
form open on a stray backdrop click. It renders into `document.body`.
`common/Modal` is the older API (`isOpen`) drawn with Dialog.
`<Dialog open={open} onClose={close} title="Rename log" footer={<><Button onClick={close}>Cancel</Button><Button variant="primary" onClick={save}>Save</Button></>}>...</Dialog>`

**Drawer** is the same thing sliding in from the right, for detail that keeps
the page in view (variant explanations, case detail). Widths are `sm` 380px,
`md` 480px and `lg` 640px; under 640px it is full width.

`confirmDialog()` and `promptDialog()` in `common/ConfirmDialog` are awaitable
replacements for `window.confirm` and `window.prompt`, drawn with Dialog,
Input and Button. `danger: true` uses the `danger` Button variant, the soft
red that sits beside the one ink primary.

**PageLoading** and **PageError** (`common/PageStates`) keep the page's
`PageHeader` on screen while a page loads or fails. A string `backTo` turns
into a breadcrumb.

## Charts

Charts use the shared `EChart` wrapper (`components/common/EChart.tsx`) with
`useChartTheme()` from `components/viz/echartsViz.ts`. That hook resolves the
theme tokens to rgb() for the canvas and re-resolves when the theme flips:
`text`, `textSecondary`, `textMuted`, `grid`, `tick`, `axis`, `surface`,
`tooltip*`, `accent`, `info`, `good`, `warn`, `bad` and `categorical`.
`baseChartOption(c)` and `chartAxis(c)` give the design's text, tooltip,
legend and axis styling. Series colours come from `SERIES_COLORS` /
`seriesColor(i)`, built from the tokens; the accent is left out because it
marks findings. Bar, line, pie, scatter, gauge, heatmap and sankey are
registered. Recharts is gone apart from the AI chat charts. Process map
renderers take their colours from `components/ProcessMap/mapTheme.ts`.

## Patterns from the artboards

- Workspace pages (Overview, Projects, a project) use `Page` default, a
  `PageHeader` and 24px gaps. Stat tiles go in
  `grid-cols-[repeat(auto-fit,minmax(230px,1fr))] gap-3.5`.
- Two-column bodies use flex-wrap. The main column is `flex-[2_1_560px]` and
  the side column `flex-[1_1_300px]`, so they stack on narrow screens without
  breakpoints.
- "Needs attention" rows are links with a `tag` Pill, a 14px title and a 12px
  muted line, split by `border-line-divider`.
- The map stage background is `#FBFBFA` with a 20px dot grid. Use
  `bg-surface-1` and a radial gradient in CSS when the map page is redone.
- Inspector panels on log pages are 320px cards on the right
  (`flex-[0_1_320px] min-w-[280px]`).

## Not mapped yet

- The design's object-centric tag uses a darker blue text (`#1E3F6E`).
  `text-info` (`#2F6FB0`) is close and passes AA, so there is no separate token.
- The map's edge greys (`#8A8F8B`, `#B9BDB8`) and the time-mode oranges
  (`#E8936A`) belong to the process map renderer. Add chart tokens when that
  page is redesigned.
