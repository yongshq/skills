# Loupe: show the work as a page

Loupe turns a markdown file into one consistent HTML page in the browser, with a
floating timeline of what happened and what changed. You write and update the
markdown; the `loupe` renderer makes the HTML. Running it again on the same file
refreshes the tab that is already open instead of opening another one.

## When to loupe

Apply this when the user says "loupe it", "loupe this", "show it in loupe", or
asks to see the current work, plan, status, or log as a page in the browser.

## Never hand-write the page

Do not write, edit, or patch loupe HTML yourself, and do not style anything
inline. The renderer owns every visual decision so that every page uses the same
components. If something does not look right, change the markdown, not the
output. If a component is missing, render it as plain prose and say so.

## Which markdown file

1. If the work already lives in a markdown file (a plan, a status note, a log, a
   README section the user pointed at), loupe that file.
2. If the user names a file, use it.
3. Otherwise create one at `~/.loupe/notes/<kebab-topic>.md` and keep using that
   same file for the same topic. The page is keyed to the file's path, so a new
   file means a new page and a new tab.

Update the file in place each time. Do not copy it to a new name per change: the
same path is what lets loupe refresh the open tab and track what changed.

## How to write it

Plain markdown works. These conventions map onto the fixed component set:

- `# Title`, then one paragraph: the page title and the subtitle under it.
- Optional frontmatter at the very top overrides them:

  ```
  ---
  title: Garden shed rebuild
  subtitle: Weekend project
  date: 2026-10-25
  ---
  ```

- `## Heading`: each H2 becomes a section card. Keep headings stable; a renamed
  heading counts as one section removed and another added.
- Stat tiles: a fenced block with the language `stats`, one tile per line,
  `value | label`, with an optional third part as a small note.

  ````
  ```stats
  14 of 20 | boards cut | 70 percent
  3 days | on site
  ```
  ````

- Callouts: `> [!NOTE]`, `> [!WARN]`, or `> [!DONE]` on the first line of a
  quote, with an optional title after the marker, then the quoted body.
- Status pills: `[status: done]`, `[status: active]`, `[status: blocked]`,
  `[status: todo]`, anywhere inline: in text, headings, table cells, timeline
  lines.
- Checklists: `- [x] done item` and `- [ ] pending item`; the card shows a
  "3 of 5 done" count.
- Tables, code blocks, links, and images as usual. Image paths are relative to
  the markdown file (absolute paths work too); local images and videos (png,
  jpg, jpeg, gif, webp, avif, svg, mp4, webm, mov) are copied beside the page.
  A video file in image syntax, `![Demo](clip.mp4)`, shows as a video player.
  Any other local file is never copied and shows as a short note instead.
- Links may point to `http(s):`, `mailto:`, `tel:`, a `#section` anchor, or a
  relative path. A link or image with any other scheme (`javascript:`,
  `data:`, `file:`, and so on) shows as plain text.
- Before and after: a fenced block with the language `compare`, two lines of
  `image-path | caption`.

  ````
  ```compare
  shots/before.png | Before: old header
  shots/after.png | After: new header
  ```
  ````

Anything else renders as plain prose. Raw HTML is shown as text, not rendered.

## The timeline

Keep a `## Timeline` section (or `## Log`; if a file has both, their entries
are merged) as a list, one line per event:

```
## Timeline

- 2026-10-25 14:10 | Framed the walls, see Tasks [status: done]
- 2026-10-24 | Poured the footing
```

- The time is optional. Newest first or oldest first both work; the rail always
  shows them in chronological order. Pick one order per file and stick to it.
- The list appears in the floating rail, not in the page body. Anything in
  that section that is not a list (a paragraph, a table) stays in the body as a
  normal card.
- An entry links to a section when it names that section's heading or contains a
  link like `[Tasks](#tasks)`.
- Add a line whenever something meaningful happens, using the current local date
  and time.

Loupe adds its own entries too: each render compares the file with the previous
render by section and records "Updated: ...", "Added: ...", "Removed: ...".
Changed sections get an "Updated" or "New" badge until the next change.

## Run it

The renderer is `bin/loupe` inside the folder that holds this `loupe.md` (the
skill folder). It is not on `PATH`, so call it by that path. It needs Node 22
or newer, and its one dependency installed once:

```
pnpm install --dir <skill folder>
<skill folder>/bin/loupe render <file.md>
```

If it exits with `dependencies missing`, run the install line it prints, then
render again.

What it prints tells you what happened:

- `refreshed 1 open tab`: the page was already open; it reloaded itself in place
  and kept its scroll position. Nothing new was opened.
- `opened in <browser>`: no tab was showing this page, so one was opened.
- `warning: the loupe server could not start`: the page was still written as a
  local file, but it will not refresh itself. The file is opened only the first
  time; later renders print its `file://` URL instead. A line before the
  warning says why, for example another program holding the port (then set
  `LOUPE_PORT` to a free port).

Then tell the user, in one line, what changed and the page URL. Other commands:
`loupe list` (pages, their source files, open tabs, and the browser pages open
in), `loupe stop` (stop the local page server). Flags for `render`: `--no-open` never opens a browser tab
(use it when a browser must not be opened); `--open` always opens one, even
when a tab is already showing the page or the local file was opened before
(use it when the user closed the tab and wants it back).

Pages open in Microsoft Edge Dev on macOS when it is installed, else Microsoft
Edge, else the system default browser; on other systems, the system default.
To pick another, set `LOUPE_BROWSER`, or put `{"browser": "<app or command>"}`
in `~/.loupe/config.json` (the environment variable wins). `loupe list` shows
which browser will be used and why.

## Do not

- Do not write a new markdown file per update; update the same one.
- Do not put secrets or credentials in the markdown: the page is served on
  localhost and kept under `~/.loupe/pages`.
- Do not publish the page anywhere. Loupe is local only.
