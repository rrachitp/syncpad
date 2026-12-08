# syncpad

[![CI](https://github.com/rrachitp/syncpad/actions/workflows/ci.yml/badge.svg)](https://github.com/rrachitp/syncpad/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Local-first notes that sync between your PCs with CRDTs written from scratch.** There's no server and no account, and
you never resolve a conflict. Every device keeps the full notebook and works offline. Devices that share a workspace code
merge each other's edits over the local network or through any shared folder (OneDrive, Dropbox, a USB stick), and
everything is end-to-end encrypted.

| Notes | Sync |
|---|---|
| ![Notes, light](docs/screenshots/notes-light.png) | ![Sync, light](docs/screenshots/sync-light.png) |
| ![History, dark](docs/screenshots/history-dark.png) | ![Convergence lab, dark](docs/screenshots/lab-dark.png) |

## Features

| Area | What's there |
|---|---|
| Text CRDT | Replicated Growable Array (RGA) written from scratch: Lamport ids, tombstones, run-length insert operations, block storage for O(√n) edits, cursor anchors |
| Metadata | Last-writer-wins registers for title, tags, pin, colour and trash |
| Replication | Per-device change log, version vectors, causal buffering of out-of-order changes, idempotent delivery |
| LAN sync | UDP discovery, TCP sessions, push of new changes, relaying through intermediate devices |
| Folder sync | One append-only encrypted file per device in any shared folder; works with cloud drives and USB sticks |
| Security | 16-character workspace codes, scrypt key derivation, ChaCha20-Poly1305 on every frame and file line |
| Storage | SQLite change log plus snapshots for fast start-up; the full history is kept |
| App | Markdown editor with live preview, search, pins, tags, trash, history slider with "restore this version", sync dashboard, convergence lab, Material You theme |

## How it works

```mermaid
flowchart LR
    subgraph Device A
        E1[editor] -- "diff every 300 ms" --> W1[Workspace<br/>RGA + LWW]
        W1 --> L1[(change log<br/>SQLite)]
    end
    subgraph Device B
        W2[Workspace] --> L2[(change log)]
    end
    W1 <-- "hello + version vector,<br/>missing changes, live pushes<br/>(ChaCha20-Poly1305)" --> W2
    W1 -. "append-only file per device" .-> F[(shared folder)]
    F -.-> W2
```

1. **Typing becomes changes.** The editor diffs its text every 300 ms and turns each burst into one *insert run*:
   *"put these characters after character X"*. Every character has a unique id `(lamport, device)`.
2. **Inserts are placed deterministically.** A remote insert goes after its origin, skipping concurrent inserts with
   larger ids. Lamport counters grow along causal chains, so every device lands on the same order (RGA, Roh et al.
   2011). Deletes only mark characters as tombstones, so later inserts can still find their origin.
3. **Sync exchanges what's missing.** Each device numbers its changes. On connect, devices swap version vectors and
   send exactly the changes the other side lacks, then push new ones as they happen. A change that arrives before its
   dependencies waits in a pending list.

## Measured results

From `python tools/bench.py 100` on the development machine (Linux, 2 vCPUs, Python 3.13):

| What | Result |
|---|---|
| Convergence lab: 100 runs × 5 replicas × 2,000 edits, 30% partitions, 15% duplicates | **100 / 100 converged**; 786,951 messages delivered out of order, 118,183 duplicates |
| Local typing (one change per keystroke) | 41,000 characters/s |
| Merging remote changes | 170,000 changes/s |
| Change log size: per-keystroke changes vs editor bursts | 133 vs **23 bytes per character** (50,000 characters typed in bursts → 8,486 changes) |
| First sync of that notebook to a new device over TCP (localhost) | 0.33 s |
| Opening that notebook: log replay vs snapshot | 0.35 s vs **0.07 s** |

The test suite (67 tests) also fuzzes the CRDT with random concurrent edits and shuffled, duplicated delivery. It syncs
real TCP sockets between 2 and 3 devices (including a chain A–B–C where A and C never connect), checks that a wrong
workspace code is rejected and tampered messages fail authentication, and syncs through a folder.

## Quick start (Windows)

```bat
setup.bat       :: once: creates .venv and installs PySide6 + cryptography
run.bat         :: opens syncpad
build_exe.bat   :: optional: standalone dist\syncpad\syncpad.exe
```

**To sync two PCs**, copy the code from **Sync → Workspace** and paste it into **Join workspace** on the other PC. On the
same network they find each other automatically: allow syncpad through Windows Firewall when it asks. Otherwise, tick
**Shared folder** on both and pick the same OneDrive or Dropbox folder.

### Command line

```bat
python -m syncpad lab --replicas 6 --ops 5000 --trials 20   :: convergence experiment
python -m syncpad bench                                     :: typing / merge speed
python -m syncpad code                                      :: generate a workspace code
```

## Project structure

```
syncpad/
├── src/syncpad/core/     # no Qt: rga.py (text CRDT), workspace.py (notes, LWW, version vectors),
│                         #   store.py (SQLite), crypto.py, net.py (LAN), folder.py, lab.py, session.py
├── src/syncpad/ui/       # PySide6 app: notes, sync, history, lab, settings pages + shared kit
├── tests/                # pytest: CRDT fuzzing, persistence, TCP/folder sync, UI smoke test
├── tools/                # bench.py (README numbers), screenshots.py (two live devices)
└── setup.bat · run.bat · build_exe.bat · launcher.py · pyproject.toml
```

## Design notes

- **RGA over YATA or Fugue.** RGA is the simplest sequence CRDT with a short correctness argument: Lamport ids plus a
  "skip larger ids" scan. It keeps forward-typed runs from different devices contiguous, which the tests check. Its
  known weakness is interleaving when two people type *backwards* at the same spot. Fugue fixes that, and it's on the
  add-on list together with a measurement of how often it matters.
- **Op-based sync with version vectors.** Changes are tiny, and "what do you have?" is a dictionary comparison. The
  cost is that every device keeps the whole log. A snapshot speeds up start-up but doesn't replace the log, because a
  device that was offline for months still needs the changes it missed.
- **Diff-based editor integration.** The Qt editor stays the source of truth for the cursor and undo. syncpad diffs it
  against the CRDT text, so a burst of typing becomes one run (23 bytes per character in the log instead of 133).
  Remote changes are applied as a minimal edit through `QTextCursor`, which keeps the user's cursor where it was.
- **The folder never sees a conflict.** Each device writes only its own append-only file and reads the others from
  where it stopped, so cloud clients never create "conflicted copy" files. The files are encrypted line by line.
- **The workspace code is the only secret.** scrypt makes guessing it expensive, discovery broadcasts only a hash of
  the derived key, and every frame is authenticated. syncpad doesn't yet hide *that* two devices are syncing, or how
  much.

## Development

```bash
pip install -r requirements-dev.txt
ruff check src tests tools
QT_QPA_PLATFORM=offscreen pytest -q
python tools/bench.py 100            # numbers above
python tools/screenshots.py          # README screenshots
```

CI runs ruff and pytest on Windows and Ubuntu with Python 3.11 and 3.12, runs 20 convergence trials, and checks
dependencies with `pip-audit`.

## Licence

MIT © rrachitp
