# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project aims to
follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html). While the
version is 0.x, a minor release may contain breaking changes; they are marked
**Breaking** and come with an upgrade note.

## Contents

- [Unreleased](#unreleased)
- [0.4.7 - 2026-12-28](#047---2026-12-28)
- [0.4.6 - 2026-12-20](#046---2026-12-20)
- [0.4.5 - 2026-12-14](#045---2026-12-14)
- [0.4.4 - 2026-12-07](#044---2026-12-07)
- [0.4.3 - 2026-12-06](#043---2026-12-06)
- [0.4.2 - 2026-11-27](#042---2026-11-27)
- [0.4.1 - 2026-11-24](#041---2026-11-24)
- [0.4.0 - 2026-11-20](#040---2026-11-20)
- [0.3.1 - 2026-11-09](#031---2026-11-09)
- [0.3.0 - 2026-11-09](#030---2026-11-09)
- [0.2.0 - 2026-11-05](#020---2026-11-05)
- [0.1.1 - 2026-11-03](#011---2026-11-03)
- [0.1.0 - 2026-10-27](#010---2026-10-27)

## [Unreleased]

### Added

- Library metadata for 58 more books (agentic coding and MCP, Rust and Python,
  data engineering: Fabric, Databricks, lakehouses, data products); 316 in
  total. All are EPUB, so their citations carry chapters but no pages.

### Changed

- `tools/usefulness_report.py` accepts `--root` more than once and adds the
  transcript folders up, with a per-root split (`by_root`). Windows and WSL
  keep separate transcripts: on 2026-12-28 the Windows folder held 43 of the
  754 turns since the hook fix, so a single-root run judged the
  proactive-use rule on 6 % of the work. A missing root is an error.

## [0.4.7] - 2026-12-28

### Added

- `tools/usefulness_report.py`: measures whether the hook's injections are
  used. It reads the Claude Code transcripts and classifies each injected turn
  as `cited`, `searched` (Claude went on to call `recall_books_search` or
  `recall_books_read`) or `ignored`, and counts proactive searches in turns
  without an injection. Prints counts and book folders only.

### Fixed

- The hook searches only what the user wrote. Between 2026-12-14 and 12-23,
  12 of 15 injections were irrelevant and none was cited
  (`tools/usefulness_report.py`): 11 came from prompts that were only pasted
  `aws iam` or PowerShell output, whose words ("arn", "iam", "policy") matched
  security books. Pasted blocks and console or JSON lines are now left out of
  the query; a prompt with nothing else is skipped as `skip-pasted`, and a
  link or path with at most three other words (`CSV: C:\...\x.csv`) is
  skipped as trivial. Entries searched without the pasted part log
  `"own_text": true`. A short paste can reach the hook without the
  `<pasted_content>` tags, so table output is recognized by its shape: columns
  separated by three or more spaces, dashed separator rows, and rows where at
  least half the words are numbers.
- `recall eval` and `tests/test_regression.py` now score the threshold
  calibration as the hook does: the best `cos − hub_weight × hub` (ADR 0011)
  among the 8 hits the hook asks for. They compared the first hit's raw cosine
  with a threshold calibrated on the adjusted score, so with 258 books a
  negative prompt at raw 0.775 was reported above the 0.76 threshold while the
  hook scored it 0.755 and did not inject. The `threshold` line names the
  score it compares and also prints the raw cosines; `recall eval` falls back
  to raw cosines, and says so, when the hub prior is off or cannot be loaded.

## [0.4.6] - 2026-12-20

### Added

- Library metadata for 3 more books (machine learning and LLM engineering);
  258 in total. *Hands-On Machine Learning* 2e is the O'Reilly Early Release
  (510 pages, incomplete); its title says so until the final edition replaces it.

### Fixed

- **`serve-stderr.log` filled with `ConnectionResetError` tracebacks.** When the
  hook gives up at its 1.5 s budget it closes the connection before the answer;
  the service printed a full traceback for each one (51 in six days), in the
  same file where the dead-man switch writes its stacks (ADR 0015). A client
  that hangs up (reset, abort, broken pipe) is now ignored; any other socket
  error is still reported.

## [0.4.5] - 2026-12-14

### Added

- Hook circuit breaker (ADR 0014): after 3 consecutive timeouts against the
  same service pid the hook skips the search for 60 s, doubling on each failed
  probe up to 15 min, and logs `breaker-open`. It resets when the service
  answers or is relaunched. Settings `hook.breaker_after`,
  `hook.breaker_cooldown_s`, `hook.breaker_max_s`. On 2026-12-09 a hung service
  cost 1.5 s on every searched prompt for ~13 hours.

### Changed

- Dev tools ruff 0.17.6 and coverage 7.18.0. Dependabot ignores
  `onnxruntime`, which stays on the `onnxruntime-directml` version.

### Fixed

- A frozen service ends itself (ADR 0015): the hang watchdog re-arms
  `faulthandler.dump_traceback_later(exit=True)` every 5 s; if the process
  stops running Python for 120 s (on 2026-12-09 it froze after a DirectML
  rebuild and the watchdog never ran again, for ~13 hours), it writes every
  thread's stack to `serve-stderr.log` and exits, and the next session start
  launches a clean service.
- Dependabot pip updates no longer fail: `requirements.in` and
  `requirements.lock` are excluded (`exclude-paths`), since they pin the
  Windows-only `onnxruntime-directml` and Dependabot resolves on Linux
  (`dependency_file_not_resolvable` on 2026-12-08). Bumps come from
  `pyproject.toml`; the maintainer mirrors them and re-locks.

## [0.4.4] - 2026-12-07

### Added

- MCP tool `recall_books_read`: the lines around a passage (up to ~6,000
  characters), only for a `book/file.md` inside a configured library root, with
  the same sanitizing as search results.
- Library quality gate (ADR 0013): before embedding, `recall index` stops on
  books with no indexable chapter or under 40 KB of Markdown (failed
  conversions; `--allow-small` overrides) and warns about books missing from
  `books_meta.json` or carrying invisible characters. `recall check` runs it
  over the whole library.
- `recall index --rechunk` re-chunks every file after a chunking change,
  re-embedding only the chunks whose text changed.
- Per-phase search timings (`emb`, `vec`, `fts`, `rows`, `snip`, windows):
  returned by `/search`, logged by the hook as `srv_t`, and written to
  `serve.log` as `slow-search` for searches over 1 s (never the query text).
- `tools/shadow_report.py` reports timeouts, latency including them, and
  per-phase percentiles.
- Under `pythonw` the service's warnings go to `serve-stderr.log`, and startup
  failures are logged in `serve.log`.
- The hook logs `boot_ms` on Windows: time from process creation to the
  hook's own clock (interpreter start-up and, from WSL, the wrappers), the part
  of the latency the log did not show.
- `tests/test_large_index.py`: search phases on a synthetic 75,000-chunk
  index, without the model.

### Changed

- MCP passages show the best-matching ~1,500-character excerpt of each chunk
  (marked `excerpt`) instead of its first 1,500 characters, keep the line breaks
  of code (each body line indented, so book text cannot pass for a header), and
  give the source as `book/file.md` instead of an absolute Windows path.
- Chunking keeps fenced code blocks whole, with their line breaks, and no
  longer reads `# comment` lines inside them as headings (bogus sections in
  citations); a long block is split at line boundaries and the overlap between
  chunks starts at a line. Existing chunks change only when re-indexed
  (`--rechunk`).
- Hook searches timed out 20 % of the time (service search p50 889 ms): the
  deadline stopped only the embedding of more windows. It now also skips the
  FTS query of the windows left, and a window whose language is under 2 % of
  the index (`search.fts_min_lang_share`; 25 of 73,531 chunks are Spanish)
  skips its FTS query, whose matches would carry the 0.02 cross-language
  weight. On the 120 labeled queries R@5 and MRR are unchanged (1.00, 0.90 /
  0.93) and the search p50 drops from 0.73 s to 0.34 s (CPU).
- The hook skips a prompt that is only links (a pasted pull request or issue
  URL): words in the URL matched books ("recall" in a PR link injected an
  unrelated passage).
- The hook log splits the latency of each search into `pre_ms` (hook setup),
  `proof_ms` (`/proof` round trip) and `srv_ms` (service search time); a timeout
  keeps the parts that finished. 16 % of searches timed out on 2026-12-06 with
  only the total logged.
- The supply-chain (SCA) CI job blocks: it was marked advisory while the
  branch rules require it.
- Docs brought up to date with the 255-book index and measured latency
  (README, ADR 0003 and 0007, paper), supported versions (0.4.x), the example
  threshold (0.76), the test table and the threat-model review; GOVERNANCE.md
  records the single-maintainer review exception (`gh pr merge --admin` after
  green checks and resolved threads).

### Fixed

- Memory under pressure: an index reload streams the rows into a preallocated
  matrix instead of holding every vector blob at once (~3x the matrix at peak;
  a MemoryError on 2026-12-03); the MCP fallback search runs on CPU and is
  released after 5 idle minutes instead of keeping a DirectML model per Claude
  session; `recall index` halves its batch size on an out-of-memory error.
- `recall index --rebuild` (and `--rechunk`) back up the index first to
  `index.sqlite3.bak-<date>`, keeping the two newest copies.
- A live service that stopped answering was never replaced: `start-recall.ps1`
  treated it as still loading (2026-11-28: three days without context). Each
  session start that finds it unresponsive is counted; after 3 over at least
  10 minutes, and only if the process is a recall service, it is killed and a
  new one launched, and the launcher prints one line saying so (ADR 0012).
- A long-lived service kept running old code after a release: `/health` now
  reports the version, and the launcher restarts a service whose version
  differs from the repo's.

### Security

- Invisible and control characters (zero-width spaces, bidirectional
  overrides, the Unicode Tag block, variation selectors, C0/C1 controls) are
  removed when a chapter is chunked and in every field the hook and the MCP
  server return: they can carry text the user does not see but the assistant
  reads (OWASP LLM01). Converted EPUBs carried U+200B. Chunks indexed earlier
  keep them until their file is re-indexed; the output side applies now.

## [0.4.3] - 2026-12-06

### Added

- Library metadata for 30 more books (mostly Python, data and security); 255
  in total.
  The hook threshold, re-measured on the 73,531-chunk index, stays at 0.76.

### Changed

- The MCP server's instructions and tool description give the library size
  from the metadata file instead of a hand-written "~148 books", which went
  stale as the library grew; Python and UX are listed among the topics.

### Fixed

- **The service hung instead of recovering after a DirectML failure.** On
  2026-11-28 a DirectML call failed, the engine guard rebuilt the session, and
  the warm-up on the new session never returned: it held the DirectML Run
  lock, every search waited on it until the request threads ran out, and
  `/health` stopped answering, so `start-recall.ps1` would not replace it. The
  hook got no context for three days. A watchdog now ends the process when one
  embedding call runs for 60 s (a call normally takes ~0.1 s) and logs it as
  `give-up` in `serve.log`; the next session starts a clean service.
- Year of *Pandas Brain Teasers* (2021): The Pragmatic Bookshelf prints the
  year the EPUB was generated in every page footer; the first printing on the
  title page is used instead.

### Security

- Dev tools: `filelock` 4.3.3 (was 4.2.9, 30 CVEs fixed in 4.3.0), a transitive
  dependency of `pip-audit`; recall does not use it at runtime.

## [0.4.2] - 2026-11-27

### Added

- Library metadata for 77 more books (AI and LLM engineering, security
  operations and threat intelligence, UX and accessibility); 225 in total.

### Changed

- Production threshold for the hook: 0.76 on the hub-adjusted score (was
  0.75), recalibrated on the 225-book index so the negative rate stays at the
  level measured before (ADR 0011, recalibration section). A penalty-only
  variant of the prior was measured and not adopted.
- Labeled queries: four query pairs (STRIDE, RTO/RPO, SBOM formats, prompt
  injection) also accept the chapter of a new book that answers them.
- CI: `astral-sh/setup-uv` 10.4.0 and `github/codeql-action` 4.39.3.

## [0.4.1] - 2026-11-24

### Added

- Operations runbook (`docs/runbook.md`), more diagrams in `docs/DIAGRAMS.md`
  and a testing section in the README.

### Changed

- Production threshold for the hook: 0.75 on the hub-adjusted score (was a
  0.74 starting point). Four days of shadow log with the prior: 1.7 % of
  searched prompts inject, 8 distinct chapters, none of the former hubs; see
  the calibration section of ADR 0011.
- Dependencies: numpy 2.5.5; dev tools ruff 0.17.5 and coverage 7.17.3.
  `onnxruntime` (non-Windows) stays at 1.24.4, the version of
  `onnxruntime-directml`, instead of the 1.32.0 Dependabot proposed.
- Documentation restructured to the shared documentation standard: the same
  files, sections and order as the owner's other repositories, with every
  diagram catalogued in `docs/DIAGRAMS.md`.
- Dependabot opens one pull request for all action updates.

## [0.4.0] - 2026-11-20

**Breaking:** `hook.threshold` now applies to the hub-adjusted score
(`cos - hook.hub_weight * hub`), not to the raw cosine. **Upgrade note:** after
upgrading, restart the service; with E5 start at `hook.threshold: 0.74` and
recalibrate with `tools/shadow_report.py --since <upgrade date>`. To keep the
old behavior, set `hook.hub_weight: 0`. Explicit search (`recall search`, MCP)
and its ranking are unchanged; no re-index is needed.

### Added

- **Hub prior for the hook threshold** (ADR 0011). Two weeks of shadow log
  showed the hook would inject on 26 % of real prompts at 0.75, mostly the
  same few chapters (agent frameworks, *Zero Trust Networks* "context-aware
  agents"), which are close to almost any prompt about agents, hooks or
  services. `recall.hub` measures, per chunk, how close it is to 90 synthetic
  operational prompts (`hub_prompts.json`); every hit carries it as `hub` and
  the hook compares `cos - hook.hub_weight * hub` with its threshold. The
  ranking is unchanged. Held-out, at the same 7 % of negatives injected:
  positives with the right passage 72 % → 77 %. The service computes it in
  the background (~15 s on the first start with a model, then cached in
  `hub_ref.npz`); until then the hook logs `hub-pending` and does not inject.
  `/health` reports `hub_ready`. **Recalibrate:** the threshold now applies to
  the adjusted score; for the production configuration start at 0.74 and use
  `tools/shadow_report.py --since` the upgrade date.
- The shadow log records the chunk ids and the adjusted scores (`adj`) of the
  hits, so a later prior or threshold can be replayed over it.

### Changed

- On CPU, all query windows of a prompt are embedded in one call (2–3× faster
  than one call per window, identical vectors).
- Read-only index connections use memory-mapped I/O (`pragma mmap_size`, 1 GiB
  cap). The FTS5 query of each window ranked its matches by re-reading pages
  through `read()` calls; with the map it is ~4x faster (183 real windows:
  p90 147 -> ~40 ms), and the slowest searches lost up to ~1 s of SQLite time.
  It uses the OS file cache, so it adds no private memory. Results unchanged.
- The hook talks to the service over a plain loopback socket instead of
  `urllib.request`, whose import cost ~200 ms of the budget on every prompt.

### Fixed

- `tools/shadow_report.py` counted would-inject prompts by `best`, the cosine
  of the first hit in the hybrid ranking, while the hook injects when any hit
  clears the threshold. It now uses the highest logged score (`best` for old
  entries without `scores`) and matches the hook's decisions exactly; on real
  logs the old count was about half (89 vs 162 at 0.75).
- **DirectML query stalls.** A week of shadow logs showed 24 % of searched
  prompts timing out because about one DirectML call in ten took seconds. The
  cause: a DirectML session is fast only for the first input shape it runs,
  and the service's warm-up fed it seven widths at start. Query sessions on
  DirectML now run every text at one fixed shape, `(1, query_window_tokens)`:
  ~90 ms per window, max ~180 ms, against 0.8 s median on CPU; vectors
  unchanged. See ADR 0010 (supersedes 0009, which had moved queries to CPU).
- CI: Windows jobs judged multi-line steps only by their last command, so a
  failing `pytest` followed by a passing `coverage report` left the job green.
  They now run in bash (`-eo pipefail`).
- `recall.__version__` and `CITATION.cff` said 0.3.0 in the 0.3.1 release
  (the version test was failing unnoticed because of the CI bug above).

## [0.3.1] - 2026-11-09

### Changed

- The CPU fallback no longer inherits the DirectML-tuned session options. The
  memory pattern (a CPU speed-up ONNX Runtime enables by default, but which
  DirectML does not support) now stays on when inference runs on CPU, and the
  Run lock that serializes DirectML — which cannot run concurrent calls — is
  skipped on CPU, where ONNX Runtime allows concurrent `Run`, so the
  multithreaded service parallelizes embeddings under load. Embedding output is
  unchanged; no re-index is needed.

### Fixed

- The shared tokenizer is now guarded while its truncation/padding is mutated,
  so concurrent requests cannot corrupt each other's encoding.

## [0.3.0] - 2026-11-09

First public release. It gathers everything since 0.2.0: the fixes from the
[2026-11-06 audit](audits/report-recall-2026-11-06.md) (AR-xx, M/L/I-x), the
translation of the code to English, and the fixes from the
[2026-11-09 audit and adversarial review](audits/report-recall-2026-11-09.md)
(ADV-x, F-xx).

### Upgrading from 0.2

1. Stop the running service once (`Stop-Process` on the pid in
   `%LOCALAPPDATA%\recall\service.json`). A 0.2 service has no `/proof`
   endpoint, so new clients do not talk to it and the launcher starts a second
   one next to it.
2. Reinstall: `uv pip sync --require-hashes ... requirements.lock`, then the
   new editable install `uv pip install --no-deps --no-build-isolation ... -e .`
   (README quickstart). It replaces the old `recall_src.pth` step.
3. If you relied on the old default library root, or on DirectML adapter 1
   being picked first, set `collections.books.roots` and
   `model.index_providers` / `model.query_providers` in `config.json`.
4. If you edited `data/books_meta.json` or query sets with the Spanish topic
   keys, rename them (see Changed). `recall index` needs no rebuild for this
   release; chunk text changes only for files that are re-chunked (see F-11).

### Added

- **Server proof** (ADV-2, F-07): `GET /proof?nonce=<n>` answers
  `HMAC-SHA256(token, "recall-proof:<n>:<port>")`; the hook, the client and
  `start-recall.ps1` verify it before sending the token or a prompt.
- `/health` reports `providers`, `device_id`, `meta_error` and `load_error`.
- 22 data and data-science books (Fundamentals of Data Engineering, Data
  Contracts, Python for Data Analysis 3e and others) that were in the library
  folder but missing from the conversion manifest; `data/books_meta.json`
  covers all 148 books, and ships inside the package (F-10).
- Model suite: recovery from a lost DirectML device with the real model, and
  a retrieval floor for the new data books (`queries_books_data.json`).
- Engine guard: when the ONNX Runtime session dies (DirectML device lost after
  the laptop resumes from sleep) the service recreates it and retries; if that
  fails it answers `/health` with 503 and exits, and `start-recall.ps1`
  replaces a 503 service. Errors go to `serve.log`.
- Query windows for long prompts (`search.query_window_tokens`, ADR 0008); the
  hook sends `budget_ms` so the service stops embedding windows in time.
- `config.example.json` with the recommended E5 configuration;
  `tests/data/prompts_long_20.json` (20 long prompts for the hook path).
- Docs: the Markdown input contract (USAGE §4), the `/proof` protocol and
  `service.json` rules, an upgrade note, model download instructions.
- Open-source readiness: Apache-2.0 license and NOTICE, `CITATION.cff`,
  contributing guide, security policy (supported versions, private
  vulnerability reporting), code of conduct with a private contact path,
  issue/PR templates, architecture docs, threat model, ADRs, `audits/` and
  `docs/ADVERSARIAL_REVIEW.md`.
- CI: unit tests on Windows with the locked environment and an 80 % coverage
  floor (L7), a `lint` job (ruff format and check, mypy; L6), an advisory
  `pip-audit` job, a `quickstart` job that runs the README install block
  verbatim, a CodeQL workflow (Python and Actions), and Dependabot.
- `requirements-dev.in` / `requirements-dev.lock`: the dev and CI tools
  (ruff, mypy, coverage, pip-audit), hash-locked; `hatchling` and `editables`
  in the runtime lock for a hash-only editable install.
- Tests: `test_server_proof.py`, `test_providers.py`, `test_publication.py`,
  `test_engine_guard.py`, CLI tests with the hash embedder, and regression
  tests for every finding below.

### Changed

- **Breaking — default library root** (F-05): `~\books\md`
  (`%USERPROFILE%\books\md`) instead of the previous, machine-specific default.
  A configured root that does not exist keeps its indexed files and is
  reported as an error (`recall index` exits 1) instead of emptying the index.
- **Breaking — default DirectML providers** (F-09): `DmlExecutionProvider`
  without a fixed adapter (was `DmlExecutionProvider:1`). `:N` still picks a
  DXGI adapter; if it cannot start, or comes up without DirectML, adapters
  0–3 are tried and then CPU, and the choice is logged and shown in `/health`.
- **Breaking — `books_meta.json` fields removed** (F-01): `source_file` and
  `year_evidence` are no longer in the repository file (title, author, format,
  year, year_source, edition, domains, lang remain).
- **Breaking — `tools/build_pages.py` CLI** (F-01): PDF locations come from a
  local, git-ignored map (`--sources`, default
  `data/books_sources.local.json`) with `--pdf-dir` and `--md-root`, instead
  of `source_file` in the metadata.
- **Breaking — English hook tag and MCP delimiters**: the hook block is
  `<recall_books source="local index of technical books">` (was
  `<recall_libros …>`), and MCP results use `<<<data source=…>>>`,
  `<<<passage n>>>` and `source:` (were `<<<datos …>>>`, `<<<fragmento n>>>`,
  `fuente:`).
- **Breaking — topic keys renamed to English**: `arquitectura` →
  `architecture`, `datos` → `data`, `seguridad` → `security`,
  `sre-observabilidad` → `sre-observability`, `agile-gestion` →
  `agile-management`, `producto` → `product`, `ia-ml` → `ai-ml`,
  `programacion` → `programming`, `requisitos-analisis` →
  `requirements-analysis`, `liderazgo-organizacion` →
  `leadership-organization` (MCP `domains` filter and `books_meta.json`). The
  eval query type is `book` (was `libro`) and the cross-language group is
  `ES->EN (cross)`.
- Translation to English: comments, docstrings, the MCP instructions and tool
  description, the hook's injected header, CLI help and output, user-facing
  errors (L9), tool help and test prose, and all documentation (installation
  moved from `INSTALL.md` to [docs/USAGE.md](docs/USAGE.md)). Spanish remains
  only where it is data: stopword lists, the regexes that recognize Spanish
  prompts, and the Spanish test queries and prompts.
- Installation: an editable install (`uv pip install --no-deps
  --no-build-isolation -e .`) replaces the hand-written `recall_src.pth`;
  README quickstart, CONTRIBUTING, Makefile and CI use it (F-04).
- `start-recall.ps1` launches `pythonw -I -c "...main(['serve'])" <statedir>`
  and so honors `RECALL_HOME` (F-06).
- Privacy wording: retrieval is local, but injected passages reach the
  assistant's provider; the hook cites library-relative paths, the MCP tool
  absolute ones (AR-06, M4, F-16).
- `recall eval` needs `--queries` outside a source checkout (exits 2 with a
  message) (F-10); `recall serve` exits 1 when the engine guard gives up.
- Lower cognitive complexity (SonarQube S3776 and related) in the HTTP
  handler, `verify_index`, `evaluate`, `query_windows` and the indexer, with no
  behavior change; `verify_index --sample` is deterministic.
- Chunking (F-11): a closing `#` run is stripped from a heading only when
  whitespace precedes it ("C#", "F#" keep their hash); a short final section
  is attached to the previous chunk instead of being dropped; front-matter
  patterns are anchored ("contents-of-a-container-image" is a chapter). Chunk
  text changes only for files that are re-chunked.
- Dependencies: numpy 2.5.4, tokenizers 0.23.3, pytest 9.2.0, with the lock
  regenerated and onnxruntime kept on the same version on every platform;
  token ids and embeddings unchanged (300 sampled chunks, max abs difference
  0.0). Code defaults stay the baseline configuration; paths derive from the
  user's home directory; experiment configs reference snapshots under
  `~/.cache`.
- `doc_max_tokens` is part of the index identity when not the default;
  existing indexes are accepted and upgraded on the next write (AR-05, M3).
- MCP score guidance follows the configured threshold (AR-13, M6).

### Removed

- `source_file` / `year_evidence` from `data/books_meta.json` (see Changed).
- The `recall_src.pth` install step (replaced by the editable install).

### Fixed

- **ADV-1** A query that fails the same way every time (e.g. a lone
  surrogate) could exhaust the engine guard and shut the service down: such
  queries get 400 / `isError`, and a non-engine error rebuilds the session at
  most once per run of failures and never counts toward giving up; replaced
  sessions are released (F-18).
- **ADV-3** ReDoS in the heading parser (a heading with 4,000 spaces took
  minutes): the parser is now linear.
- **ADV-4** A hostile `books_meta.json` broke searches: entries are
  normalized on load.
- **ADV-6** Slow-loris: an absolute 3 s request-read deadline per connection.
- **ADV-8** A directory junction inside a library root made outside content
  indexable: links and junctions are ignored and real paths must stay under
  the root.
- **ADV-9 / ADV-10** Deeply nested JSON stopped the MCP stdio server and
  dropped service connections: -32700 / 400, and both keep serving.
- **F-03** After `--rebuild`, a running service could return the wrong
  passage (reused row ids), and after an identity change keep old vectors
  joined to new rows: rows are verified against the snapshot's `input_sha`,
  and an identity change makes `/health` and `/search` answer 503.
- **F-06** `start-recall.ps1` failed every health check under Windows
  PowerShell 5.1 (`Invoke-RestMethod -NoProxy`): it now works in 5.1 and
  pwsh 7.
- **F-10** Filters and `recall eval` broke from a wheel: metadata is package
  data, and a missing meta file is reported (`meta_error`), not silent.
- **F-12** A malformed `service.json` crashed `recall serve` or surfaced as
  "recall unavailable: KeyError": one validating reader everywhere.
- **F-17** Tests: vacuous assertions in `test_snippets.py` and the lock-hash
  check made strict; timing-sensitive asserts use bounded polling or generous
  bounds around the operation only.
- The hook timed out on almost every real prompt with E5: DirectML takes
  seconds once a call exceeds 32 tokens (query windows, ADR 0008).
- The service crashed in the GPU driver under concurrent requests: DirectML
  `Run` calls are serialized, with `mem_pattern` off and sequential execution.
- The hidden service ran throttled as background work (EcoQoS); it now opts
  out of power throttling on start.
- After the laptop resumed from sleep the service stayed up with `/health` ok
  while every search failed (engine guard, see Added).
- Book metadata was read once at start; the searcher now re-reads the file
  when it changes and keeps the old data if the new file is unreadable.
- Queries B04en/B04es also accept *Data Management at Scale* ch. 2.
- `recall eval` crashed when a query set had no queries for a language group;
  `recall index` assumed every embedder has `providers`.
- `docs/architecture.md` and `.github/PULL_REQUEST_TEMPLATE.md` had
  upper-case duplicates that clashed on case-insensitive checkouts; one copy
  of each remains.
- A stale `service.json` whose PID was reused no longer keeps recall from
  starting, and concurrent starts no longer leave an orphaned service
  (AR-08, AR-09).
- `tools/shadow_report.py` covers the embeddinggemma-2 threshold range.
- A row with a wrong-length vector is skipped with a warning instead of
  aborting the index load (AR-15).

### Security

- **ADV-2 / F-07** Clients sent the bearer token and up to 1,000 characters
  of the prompt to whatever process held the port of a stale `service.json`,
  and the launcher could kill an unrelated pid: fixed by the server proof
  (see Added); the launcher only stops the pid a proven server reports.
- **ADV-5 / ADV-7 / F-08** The hook did not defang `year`, and newlines in
  book/chapter/section could forge an entry line (hook) or a `source:` line
  (MCP): every header field is collapsed to one line and defanged in both
  renderers.
- **ADV-11** Fullwidth and other look-alike angle brackets: `<`, `>` and
  their look-alikes become `&lt;`/`&gt;` in every field.
- **F-01 / F-05** Publication hygiene: no source file names or private paths
  in the repository; `tests/test_publication.py` guards it.
- **F-13** CI: checkouts without persisted credentials, CodeQL, hash-locked
  dev tools.
- From the 2026-11-06 audit: every field taken from the index has `<`/`>`
  neutralized in the hook and MCP output (AR-01–03, M1); the hook's 1.5 s
  budget is a wall-clock deadline (AR-04, M2); non-finite scores are rejected
  (AR-07, L1); the shadow-log prompt hash is an HMAC with a per-install key
  (AR-12, L4); MCP errors return only the exception type (AR-16); `pip-audit`
  pinned (AR-17); the service rejects `Infinity`/`NaN`/overflowing numbers
  with 400 (AR-11), caps concurrent connections at 32 and closes idle ones
  (AR-10), and re-hashes the model files on start (AR-14).

## [0.2.0] - 2026-11-05

### Added

- Chunking and model experiments (`experiments/`), the 80-query evaluation set
  and the study in [docs/paper.md](docs/paper.md).
- `tools/verify_index.py`: read-only integrity verifier (SQLite check, chunk
  accounting, vector sanity, text–vector correspondence, FTS rows, library
  coverage, re-embedded sample).
- `tools/shadow_report.py`: summarizes the shadow log and shows how many real
  prompts would be injected at each candidate threshold.
- Passage trimming: the service returns the window of each chunk that shares
  the most terms with the question (`snippet_chars`, `snippet_top`).

### Changed

- Production configuration E5: embeddinggemma-2 with ~3,500-character chunks
  (34,721 chunks, R@5 0.988 on 80 queries); hook threshold 0.75.

### Found

- The quantized ONNX export of Qwen3-Embedding-0.6B is not padding-invariant
  (cosine 0.92–0.96 against the unpadded vector); not used.

## [0.1.1] - 2026-11-03

### Added

- Topic-domain and publication-year filters (`data/books_meta.json`).
- Page citations for PDFs via `tools/build_pages.py` (96.1 % exact).
- Configurable model and chunking, part of the index identity.

## [0.1.0] - 2026-10-27

### Added

- Hybrid index (SQLite, float32 vectors + FTS5, RRF), incremental indexing with
  atomic batch writes and model identity guard.
- Local service (`recall serve`, 127.0.0.1 + Bearer token), fail-open
  `UserPromptSubmit` hook with shadow mode, and a dependency-free MCP server
  (`recall_books_search`).

<!-- Versions before 0.3.0 predate the public repository and have no tags. -->
[Unreleased]: https://github.com/andreshma/recall/compare/v0.4.7...HEAD
[0.4.7]: https://github.com/andreshma/recall/compare/v0.4.6...v0.4.7
[0.4.6]: https://github.com/andreshma/recall/compare/v0.4.5...v0.4.6
[0.4.5]: https://github.com/andreshma/recall/compare/v0.4.4...v0.4.5
[0.4.4]: https://github.com/andreshma/recall/compare/v0.4.3...v0.4.4
[0.4.3]: https://github.com/andreshma/recall/compare/v0.4.2...v0.4.3
[0.4.2]: https://github.com/andreshma/recall/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/andreshma/recall/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/andreshma/recall/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/andreshma/recall/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/andreshma/recall/releases/tag/v0.3.0
