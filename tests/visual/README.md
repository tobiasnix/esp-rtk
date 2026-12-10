# Visual evidence and references

Application references are not approved yet. #50's font decision, complete reviewed
coverage and #53 reference approval remain open. Geometry is font dependent too.

Use `python3 tests/browser_acceptance.py --suite visual --visual-mode provisional
--visual-profile ci --visual-artifacts /private/evidence` to audit pending descriptors.
This collects `pendingVisualStates` without activating `visualStates`, runs semantic
proofs and every accessibility/layout audit, and writes actual JSON/PNG/grayscale
only. It rejects reference updates. `visual-report.json` records
`referenceEligible:false`, source and descriptor hashes, inventory/manifest hash,
font file hashes/packages, loaded faces/stacks, OS, Node, Playwright, Chromium,
image identity when supplied, device scale, failures and per-case/audit/p95 timing.
Provisional system fonts are not an approved #50 system-font outcome.
Set `RTK_VISUAL_STATE_SET=lead` in provisional mode to capture the registered lead
states without comparing or updating references. Use `--timeout SECONDS` for a
long local run. The CI profile has a 590-second suite limit.

`--visual-profile ci` is exactly 390 px, German, light and high-contrast for every
canonical target: 2N structures and 2N normal screenshots plus N light/DE grayscale
artifacts. `--visual-profile full` explicitly runs all five widths
320/360/390/480/1280 × three themes × DE/EN (30 variants). It compares the two CI
variants; the other 28 are manual #73 evidence. The full profile does not create
another baseline set. Landscape/physical field checks remain separate.

Default `--visual-mode final` rejects empty, unapproved or incomplete coverage.
Pass `--visual-manifest PATH` with the independently approved finite manifest:
`approved`, `review`, `source`, `fontDecision`, `targets` (suite/name),
`requiredCases`, `requiredScreens`, and `cases` containing `id`, `target`, `screen`,
`behavior`, and `equivalenceReview` for an equivalent case. No arbitrary state
minimum replaces that reviewed inventory. Mapping approval requires matching
text/actions/state/layout in both CI variants and retained native behavior tests.
`--visual-mode foundation` explicitly runs mechanism checks without claiming
application acceptance. Its success marker is `visual-foundation=ok`.

Each import-safe numbered suite exports pending descriptors with this contract:

```js
{
  name: 'screen.state', route: 'route', document: 'app',
  fixture: async (mock, variant) => ({ /* isolated control object */ }),
  landmarks: ['header', '#app-main'],
  init: async (page, variant, control) => { /* capability init before navigation */ },
  prepare: async (page, variant, control) => { /* real controller interactions */ },
  ready: async (page, variant, control) => { /* named presentation ready */ },
  assertState: async (page, variant, control) => { /* semantic text/action/state proof */ },
  cleanup: async (page, variant, control) => { /* retire native operation if needed */ },
}
```

Fixtures use the supplied mock; their return object reaches every hook.
`assertState`, `init`, and `cleanup` can instead live on that control. Login uses
`document:'login'`, the real `RTK_LOGIN_HTML` and `#v2-login-form`; app uses the real
`RTK_APP_HTML` and strict settled `#app-main`. `origin:'https://local.test'` enables
an actual secure context for capability mocks. Every request is intercepted locally;
external requests fail. The real production CSP is attached to fixture responses.
A same-origin harness stylesheet freezes animation/carets and applies grayscale;
blocked inline styles are never ignored. CSP violations and page errors fail.

Ordinary captures require zero pending requests. For an intentional loading state:

```js
const owner = {};
const hold = visual.createHeldRequest(owner, {
  method: 'PUT', path: '/api/field-setup', count: 1,
});
// In the fixture's exact request branch: return hold.capture(route).
// Return {owner, heldRequests:[hold]}; readiness may await hold.arrived.
```

The private handle binds a concrete Playwright Request, fixture owner, exact method,
pathname **including query**, and one arrival; URL exemptions are not accepted.
Missing/duplicate/wrong-owner/unexpected requests fail. The producer cannot respond
until cleanup. `allowBusy:true` only permits the descriptor's intentional busy main
when it has an owned held request. The state and exact pending set are checked before
and after DOM, PNG and grayscale capture. Control `freezeProducer` and
`assertProducerFrozen` hooks support an owned synthetic browser stream; those hooks
must prove its owner, frozen chunks and named phase. Cleanup runs in `finally`,
retires/aborts holds and verifies zero residual requests under a host-wall deadline,
even while the page clock is paused. Page close is not used as cleanup proof.

Audits retain 47.5px controls, text/disabled/stale contrast, focus/nontext contrast,
state cues, disabled reasons and protected-slot overlap. Semantic structures compare
exactly with ±1px geometry tolerance. Every unequal RGBA pixel counts: >0.1% changed
pixels or a four-neighbour connected component ≥24 pixels fails. PNG dimensions
must match. CI compares application structures and uses pixel comparisons for the
synthetic mechanism checks. For a local application pixel comparison, set
`RTK_VISUAL_PIXELS=1` with the matching PNG references available. The four gallery
grayscale references use this same pixel policy when enabled.
The foundation exercises displacement, color, 44px controls, opacity, color-only
marks, missing disabled reasons, exact held-request rejection and retired responses.

Only an approved pinned environment may propose references with `--update-visual
--visual-reason 'specific reviewable change'`. Review every JSON/PNG/grayscale and
run twice unchanged before Integrator approval. The CLI grants no approval authority.
Publication stages backups and rolls back caught I/O/report failures; this is not a
crash-atomic transaction. PNGs and private actuals stay private; public export retains
reference JSON and this guide. No new public allowlist entries are needed.

Official image resolution: Microsoft registry `playwright:v1.62.1-noble`, index
`sha256:dcc5531e97840b9b5e794f2814476b21571c5124a3fca2267d73041f56e7580e`,
Linux amd64 manifest
`sha256:c091b21d9fae78c76e85cd4356431e9b018402f172a214fc7d7a5e9a7e29d8ac`.
Registry metadata includes bundled Node 24; the visual job explicitly installs
Node 22.23.4 to match the selected runtime. The image contains browsers/dependencies,
not the Playwright npm package ([official Docker guide](https://playwright.dev/docs/docker)).
Digest resolution is not proof of a run in that image. No local container runtime
was available at implementation; pinned execution, two unchanged final runs and the
complete ≤600s CI measurement remain required before reference approval.
