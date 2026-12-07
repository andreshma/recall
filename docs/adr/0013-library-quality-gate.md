# 0013. Gate the library at the index boundary

- Status: Accepted
- Date: 2026-12-07

## Context and problem statement

recall indexes Markdown it does not produce: EPUB and PDF books are converted by
an external tool. On 2026-11-26 that converter wrote 17 books with only their
front matter (the chapters ended up inside a skipped "contents" section) and
reported them as converted; four more had lost 75-85 % of their text. Nothing in
recall noticed: the indexer compares files and hashes, not whether a book makes
sense, and a book with only front matter is simply never indexed. The
converter was fixed and now fails such books itself, but the boundary should not
depend on every converter being right.

## Decision drivers

- Catch a failed conversion before hours of GPU time are spent on it.
- No false alarms on the existing library (255 books, smallest 60 KB).
- Keep the converter outside the package: it pulls PDF/EPUB tooling recall does
  not need, and its manifest holds local file names that never go in the repo.

## Considered options

- **Trust the converter.** Rejected: it already failed silently once.
- **Move the converter into the repo.** Deferred: it carries heavy, optional
  dependencies and a manifest of local file names; the gate protects the index
  whichever converter is used.
- **A gate in `recall index` (chosen).**

## Decision

`recall.library_check` runs before `recall index` embeds anything, over the
books not yet indexed (all books with `--rebuild` or `--rechunk`):

| Check | Severity | Rule |
|---|---|---|
| `empty` | error | A book directory with no indexable chapter |
| `tiny` | error | Less than 40 KB of Markdown |
| `no-metadata` | warning | Not in `books_meta.json` (year/topic filters skip it) |
| `invisible` | warning | Files with invisible or control characters |

An error stops the run with the list of books; `--allow-small` indexes them
anyway (a genuinely short book). `recall check` runs the gate over the whole
library and exits 1 on errors.

## Consequences

- Positive: a broken conversion is reported by name before indexing, whatever
  produced it.
- Negative: a real book under 40 KB needs `--allow-small` once.
- Negative: the checks are size and character based; a conversion that keeps
  enough text but scrambles it still passes (the retrieval evaluation is the
  next line of defence).
