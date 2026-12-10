# Model card: new-release malicious-package scorer (v2, `heuristic-v0`)

## What it does

Scores each new PyPI release minutes after it appears in PyPI's updates feed, and posts an alert
when the score is at or above 0.6. It answers a different question from the v1 risk model:
not "which established package will get an advisory next year" but "does this brand-new upload
look like malware".

## Status

**Built and unit-tested, not deployed.** The poller, Pub/Sub push scorer, Storage Write API sink,
dead-lettering and alert policies are all in the repo and in Terraform (`stream_enabled = false`
by default). No live precision or latency figure exists yet, so none is claimed.

## How it scores

Two transparent rule sets, combined as `1 - (1 - metadata) × (1 - code)`:

- **Metadata and name** (`stream/scorer.py::metadata_score`): one edit (insert, delete,
  substitute or swap adjacent letters) from a popular package name; typosquat patterns
  (separator change, added or dropped "s", affixes such as `python-`); name equal to a popular
  package's import name; first release; disposable e-mail domain; no description and no links;
  a large version jump.
- **Static code** (`stream/features.py::heuristic_code_score`): suspicious calls that run at
  install time (in `setup.py` or a top-level `__init__.py`); a custom install command that starts
  processes; hard-coded webhook or paste URLs; reads of credential or browser-data paths;
  decode-then-exec; high-entropy string literals; very long lines; hard-coded IP addresses.

Each rule that fires becomes a reason line in the alert, so every score can be explained.

## Safety

Archives are downloaded into memory, opened as data with `zipfile`/`tarfile` (no extraction
to disk, no links followed, size limits on archive and members), and Python is parsed with
`ast.parse` only. Nothing is installed, imported, compiled or run. The Cloud Run service sits in
a VPC whose egress firewall allows only PyPI's CDN ranges and Google APIs.

## Why rules and not a trained model yet

The plan's metadata model trains on OSV `MAL-` advisories (12,169 entries) against benign
releases from the same weeks. The positives are available, but most of their artefacts were
removed from PyPI, so code features for them would have to come from a malware sample archive,
which this project does not handle without a separate, reviewed setup. The rules are the
baseline any trained model has to beat, and their features are exactly the ones a model would
use (`features_json` is stored on every scored row for that purpose).

## Known blind spots

- Malware that hides in compiled extensions, data files or a second-stage download.
- Attacks on established packages through a hijacked maintainer account: the name and
  metadata look normal.
- Rule weights are hand-set, so the score is a ranking aid, not a probability.
- An alert threshold of 0.6 has not been tuned on live traffic.
