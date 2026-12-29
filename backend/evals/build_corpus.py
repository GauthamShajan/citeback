"""Convert PostgreSQL manual pages from HTML into the evaluation corpus.

The converted files are committed, so this only needs to run to rebuild them:
    python evals/build_corpus.py "<PostgreSQL folder>/doc/src/sgml/html"
Needs the "dev" extra (reportlab) for the PDFs.
"""

import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from xml.sax.saxutils import escape

CORPUS = Path(__file__).with_name("corpus")

MARKDOWN_PAGES = [
    "auth-password",
    "ddl-partitioning",
    "explicit-locking",
    "indexes-index-only-scans",
    "indexes-multicolumn",
    "indexes-partial",
    "indexes-types",
    "mvcc-intro",
    "routine-vacuuming",
    "textsearch-indexes",
    "transaction-iso",
    "wal-async-commit",
    "wal-configuration",
    "wal-intro",
]
PDF_PAGES = ["continuous-archiving", "warm-standby"]

BLOCKS = {"p", "li", "dt", "dd", "tr", "h1", "h2", "h3", "h4", "h5", "pre", "div", "table"}


class ManualPage(HTMLParser):
    """Collects (kind, text) blocks, skipping navigation headers and footers."""

    def __init__(self) -> None:
        super().__init__()
        self.blocks: list[tuple[str, str]] = []
        self._kind = "p"
        self._text = ""
        self._skip_depth = 0
        self._in_pre = False

    def _flush(self) -> None:
        text = self._text if self._in_pre else re.sub(r"\s+", " ", self._text)
        if text.strip():
            self.blocks.append((self._kind, text.strip("\n") if self._in_pre else text.strip()))
        self._text = ""

    def handle_starttag(self, tag, attrs):
        css = dict(attrs).get("class") or ""
        if self._skip_depth:
            self._skip_depth += tag == "div"
            return
        if tag == "div" and css in {"navheader", "navfooter", "toc"}:
            self._flush()
            self._skip_depth = 1
            return
        if tag in BLOCKS:
            # A paragraph inside a list item keeps the list item's bullet.
            keep = tag in {"p", "div"} and self._kind in {"li", "dd"} and not self._text.strip()
            self._flush()
            if not keep:
                self._kind = tag
            self._in_pre = tag == "pre"
        elif tag in {"td", "th"} and self._text.strip():
            self._text += " | "

    def handle_endtag(self, tag):
        if self._skip_depth:
            self._skip_depth -= tag == "div"
            return
        if tag in BLOCKS:
            self._flush()
            self._kind = "p"
            self._in_pre = False

    def handle_data(self, data):
        if not self._skip_depth:
            self._text += data.replace("\u00a0", " ")


def read_page(path: Path) -> list[tuple[str, str]]:
    parser = ManualPage()
    parser.feed(path.read_text("utf-8").split("<body", 1)[1].split(">", 1)[1])
    return parser.blocks


def to_markdown(blocks: list[tuple[str, str]]) -> str:
    parts = []
    for kind, text in blocks:
        if kind.startswith("h"):
            # Headings end with a "#" permalink on the website.
            title = text.removesuffix("#").rstrip()
            parts.append("#" * max(1, int(kind[1]) - 1) + " " + title)
        elif kind == "pre":
            parts.append(f"```\n{text}\n```")
        elif kind == "li":
            parts.append(f"- {text}")
        else:
            parts.append(text)
    return "\n\n".join(parts) + "\n"


def write_pdf(blocks: list[tuple[str, str]], path: Path) -> None:
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, Preformatted, SimpleDocTemplate, Spacer

    styles = getSampleStyleSheet()
    story = []
    for kind, text in blocks:
        if kind == "pre":
            story.append(Preformatted(text, styles["Code"], maxLineLength=90))
        else:
            heading = kind.startswith("h")
            text = text.removesuffix("#").rstrip() if heading else text
            story.append(Paragraph(escape(text), styles["Heading2" if heading else "BodyText"]))
        story.append(Spacer(1, 4))
    # invariant=1 leaves out the build time, so rebuilding gives an identical file.
    SimpleDocTemplate(str(path), title=path.stem, invariant=1).build(story)


def main(html_dir: Path) -> None:
    CORPUS.mkdir(exist_ok=True)
    for name in MARKDOWN_PAGES:
        text = to_markdown(read_page(html_dir / f"{name}.html"))
        (CORPUS / f"{name}.md").write_text(text, "utf-8", newline="\n")
    for name in PDF_PAGES:
        write_pdf(read_page(html_dir / f"{name}.html"), CORPUS / f"{name}.pdf")
    notice = to_markdown(read_page(html_dir / "legalnotice.html"))
    (CORPUS / "LICENSE").write_text(notice, "utf-8", newline="\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
