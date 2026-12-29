#!/usr/bin/env python3
"""Every table the hub renders must be made of cells, checked by parsing the HTML rather than grepping it.

Found on 2026-12-30 while re-ordering the dashboard's run row, because the list the user pasted read like one
run-on sentence -

    20261229T175933Z-5f1883 · cosmic-settings on 10.17.90.12011 min deploy → collect38 items38 passed 0 failed…

- and no amount of column work would explain that until the markup was parsed.  `theme.table()` joined bare cell
strings inside `<tr>`.  HTML5 does not invent a cell for loose text in a row: it **foster-parents** the text out of
the table, before it.  So every table on the hub was an empty grid with its contents dumped above it as a paragraph,
and every column, row height, hover and stripe in `hub/theme.py` had been styling elements that never existed.

A grep for `<td>` would not catch this, because the string is simply absent everywhere: absence is only detectable
against a rule about what must be there.  So these pins parse the rendered pages and assert the shape of a row.
"""
from __future__ import annotations

import html.parser
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hub import render  # noqa: E402
from hub.store import Store  # noqa: E402
from hub.theme import table  # noqa: E402

CELL_ELEMENTS = ("td", "th")
#: Elements that hold rows and cells, and must never hold text of their own.
STRUCTURE_ELEMENTS = ("table", "thead", "tbody", "tfoot", "tr")


class RowShape(html.parser.HTMLParser):
    """What the browser's parser sees: each row's element children, and any text a row tried to hold directly.

    The innermost open element is what decides, not "is a `<tr>` open somewhere": text inside a `<th>` is normal,
    text inside a `<tr>` is the bug.
    """

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []
        self.rows: list[list[str]] = []
        self.loose_text: list[tuple[str, str]] = []

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
        elif tag in CELL_ELEMENTS and self.rows:
            self.rows[-1].append(tag)
        if tag not in ("br", "img", "input", "meta", "link", "hr"):
            self.stack.append(tag)

    def handle_endtag(self, tag):
        while self.stack and self.stack[-1] != tag:
            self.stack.pop()
        if self.stack:
            self.stack.pop()

    def handle_startendtag(self, tag, attrs):
        pass

    def handle_data(self, data):
        if not data.strip() or not self.stack:
            return
        innermost = self.stack[-1]
        if innermost in STRUCTURE_ELEMENTS:
            # Text held directly by a row or a table body: the exact mistake, and the reason a browser moves it
            # out of the table and lays it above the grid.
            self.loose_text.append((f"directly inside <{innermost}>", data.strip()[:60]))

    def feed(self, markup: str) -> None:
        """Named here so the static check can see the inherited call: `HTMLParser.feed` is the entry point."""
        super().feed(markup)


def shapes(markup: str) -> RowShape:
    parser = RowShape()
    parser.feed(markup)
    return parser


def test_a_built_table_wraps_every_cell_in_a_cell_element():
    """The unit case: a row of two cells is two `<td>` elements, not two strings."""
    parser = shapes(table(["left", "right"], [["<b>one</b>", "two"]]))
    assert not parser.loose_text, f"the table leaks text outside its cells: {parser.loose_text}"
    assert parser.rows[-1] == ["td", "td"], f"a row of two cells rendered as {parser.rows[-1]}"


def test_a_caller_that_wrote_its_own_cells_is_not_double_wrapped():
    """The manual-entry form builds `<td>` itself, because its inputs need attributes on the cell."""
    parser = shapes(table(["item", "verdict"], [[f'<td><input name="verdict:x"></td>', "<td>notes</td>"]]))
    assert not parser.loose_text
    rendered = table(["item"], [[f'<td><input name="verdict:x"></td>']])
    assert rendered.count("<td>") == 1 and "<td><td>" not in rendered


def test_a_table_body_leaves_no_cell_unstyled():
    """A table whose rows have no cells is a table with no rows, and the styling on it is decoration on nothing.

    The dashboard's run table is the one this was measured on: five columns, five cells, plus a header row.  This
    is the shape the `col.build` and `col.machine` widths and the striped rows all depend on.
    """
    rendered = table(["build the box reported", "machine", "run verdict"],
                     [["<a>v</a>", "<b>bonw16</b>", "passed"], ["<a>w</a>", "<b>oryp14</b>", "failed"]])
    assert rendered.count("<td>") == 6 and rendered.count("<th>") == 3
    assert '<col class="build">' in rendered and '<col class="machine">' in rendered, \
        "the two identifier columns need their widths, or the longest version string in the store wraps them"
    assert table(["box"], [["x"]]).count("<col>") == 1, "a column nobody names still gets a col, kept aligned"


def _fixture_store(tmp_path) -> Store:
    store = Store(pathlib.Path(tmp_path) / "store")
    store.save_run("10.17.90.120", "20261229T175933Z-5f1883",
                   {"host": "10.17.90.120", "run_id": "20261229T175933Z-5f1883", "suite": "cosmic-settings",
                    "run_status": "passed", "started": "2026-12-29T17:54:33+0000",
                    "finished": "2026-12-29T18:05:43+0000",
                    "build": {"side": "candidate", "verdict": "matched", "subject": "cosmic-settings",
                              "found": {"cosmic-settings": {"installed": "1.12.0~1798469446~26.04~081599f",
                                                            "commit": "081599f"}}},
                    "machine": {"model": "bonw16", "product": "Bonobo WS", "vendor": "System76"}})
    bundle = store.run_dir("10.17.90.120", "20261229T175933Z-5f1883") / "bundle"
    bundle.mkdir(parents=True, exist_ok=True)
    (bundle / "manifest.json").write_text(
        '{"run_id": "20261229T175933Z-5f1883", "created": "2026-12-29T17:59:33Z", "status": "passed",'
        '"summary": {"passed": 9, "failed": 0, "error": 0, "skipped": 0, "deselected": 808},'
        '"tests": [{"id": "sound.item0", "status": "passed", "summary": "measured", "evidence": []}]}',
        encoding="utf-8")
    store.create_job({"id": "job-20261229T175422Z-cosmic-settings-candidate-1.12.0-081599f",
                      "host": "10.17.90.120", "suite": "cosmic-settings", "tests": '-k "sound"', "state": "done",
                      "created": "2026-12-29T17:54:22+0000", "claimed": "2026-12-29T17:55:01+0000",
                      "build": "candidate"})
    return store


def test_every_page_with_a_table_renders_rows_of_cells(tmp_path):
    """The pages a person reads, not the function: a table that leaks its text is a page that reads as a paragraph.

    Checked on the pages that carry the widest tables - the dashboard, runs, jobs, items, the boxes list and one
    checklist - because the bug was in the shared builder and would have been invisible in a unit test of a
    two-column table.
    """
    store = _fixture_store(tmp_path)
    checklists = ROOT / "checklists"
    pages = {
        "index": render.index(store, checklists=checklists),
        "history": render.history(store),
        "jobs": render.jobs(store),
        "items": render.items(store),
        "boxes": render.boxes(store),
        "box": render.box(store, "10.17.90.120"),
        "checklist-suite": render.checklist_page(store, checklists=checklists, suite="cosmic-settings"),
        "running": render.running(store),
        "export-suite": render.export_page(store, "cosmic-settings", checklists=checklists),
    }
    for name, markup in pages.items():
        parser = shapes(markup)
        assert not parser.loose_text, f"{name} puts text outside its table cells: {parser.loose_text[:3]}"
        rows = [cells for cells in parser.rows if cells]
        if not rows:
            # A page with no grid at all is legitimate - `/running` when nothing is in flight answers with a
            # sentence, and the export's marked checklist is a list, not a table.  What is not legitimate is a
            # `<table>` on the page with no rows in it: that is the broken shape.
            assert "<table" not in markup, f"{name} renders a table with no rows"
            continue
        for cells in rows:
            assert all(cell in CELL_ELEMENTS for cell in cells), f"{name}: a row with a non-cell child"
            assert len(set(cells)) == 1, f"{name}: a row mixing {cells}"


def test_a_row_of_the_dashboard_table_has_one_cell_per_column(tmp_path):
    """The specific row that started this: five columns, five cells, in the order the release call reads them."""
    markup = render.index(_fixture_store(tmp_path), checklists=ROOT / "checklists")
    parser = shapes(markup)
    widths = [len(cells) for cells in parser.rows if cells]
    assert 5 in widths, f"no five-column row among {widths}"
    header, first = parser.rows[0], parser.rows[1]
    assert header == ["th"] * 5 and first == ["td"] * 5, \
        f"the header has {len(header)} cells and the run row has {len(first)}"
    assert "bonw16" in markup and "deploy → collect" in markup, \
        "the model and the labelled window, now inside cells rather than above the grid"
