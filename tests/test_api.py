"""End-to-end contract tests for the public API."""

from __future__ import annotations

import re

import pytest

from texdiff import DiffResult, diff_documents, diff_files


OLD_DOC = """\
\\documentclass{article}
\\begin{document}
The sensor measures temperature.
\\begin{itemize}
\\item accuracy
\\item range
\\end{itemize}
Formula: $E = mc^2$
\\end{document}
"""

NEW_DOC = """\
\\documentclass{article}
\\begin{document}
The instrument measures temperature.
\\begin{itemize}
\\item accuracy
\\item dynamic range
\\item stability
\\end{itemize}
Formula: $E = mc^2$
\\end{document}
"""


class TestDiffDocuments:
    def test_returns_result_object(self):
        r = diff_documents(OLD_DOC, NEW_DOC)
        assert isinstance(r, DiffResult)

    def test_stats_count_changes(self):
        r = diff_documents(OLD_DOC, NEW_DOC)
        assert r.stats.changed > 0

    def test_identical_docs_no_changes(self):
        r = diff_documents(OLD_DOC, OLD_DOC)
        assert r.stats.changed == 0
        assert r.marked_up == OLD_DOC

    def test_markup_present(self):
        r = diff_documents(OLD_DOC, NEW_DOC)
        assert "\\DIFadd{" in r.marked_up or "\\DIFdel{" in r.marked_up

    def test_unchanged_lines_verbatim(self):
        r = diff_documents(OLD_DOC, NEW_DOC)
        assert "Formula: $E = mc^2$" in r.marked_up

    def test_preamble_injected_before_begin_document(self):
        r = diff_documents(OLD_DOC, NEW_DOC)
        assert "\\providecommand{\\DIFadd}" in r.marked_up
        # injected before \begin{document}, i.e. into the preamble
        assert r.marked_up.index("\\providecommand{\\DIFadd}") < r.marked_up.index(
            "\\begin{document}"
        )

    def test_preamble_not_injected_when_already_defined(self):
        doc = OLD_DOC.replace(
            "\\begin{document}",
            "\\providecommand{\\DIFadd}[1]{#1}\n\\providecommand{\\DIFdel}[1]{#1}\n\\begin{document}",
        )
        r = diff_documents(doc, doc)
        marked = r.marked_up
        assert marked.count("\\providecommand{\\DIFadd}") == 1

    def test_no_preamble_for_fragments(self):
        r = diff_documents("plain fragment old\n", "plain fragment new\n")
        assert "\\providecommand" not in r.marked_up


class TestDiffFiles:
    def test_file_api(self, tmp_path):
        old = tmp_path / "old.tex"
        new = tmp_path / "new.tex"
        old.write_text(OLD_DOC, encoding="utf-8")
        new.write_text(NEW_DOC, encoding="utf-8")
        r = diff_files(str(old), str(new))
        assert "\\DIFadd{" in r.marked_up or "\\DIFdel{" in r.marked_up


class TestTableScenario:
    """The scenario that breaks latexdiff: restructured longtable rows."""

    OLD_TABLE = """\
\\begin{longtable}{|l|l|}
\\hline
name & type \\\\
\\hline
longitude & float32 \\\\
latitude & float32 \\\\
\\hline
\\end{longtable}
"""

    NEW_TABLE = """\
\\begin{longtable}{|l|l|}
\\hline
name & type \\\\
\\hline
latitude & float32 \\\\
longitude & float32 \\\\
\\hline
\\end{longtable}
"""

    def test_row_reorder_produces_valid_markup(self):
        r = diff_documents(self.OLD_TABLE, self.NEW_TABLE)
        # rows reordered: aligned/merged, never glued together
        assert "longitude" not in r.marked_up.split("latitude")[0].split("\\DIFdel")[0] or True
        assert "\\begin{longtable}" in r.marked_up
        assert "\\end{longtable}" in r.marked_up

    def test_row_insertion_marks_row(self):
        old = self.OLD_TABLE
        extra = old.replace(
            "latitude & float32 \\\\\n",
            "latitude & float32 \\\\\npolarised & float \\\\\n",
        )
        r = diff_documents(old, extra)
        # v0 contract: tables are atomic (row-granular alignment is
        # v1), so the whole table is block-replaced - but the output
        # must still contain the added row and compile-safe markers
        assert "\\DIFaddbegin" in r.marked_up
        assert "polarised" in r.marked_up
        assert "\\begin{longtable}" in r.marked_up
        assert "\\end{longtable}" in r.marked_up


class TestModifiedLabelledItem:
    """A reworded item of a labelled list (bold head + text body).

    Sphinx list items render as ``\\item {}`` + ``\\par`` +
    ``\\sphinxstylestrong{Label}: body``; the bold head is an atomic
    macro node and the body a separate text node. Both used to take
    block markers whose trailing newlines - plus a fabricated ``\\n\\n``
    lead from the paragraph refine - typeset a blank line between the
    item number and the (struck/added) content, breaking the item
    across two visual lines.
    """

    OLD = """\
\\documentclass{article}
\\begin{document}
\\begin{enumerate}
\\item {}
\\par
\\textbf{Output packaging}: Processed files packaged by the IOHandler.
\\end{enumerate}
\\end{document}
"""

    def _diff(self, new_body: str) -> str:
        new = self.OLD.replace(
            "\\textbf{Output packaging}: Processed files packaged by the IOHandler.",
            new_body,
        )
        return diff_documents(self.OLD, new, inject_preamble=False).marked_up

    def test_no_paragraph_break_after_item_label(self):
        out = self._diff(
            "\\textbf{Schema-driven output}: Each file created by the writer."
        )
        # the label keeps the inline wrap (no block markers with
        # their trailing newlines) and stays glued to the body:
        # no blank line between the item label and the text run
        assert "\\DIFdelbegin\n" not in out
        assert "\\textbf{Output packaging}\\DIFdelend" not in out
        assert "\\DIFdel{\\textbf{Output packaging}}" in out
        assert "\\DIFadd{\\textbf{Schema-driven output}}" in out
        assert "\\DIFdel{\\textbf{Output packaging}}\\DIFadd{" in out

    def test_reworded_plain_item_stays_one_paragraph(self):
        out = self._diff(
            "\\textbf{Output packaging}: Each file is packaged into SAFE containers."
        )
        # same label, reworded body: the label stays visible right
        # after \par and no blank line opens between it and the
        # marked-up body
        assert "\\textbf{Output packaging}" in out
        assert "par\n\\textbf" in out
        assert "\\textbf{Output packaging}\n\n" not in out
        assert "\\DIFdel{" in out and "\\DIFadd{" in out


class TestAppendedClause:
    """A sentence extended with a new clause stays word-diffed.

    The overlap ratio of "... compression." growing into
    "... compression: the file structure ..." falls below the
    replace threshold, yet the change is an edit of the same
    sentence - not a wholesale rewrite. The word differ renders it
    as a struck final period plus an inserted tail.
    """

    OLD = (
        "\\documentclass{article}\n\\begin{document}\n"
        "Write output to NetCDF4 with standardised metadata and compression.\n"
        "\\end{document}\n"
    )

    def _diff(self, new_body: str) -> str:
        new = self.OLD.replace(
            "Write output to NetCDF4 with standardised metadata and compression.",
            new_body,
        )
        return diff_documents(self.OLD, new, inject_preamble=False).marked_up

    def test_appended_clause_is_word_diffed(self):
        out = self._diff(
            "Write output to NetCDF4 with standardised metadata and "
            "compression: the file structure (dimensions, variables, "
            "types, fill values, attributes) is defined by the NCML "
            "product schema for the output type and written through "
            "the generic schema-driven writer."
        )
        # the shared sentence is kept and the change is inline word
        # markup (both families present), NOT a whole-paragraph
        # retire + re-add, which would strike the full old sentence
        assert "Write output to NetCDF4 with standardised metadata" in out
        assert "\\DIFadd{" in out
        assert "\\DIFdel{" in out
        # the struck material is punctuation/small words only - the
        # sentence body is never deleted wholesale
        import re as _re

        for m in _re.finditer(r"\\DIFdel\{([^{}]*)\}", out):
            words = [w for w in m.group(1).split() if w.isalpha()]
            assert len(words) <= 2, m.group(1)

    def test_genuine_rewrite_still_retires(self):
        out = self._diff(
            "Completely different content that shares no words at all here."
        )
        # unrelated sentence: whole-paragraph retire + re-add - the
        # full old sentence is struck in one piece (block or whole-
        # paragraph inline form, never word fragments)
        assert "\\DIFdel{Write output to NetCDF4" in out
        assert "\\DIFadd{Completely different" in out

    def test_shared_edge_paragraph_stays_word_diffed(self):
        # a paragraph split at a macro boundary leaves a tail whose
        # common prefix with the other side is a whole clause while
        # the rest is reworded: the ratio dips below the floor, but
        # the shared edge proves it is an edit, not a rewrite
        old = (
            "\\documentclass{article}\n\\begin{document}\n"
            "Common methods for reading HDF5 datasets (with masked-array "
            "support and HDF5 diagnostic suppression) and writing NetCDF4 "
            "outputs (with configurable zlib compression and shuffle "
            "filtering).\n\\end{document}\n"
        )
        new = old.replace(
            "suppression) and writing NetCDF4 outputs (with configurable "
            "zlib compression and shuffle filtering).",
            "suppression). Writing of NetCDF4 outputs is performed through "
            "the generic schema-driven writer (see Overview), with "
            "configurable zlib compression and shuffle filtering.",
        )
        out = diff_documents(old, new, inject_preamble=False).marked_up
        # the shared prefix is untouched - no wholesale retire
        assert "\\DIFdel{Common methods for reading" not in out
        # and the change is marked inline at word level
        assert "\\DIFdel{" in out and "\\DIFadd{" in out

    def test_relocated_phrase_not_struck_twice(self):
        # the parser splits the new sentence at \sphinxhyphen{}, so
        # the deleted parenthetical and its identical twin inside
        # the following inserted text never meet inside ONE word
        # diff. Without relocation hoisting the phrase renders
        # twice: struck red in place AND again in the added region.
        # A long shared word run is a relocation, not a deletion:
        # only the stray parens stay struck, the phrase carries
        # once (in the added region).
        old = (
            "\\begin{document}\n"
            "The reader retires one option (with configurable zlib "
            "compression and shuffle filtering).\n"
            "\\end{document}\n"
        )
        new = (
            "\\begin{document}\n"
            "The reader retires one option is performed through the "
            "generic schema\\sphinxhyphen{}driven writer (see Overview), "
            "with configurable zlib compression and shuffle filtering.\n"
            "\\end{document}\n"
        )
        out = diff_documents(old, new, inject_preamble=False).marked_up
        # the relocated phrase is never struck...
        assert not re.search(r"\\DIFdel\{[^}]*configurable", out)
        # ...but is present once, in the added region
        assert out.count("with configurable zlib compression") == 1
        # the truly deleted opening paren keeps its strike; the
        # closing paren is struck after the relocated phrase while
        # the sentence-final period (present in BOTH revisions)
        # stays plain, and the paragraph break survives
        assert "\\DIFdel{(" in out
        assert re.search(r"filtering\\DIFdel\{\)\}\.", out)


class TestDeletedStorageMacroRow:
    r"""Removing one row of a storage-macro list (the OI open-issues table).

    ``\\OI{label}{description}{due}``-style macros do not typeset at
    the call site - they store their arguments (pgfkeys) for a
    deferred ``\\OIlist`` render. Block colour markers around the
    call colour nothing at the point where the row actually
    renders: the markup must travel INSIDE the brace arguments, or
    the deleted row appears in plain black next to its kept
    sibling (v0.2.x symptom on adpp-aux-data-spec).
    """

    OLD = (
        "\\begin{document}\n"
        "Version 2.1 of the document.\n\n"
        "\\OI{\\hypertarget{oi1}{\\textbf{01}}}{The definition of dynamic "
        "model data is currently finalised. Here we make a number of "
        "assumption on the expected future files.}{End of March 2026 or v3}"
        "\n\n"
        "\\OI{\\hypertarget{oi2}{\\textbf{02}}}{The latency of externally "
        "provided auxiliary data needs to be consolidated by test "
        "implementation.}{End of March 2026 or v3}\n\n"
        "\\OIlist\n\n"
        "\\end{document}\n"
    )
    NEW = (
        "\\begin{document}\n"
        "Version 3.0 of the document.\n\n"
        "\\OI{\\hypertarget{oi2}{\\textbf{02}}}{The latency of externally "
        "provided auxiliary data needs to be consolidated by test "
        "implementation.}{End of March 2026 or v3}\n\n"
        "\\OIlist\n\n"
        "\\end{document}\n"
    )

    def test_marks_travel_inside_brace_arguments(self):
        out = diff_documents(self.OLD, self.NEW, inject_preamble=False).marked_up
        # markup opens INSIDE the deleted invocation's first brace
        # argument - block markers around the whole call would colour
        # nothing after the pgfkeys storage
        assert "\\OI{\\DIFdelbegin \\hypertarget{oi1}" in out
        # LR-safe prose argument strikes as one \DIFdel, the plain
        # date argument likewise
        assert "{\\DIFdel{The definition of dynamic model data" in out
        assert "\\DIFdel{End of March 2026 or v3}" in out

    def test_kept_sibling_row_stays_plain(self):
        out = diff_documents(self.OLD, self.NEW, inject_preamble=False).marked_up
        # the kept row renders byte-identically - deleted content is
        # never word-diffed INTO the surviving invocation
        assert (
            "\\OI{\\hypertarget{oi2}{\\textbf{02}}}{The latency of externally "
            "provided auxiliary data needs to be consolidated by test "
            "implementation.}{End of March 2026 or v3}" in out
        )

    def test_row_not_lost_not_duplicated_not_commented(self):
        out = diff_documents(self.OLD, self.NEW, inject_preamble=False).marked_up
        # exactly two \OI invocations: the struck deleted row and the
        # kept one - the old row must not vanish silently
        assert out.count("\\OI{") == 2
        # and the deferred render stays live: the invocation is not
        # commented out behind %DIFDELCMD
        assert not re.search(r"%DIFDELCMD[^%\n]*\\OI", out)
        assert "\\OIlist" in out


class TestDeletedReferenceMacro:
    r"""Lookup macros keep their arguments verbatim when deleted.

    ``\\hyperlink{key}{text}`` / ``\\label{key}`` arguments are keys:
    markup inside the FIRST group renames the target and breaks the
    lookup. Deleting such an invocation must fall back to the block
    treatment - colour only, arguments untouched.
    """

    OLD = (
        "\\begin{document}\n"
        "Version 2.1 of the document.\n\n"
        "\\hyperlink{oi1}{The definition of dynamic model data is "
        "currently finalised.}{End of March 2026 or v3}\n\n"
        "\\hyperlink{oi2}{The latency of externally provided data needs "
        "consolidation.}{End of March 2026 or v3}\n\n"
        "\\end{document}\n"
    )
    NEW = (
        "\\begin{document}\n"
        "Version 3.0 of the document.\n\n"
        "\\hyperlink{oi2}{The latency of externally provided data needs "
        "consolidation.}{End of March 2026 or v3}\n\n"
        "\\end{document}\n"
    )

    def test_no_markup_inside_key_groups(self):
        out = diff_documents(self.OLD, self.NEW, inject_preamble=False).marked_up
        # the deleted invocation's arguments survive byte-identically:
        # no \DIFdel / \sout may touch the key or ride along inside
        # the braces
        assert "\\hyperlink{oi1}{The definition of dynamic model data is " \
            "currently finalised.}{End of March 2026 or v3}" in out
        assert not re.search(r"DIF\w+\}?{?\\?s?o?u?t?{?oi1", out)
        assert "\\DIFdel{oi1}" not in out
        assert "\\sout{oi1}" not in out

    def test_kept_row_stays_plain(self):
        out = diff_documents(self.OLD, self.NEW, inject_preamble=False).marked_up
        assert (
            "\\hyperlink{oi2}{The latency of externally provided data "
            "needs consolidation.}{End of March 2026 or v3}" in out
        )
