---
name: unity-csharp-tool-selection
description: "Right-tool-for-the-job tradeoffs in Unity C#: when LINQ is acceptable (Editor-time) vs avoided (runtime hot paths), and a decision framework for Coroutines vs async/UniTask, including cancellation-token discipline. Use when writing or reviewing Unity gameplay/tooling code that touches LINQ, Coroutines, async/await, or UniTask, in any Unity project."
---

## Core principle: no single default tool

Game code has genuinely different constraints per context (per-frame runtime vs Editor tooling; fire-and-forget vs awaited result). Don't prescribe one mechanism everywhere — pick per scenario, and be able to say why.

## LINQ

- Avoid in runtime hot paths (`Update`, per-frame loops, anything called per-entity at scale) — allocations and iterator/closure overhead cause GC pressure even with C# 8+ improvements.
- Fine, and often preferable for readability, in Editor-time code: editor windows, asset validators, import pipelines, build scripts, one-shot tooling. That code doesn't run every frame and correctness/readability matters more than allocation count.
- When in doubt in runtime code: measure first (profiler), don't assume LINQ is the bottleneck or assume it isn't.

## Coroutines vs async/UniTask

No universal winner — coroutines have gotten cheaper in modern Unity and remain a practical default for fire-and-forget; async/UniTask solves problems coroutines structurally can't (return values, exceptions, off-main-thread work). Decision framework:

| Situation | Prefer |
|---|---|
| You need a return result from the operation | Async (Task/UniTask) |
| Fire-and-forget, no result needed | Coroutine |
| Continuation of an existing Coroutine | Stay Coroutine |
| Continuation of an existing async method | Stay async |
| Needs ThreadPool or off-main-thread work | Async |

Caveats:
- Switching Coroutines → async doesn't automatically improve performance. If the result has to marshal back to the main thread, context-switch overhead can cancel out any gain — don't convert without a measured reason.
- Don't trade one set of problems for another: a coroutine-based system replaced by async/UniTask that *doesn't* implement cancellation tokens correctly is a regression, not an upgrade.

## Cancellation tokens are not optional

The most common failure mode with async/UniTask in Unity is skipping or half-implementing `CancellationToken`. Every async operation should:
- accept or create a `CancellationToken` scoped to its owner's lifetime (the GameObject/service/scene that started it);
- actually check/honor it — both via the awaited call and, after any `await`, by revalidating before touching Unity-object state (a destroyed Unity object can pass a stale reference check via fake-null semantics);
- get cancelled explicitly on owner destroy/disable/scene-unload/reset — don't rely on scene unload to implicitly cancel arbitrary tasks, it doesn't.

This is the same lifecycle discipline covered in depth by Unity architecture practice for async ownership, initialization rollback, and resource cleanup (owner-scoped cancellation, no fire-and-forget for transitions/persistence/loading, revalidate after `await`). When the work being reviewed also touches bootstrap, scene transitions, initialization, or persistence — not just an isolated async utility — cross-check against that broader lifecycle/ownership guidance rather than treating cancellation-token hygiene as the whole story.

## Quick review checklist

1. Is LINQ used in a per-frame/runtime hot path? Flag for a profiled measurement or a manual loop.
2. Does every `async`/UniTask method that isn't a true fire-and-forget event entry point accept and honor a `CancellationToken`?
3. Is the async/Coroutine choice justified by the table above, or just "async because it's newer"?
4. After an `await`, is Unity-object/scene state revalidated before use?
5. Is cancellation wired to the actual owner lifetime (destroy/disable/unload), not left to run to completion regardless?
