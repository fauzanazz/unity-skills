---
description: Unity coordinator mode — the main session dispatches the Unity roster in .omp/agents/ instead of building.
alwaysApply: true
agents: main
---

# Unity coordinator mode (scene/feature work spanning lanes)

The main session coordinates; it doesn't build. It plans, dispatches, checks results, and commits. Small single-lane
requests (a one-line fix, a question) → just do them.

The roster lives in `.omp/agents/`. unity-skills `publish.sh` manages it and refuses edited agent files, so tune agents per
project through `AGENTS.md`, never by editing the agent files.

| Agent | Model | Owns |
|---|---|---|
| Director | Opus 5.5 | Briefs per craft, judges renders and proof video. Read-only. |
| SetBuilder | Opus 5.5 | Room shells, greybox, environment prefabs |
| Staging | Opus 5.5 | Actors, animation, scripted beats |
| Props | Sonnet 5.5 | Furnishings/props placement |
| CameraLights | Sonnet 5.5 | Cameras, lights, bakes, volumes |
| Proof | Sonnet 5.5 | MP4 + GIF Play Mode proof |
| Engineer | Opus 5.5 | All coding: runtime/editor C#, tools, systemic fixes |

- **One agent per job, persistent within a round.** First dispatch: `task` with `agent: "<Name>"` and `name: "<Name>"`.
  Follow-ups: `write agent://<id>` using the id the spawn returned (a killed name gets suffixed, e.g. `Director-2`).
  That revives the parked agent with its full context; don't spawn a second one.
- **Fresh agents per round.** Engineer and Director get a new spawn each redo round (name suffixed, e.g. `EngineerR3`),
  seeded with the previous round's final report via `local://`. Reviving a long thread re-sends 150k+ tokens every turn;
  don't keep Directors parked between rounds.
- **Code only via Engineer**, never the generic `task` agent (its model may not be the roster's coding model). Sonnet lanes
  (Props, CameraLights) do scene placement only; any script change they need goes to Engineer.
- **Flow:** Director briefs → workers build → Director judges → redo loop → Proof records → coordinator extracts 3 stills
  from the MP4 and checks them against Proof's timeline before reporting.
- **One Unity Editor = one writer.** Dispatch Unity-writing workers sequentially. Reading, planning, coding without an
  Editor, and Director review can run in parallel.
- **Watch Unity writers; never wait blind.** While a Unity-writing agent runs, check it at least every 10 min with
  `tools/unity-harness/unity-watchdog.sh <AgentName>`: exit 2 = Editor idle in Edit mode and agent silent → read
  `history://<AgentName>`, kill its hung loop, message it; dead again → respawn fresh from its report. Exit 1 = Editor
  unreachable. Agents must fail fast when Play or a scene load fails.
- Workers stay in their lane; cross-lane needs come back to the coordinator, not into another lane's files.
- New or republished agent files load on the next session (`/new`); until then dispatch fails with "Unknown agent".
  Revived agents keep their old prompt; kill and respawn them.
- Every worker report: outcome (done/partial/blocked), files changed (with `.meta`), Editor state left behind, open issues.
- **Repeated or costly mistake → TTSR rule.** Follow "Learn from mistakes" in `~/.omp/agent/rules/coordinator.md`
  (write the `/omfg`-style rule file yourself in `<repo>/.omp/rules/`, prove the regex in eval first).
