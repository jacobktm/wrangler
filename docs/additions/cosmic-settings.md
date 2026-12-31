# Additions this project makes to the checklist

These lines are **not upstream's**.  The contract stays `docs/upstream/cosmic-settings-TESTING.md`, verbatim and
digest-pinned, and `check_upstream.py` still reports drift against it.  What lives here are the claims this
project's own tests settle and `TESTING.md` never asks for - a radio switch, a slider, an overlap guard.  They are
joined by the same quote rule as every other line (the covering test declares them in `CHECKLIST`, never by
position), they are marked `"upstream": false` in `checklists/cosmic-settings.json`, and `additions_sha256` names
this document so a report can say which additions revision it was measured against.  An addition may not duplicate
an upstream line: if upstream ever grows the claim, this file loses its copy and the join moves over.

### Network & Wireless

#### Wi-Fi

- [ ] Able to turn the Wi-Fi radio off and back on.

### Desktop

#### Panel

- [ ] Moving the Panel size slider resizes the panel, and the handle shows the size the panel is drawn at.
- [ ] The Panel opacity slider changes the panel's transparency.

### Displays

- [ ] Displays cannot be made to overlap by dragging one onto another.
