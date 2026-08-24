# Contributing

Rules for working in the unity-skills repository. This repo publishes a
machine-driven loop: a human inspects the result, and an agent executes it.
Most failures are silent, so the rules below exist to make failure visible.

## Exact-command rule

Copy commands exactly. Every executable command in `engines/unity.md`, this
repository, and the roadmap enters a finite-time `scripts/proof_loop.py`
subcommand with an explicit `--timeout`. Do not shorten flags, reorder
arguments, or substitute your own editor path/version: environment values are
bindings resolved by `BIND-ENV` and recorded in `$RUN_ROOT/environment.txt`.
Never hard-code a machine path or an Editor version in repository content.

## Silent-failure rule

Unity batch mode exits **0 even when the requested work did not happen**. A bad
import, an empty asset dir, a skipped GLB, or a scene that never saved still
produces a clean-looking exit code. Never trust the process exit code alone —
verify the artifacts you asked for:

- `SceneBuilder.Validate` is the before/after import gate. Run it and read the
  log line `[SceneBuilder] Validate: N PNG, M GLB imports checked`. Absence of
  that line means generation silently produced nothing.
- `Generate` produces `Assets/Game/Generated/Generated.unity` and prefabs.
  Confirm the files exist and are non-empty, and that `EditorBuildSettings`
  points at the live scene.
- A missing `Generated/` or a present `Generated.__backup__/` root means
  generation did not complete — restore and re-run.
- `Shader.Find` returns `null` in `-batchmode`; the code back-falls to
  `Standard`/`Sprites/Default` and warns. A magenta quad means the fallback
  also failed — report a FIX, never trust the proof.
- A GLB may import with no mesh or no material; `Validate` rejects those. A
  static GLB (no clips) is a warning, not an error.
- The proof player exiting 0 means nothing by itself: the verifier checks the
  frame/video inventory, and a missing, blank, or static proof blocks.

**Report every silent failure. Never ignore one, even when the exit code is
0.** A failure you observe but do not report is a defect you shipped.

## Development loopback bridge contract

`engines/Runtime/UnityBridge.cs` is an opt-in TCP command bridge:

- Compiled and started only under `DEVELOPMENT_BUILD || UNITY_EDITOR`; binds
  `IPAddress.Loopback`; defaults off; enables only with `--bridge <1..65535>`.
  A release player has **no listener** — the proof loop proves this with a
  refusal probe (`probe --expect-refused`).
- One connection, one newline-delimited JSON command, one JSON line reply,
  close. Exactly one concurrent client; an extra connection receives
  `{"ok":false,"error":"server busy"}` and closes.
- Request capped at 65,536 bytes; five-second read deadline; strict JSON
  parse (malformed, duplicate-key, or wrong-typed fields → an error reply,
  never silence).
- Commands: `ping` → `{"ok":true,"frame":<int>}`; `state` →
  `{"ok":true,"state":{...}}`; `action` with `"name"` (non-empty string) and
  optional `"hold"` (0..10 s, default 0.1) → `{"ok":true}`. Unknown command →
  `{"ok":false,"error":"unknown cmd ..."}`.
- All game state/actions are processed on the main thread; the bridge resets
  its static state on play-mode and domain reload. A game registers exactly
  one state provider.

Client example:

```bash
printf '{"cmd":"ping"}\n' | nc -w 2 127.0.0.1 65312
```

Connection refused means the player is not running with `--bridge`.

## Generate / Validate and rollback

Scenes and prefabs are written by the Editor-only `SceneBuilder` static
methods — never hand-edit Unity YAML (`*.unity`, `*.prefab`, `*.meta`).

- `SceneBuilder.Generate` — validates imports, builds prefabs and a scene into
  `Assets/Game/Generated.__staging__`, then promotes staging →
  `Assets/Game/Generated` with an owner marker, a last-good backup, and
  rollback on failure, then registers the scene in `EditorBuildSettings`.
- `SceneBuilder.Validate` — a separate Editor call that validates imported PNG
  (alpha channel + dimensions) and GLB (mesh, material, scale, animation
  clips). Missing/failed imports block generation (nonzero exit).
- `BuildDevelopment` / `BuildRelease` are the player-build entry points invoked
  by the bounded build command.

`install-source --refresh` (used after a UNI-200 fix) reads the prior canonical
receipt before staging, verifies managed marker/path hashes and unchanged
user/unmanaged inventory, backs up `Assets/UnitySkills/**` to a **sibling of
the project root** (fully outside the project — a backup inside the project
would be imported by Unity and duplicate the assemblies), atomically promotes,
and runs import/compile before commit. Success atomically replaces the
canonical receipt; failure restores the exact prior tree and receipt. A
defensive guard fails closed (exit 2, no backup placed) if the computed backup
resolves inside or equal to the project path.

The publisher (`publish.sh`) is likewise non-destructive: it compares every
managed path against its prior hash in `.unity-skills-publish.json`, refuses
unrecorded or hash-changed paths before any write, and atomically rewrites the
receipt. Sibling skills and all user files are left unchanged.

## Quirk tolerance ("bugs can be a feature")

Per the steering decision, a non-blocking visual/gameplay quirk may ship when
the player stays usable and the capture/watch-back loop makes it visible. The
exercised run accepted cosmetic quirks (low-detail graphics, dark scene,
slight pixel-stepping on diagonal edges, sparse environment) after a full 1x
watch.

Blocking — route a `FIX` to the owning lane, never ship:

- setup/creation failure;
- destructive or unowned write;
- paid generation without approval (G-COST);
- bridge exposure (non-loopback bind, release start, start without opt-in, or
  unbounded/malformed input);
- import/build failure;
- data loss or failed rollback;
- unusable/blank/static proof;
- failed release interaction or a non-overlapping refusal probe.

## Ownership boundaries

| Lane | Owns |
|------|------|
| UNI-100 | publisher (`publish.sh`), asset skill, engine guide payload |
| UNI-200 | bridge/proof C# and Editor build scripts under `engines/` |
| UNI-300 | `scripts/proof_loop.py` runner + its tests |
| UNI-400 | `README.md`, `setup.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, `docs/PROJECT.md`, `.gitignore` |

A FIX returns to the owning lane, which edits its own files and replays every
downstream dependency. `UNI-400` never edits source owned by another lane.

## Cleanup

After docs acceptance, cleanup runs through the bounded run-owned cleanup
subcommand (`proof_loop.py cleanup --run-root "$RUN_ROOT"`): it rejects `/`,
the source repository, the consumer repository, empty/unmarked paths, and any
path outside the run marker; stops only receipt-recorded children; deletes
only run-owned evidence; and confirms no source residue before removing the
marker.
