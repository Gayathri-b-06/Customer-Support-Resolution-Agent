# Design: Customer Support Resolution Agent

Version: 1.0 (derived from the maroon and cream design board, prd.md v1.3 and architecture.md v1.0)
Owner: Gayathri Bura
Purpose of this file: HOW the product looks and behaves: visual system, components, screens, states and motion. WHAT the product does is in prd.md; HOW it is built is in architecture.md. If this file conflicts with prd.md, stop and ask the owner. Do not guess.

Related files (written separately): prd.md, architecture.md, rules.md, tracker.md, memory.md.

Note on values: colors below are approximated from the design image and tuned for contrast. Confirm exact hex values with a color picker on the original image, then update the token block in section 3.

---

## 1. Design principles

1. **Calm and trustworthy.** This app talks about money and decisions. Warm neutrals, one confident accent, no flashy effects.
2. **Honest status.** Every visible state matches verified system state (prd section 11.5). The UI never looks more finished than the system is.
3. **Clarity before delight.** Delight comes from small, purposeful motion and friendly copy, never from decoration that hides information.
4. **Minimal motion.** Motion explains change (something arrived, something moved, something finished). It is short, quiet and optional for users who prefer reduced motion.
5. **Two audiences, one system.** Customer and reviewer screens share tokens and components but have different layouts and tone: the customer area is conversational and reassuring; the reviewer area is dense, scannable and decision-focused.
6. **The UI displays, the backend decides.** The UI never computes money, eligibility or status wording (architecture section 10).

## 2. Brand and mood

- Personality: warm, careful, human. Think "helpful support desk", not "banking dashboard".
- Visual language from the board: dusty maroon header and sidebar, cream page, white cards with soft borders, rounded corners, pastel status chips, outlined icons, a serif heading voice with a clean sans for UI text.
- Logo: small robot-headset mark beside the product name "Customer Support Resolution Agent".

## 3. Design tokens

Implement as CSS custom properties in `frontend/src/styles/tokens.css`. Components use tokens only, never raw hex values.

### 3.1 Color

| Token                        | Value                                      | Use                                                  |
| ---------------------------- | ------------------------------------------ | ---------------------------------------------------- |
| `--color-primary-600`        | #8F3F57                                    | Primary buttons and controls                         |
| `--color-primary-700`        | #732F45                                    | Pressed buttons, strong emphasis, active-nav text    |
| `--color-primary-500`        | #A85A71                                    | Hover and focus accents                              |
| `--color-primary-100`        | #F3DDE1                                    | Selected rows, hover tint, user bubble background    |
| `--color-primary-50`         | #FAF0F1                                    | Subtle highlight and active tab background           |
| `--color-header-bg`          | #F6E4E6                                    | Light blush application header                       |
| `--color-sidebar-bg`         | #F7E8E9                                    | Light blush customer or reviewer sidebar             |
| `--color-nav-active`         | #EBCBD1                                    | Active navigation background                         |
| `--color-bg`                 | #FBF3F1                                    | Page background                                      |
| `--color-surface`            | #FFFFFF                                    | Cards, tables, inputs                                |
| `--color-border`             | #EBD3D6                                    | Card and input borders                               |
| `--color-border-strong`      | #D3BFBB                                    | Hover borders, dividers                              |
| `--color-text`               | #2B2024                                    | Primary text                                         |
| `--color-text-secondary`     | #5F5156                                    | Supporting text                                      |
| `--color-text-muted`         | #6A5D62                                    | Placeholders, metadata on approved light backgrounds |
| `--color-text-on-nav-active` | #5F5156 (same as `--color-text-secondary`) | Active navigation labels on `--color-nav-active`     |
| `--color-on-primary`         | #FFFFFF                                    | Text on primary surfaces                             |

Status colors (background / text pairs, each also paired with an icon):

| Role    | Background | Text    | Meaning                                           |
| ------- | ---------- | ------- | ------------------------------------------------- |
| Success | #E4F1E6    | #2F6B3F | Delivered, resolved, completed                    |
| Info    | #E3EDF8    | #2B5C8F | In transit, investigating, processing             |
| Warning | #FBEBD3    | #8A5A12 | Awaiting review, needs information, being checked |
| Danger  | #F9E0E0    | #9B2C2C | Failed, not approved                              |
| Neutral | #EFE7E5    | #5E4E53 | Received, not eligible, waiting, closed           |
| Plum    | #EBDDF0    | #6A3A7D | Escalated                                         |

Contrast ratios below use the WCAG relative-luminance formula. Normal text must reach AA (4.5:1). The three text columns are `--color-text`, `--color-text-secondary`, and `--color-text-muted`, in that order.

| Background                    | Text / Secondary / Muted contrast |
| ----------------------------- | --------------------------------- |
| `--color-bg` #FBF3F1          | 14.38:1 / 6.86:1 / 5.72:1         |
| `--color-surface` #FFFFFF     | 15.73:1 / 7.51:1 / 6.26:1         |
| `--color-header-bg` #F6E4E6   | 12.85:1 / 6.13:1 / 5.11:1         |
| `--color-sidebar-bg` #F7E8E9  | 13.24:1 / 6.32:1 / 5.27:1         |
| `--color-nav-active` #EBCBD1  | 10.49:1 / 5.00:1 / **4.17:1**     |
| `--color-primary-100` #F3DDE1 | 12.17:1 / 5.80:1 / 4.84:1         |
| `--color-primary-50` #FAF0F1  | 14.08:1 / 6.72:1 / 5.60:1         |

Do not use muted text on `--color-nav-active`; use secondary text or primary-700 there. The approved status-chip background/text pairs are Success 5.47:1, Info 5.85:1, Warning 5.05:1, Danger 6.01:1, Neutral 6.40:1, and Plum 6.42:1. White text on primary-600, primary-700, and primary-500 is 6.96:1, 9.45:1, and 4.81:1, respectively. Recheck all pairs whenever a token changes.

### 3.2 Typography

| Token            | Value                                    |
| ---------------- | ---------------------------------------- |
| `--font-heading` | Source Serif 4, fallback Georgia, serif  |
| `--font-body`    | Inter, fallback system-ui, sans-serif    |
| `--font-mono`    | ui-monospace for ids and references only |

| Style   | Size / weight  | Use                                              |
| ------- | -------------- | ------------------------------------------------ |
| Display | 32 / 600 serif | Login title, final resolution title              |
| H1      | 24 / 600 serif | Page titles ("Hello, Gayathri!", "Review Queue") |
| H2      | 18 / 600 serif | Card titles                                      |
| Body    | 15 / 400       | Default text                                     |
| Small   | 13 / 400       | Table cells, metadata                            |
| Caption | 12 / 500       | Chips, timestamps                                |

Rules: sentence case everywhere; amounts and ids use tabular numerals (`font-variant-numeric: tabular-nums`); line height 1.5 for body.

### 3.3 Spacing, radius, elevation

- Spacing scale (px): 4, 8, 12, 16, 24, 32, 48. Page padding 24 (desktop), 16 (mobile).
- Radius: 8 (inputs, buttons), 12 (cards), 999 (chips, avatar), 16 (chat bubbles).
- Elevation: flat by default with a 1px border. One soft shadow only for floating layers (menus, dialogs, toasts): `0 8px 24px rgba(43, 32, 36, 0.12)`.
- Layout widths: sidebar 220px (64px collapsed), content max width 1200px, chat column max width 760px.

### 3.4 Iconography

One outline icon set at 20px (proposed: Lucide, stroke 1.75). Icons always inherit text color. Icons never carry meaning alone; a text label or accessible name is always present. Avoid emoji in UI text.

### 3.5 Motion tokens

| Token           | Value                          |
| --------------- | ------------------------------ |
| `--motion-fast` | 120ms                          |
| `--motion-base` | 200ms                          |
| `--motion-slow` | 320ms                          |
| `--ease-out`    | cubic-bezier(0.2, 0.8, 0.2, 1) |
| `--ease-in-out` | cubic-bezier(0.4, 0, 0.2, 1)   |

## 4. Layout

### 4.1 App shell

- **Header bar** (maroon): logo and product name on the left; user chip on the right with display name and, for reviewers, the role label (for example "Ravi Kumar (Reviewer)"). Menu: sign out.
- **Sidebar** (maroon): customer items: Home, My Orders, My Complaints, Create Complaint, Conversation History, Log Out. Reviewer items: Review Queue, All Tickets, Policies (read-only), Log Out. The active item has a lighter pill background.
- **Content area** (cream): page title, optional subtitle, then cards.
- Customer and reviewer have separate layouts. A user never sees the other role's navigation.

### 4.2 Responsive behavior

- 1280px and up: full sidebar.
- 1024 to 1279px: full sidebar, tighter padding.
- 768 to 1023px: icon-only sidebar (64px) with tooltips.
- Below 768px: sidebar becomes a slide-in drawer from a menu button; tables become stacked cards; chat input stays fixed at the bottom.

## 5. Components

### 5.1 Buttons

- Primary: maroon fill, white text, radius 8, height 40. Hover `--color-primary-500`, pressed `--color-primary-700`.
- Secondary: white fill, maroon text and border.
- Destructive (Reject): white fill with danger text and border; fills with danger tint on hover.
- Positive (Approve): success background tint with success text; solid on hover.
- Only one primary button per view region. Disabled buttons are avoided; show an inline reason instead. Loading state: label stays, a small spinner replaces the icon, the button ignores repeat clicks.

### 5.2 Inputs

White fill, 1px border, radius 8, height 40. Focus: 2px maroon outline with 2px offset. Error: danger border plus a message below linked with `aria-describedby`. Placeholders use `--color-text-muted`. Password field has a show and hide toggle.

### 5.3 Status chips

Pill shape, 12px caption text, icon plus label, 24px high. One shared `StatusChip` component reads the API `ticket_status` and maps it to label, color and icon in one place.

| API ticket status   | Label             | Color   | Icon                          |
| ------------------- | ----------------- | ------- | ----------------------------- |
| `received`          | Received          | Neutral | inbox                         |
| `investigating`     | Investigating     | Info    | search                        |
| `needs_information` | Needs information | Warning | message-circle                |
| `awaiting_review`   | Awaiting review   | Warning | clock                         |
| `processing`        | Processing        | Info    | loader (static, not spinning) |
| `being_checked`     | Being checked     | Warning | clock                         |
| `resolved`          | Resolved          | Success | check                         |
| `not_approved`      | Not approved      | Danger  | x                             |
| `not_eligible`      | Not eligible      | Neutral | info                          |
| `waiting`           | Waiting on return | Neutral | clock                         |
| `escalated`         | Escalated         | Plum    | users                         |
| `failed`            | Needs follow-up   | Danger  | alert-triangle                |

Order shipment chips (separate set): In transit (Info), Delivered (Success), Processing (Warning). In transit is never red: red is reserved for problems.

### 5.4 Cards

White surface, 1px border, radius 12, padding 16 to 24. Card title H2. Optional footer action aligned right.

### 5.5 Tables

Header row with caption-style labels on `--color-primary-50`; rows with 48px height, 1px bottom borders; hover tint `--color-primary-50`. Row action is a small primary or secondary button. On narrow screens, rows become stacked cards.

### 5.6 Tabs

Underline tabs with a maroon underline on the active tab; counts shown in a small chip (for example "Awaiting Review (1)"). Keyboard: arrow keys move between tabs.

### 5.7 Chat

- Message list inside `--color-surface-warm`; customer bubbles right-aligned on `--color-primary-100`; agent bubbles left-aligned on white with a border; system messages centered, small, muted.
- Timestamp under each bubble in caption style.
- Agent avatar: the robot mark in a circle.
- Input bar: attach button, text field, send button (primary). Enter sends; Shift+Enter adds a line.
- **Cards inside chat** are built from verified data returned by the API, never from model free text:
  - Order card: product thumbnail or icon, product name, price, shipment chip, shipment info block, "View order details" secondary button.
  - Order picker card: selectable order rows with product, order id and price.
  - Refund proposal card: title, amount (large), status chip, one-line status text from the server, and the fixed sentence "Your refund request is awaiting approval."
  - Upload request card: dashed drop zone, "Upload damage photo (required)", Upload button, file type and size hint.
  - Status card: chip plus the server's status text.
- Category cards on the start screen: three equal cards (Order status, Refund request, Damaged item), each with an icon, title and one-line hint. Selecting one posts the category with the first message.

### 5.8 Timeline

Vertical list. Completed step: filled maroon dot with a check, label, timestamp. Active step: ring dot. Future step: empty dot (shown only where the next step is certain). The line between dots is 2px `--color-border-strong`; completed segments are maroon. Events come from `GET /runs/{id}/events`; labels are plain language, never raw event names.

### 5.9 Ticket progress stepper (Overview tab)

Horizontal steps: Received, Investigating, Review, Processing, Resolved. The current step is derived from the API ticket status. Branch states (Needs information, Escalated, Not approved, Not eligible, Failed) replace the stepper with a single banner explaining what is happening and what comes next.

### 5.10 "What happens next" panel

A small card on the ticket page. Text comes from the server for each status (for example under Awaiting review: "A support reviewer is checking your request. You will see an update here."). Never promise a time for money arriving.

### 5.11 Evidence

Thumbnail grid with filename, size and upload time. Clicking opens a larger preview in a dialog with alt text derived from the filename and ticket id. Download goes through the access-checked API.

### 5.12 Reviewer decision panel

- Review checklist with green check rows: Order and customer verified, Delivery and damage evidence, Policy and citations, Eligibility and refund balance. The checklist reflects real validation results from the server, not static text.
- Reason text area ("Add reason"): optional for approve, required for reject; the error appears inline when empty on reject.
- Approve and Reject buttons side by side. After a decision, the panel is replaced by a decision banner showing who decided and when.
- Expiry shown as a clear label ("Expires in 24 hours"); once expired, the panel shows an "Expired" banner and the buttons are replaced by the explanation.

### 5.13 Banners, toasts, dialogs

- Banner: inline, tinted by status color, icon plus text, for persistent conditions (Escalated, Reconciling, Expired).
- Toast: bottom-right, 4 seconds, pause on hover, for short confirmations ("Message sent", "Decision recorded"). Not for errors that need action.
- Dialog: only for confirmations that cannot be undone (for example approving a refund), with a clear summary of amount and order.

### 5.14 Empty, loading and error states

- Empty: short line illustration (single stroke, maroon at 40 percent), a headline that names the space, one sentence, and one action. Examples: "No complaints yet" with "Start a complaint"; "No approvals waiting" in the reviewer queue.
- Loading: skeleton blocks matching the final layout; shown only if loading takes longer than 300ms.
- Error: friendly sentence plus a retry button. Never show stack traces or raw error codes to users.
- 403 and 404 for records a user does not own use the same neutral "We couldn't find that" screen (no disclosure).

## 6. Screens

Screen numbers match the design board and prd section 15. Data comes only from the API listed in prd section 14.

### 6.1 Customer screens

| #   | Screen                    | Layout and content                                                       | Key states                                                               |
| --- | ------------------------- | ------------------------------------------------------------------------ | ------------------------------------------------------------------------ |
| 1   | Login                     | Split layout: left illustration of headset and laptop with three feature<br>bullets (Track orders, Request refunds, Report damaged items); right<br>"Welcome back!" form with email, password, Sign in. | Invalid credentials message; submitting state                            |
| 2   | Dashboard                 | Greeting with first name; three stat cards (Total orders, Open<br>complaints, Resolved); Recent orders table (order id, product, status<br>chip, date); optional quick actions (Track order, Request refund, Report<br>damage); "Your complaints" list. | Empty orders; loading skeleton                                           |
| 3   | Start a new complaint     | Heading, hint line, three category cards, assistant greeting bubble,<br>input bar. | Category selected; first message sent                                    |
| 4   | Chat: order status        | Customer question bubble; agent bubble with order card (product, price,<br>In transit chip, shipment block with estimated delivery, View order<br>details). | Shipping service unavailable: card shows the limitation sentence         |
| 5   | Chat: refund request      | Agent asks which order; order picker card; after selection, agent<br>explains the check in one line; Refund proposal card with amount and<br>Awaiting reviewer approval chip. | Not yet eligible (return in transit) card; not eligible card with policy<br>reason; needs information question |
| 6   | Chat: damaged item        | Agent asks for a photo; order selector; dashed upload zone with Upload<br>button. | Uploading with progress; file rejected (type or size); upload accepted<br>with thumbnail |
| 7   | Ticket details            | Title with ticket id and category, status chip, tabs (Overview, Chat,<br>Evidence, Timeline). Timeline tab: vertical timeline left, Order details<br>card right. Overview tab: stepper, "What happens next" panel, order<br>details. | Every status in section 5.3; the timeline grows as events arrive         |
| 8   | My complaints and history | Tabs All, Open, Awaiting review, Resolved; rows with icon, ticket id,<br>category, order id, date, snippet and status chip; opening a row shows<br>the saved thread read-only. | Empty tab                                                                |
| 9   | Status states             | One card per state: Needs information, Being checked, Processing,<br>Escalated, Not approved (with reviewer's reason), Not eligible (with<br>policy reason), Waiting on return, Needs follow-up. Text comes from the<br>server's fixed templates. | All listed                                                               |
| 10  | Final resolution          | Centered checkmark, "Refund completed", the server sentence (for example<br>"Your refund of ₹2,499 was confirmed by the payment service."), Ticket<br>summary card (ticket id, category, amount, status chip), Next steps<br>list. No delivery or business-day promise. | Shown only when the refund operation is succeeded                        |

### 6.2 Reviewer screens

| #   | Screen          | Layout and content                                                     | Key states                                                               |
| --- | --------------- | ---------------------------------------------------------------------- | ------------------------------------------------------------------------ |
| 11  | Reviewer queue  | Title, subtitle, pending count chip; tabs Pending, In progress,<br>Completed, Rejected; table with ticket id, category, order id, amount,<br>submitted time, Review button; flags (Expired, Reconciling, Failed,<br>Escalated). | Empty tab; row removed after decision                                    |
| 12  | Reviewer detail | Left: customer, order details, proposed action and amount, evidence<br>(photo thumbnails), policy citation, expiry. Right: review checklist,<br>Approve and Reject buttons, reason box, notes. | Pending; approved and processing; reconciling; expired; rejected;<br>escalated (read-only with Add note and Mark handled manually); completed |

### 6.3 Mockup corrections (fix when implementing)

- The approved board replaces the earlier dark maroon header and sidebar with the light blush `--color-header-bg` and `--color-sidebar-bg` surfaces.
- Customer and reviewer areas use separate sidebars. The reviewer header reads "Reviewer Portal"; each header user chip matches the signed-in user and role.
- In transit uses the Info chip colors everywhere. Chip text uses the darker text color paired with its status background in section 3.1.
- Dashboard "Open complaints" uses a red warning icon for a normal state. Use a neutral or primary icon; red is for problems.
- TKT-099 shows different order ids and amounts across screens 8, 9 and 12. The seed script is the single source of data; every screen reads from the API.
- The final screen sidebar is missing Home. Use the full customer sidebar everywhere.
- The reviewer queue should list only tickets needing a decision or escalations; do not show order-status tickets (prd FR-64).
- Screen 8 sidebar spacing and some text on the original board is garbled; ignore it and follow this document.
- The approved palette has no separate warm-surface color. The warm inner chat panel currently named in section 5.7 uses the page background token `--color-bg`.

## 7. Motion and animation

### 7.1 Principles

- Motion explains change; it never decorates in a way that competes with content.
- Only `transform` and `opacity` (and color crossfades) are animated, so layout never jumps.
- At most one looping animation per screen. Everything else plays once.
- Motion never implies progress that is not real. Progress indicators reflect actual workflow events.
- Money values, approval buttons and error messages never animate in ways that delay reading or clicking.
- Honor `prefers-reduced-motion`: replace transforms and loops with instant changes or a 100ms fade.
- Implement with CSS transitions and keyframes. A motion library is added only if the owner approves it.

### 7.2 Animation catalog

| Where                                | Animation                                                               | Duration and easing                     | Rule                                                                     |
| ------------------------------------ | ----------------------------------------------------------------------- | --------------------------------------- | ------------------------------------------------------------------------ |
| Route change                         | Content fades in and rises 8px                                          | `--motion-base`, ease-out               | Skip for tab switches inside a page                                      |
| Sidebar active item                  | Highlight pill slides to the new item                                   | `--motion-base`, ease-in-out            | Instant on reduced motion                                                |
| Buttons                              | Hover color shift; pressed scale 0.98                                   | `--motion-fast`                         | No bounce                                                                |
| Table rows and cards                 | Hover tint                                                              | `--motion-fast`                         | Color only                                                               |
| Chat message arrival                 | Fades in and rises 6px                                                  | `--motion-base`, ease-out               | Only for messages that arrive after page load; history renders without<br>animation |
| Agent working indicator              | Three small dots with a soft pulse, next to a real status line from the<br>event feed (for example "Checking your return") | Loop, 1.2s, ease-in-out                 | Shown only while the run is active; this is the screen's one loop        |
| Chat cards                           | Card expands (opacity and slight scale from 0.98)                       | `--motion-slow`, ease-out               | Content must already be final                                            |
| Status chip change                   | Color crossfade and one small scale pulse (1.0 to 1.04 to 1.0)          | `--motion-slow`                         | Plays when polling changes the status; announced through<br>`aria-live="polite"` |
| Timeline                             | New step slides in from the left by 8px with fade; its dot fills        | `--motion-base`, ease-out               | Active step has a soft ring pulse only while the ticket is non-terminal;<br>stops on terminal status or hidden tab |
| Stat cards (dashboard)               | Count up once from 0                                                    | 600ms, ease-out                         | Counts only, never currency amounts                                      |
| Success (Resolved, Refund completed) | Checkmark stroke draws once                                             | 500ms, ease-out                         | No confetti, no sound                                                    |
| Reviewer approve or reject           | Decision panel cross-collapses into a decision banner                   | `--motion-slow`, ease-in-out            | Banner text is selectable and readable immediately                       |
| Queue row after a decision           | Row fades and collapses out                                             | `--motion-slow`, ease-in-out            | Row appears in its new tab with a brief tint highlight (fade out 1.2s)   |
| Upload                               | Determinate progress bar; thumbnail fades in on success; invalid file<br>shows a border color transition and message | `--motion-base`                         | No spinner-only states                                                   |
| Skeletons                            | Subtle shimmer                                                          | 1.4s loop                               | Appear only after 300ms; do not count as the screen's loop if the page<br>is loading |
| Toast                                | Slides in from the right by 16px, fades out                             | `--motion-base` in, `--motion-fast` out | Auto-dismiss 4s, pause on hover                                          |
| Login illustration                   | Slow float of the headset and laptop (translateY about 4px)             | 6s loop, ease-in-out                    | Decorative; paused on reduced motion                                     |

### 7.3 What must not be animated

Refund amounts, status text on the final page after it appears, error text (apart from the first fade), checklist items (they appear as complete or not), and anything inside a confirmation dialog.

## 8. Engagement and tone (kept minimal)

- Personal greeting by first name on the dashboard.
- Friendly, plain, sentence-case copy. Contractions are fine. No exclamation marks on system text; no "successfully", "please" or filler.
- The agent explains its next step in one short line ("I'm checking your order and our return policy."), then shows the result card.
- Empty states invite action rather than apologize.
- A "What happens next" panel reduces anxiety on every non-terminal status.
- Status wording comes from prd section 11.5 and is never rewritten by the UI or the model:
  - "Your refund request is awaiting approval."
  - "The payment service accepted your refund request. Processing is still pending."
  - "We couldn't confirm the refund outcome yet. The case is being checked."
  - "Your refund of ₹X was confirmed by the payment service."
- No delivery dates for refunds, no "within 3 to 5 business days".

## 9. Data display rules

- Money: rupee symbol with Indian digit grouping (₹2,499; ₹1,25,000). Show two decimals on summaries and detail views (₹2,499.00) and none in tight lists. Format from stored paise for display only.
- Dates and times: Asia/Kolkata, format "Oct 20, 2026, 10:24 AM"; relative time ("2 hours ago") only in lists, with the exact time in a tooltip.
- Ids: show display ids (ORD102, TKT-102) in monospace or tabular style.
- Text from customers, files and policies is rendered as plain text (escaped), never as HTML.
- Citations show document name, version and section (for example "Damaged Item Policy v2.1, Section 3").

## 10. Accessibility

- Target WCAG 2.1 AA.
- Visible focus ring on every interactive element (2px maroon outline, 2px offset).
- Every status chip pairs color with an icon and a text label.
- Tabs, menus and dialogs are fully keyboard operable; dialogs trap focus and restore it on close.
- Status changes and new agent messages are announced through `aria-live="polite"` regions; errors use `role="alert"`.
- Form errors are linked to fields with `aria-describedby`.
- Tables use real table semantics; icon buttons have accessible names.
- Evidence images have alt text; uploads work by keyboard.
- Motion respects `prefers-reduced-motion` (section 7.1).

## 11. Implementation notes for the frontend

- Tokens live in `frontend/src/styles/tokens.css`; shared components in `frontend/src/components`; feature screens in `frontend/src/features` (architecture section 3).
- Shared components to build first: `AppShell`, `StatusChip`, `MoneyText`, `Timeline`, `Stepper`, `ChatBubble`, `ChatCard`, `EvidenceGrid`, `DecisionPanel`, `EmptyState`, `Skeleton`, `Toast`, `Dialog`.
- `StatusChip` and the status text come from the API values; the frontend contains no refund-status sentences.
- Animations are implemented as small CSS classes (`.enter-rise`, `.pulse-once`, `.collapse-out`) that read the motion tokens, so reduced-motion handling lives in one media query.
- Polling and animation work together: a status change from polling triggers the chip animation and the live-region announcement once, not on every poll.
- Test visual rules that matter: chip mapping for every status, no "completed" text unless the operation is succeeded, reduced-motion disables loops, keyboard path through the reviewer decision.

## 12. Instructions for the AI coding tool

- Use only the tokens in section 3; do not introduce new colors, fonts or shadows without asking.
- Build shared components first, then screens in the order of prd section 18 (customer screens with Phase 2 endpoints, reviewer screens with Phase 3).
- Follow the mockup corrections in section 6.3.
- Keep motion to the catalog in section 7.2. Do not add new animations, libraries or looping effects without asking.
- Never write refund or ticket status sentences in the UI; render the server's text.
- Never compute money, eligibility or approval validity in the frontend.
- Use semantic HTML and the accessibility rules in section 10.
- Ask when a screen or state is not covered here; do not invent behavior.
