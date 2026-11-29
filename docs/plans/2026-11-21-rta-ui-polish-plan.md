# RTA UI Polish Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the agent screen issues from the 21 Nov UI audit so a breach is never off-screen, prompts expire as they do live, text is readable mid-call, and wrap-up is one screen.

**Architecture:** One generator fix (`scripts/make_fake_events.py`, so `?fake=1` behaves like the live gateway) and four web changes in `web/src` (a breach banner, a type scale, a compact wrap-up, three edge states). No contract change and no gateway change.

**Tech Stack:** Next.js 15 / React 19 (`web/`), plain CSS tokens in `web/src/app/globals.css`, Python 3.12 + pytest for the generator.

**Spec:** The UI/UX audit of 21 Nov 2026 (session findings, RTA section), items 1–5.

## Global Constraints

- Phase 1 (Tasks 1–3) is demo-critical for the city round on 21 Nov 2026. Phase 2 (Tasks 4–5) can follow.
- Lane rules: stay in `web/` and `scripts/` + `fixtures/` + `tests/`. Don't touch `gateway/rules.py`, `gateway/replay.py` or the wire contract (`docs/contracts.md`, `gateway/schemas.py`, `web/src/lib/contracts.ts`).
- No new npm or pip dependencies. `next/font/google` ships with Next and is allowed.
- No real client names or data. The demo insurer stays "Suraksha Health".
- Keep every existing `data-testid`.
- Text sizes are CSS custom properties on `[data-text-size]`; components use `var(--fs-*)`, never a raw px font size.
- After editing the generator, run `python scripts/make_fake_events.py` and commit `fixtures/events.jsonl` with it.
- Commit by path and push to `main`. Other sessions edit this folder; check `git status` before each commit and never stage files you didn't change.

## UI audit snippet (used by verification steps)

Run in the browser console (or `javascript_tool`) on `http://localhost:3000/agent?fake=1` at a 1440×900 viewport, after the call has started:

```js
(() => {
  const vis = (e) => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden";
  const texts = [...document.querySelectorAll("body *")].filter((el) =>
    vis(el) && [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()));
  const small = texts.filter((el) => parseFloat(getComputedStyle(el).fontSize) < 12);
  const panelBtns = [...document.querySelectorAll(".prompter-panel button")].filter(vis);
  return {
    textNodes: texts.length,
    under12px: small.length,
    under12Examples: small.slice(0, 5).map((e) => e.textContent.trim().slice(0, 30)),
    panelButtonsUnder32px: panelBtns.filter((b) => b.getBoundingClientRect().height < 32).length,
    bodyFont: getComputedStyle(document.body).fontFamily.split(",")[0],
  };
})();
```

Audit baseline at size M: 66 of 89 text nodes under 12 px; 24 controls under 32 px.

## Review Focus

1. **Two breaches in one call.** Expected: the banner lists both, in C-number order, and it stays until the call ends. Test step in Task 2.
2. **A breach while a pinned alert is showing.** Expected: the alert stays pinned above the banner, and the banner still shows without scrolling. Check in Task 2.
3. **Text size L in the 360 px panel.** Expected: no horizontal scroll in the panel, and long checklist labels wrap rather than clip. Check in Task 3.
4. **Wrap-up with an empty required field** (the agent cleared one). Expected: the fields section opens by itself and Save stays enabled, as it is today; the CRM is the agent's call. Check in Task 4.
5. **Same-kind prompt arrives while one is showing** (a second objection). Expected: the new one replaces the old one, as the contract says. Covered by the same-kind assertion in Task 1.

---

## Phase 1: demo-critical

### Task 1: Fake stream expires prompts like the gateway

The audit saw "Ask next: health conditions" still showing at stage 6 in `?fake=1`. The live gateway clears prompts after `TTL_TURNS` turns (`gateway/prompts.py:17`), but the generator only clears alerts and ticked compliance prompts.

**Files:**
- Modify: `scripts/make_fake_events.py` (the per-turn loop in `build()`, lines 70–140)
- Regenerate: `fixtures/events.jsonl`
- Test: `tests/test_fixtures.py`

**Interfaces:**
- Consumes: `TTL_TURNS: dict[str, int]` from `gateway.prompts`.
- Produces: no new names. `build() -> list[dict]` keeps its signature and prompt ids (`p-comp-N`, `p-alert-N`, `p-obj-N`, `p-nq-N`, `p-info-N`, `p-ts-N`).

- [ ] **Step 1: Write the failing test**

```python
def test_fake_events_expire_prompts_like_the_gateway():
    from gateway.prompts import TTL_TURNS

    events = [json.loads(l) for l in (ROOT / "fixtures/events.jsonl").read_text(encoding="utf-8").splitlines()]
    turn, shown = 0, {}  # prompt_id -> (kind, turn shown)
    for e in events:
        if e["type"] == "transcript" and e["final"]:
            turn += 1
        elif e["type"] == "prompt":
            shown[e["prompt_id"]] = (e["kind"], turn)
        elif e["type"] == "prompt_clear":
            shown.pop(e["prompt_id"], None)
        for pid, (kind, t0) in shown.items():
            ttl = TTL_TURNS.get(kind)
            assert ttl is None or turn - t0 <= ttl, f"{pid} ({kind}) still shown {turn - t0} turns later"
        kinds = [k for k, _ in shown.values()]
        assert len(kinds) == len(set(kinds)), f"two prompts of one kind at once: {kinds}"
```

- [ ] **Step 2: Run it and confirm it fails**

Run: `python -m pytest tests/test_fixtures.py::test_fake_events_expire_prompts_like_the_gateway -q`
Expected: FAIL with `p-nq-… (next_question) still shown 3 turns later`.

- [ ] **Step 3: Expire and replace prompts in `build()`**

Replace the dict `open_prompts` with `open_prompts: dict[str, tuple[str, str, int]]` (prompt_id → kind, checklist id it waits for or `""`, turn number when shown). At the start of each turn, after the final transcript, emit `prompt_clear` for every open prompt whose `TTL_TURNS.get(kind)` is set and `turn_no - shown_at >= ttl`. This replaces the alert-only loop at lines 80–84. Route every `prompt` emit through one local helper `show(t, pid, kind, **fields)` that first clears an open prompt of the same `kind`. Compliance prompts keep clearing when their checklist item is ticked.

- [ ] **Step 4: Regenerate the fixture and run the fixture tests**

Run: `python scripts/make_fake_events.py`, then `python -m pytest tests/test_fixtures.py -q`
Expected: all pass, including `test_events_file_is_current_and_valid`.

- [ ] **Step 5: Run the full suite**

Run: `python -m pytest -q`
Expected: no new failures (`test_replay.py` reads the same fixture).

- [ ] **Step 6: Commit**

```bash
git add scripts/make_fake_events.py fixtures/events.jsonl tests/test_fixtures.py
git commit -m "fix(fixtures): fake stream expires prompts by TTL like the live gateway"
```

### Task 2: Breach banner pinned at the top of the panel

The audit saw the header say "1 BREACHED" while C5 sat below the fold.

**Files:**
- Create: `web/src/components/BreachBanner.tsx`
- Modify: `web/src/components/PrompterPanel.tsx:147-210` (render the banner first inside `.prompter-core`, in both the live and the ended branch)
- Modify: `web/src/app/globals.css` (add `.breach-banner` next to the `.checklist-badge--breached` rules, using the same colour tokens)

**Interfaces:**
- Consumes: `CHECKLIST_META`, `Tick` from `@/lib/contracts`; `state.checklist`, `state.callStatus` in `PrompterPanel`.
- Produces: `export function BreachBanner({ checklist, callEnded }: { checklist: Record<string, Tick>; callEnded: boolean }): JSX.Element | null`

- [ ] **Step 1: Implement `BreachBanner`**

It returns `null` when no item is `breached`. Otherwise it renders `<section className="breach-banner" role="alert" data-testid="breach-banner">` with one row per breached item, in `CHECKLIST_META` order: `{id} breached · {evidence_turn}: {label}`, using the `XOctagon` icon with `aria-hidden`. Add one line under the rows. While live: "Correct this with the customer before the call ends." After the call: "Flagged for QA review."

- [ ] **Step 2: Render it in `PrompterPanel`**

Render `<BreachBanner checklist={state.checklist} callEnded={state.callStatus === "ended"} />` as the first child of `.prompter-core`, in both branches.

- [ ] **Step 3: Typecheck**

Run: `npm --prefix web run typecheck`
Expected: exit 0.

- [ ] **Step 4: Verify in the browser**

Start `rta-web` from `.claude/launch.json` and open `/agent?fake=1` at 1440×900, speed 5×.
Expected:
- Before T18: no banner.
- From T18: the banner shows "C5 breached · T18: Never promise claim approval" without scrolling the panel.
- At stage 6 and through wrap-up: still visible, with the copy switching to "Flagged for QA review."
- Light theme: the banner's text-to-background contrast is at least 4.5:1.

- [ ] **Step 5: Commit**

```bash
git add web/src/components/BreachBanner.tsx web/src/components/PrompterPanel.tsx web/src/app/globals.css
git commit -m "feat(web): pin compliance breaches at the top of the assist panel"
```

### Task 3: Readable type scale and the Inter font

**Files:**
- Modify: `web/src/app/globals.css:138-165` (the three `[data-text-size]` blocks) and every raw `font-size: <n>px` rule (24 today)
- Modify: `web/src/components/*.tsx`: inline `fontSize` style values under 12
- Modify: `web/src/app/layout.tsx` (load Inter)

**Interfaces:**
- Produces: the tokens `--fs-xs | --fs-sm | --fs-base | --fs-md | --fs-lg` (names unchanged), plus `--font-inter` set on `<html>`.

- [ ] **Step 1: Raise the scale**

| Size | `--fs-xs` | `--fs-sm` | `--fs-base` | `--fs-md` | `--fs-lg` |
|---|---|---|---|---|---|
| S | 11px | 12px | 13px | 14px | 15px |
| M | 12px | 13px | 14px | 15px | 17px |
| L | 13px | 14.5px | 16px | 17.5px | 19px |

- [ ] **Step 2: Replace raw sizes with tokens**

Map each raw size in `globals.css` and in inline `fontSize` styles:

| Raw size | Token |
|---|---|
| ≤ 11px (9.5, 10, 10.5, 11) | `var(--fs-xs)` |
| 12px | `var(--fs-sm)` |
| 13px | `var(--fs-base)` |
| 14px | `var(--fs-md)` |
| ≥ 15px | `var(--fs-lg)` |

Leave lucide `size=` props alone. Give `.prompter-panel button` a `min-height: 32px`.

- [ ] **Step 3: Load Inter**

In `layout.tsx`, use `Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" })` and add `inter.variable` to `<html className>`. In `globals.css:182`, make the body stack `var(--font-inter), -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`.

- [ ] **Step 4: Typecheck and build**

Run: `npm --prefix web run typecheck`, then `npm --prefix web run build`
Expected: both exit 0.

- [ ] **Step 5: Verify with the audit snippet**

Run the snippet at size M, mid-call (T10–T12).
Expected:
- `under12px === 0`, `panelButtonsUnder32px === 0`, and `bodyFont` contains `__Inter`.
- At size L, the panel has no horizontal scrollbar (`document.querySelector(".prompter-panel").scrollWidth <= clientWidth`).
- A screenshot at 1440×900 shows the stage bar, at least one prompt card and the breach banner without scrolling.

- [ ] **Step 6: Commit**

```bash
git add web/src/app/globals.css web/src/app/layout.tsx web/src/components
git commit -m "feat(web): 12px floor type scale, tokens everywhere, load Inter"
```

## Phase 2: wrap-up and edge states

### Task 4: One-screen wrap-up

The wrap-up repeats the 8 CRM fields already visible on the left. Save sits about two screens down in the 360 px panel.

**Files:**
- Modify: `web/src/components/WrapupReview.tsx:95-246` (reorder the JSX, and wrap the field list)
- Modify: `web/src/app/globals.css` (`.wrapup-fields` disclosure styles)

**Interfaces:**
- Consumes: the existing `WrapupReview` props; no change to the props or to `onSaveWrapup`'s payload.

- [ ] **Step 1: Reorder the wrap-up**

New order: summary, disposition `<select>`, the consent box (both checkboxes), the Save button, then `<details className="wrapup-fields">` holding the `WRAPUP_FIELD_SPECS` inputs. The `<summary>` reads "Review auto-filled fields ({filled} of {total} filled)". The `<details>` starts open only when `filled < total`. Keep every `data-testid` and the existing disabled logic on Save.

- [ ] **Step 2: Typecheck**

Run: `npm --prefix web run typecheck`
Expected: exit 0.

- [ ] **Step 3: Verify in the browser**

Replay `/agent?fake=1` to the end at 1440×900.
Expected:
- The summary, disposition, both consents and the Save button are visible without scrolling the panel. The fields section is collapsed (all 8 filled).
- Clearing one field in the expanded list and reloading the wrap-up shows the section open.
- Ticking both consents and saving still reaches the QA handoff card.

- [ ] **Step 4: Commit**

```bash
git add web/src/components/WrapupReview.tsx web/src/app/globals.css
git commit -m "feat(web): wrap-up shows save and consents first, fields collapsed"
```

### Task 5: Edge states: floating card, customer link, narrow screens

**Files:**
- Modify: `web/src/components/FloatingPromptCard.tsx` and its CSS (default position bottom-right, 16 px from the edges)
- Modify: `web/src/app/customer/page.tsx:~280-300` (the no-room state)
- Modify: `web/src/components/AgentScreen.tsx` + `globals.css` (narrow-screen notice)

**Interfaces:** none new.

- [ ] **Step 1: Move the floating card**

Default it to bottom-right, so it no longer covers the CRM header ("Auto-fills from live RTA events").

- [ ] **Step 2: Customer no-room state**

When there is no `room` and it isn't `?fake=1`, replace the Tap to Speak control with a card:
- Title: "This call link is incomplete"
- Body: "Ask the agent to send the link again."
- `role="alert"`

- [ ] **Step 3: Narrow-screen notice**

Below 1024 px, `AgentScreen` shows a top banner: "RTA needs a screen at least 1024 px wide." Use a CSS `@media (max-width: 1023px)` rule on a `.narrow-notice` element, rendered with `aria-live="polite"`.

- [ ] **Step 4: Typecheck and verify**

Run: `npm --prefix web run typecheck` (expected: exit 0).
Then check in the browser:
- `/agent?fake=1` in Float mode: the card sits bottom-right and doesn't overlap the CRM header.
- `/customer` with no query: the incomplete-link card shows, at both 375×812 and 1440×900.
- `/agent?fake=1` at 768 px wide: the notice shows.

- [ ] **Step 5: Commit**

```bash
git add web/src/components/FloatingPromptCard.tsx web/src/app/customer/page.tsx web/src/components/AgentScreen.tsx web/src/app/globals.css
git commit -m "fix(web): floating card bottom-right, incomplete customer link, narrow-screen notice"
```

### Task 6: Final check

- [ ] Run `python -m pytest -q` and `npm --prefix web run typecheck`; both are clean.
- [ ] Replay `/agent?fake=1` start to finish at 1440×900, in dark and light themes. The audit snippet at M gives `under12px === 0`. The breach banner is visible from T18 to the end, and no `next_question` prompt shows after stage 3.
- [ ] Push `main`.
