# jsonl-viewer

`jsonl-viewer` is a read-only, transient, structured JSONL viewer for Python
terminals. It parses one bounded immutable byte snapshot, renders colored
multiline JSON with separate record and display-line gutters, and discards navigation,
cursor, selection, fold, search, help, and mode state when the view closes.

The package is Python 3.11+, MIT licensed, and has no runtime dependencies. It
has no knowledge of Story, agent runtimes, storage layouts, provider schemas,
or terminal-driver implementations.

## Capabilities

- a four-name root facade: `ViewerSpec`, `ViewerHost`, `ViewerTerminal`, and `view_jsonl`,
  with immutable descriptors in the public `jsonl_viewer.inspection` module;
- Simple and Verbose views, with configurable date/time, request-type, and
  content fields ordered first;
- recursive, bounded expansion of string values that contain complete strict
  JSON objects or arrays, including multiply encoded provider payloads;
- per-string-leaf UTF-8 previews (4 KiB in Simple and 64 KiB in Verbose), with
  explicit retained/full byte counts and aggregate display facts;
- strict UTF-8 JSONL parsing with bounded, content-safe malformed-input views;
- first-visible-row record labels, continuous formatted line numbers, record
  navigation, paging, and exact source-line goto;
- literal, case-insensitive full-text search, including decoded nested JSON,
  with `n`/`N` moving between individual keyword occurrences, visible keyword
  focus, current/total counts, and hidden-hit Verbose promotion;
- blinking character focus, structural sibling-key navigation, and container folding;
- horizontal body scrolling with fixed record/line gutters and automatic cursor reveal;
- mouse drag selection with continuous edge scrolling, automatic local clipboard
  copying on release, and visible copy results;
- viewer-owned key bindings, ordinary-line command grammar, and bounded search
  and go-to-line drafts through an opt-in physical-input protocol;
- Unicode-aware cell clipping and visible neutralization of embedded terminal
  controls, bidi controls, and other format controls; and
- an explicit terminal owner for library and CLI calls plus an injected host boundary for applications
  that already own raw mode, signals, geometry, input, output, and cleanup.

There is no source writer API, persistence, live tail, network access, replay, retry,
or arbitrary search-expression language.

## Generic inspection in 0.7.0

Open ordinary JSONL without identity headers:

```bash
jsonl-viewer audit.jsonl
```

`ViewerSpec()` is the equivalent generic library entry. It shows ordinary
record fields rather than requiring a particular three-field projection.
Optional `Context`, `Group`, `Section`, `Facet`, and `SearchScope` descriptors
add contextual labels, related-record browsing, typed filters and explicit
literal-search ranges. They are inert data, not application plugins or runtime
callbacks. Groups can have any number of members or sections; ungrouped records
remain independent. All JSON root types stay valid.

The [inspection guide](docs/inspection.md) defines source references, typed
Missing/null values, filter composition, scope coverage, modal apply/cancel,
counts, focus, responsive layout and independent acceptance. Legacy populated
session/conversation/agent headers without an inspection descriptor retain their
display and projection behavior. Supplying `Inspection` explicitly opts into
full-record inspection even with those display headers; Simple still bounds
string previews, but does not hide fields through the historical three-field
projection. Header labels do not define the generic engine's data model.

In 0.7.1, inspection opens directly on full-width detail. Tab/Shift+Tab switches
between separate list and detail screens; Enter in the list opens detail.
Up/Down traverses source records in detail and selects items in the list.
Press `v` to select the optional Split layout: at least 120 columns and 12 rows
retain a fixed left list beside detail. Compact terminals keep one screen visible
and restore Split when enlarged. Layout selection lasts only for the current view.

### Group navigation in 0.9.0

Each list item occupies one row with aligned selection/kind/number, name, and record
count columns. Long names are clipped by terminal cell width; the selected
information area retains the complete name, ID, and exact counts. With list
focus, `,` and `.` scroll that information without adding rows to each item.
Alternating row backgrounds and a blue selected row make group boundaries
visible. `p` cycles Dark, Light, and ANSI palettes for this view; disabled color
and `NO_COLOR` retain selection and focus markers.

In the list, `t` finds names and IDs using a bounded literal, Unicode-casefold
substring. It narrows only current list results, independently of `/` source
search and `f` filters. A hidden selection stays in detail until an explicit
selection; empty name results do not move the current group. Escape clears only
name finding. Returning to a recently visited group restores its section,
record, folds, cursor, and scroll position. The cache includes at most 32 groups
per invocation; changing applied source-search/filter conditions invalidates it.
No application types, callbacks, extra host methods, or persistent state are
required. See the [inspection guide](docs/inspection.md#main-controls).

## Preview

The left gutter distinguishes `R` (record number) from `L` (formatted JSON line
number). A record label appears only on its first visible row, including when
a page begins midway through the record. Line numbers continue across records
in the fully expanded layout of the selected mode; folded rows leave gaps.
Simple and Verbose have separate numbering. Blank separators, caret rows, and
supplemental search excerpts do not consume line numbers; excerpts show `L–`.
The footer and `g` still refer to the original JSONL source line.
Below 48 columns, the gutter removes padding. If complete identity labels leave
no room for one JSON cell, the viewer shows `Too narrow` until it is widened.

This excerpt shows the plain view. ANSI uses inverse-video character focus;
plain output inserts an aligned caret row below the focused JSON row:

```text
JSONL VIEWER • READ ONLY • SIMPLE
Session: session-01 • Conversation: conversation-01 • Agent: agent-01
@ R1 L 1 │ {
@    L 2 │   "timestamp": "2026-08-29T09:00:00Z",
@    L 3 │   "⟦r⟧equest_type": "request",
               ^
@    L 4 │   "content": "Find the mismatch."
@    L 5 │ }

* R2 L 6 │ {
*    L 7 │   "timestamp": "2026-08-29T09:00:01Z",
*    L 8 │   "request_type": "response",
*    L 9 │   "content": "The field is missing."
*    L10 │ }
1/4 occurrences • Search all text='r' • ⟦active⟧ • n/N
? help • q close
```

An encoded provider response is expanded as a derived, read-only display. The
cue is visible without color, and genuine string leaves retain the JSON
escaping required for quotes, backslashes, and control characters:

```text
JSONL VIEWER • READ ONLY • SIMPLE | Session: session-01 | Conversation: conversation-01 | Agent: ag…
> R1 L 1 │ {
           ^
>    L 2 │   "timestamp": "2026-08-29T09:00:00Z",
>    L 3 │   "request_type": "response",
>    L 4 │   "content": [expanded JSON string ×1] {
>    L 5 │     "action": "provider_response",
>    L 6 │     "response_text": [expanded JSON string ×1] {
>    L 7 │       "status": "provider_error",
>    L 8 │       "details": [
>    L 9 │         "correlation token mismatch",
>    L10 │         {
>    L11 │           "retryable": false
>    L12 │         }
>    L13 │       ]
>    L14 │     }
>    L15 │   }
>    L16 │ }
Record 1/1 • source line 1 • JSON display 2 expanded, 0 skipped, 0 truncated
←/→ pan • h/j/k/l • J/K keys • Enter fold • ↑/↓ • PgUp/Dn • / search • n/N • m • ? help • q close
```

The [design system](docs/design-system.md) defines every visual role and user
state. Sixteen [deterministic full-frame samples](docs/samples/README.md) cover
Simple, Verbose, search, nested expansion, leaf truncation, malformed input,
cursor folding, search through folds, tiny terminals, and plain / `NO_COLOR` output.

## Install and run

```bash
python -m pip install jsonl-viewer
jsonl-viewer audit.jsonl
```

Existing header arguments remain available as display-only compatibility inputs:

```bash
jsonl-viewer audit.jsonl \
  --session session-01 \
  --conversation debate-full-id \
  --conversation-label Debate \
  --conversation-subject "Provider response diagnostics" \
  --agent agent-01
```

`NO_COLOR` or `--no-color` disables ANSI styling and uses an aligned caret row
under the focused JSON character, leaving one fewer data row when space allows.
A non-TTY uses an ordinary-line command fallback. Use `-` as
the path to snapshot standard input; because that consumes stdin, the view is
then rendered once and closes on EOF.

Standalone keys are `h/j/k/l` for the character cursor, Up/Down for records,
Page Up/Page Down or `b`/Space for paging, Enter to fold, `g`, `/`, `n`, `N`,
`m`, `?` for help, `c` to clear search, Escape, and `q`. In
ordinary-line mode, use `g LINE` to navigate and the
[search commands below](#search-in-ordinary-line-mode) to search.

On a supported interactive terminal, `/` opens one `Search query:` draft;
follow the [search walkthrough](#search-text-and-nested-values)
below. `g` opens `Go to source line:`. The viewer engine owns these drafts
and shows a printable `│` insertion cursor in
the frame footer. Enter submits the current stage. Left/Right, Home/End or
Ctrl-A/E, Backspace, and Delete edit the draft. Ctrl-U deletes before the
cursor, Ctrl-K deletes after it, and Ctrl-W deletes the preceding word and
intervening whitespace. Letters such as `j`, `k`, `n`, `q`, and `g` are literal
text while a draft is open;
Up/Down and Page keys leave the draft and viewer position unchanged.

Escape discards only the unfinished search or goto draft and renders the prior
committed viewer state, preserving any active search and its current `i/N`
position. Unsupported or incomplete Escape sequences are bounded by the host
decoder and reported as `unknown_escape`, which also cancels a draft. Ctrl-C
closes the view during a prompt; in the main view it applies Escape's existing
cancel behavior. EOF always closes. In the main view, Escape dismisses help,
then search, then transient status, and otherwise closes. Ordinary-line
`g LINE` and textual `esc` retain their existing grammar.

### Command input language (0.6.5)

On supported local macOS and Linux desktops, a viewer-owned interactive call
temporarily selects an English keyboard source for navigation, help, and the
numeric go-to prompt. Opening `/` restores the source that was active when the
viewer opened, so a Korean entry source remains available for literal search.
Successful submission or cancellation selects English again; an invalid search
keeps its draft and text input active. Closing the view attempts to restore the
exact entry source, including after interruption or a terminal failure.

In 0.7.2, changing to a non-English input source while the viewer is open no
longer leaves command input waiting for a manual language switch. If a command
text event begins with a non-ASCII character, the owned terminal attempts to
select English and verifies the result. On success it consumes that invalid
event without running a command; press the command key again. Search drafts and
ASCII-prefixed text events such as `/한글` stay literal. Ordinary line input
keeps its existing grammar, including `/ QUERY` for a submitted search.
If source control is unavailable or recovery fails, the original event reaches
the existing command handling and manual-switch guidance remains available.
The saved entry source is never replaced by this recovery or a later OS choice.

Source reads occur at context changes, recovery attempts, and cleanup. ASCII
commands, physical control keys, and idle redraws do not trigger source polling.
Received text is never transliterated or replayed as an English command.

macOS uses native TIS/CoreFoundation calls and refreshes pending source-change
notifications before observing the current source. Linux supports a configured
or unambiguous IBus/Fcitx5 desktop framework through installed tools with bounded
calls. Source control is best effort: remote, multiplexed, background, redirected,
and unsupported sessions retain manual keyboard selection. Source-selection
failures do not prevent viewing or replace the primary terminal error. Ordinary
line input and existing borrowed hosts retain their lifecycle.

## Search text and nested values

Press `/`, type a phrase at `Search query:`, and press Enter. For example,
`correlation token mismatch` finds that text anywhere in a record, including
nested JSON stored inside strings. Search includes keys, scalar values, every
JSON root type, hidden fields, and complete values beyond display previews.
Queries are literal, case-insensitive substrings; there are no regular
expressions, wildcards, or field-selector query syntax. An explicit inspection
scope can select source targets through bounded data descriptors without
changing the query language. The default scope remains all original text.

### Move through keyword occurrences

The first occurrence is focused as `⟦keyword⟧`. Press `n` for the next
occurrence or `N` for the previous one, wrapping at either end. Multiple
matches within one value or record are separate stops. The footer reports
`i/N occurrences`; `@` marks the active occurrence's record and `*` marks
other matching records. Only the active keyword receives the search highlight.

The viewer brings the selected occurrence into view vertically and shows a
bounded text window around it, even beyond a long value's normal preview.
Hidden-field hits promote the view to Verbose. Manual paging remains available;
`n` or `N` brings the next selected occurrence back into view. Resizing
recomputes the window at the current geometry. At very narrow widths, the active keyword takes priority over context and
display brackets. The record/line gutter stays fixed; a readable bare keyword uses
ANSI focus or the plain caret when its brackets cannot fit. Long keywords can
still be clipped to the available body cells. Press `c` to clear
search; Escape follows the cancellation rules above.

### Search in ordinary-line mode

Type `/ correlation token mismatch` and press Enter. A separating space after
`/` is required in ordinary-line mode; the entire phrase is the query.
`// correlation token mismatch` is also accepted as a full-text alias, with
the same separator requirement. Leading and trailing command whitespace is
trimmed.

### Matching and bounds

Occurrences follow source-record order, object insertion order and array
order, then left-to-right offsets within each key or value. Unicode
`casefold` matching maps back to original characters: searching `s` in
`ß` produces one focused occurrence, not two overlapping highlights.
Overlapping original-character spans are suppressed.

Complete strict JSON objects/arrays encoded inside strings are decoded under
the [shared bounds](#input-and-safety-contract). Decoded children take
precedence over their raw representation. When a subtree has no direct hits,
search can fall back to its original encoded string or compact normalized JSON
with sorted keys, allowing structural phrases without duplicate representation
hits. If a match cannot be shown in the normal projection, a labeled
`[raw search excerpt]`, `[normalized search excerpt]`, or
`[decoded search excerpt]` provides its focused text.

Queries must be nonempty, contain supported printable text, and have at most
1,024 characters. An absent substring produces no matches. More than 100,000
occurrences rejects the new search with a request to refine the query; the
previous committed search and position remain intact. Invalid input also
preserves the committed search.

## Embed without transferring terminal ownership

```python
from jsonl_viewer import ViewerHost, ViewerSpec, view_jsonl

spec = ViewerSpec(
    session_id="session-01",
    conversation_id="debate-full-id",
    agent_id="agent-01",
    conversation_label="Debate",
    conversation_subject="Provider response diagnostics",
    input_protocol="keys",
)

# `host` implements ViewerHost using the application's existing terminal
# driver. The viewer never enters raw mode, clears a screen, handles signals,
# reads a file, or closes that terminal.
view_jsonl(snapshot_bytes, spec, host)
```

The `primary_fields` property, derived from `date_time_field`,
`request_type_field`, and `content_field`, controls Simple-mode display
priority and does not constrain search.

A host that owns desktop input-source control may optionally provide
`set_input_mode(mode)`, accepting `"command"` or `"text"`. The engine resolves
this capability once, then notifies it initially and on context changes before
the next event read. Only a search draft requests `"text"`; navigation, help,
go-to, empty, and malformed views request `"command"`. This is not a sixth
required `ViewerHost` method. The host owns switching, restoration, and failure
handling; callback errors follow the existing host-error cleanup contract.

## Embed with viewer-owned terminal control

Version 0.6.0 can own the terminal around a library call. Existing
`view_jsonl(snapshot_bytes, spec, host)` calls keep their borrowed-host behavior.

```python
import sys
from jsonl_viewer import ViewerSpec, ViewerTerminal, view_jsonl

spec = ViewerSpec("session-01", "conversation-01", "agent-01")
terminal = ViewerTerminal(sys.stdin, sys.stdout)
view_jsonl(snapshot_bytes, spec, terminal=terminal, transient_only=True)
```

Omitting both `host` and `terminal` uses the process's standard input and output.
The owned path uses physical-key input through a copy of `spec`; it does not
mutate the caller's specification or close supplied streams. It owns raw mode,
the alternate screen, mouse reports, decoding and cleanup for that call.
`transient_only=True` refuses unsupported terminals before displaying content.
A supplied `host` cannot be combined with `terminal` or `transient_only=True`.

An embedding application with buffered input can supply
`ViewerTerminal(input_stream, output_stream, read_character=read_character)`.
The callback receives an optional `before_read` readiness function, returns one
decoded character, and may raise `EOFError` for EOF. It must invoke that function
before reading new bytes and deliver already buffered characters without waiting.
The terminal owner retains decoding across idle intervals and bounded escapes.
The application lends its current terminal baseline and resumes only after cleanup;
it must not create another viewer screen or read concurrently.

### Portable screen restoration (0.6.4)

Viewer-owned calls repaint with absolute cursor positions and erase-line commands
on supported POSIX VT/xterm-compatible terminals. They use the observed terminal
dimensions as the physical paint limit; smaller `COLUMNS`/`LINES` overrides remain
available. Repaints are sent together without scrolling past the bottom row;
the final physical row's last cell is reserved to avoid automatic wrapping.

Cleanup first erases the visible alternate-buffer rows, then sends the existing
terminal-restoration trailer. Its clear-screen command therefore sees an empty
buffer rather than archiving a viewer frame. This preserves the caller's screen
and existing history without changing terminal preferences or erasing saved
history. Previously archived viewer rows remain in existing history. Injected
hosts retain responsibility for their own screen presentation and cleanup.

### Mouse selection and navigation (0.8.3)

Ordinary mouse-wheel reports move the cursor one navigable line, like `j`/`k`,
including automatic viewport scrolling. A left press on a visible JSON character
moves the cursor to that character. Clicking either cell of a wide character
focuses the same character; panning and plain-mode caret rows are accounted for.
A plain click does not copy or fold anything. Synthetic viewport ellipsis and
padding for a partly clipped wide glyph cannot start a text selection; literal
source glyphs remain selectable.

Hold the left button and drag to select a substring or multiple JSON body lines,
in either direction. The colored view highlights the range; plain output reports
the range and character count in the footer. Holding the pointer at a body edge
continuously scrolls through the selection, vertically and horizontally, even
without further mouse movement. Each edge motion can also advance one bounded
scroll step, so continuous motion and hosts without idle events can extend the
range. Stationary-edge polling runs every 50 ms, moving one
projected row or two body cells per tick and preserving complete Unicode clusters.
Scrolling stops at the displayed document's boundaries. In inspection views, that
document is the current detail section: dragging never opens another item,
section, list, or modal. Single and Split use the same selection behavior.

Release the button to copy a nonempty drag automatically. The copy contains the
projected JSON spelling, indentation, and line breaks, including selected text
revealed by scrolling. It excludes record/line gutters, header/footer text, ANSI
codes, and cursor/search decorations. Existing folded values and preview limits
remain in effect, including their existing expansion/truncation/fold cues;
copying does not expand hidden data or decode displayed JSON escapes into raw
string values. A selected range is displayed text, not a raw-JSON export.

After the local clipboard backend accepts the write, the footer prioritizes
`Copied N characters` until the next user action. Missing support, failure, or a
timeout produces a separate unavailable/failed notice. Empty drags, plain clicks,
and cancelled selections do not write the clipboard. Escape, keyboard navigation,
view changes, and resizing cancel an active drag. Releasing over surrounding
chrome completes the active drag without activating that chrome.

Viewer-owned local macOS terminals use `pbcopy`; Linux uses an available `wl-copy`
or `xclip` backend. Helpers receive text through standard input with fixed
arguments and a two-second timeout, without a shell or Python runtime dependency.
Clipboard contents outlive the viewer until replaced. SSH clipboard forwarding
is outside this feature's scope.

The terminal owner enables SGR coordinates (`1006`), preserves the contiguous
legacy click-tracking activation (`1000`), then enables button-motion tracking
(`1002`). Cleanup disables all three modes.
A plain click followed by a wheel event keeps ordinary
wheel navigation; selection scrolling starts after actual drag intent. Ordinary wheel input therefore
goes to the viewer rather than terminal history. iTerm2 must permit mouse and
wheel reporting: disabling reporting or holding Option can force the emulator's
native behavior. No terminal history is erased. Noninteractive line fallback
retains its existing behavior. Mouse input does not edit search/goto drafts or
help views.

Physical-input hosts may return
`mouse<TAB>BUTTON<TAB>COLUMN<TAB>ROW<TAB>PHASE` in `input_protocol="keys"`.
Button is the SGR button/modifier value (0–255); coordinates are positive one-based
terminal cells with at most six decimal digits; phase is `press` or `release`.
Wheel codes 64/65 retain their navigation behavior. Left-button code 0 starts or
completes a selection; motion code 32 extends an active drag after modifier bits
are removed. Unsupported or malformed reports remain inert. Injected hosts own
enabling, decoding, and restoring their mouse modes.

Two optional concrete-host capabilities support embedding without changing the
five required `ViewerHost` methods:

- `copy_to_clipboard(text: str) -> bool` returns whether the host accepted a
  clipboard write. A host without it reports clipboard unavailability.
- `set_autoscroll_active(active: bool) -> None` tells a host when a scrollable
  drag edge is active. The owned terminal then emits `idle` at 50 ms intervals,
  returning to its usual 500 ms polling afterward; Escape decoding retains its
  independent 20 ms deadline and buffered characters retain their readiness rules.

Injected hosts may retain their own idle cadence. Hosts that never emit `idle`
extend selections only when mouse events arrive, so continuous stationary-edge
scrolling requires an idle-capable host. Clipboard and polling work remain owned
by the injected host; supplying it never transfers terminal ownership.

### Navigation responsiveness (0.6.2)

Cursor movement and horizontal panning reuse bounded row layouts and fitting
visible-record projections. Dense panes also reuse navigation work, reducing
the cost of repeated movement through long values and multiple records.
Inputs stay ordered; the viewer does not discard queued keys or read ahead
across blocking host events.

Derived layouts belong to the current view and are discarded when it closes.
Mode, folding, search, record, and viewport changes refresh the affected data.
The existing capture and string-preview limits remain unchanged.

### Search shortcut in 0.9.9

The inspection footer moves the search shortcut near the start when the full
set of hints does not fit.

### Cursor response in 0.9.8

In an owned terminal, `h`/`j`/`k`/`l` navigation limits output to changed
rows when the viewport can be updated safely. When the same key is already
buffered, the viewer can combine intermediate paints while applying every
movement in order. It paints the latest state before handling a different
input. Split view reuses the
current query's list counts and duplicate names during cursor movement.
Borrowed hosts continue to receive complete frames.

### Cursor response in 0.9.7

Repeated navigation reuses the detail viewport's visible character data as
rows scroll. Adjacent cells with the same style share terminal color codes
so a held movement key produces less output. The viewer continues to process
movement keys in order and keeps cursor and mouse positions aligned.

### Focused key paths in 0.9.5

The detail footer displays the current key path as you move the character
cursor. A key and its value share the same path, such as
`Key: $.items[2].name`. Array elements without a key show the array's owning
key. Keys containing punctuation or spaces use bracket notation, such as
`$["a.b"]`. Narrow terminals show the end of a long path when space permits.

### Continuous record scrolling in 0.9.4

The cursor and mouse wheel move across eligible records a row at a time.
A record boundary keeps neighboring JSON rows visible when they fit.
Page Up/Down and `b`/Space still move by pages.

### Incremental cursor scrolling in 0.9.1

At a viewport edge, `h/j/k/l` reveal just enough of the display to reach the
adjacent JSON row. A neighboring display row scrolls the viewport one line.
Page Up/Down and `b`/Space still move by pages.

### New in 0.5.4

Left/Right arrows pan the JSON body by half its visible width, rounded down
with a minimum of one display column. Header, record/line gutters, and footer
stay fixed. The footer shows `x OFFSET` and `←`/`→` for content available on
either side. Scroll stops at the beginning and end of the visible rows' full
projected content; shorter rows can be blank at a shared offset.

`h`/`l` moves through the full projected row and scrolls to reveal the next
character. Row wrapping happens at the actual row boundary, rather than the
clipped screen edge. Existing vertical cursor paging and record cycling stay
available. Wide characters and combining marks remain intact.

Record changes, go-to-line, and mode changes reset horizontal position.
Paging within a record and resizing retain it when possible and clamp it otherwise.
Page commands focus the first visible JSON character on their target row;
if that row has no visible characters, they reveal its logical first character.
Search, sibling jumps, and folding reveal their target when needed. Manual
arrow panning keeps a visible cursor or moves it to the nearest visible JSON
character without undoing the requested scroll. Prompt arrows continue editing
the draft, and Help does not pan.

Semantic hosts can send `scroll_left` and `scroll_right`; ordinary-line mode
accepts `left` and `right`. The three public exports and the host/spec signatures
remain unchanged. Scrolling reveals the retained display preview: it does not
increase the 4 KiB/64 KiB string-preview bounds or recover omitted source text.

### New in 0.5.3

All `h/j/k/l` keys reveal adjacent JSON content across page boundaries.
Forward crossing places the cursor on the next page’s first JSON row;
backward crossing places it on the previous page’s last JSON row.
`l` chooses the first character and `h` the last; `j/k` retain the preferred column.
At a record boundary, movement enters the next record’s first row or the
previous record’s final row and cycles at the snapshot endpoints. Existing
first/last/only-record footer notices apply when crossing a record boundary.
Visible movement continues to skip gutters, annotations, and separators.

Page Up/Down (`b`/Space) use the same directional row landing: Page Up
focuses the previous page’s last JSON row, Page Down its first. Page Up
crossing a record boundary opens the previous record’s final page. These
page commands reset the column to the first JSON character of that row.
Up/Down record navigation still resets to the first visible JSON character.
Folds, search occurrence counts, and source bytes remain unchanged.

### New in 0.5.2

Up/Down cycle through source records: Down wraps from the last record to the first,
and Up wraps from the first to the last. Arrival at an endpoint shows
`First record.` or `Last record.`; a single-record snapshot shows `Only record.`.
Each traversal resets the viewport and cursor to the first visible JSON character.
Record notices follow sibling notices: idle/redraw preserves them, ordinary cursor
movement clears them, and Escape dismisses them before clearing active search.
Page Up/Down (`b`/Space) scroll within a record first, then cycle records at
its boundary with the same notices. Semantic `up`/`down` events and ordinary-line
`up`/`down` commands use the same circular traversal.

### New in 0.5.1

`J`/`K` now cycle through the nearest object's displayed sibling properties.
The footer shows `First sibling.` or `Last sibling.` when a jump reaches an
endpoint, including after wrapping. A single-property group shows `Only sibling.`.
These notices stay visible during cursor blinking and redraws, clear when moving
to an interior sibling or using ordinary cursor movement, and can be dismissed
with Escape without clearing an active search. Prompts retain their own footer.
Lowercase `h/j/k/l` keep their existing movement behavior.

### New in 0.5.0

The main-view cursor blinks every 500 ms while idle in the standalone terminal
and updated interactive hosts. JSON characters remain readable; the cursor's
emphasis alternates, while matching-container emphasis stays steady. On a
highlighted delimiter, its distinguishing underline blinks. Any input makes the
cursor visible immediately. Help and prompt editing pause blinking. Interactive
plain/NO_COLOR output blinks the caret without removing its reserved row;
ordinary-line output and hosts without idle support retain a steady cursor.

Press `J` or `K` to jump to the next or previous sibling property's key, from
anywhere in that property's key or value. Navigation uses the nearest object and
its displayed key order, including expanded encoded JSON. It scrolls to offscreen
keys and reveals clipped key starts without opening folded values, changing
search counts, or promoting Simple mode. The destination is the first displayed
character inside the key's quotes, or the opening quote for an empty key.

Sibling movement is circular: `J` wraps from the last sibling to the first, and
`K` wraps from the first to the last, without crossing records. A container's
braces/brackets belong to its owning property; array contents use the nearest
owning property. At a root object's delimiters, `J` selects its first key and `K`
its last. A folded or empty root has no reachable keys, so these jumps do nothing.
Other positions without a property do nothing. Ordinary-line mode also
accepts `J` and `K`; within prompts they remain literal characters.

Semantic hosts can send `next_sibling`, `previous_sibling`, and `idle`. An
interactive host can return `idle` after 500 ms without input, preserving partial
UTF-8 and buffered input. `None` still means EOF. Hosts keep the existing five
methods and own polling, terminal state, and restoration. The engine reuses
cursor-on/off frame variants during idle rather than parsing/projecting JSON
again; geometry or state changes invalidate those variants.

### Migrating to 0.4.x

Main-view `h` now moves left, and `j`/`k` move down/up within visible JSON.
Use `?` for help and the Up/Down arrows to select records. `l` moves right;
Enter folds the innermost nonempty object or array containing the cursor.
Ordinary-line input accepts `h`, `j`, `k`, `l`, `fold`, and `?`/`help`.
Prompt editing retains its existing keys and treats these letters as text.
Semantic hosts can send `cursor_left`, `cursor_right`, `cursor_up`,
`cursor_down`, and `toggle_fold`; existing `up`, `down`, and `help` events
retain their meanings. The three public exports and five host methods remain
unchanged.

From 0.4.1, `l` at a row’s end moves to the next JSON row’s first
character; `h` at its start moves to the previous row’s last character.
Since 0.9.1, character cursor keys reveal adjacent rows with minimal viewport scroll.
Since 0.5.4, horizontal movement reveals clipped characters before wrapping
at the full projected row's end.
Gutters, display annotations, caret rows, and record separators are skipped.

The cursor starts at the first JSON character of the top visible data row.
Successful record, go-to-line, and mode changes reset it there. Page commands
land on the first or last JSON row according to their direction. Vertical
movement preserves its preferred display column and resizing clamps it to
visible content. Gutters and display annotations are skipped. ANSI output uses
a readable inverse-video cell and bold inverse-video matching delimiters;
the cursor is also underlined when it sits on a highlighted delimiter.
Plain/NO_COLOR output reserves a caret row underneath the focused row.
The layouts therefore intentionally differ by that row.

From 0.4.2, folded objects and arrays use three full-contrast dots in `{...}`
and `[...]`, distinct from the dim `…` used for clipping and previews. They
preserve keys, commas, and encoded-JSON expansion cues. Fold state belongs to a record and
structural path for this viewer session; reopening a parent restores nested
folds. Enter leaves the cursor on the toggled opening delimiter. Empty
containers and scalar roots do nothing. Braces inside strings are text.
Search and `n`/`N` unfold the selected hit's ancestors and focus its first
character without changing occurrence counts. Manually folding an active hit
stays effective until the next search navigation.

### Migrating to 0.3.0

Version 0.3.0 deliberately removes field-scoped search. Remove
`searchable_fields` from `ViewerSpec` calls and `--searchable-field` from
CLI commands. When migrating positional constructor calls, remove the former
fourth argument; prefer keywords for optional display fields. Send
`search<TAB>QUERY` instead of the former three-part field/query event,
including the former blank-field form. Three-part events are rejected.
Ordinary `/ content text` now searches the complete phrase `content text`;
it does not select `content`. Remove the field portion to search for `text`
anywhere. Hosts validating the exact constructor signature must update that
check. The three public exports, five host methods, and terminal ownership
remain unchanged.

`ViewerHost` supplies `terminal_size()`, `color_enabled()`, `present(frame)`,
`read_event()`, and `close_view()`. Frames contain printable text, newlines,
and optionally ANSI SGR color sequences—never cursor movement, alternate-screen,
or terminal-mode controls.

Header strings are generic display values, bounded to 512 characters and
neutralized before rendering. `conversation_id` remains the exact scope ID;
`conversation_label` names its generic kind and defaults to `Conversation`;
`conversation_subject` is an optional separate subject. The renderer combines
them as `Conversation: FULL_ID — subject` or `Debate: FULL_ID — subject`, so an
embedding application never has to concatenate display text into the ID. The
embedding application owns the scope vocabulary and any picker used to select
it. Responsive clipping can shorten the combined header line but never mutates
those `ViewerSpec` values.

`input_protocol="keys"` lets the viewer own all key bindings, command grammar,
prompt editing, and cancellation. The host decodes physical input into these
envelopes; `<TAB>` denotes one literal tab:

```text
text<TAB>TEXT
key<TAB>PHYSICAL_KEY_NAME
line<TAB>LITERAL_COMMAND
```

Each payload is limited to 8,192 characters, excluding its envelope. Text
contains printable Unicode; literal line input may also contain tab separators.
The host preserves command text and leaves its interpretation to the viewer.
Physical key names are `enter`, `escape`, `unknown_escape`, `backspace`,
`delete`, `left`, `right`, `home`, `end`, `up`, `down`, `page_up`, `page_down`,
`tab`, `shift_tab`, `ctrl_a`, `ctrl_e`, `ctrl_u`, `ctrl_k`, `ctrl_w`, `interrupt`, `eof`, and
`unknown`. Goto drafts are bounded to 128 characters; search query drafts to
1,024. Drafts and their logical cursors arrive in
ordinary complete frames, so the host needs no prompt buffer or second input
lifecycle. The standalone adapter uses this protocol for both terminal keys
and ordinary lines.

`ViewerSpec.input_protocol` defaults to `"semantic"`. Its closed event
vocabulary is:

```text
up | down | page_up | page_down | next_match | previous_match
toggle_mode | help | cancel | clear_search | close
cursor_left | cursor_right | cursor_up | cursor_down | toggle_fold
scroll_left | scroll_right
next_sibling | previous_sibling | idle
goto<TAB>POSITIVE_SOURCE_LINE
search<TAB>NONEMPTY_QUERY
```

Inspection also accepts `filters` / `begin_filter`, `focus_next`,
`focus_previous`, `section_next`, `section_previous`, `toggle_layout`,
`list_find`, `cycle_appearance`, `info_previous`, and `info_next`.
Physical Tab and
Shift+Tab select focus; `[` and `]` select arbitrary configured sections.
Physical or ordinary-line `v` switches Single/Split in the main view only.
`a` opens prepared annotations without adding their text to source search.
See the [inspection controls](docs/inspection.md#main-controls) for modal
selection and commit behavior.


`None` means EOF/close in either protocol. These semantic events are also
accepted in `"keys"` mode. Unknown semantic events produce a transient help
hint. A semantic host owns its input-to-event mapping; a host opting
into `"keys"` supplies physical inputs and lets the viewer handle actions.
Terminal modes, signals,
geometry, presentation, application focus, and restoration remain host-owned.

## Input and safety contract

`view_jsonl` accepts exact immutable `bytes`. It never accepts a writable
stream or path and never mutates the object. The standalone adapter opens a
path only for a bounded binary read.

- snapshot bound: 16,777,216 bytes;
- record bound: 2,097,152 UTF-8 bytes;
- record-count bound: 10,000;
- nesting bound: 64 levels;
- value-node bound: 200,000 per record;
- nested JSON decoding, independently for search and display: at most 16
  encoding layers, 64 projected levels, 200,000 derived nodes, and 16,777,216
  cumulative decoded UTF-8 bytes per record;
- Simple string-leaf preview: at most 4,096 UTF-8 bytes at a complete code
  point; and
- Verbose string-leaf preview: at most 65,536 UTF-8 bytes.

Before applying a preview, the renderer recursively expands a displayed
string only when its complete strict JSON value (apart from surrounding JSON
whitespace) resolves to an object or array. Prose, fragments, scalar JSON,
malformed JSON, duplicate object fields, and non-finite numbers remain genuine
JSON strings. Expansion never truncates a container, key, structural token, or
child. If an expansion would cross a safety bound, the renderer shows a
`[JSON expansion skipped: REASON]` cue and the bounded original string instead;
it never exposes a partial container.

Expansion is a derived presentation, so a displayed object is not always a
type-preserving JSON projection of the source record. The immutable source
value remains a string. Search and rendering traverse independently under the
same strict decoding rules and bounds, with separate per-record budgets. A
selected occurrence receives a bounded focused window or labeled excerpt,
including when display expansion skips or previews would hide it. Geometry
still limits the visible window; manual paging can move away from the focus.
A displayed leaf that is still a genuine string uses normal JSON
escaping: embedded quotes and backslashes remain escaped, while unsafe control
and format characters remain visible as `\uXXXX` text.

Blank records, duplicate object fields, non-finite numbers, malformed JSON,
invalid UTF-8, and exceeded bounds render content-safe diagnostics. Source
values are untrusted: control and format characters are rendered as visible
`\uXXXX` text. Color is never the only signal.

Simple mode is an orientation view, not a privacy boundary. Verbose mode can
show every field in a valid record; search covers all text. The embedding
application is responsible for authorizing,
selecting, retaining, and redacting snapshot data. The snapshot engine performs no
filesystem or network I/O, telemetry, or persistence; viewer prompt drafts and
frames exist only while the view is open. The standalone adapter reads only the
explicit bounded file or standard input. An owned interactive terminal may query
and temporarily select its desktop input source; Linux adapters may read existing
input-method configuration and invoke installed input-method tools. They do not
change saved desktop configuration or the source JSONL. An explicit completed
mouse drag can additionally ask the terminal host to write selected projected
text to the local clipboard; no clipboard read is performed.

## Design and verification

- [Terminal design system, previews, and hosted scenarios](docs/design-system.md)
- [Source-controlled deterministic sample views](docs/samples/README.md)
- [Python module inventory](PYTHON_MODULE_INDEX.md)
- [Python modularity policy](.codex/agents/modularity_maintainer/PYTHON_MODULARITY_POLICY.md)

Run the dependency-free checks from a checkout:

```bash
PYTHONPATH=src python -W error -m unittest discover -s tests -v
python -m compileall -q src tests
```
