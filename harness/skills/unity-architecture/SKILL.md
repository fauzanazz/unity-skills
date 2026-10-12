---
name: unity-architecture
description: "Visible entry point for Unity architecture: maps repository ownership, runs an evidence-gated execution flow, and routes DI/patterns, events/state, runtime/persistence, or high-volume rendering work to hidden internal references."
---

# Unity Architecture

This is the visible entry point for Unity architecture work. It provides repository mapping, general boundaries, routing, and end-to-end verification. Detailed guidance lives in internal reference modules beside this file; read only the module selected by the routing table. Do not load every module by default.

Adapt every recommendation to the repository's existing conventions. Preserve one coherent architecture and its invariants; never introduce a second dependency, event, scene, persistence, or simulation model beside one that already works.

## Core model

A maintainable Unity project commonly separates:

- **Bootstrap/composition root** — creates long-lived systems and controls startup.
- **Services** — orchestrate use cases and cross-domain dependencies.
- **Domain logic** — plain C# rules and authoritative runtime state.
- **Data definitions** — typed IDs, values, enums, DTOs, and save models.
- **State model** — one authoritative runtime owner, with explicit derived, cached, presentation, authored, and persistent projections.
- **ScriptableObjects** — designer-authored content and tuning by default.
- **Events** — explicit requests, committed facts, and presentation reactions.
- **Presentation adapters** — MonoBehaviours for input, UI, animation, audio, VFX, physics, scenes, and prefabs.
- **Persistence/reset** — storage plus coordinated restoration of live state.
- **High-volume simulation/rendering** — optional native jobs and GPU-driven presentation behind an owning service.

Default dependency direction:

```text
Unity presentation -> service/API -> domain logic
                           |
                           +-> persistence
                           +-> committed facts -> UI/audio/VFX
ScriptableObjects --------> service/domain configuration
```

Folder names do not establish architecture. Runtime ownership, call sites, initialization, mutation, and cleanup do.

## Mandatory repository mapping

Before explaining or changing architecture:

1. Find the actual first build scene and bootstrap component.
2. Identify how long-lived systems and resources are created, registered, initialized, cancelled, reset, released, disposed, and destroyed—including partial initialization failure.
3. Locate dependency access: constructors, initialization methods, serialized references, locators, providers, and static globals.
4. Establish event semantics: exact or polymorphic, synchronous or queued, thread requirements, exception behavior, ordering, and cleanup.
5. Map bootstrap, persistent, gameplay/menu, and additive scene ownership.
6. Inspect one representative domain from input to authoritative mutation and UI/audio/VFX feedback.
7. Inspect save/load, migrations, default/corrupted data, and runtime reset behavior.
8. When scale is relevant, inspect a representative player-build profile, entity counts, allocations, draw grouping, render pipeline, and target-platform support.

Use call sites and lifecycle methods, not folder-name inference. Run symbol references before changing exported contracts.

## Internal routing table

These reference files are intentionally not standalone visible skills. Access them only through this entry point.

| Work detected | Read this internal reference |
|---|---|
| DI, serialized references, Service Locator, interfaces, inheritance, factories, generics, ScriptableObjects, runtime-state classification, refactoring, cohesion, or modular AI | `skill://unity-architecture/patterns-and-dependencies.md` |
| Direct calls, C# events, UnityEvents, event bus, request/fact semantics, state authority, update scheduling, error flow, observability, subscription cleanup, or UI/audio/VFX reactions | `skill://unity-architecture/events-and-state-flow.md` |
| Bootstrap, composition root, initialization rollback, async/cancellation, resource ownership, service lifecycle, additive scenes, serialization, persistence migration, save/load, observability, or coordinated reset | `skill://unity-architecture/runtime-lifecycle-persistence.md` |
| Measured high entity counts, Burst, jobs, NativeContainers, simulation LOD, culling, instancing, indirect rendering, BatchRendererGroup, or OBB picking | `skill://unity-architecture/high-volume-simulation-rendering.md` |

### Routing rules

1. Complete the mandatory repository mapping first.
2. Select the smallest set of references covering the actual change.
3. Read one reference for a focused question; read multiple only when the user flow genuinely crosses their boundaries.
4. Apply cross-module contracts explicitly. Example: a scene transition that saves state and publishes completion needs runtime lifecycle plus events/state flow.
5. Return here for the end-to-end review and verification.

Do not expose or register internal references as separate skills. Do not duplicate their detailed guidance back into this entry file.

## Execution protocol

Run this protocol for every Unity architecture request. Scale the depth to the request; do not turn a local question into a repository-wide audit.

```text
Classify request
-> select depth
-> map the real flow
-> establish evidence
-> route internal references
-> decide ownership and communication
-> explain, review, debug, or implement
-> verify the observable flow
-> report evidence and remaining risk
```

### 1. Classify the request

Choose one primary mode:

| Mode | Required outcome |
|---|---|
| Explain | Repository-adapted explanation and decision guidance; no speculative implementation |
| Review | Evidence-backed findings ranked by impact, with the smallest corrective direction |
| Debug | Reproduce, locate the broken ownership/lifecycle/flow, fix the source, repeat the reproduction |
| Change | Implement the requested behavior within the existing architecture and migrate affected callers |
| Audit | Produce a repository architecture map, systemic risks, and prioritized corrections |
| Performance | Measure first, change the smallest proven bottleneck, and compare before/after |

If a request spans modes, keep one primary mode and use the others only where required. A feature change may include focused review; it does not imply a full audit.

### 2. Select analysis depth

| Depth | Use when | Minimum mapping |
|---|---|---|
| Quick | Concept question or obvious local change | Owner, caller, dependency, lifetime, communication path |
| Focused | Feature, bug, or one subsystem | Complete input-to-result flow, state owner, callers/subscribers, scene/save/reset impact |
| Full | Explicit architecture audit or cross-system redesign | Composition root, service graph, state ownership, event catalog, scene graph, persistence/reset, resource lifetime, performance boundaries |

Default to Quick or Focused. Use Full only when the request or discovered systemic risk requires it.

### 3. Map the real flow

Before choosing a pattern or editing code, establish:

```text
Entry/caller
-> dependency access
-> owning service/domain
-> authoritative state mutation
-> result or committed fact
-> presentation reactions
-> persistence/reset if applicable
-> cleanup at lifetime end
```

For each affected object or resource, answer:

- Who creates it?
- Who owns it?
- Who may mutate it?
- How is it accessed?
- How long does it live?
- How is failure observed?
- How is it reset, cancelled, released, and destroyed?

Do not proceed with a structural recommendation while the authoritative owner is unknown. Continue discovery or mark the missing fact explicitly.

### 4. Establish evidence

Classify architecture claims:

- **Confirmed** — observed in a scene, asset, call site, lifecycle method, runtime trace, profiler capture, or executed flow.
- **Inference** — likely interpretation supported by evidence but not directly observed.
- **Risk** — a concrete failure path created by the confirmed or inferred design.
- **Unknown** — required information not yet reachable; never present it as fact.

Architecture findings should name the relevant file, symbol, scene, asset, call path, or runtime observation. Folder names and pattern-shaped class names are not evidence of runtime behavior.

### 5. Route internal references

Use the internal routing table above after mapping. Read the smallest set that covers the flow. When multiple modules apply, process them in dependency order:

```text
ownership and construction
-> runtime/scene lifetime
-> authoritative state transition
-> communication and presentation
-> persistence/reset
-> optional measured high-volume implementation
```

Cross-module contracts must remain explicit. Examples:

```text
Scene transition:
load -> initialize -> set active -> publish SceneChanged

Reset:
block overlap -> cancel pending work -> clear storage
-> reset live owners -> restore defaults -> publish ResetCompleted

High-volume simulation:
job computes -> owner commits -> stable entity ID
-> main-thread presentation -> meaningful fact event
```

### 6. Decide the architecture

Every decision must identify:

```text
Owner
Authoritative state
Dependency direction
Communication mechanism
Lifetime and cleanup
Failure behavior
Verification path
```

Choose the narrowest mechanism that satisfies the flow. A named pattern is not a decision by itself; explain the concrete variation, policy, or boundary it protects.

### 7. Execute the selected mode

#### Explain

- Ground the explanation in mapped repository behavior when a repository exists.
- Compare only materially relevant options.
- Recommend the simplest option that preserves ownership and lifetime invariants.

#### Review

```text
trace -> identify violation -> prove impact -> rank risk
-> recommend the smallest source-level correction
```

Do not report style preferences as architecture defects.

#### Debug

```text
reproduce -> trace broken flow -> locate source
-> fix once at the owning boundary -> repeat reproduction
```

Do not patch each symptom caller when a shared owner is wrong.

#### Change

```text
trace callers/subscribers -> establish contract
-> edit owning boundary -> migrate affected paths
-> remove obsolete route -> exercise real flow
```

Do not leave parallel old/new architectures, aliases, or speculative extension points.

#### Audit

Map the whole runtime before ranking findings. Separate confirmed defects, inferred risks, and intentional tradeoffs. Rank by player-visible failure, data loss, lifecycle leak, hidden ordering, and change amplification—not by pattern purity.

#### Performance

```text
representative player-build profile -> identify bottleneck
-> apply first sufficient optimization rung -> measure again
```

Do not enter the high-volume reference without measured scale and a repeatable performance scenario.

### 8. Verify the observable flow

Verification must match the mode and changed contract:

- Explanation: confirm repository facts and API semantics used by the recommendation.
- Review: trace the claimed failure path and affected ownership/lifecycle.
- Debug: reproduce before, repeat after, and confirm the original failure no longer occurs.
- Change: run from the real entry point through authoritative mutation and visible result.
- Audit: triangulate maps from composition, call sites, scenes/assets, and representative runtime flows.
- Performance: compare equivalent player builds and scenarios before/after; verify correctness as well as timing.

Apply only relevant lifecycle checks: scene reload, save/load, reset, cancellation, cleanup, or target-platform behavior. Compilation alone is not end-to-end verification.

### 9. Report the result

For Explain, Review, Debug, Change, and Performance modes, use this compact evidence contract:

```text
Problem
Decision
Evidence
Resulting flow
Verification
Remaining risk or unknowns
```

For Full Audit mode, use:

```text
Entry and composition root
Runtime ownership table
Dependency map
Authoritative state map
Event/request/fact catalog
Scene and lifetime map
Persistence/reset map
Confirmed findings
Inferences and unknowns
Risks ranked by impact
Smallest recommended corrections
Verification performed
```

Omit empty sections. Do not fabricate completeness when a map dimension is outside the request.

## Execution gates

These gates are mandatory:

- **Ownership gate** — no structural recommendation before the authoritative owner is identified.
- **Dependency gate** — no DI, locator, factory, or event choice before result and lifetime requirements are known.
- **Event gate** — no event change before publisher, owner, subscribers, delivery semantics, and cleanup are mapped.
- **Lifecycle gate** — no persistent object or resource without an owner, failure path, reset/cancellation behavior, and cleanup.
- **Persistence gate** — no persistent-state change without checking save, load, migration/default behavior, and reset.
- **Performance gate** — no DOD, Burst, job, or GPU-driven rewrite without representative profiling evidence.
- **Completion gate** — no “done” based only on compilation or a narrowed check; exercise the observable contract.

## General decision rules

Use the narrowest communication and ownership mechanism that matches the use case:

1. **Serialized reference** — known scene/prefab collaborator.
2. **Direct method call** — immediate result, validation, or ordered transaction.
3. **C# instance event** — narrow one-to-many relationship with a known source.
4. **UnityEvent** — Inspector-authored presentation wiring.
5. **Event bus** — decoupled cross-system request or committed fact.
6. **Service locator** — established application-level infrastructure only.

Patterns are vocabulary, not mandatory layers. Start with direct references, direct calls, plain classes, existing pools, and native Unity/platform features. Add interfaces, factories, generic abstractions, event channels, or data-oriented infrastructure only for real variation, policy, scale, lifecycle ownership, or dependency direction.

## Ownership invariants

- One system owns each authoritative state mutation; derived, cached, presentation, authored, and persistent representations never become competing writers.
- UI, audio, VFX, and animation adapt state; they do not complete domain transactions.
- Publish facts only after successful authoritative mutation.
- Every subscription, registration, async operation, loaded asset/handle, runtime-created resource, native container, graphics buffer, and persistent object has a matching cleanup owner.
- Mutable player progress belongs to runtime domain state and save models, not shared ScriptableObject assets.
- Scene navigation and gameplay state are separate concerns.
- Cross-service startup dependencies are explicit and initialized deterministically; partial failure cancels and rolls back initialized work in reverse ownership order.
- Reset updates storage and live memory.
- GameObject and native simulation state never mutate as competing authorities.

## Adding or changing a feature

1. Identify the owning domain and authoritative state.
2. Trace the current input-to-result flow and every caller/subscriber.
3. Read only the routed internal references needed by that flow.
4. Determine whether the caller needs an immediate result, a decoupled request, or a broadcast fact.
5. Check construction, scene, initialization, save, reset, and cleanup lifetimes.
6. Put deterministic rules in plain C# unless measured scale justifies native jobs.
7. Keep authored tuning in ScriptableObjects and mutable progress in runtime/save models.
8. Implement the smallest change that preserves the existing architecture.
9. Exercise the real flow from bootstrap through committed state and presentation feedback.

Typical transaction:

```text
Input/UI request
-> owning service validates
-> direct dependency returns required result
-> authoritative state mutates
-> save state becomes consistent
-> committed fact publishes
-> UI/audio/VFX react
```

## Architecture observability

Important flows must be diagnosable without depending on a telemetry framework. Prefer stable service/entity/operation identities and structured phase evidence for startup, scene transitions, save/load, reset, and failure rollback. Diagnostics observe the authoritative flow; they never become required subscribers that complete it.

Capture only useful lifecycle facts and failure context. Do not log secrets, complete save payloads, or per-frame noise. Route detailed event-flow observability to `events-and-state-flow.md` and runtime/resource observability to `runtime-lifecycle-persistence.md`.

## Umbrella review

### Structure and ownership

- Is there one composition root and one coherent dependency model?
- Does each service own a clear use-case boundary?
- Is authoritative state unambiguous?
- Are scene-local relationships kept local?
- Are abstractions carrying real responsibility rather than naming patterns?

### Communication

- Are direct results returned through direct calls?
- Is every message clearly a request or committed fact?
- Does every subscription have matching cleanup?
- Is hidden event ordering avoided?
- Can presentation bypass domain invariants?

### Lifecycle and data

- Are startup, partial failure rollback, async cancellation, scene transition, reset, and teardown deterministic?
- Does every changed state round-trip through save/load where required?
- Does reset clear both storage and live state?
- Are ScriptableObject mutations intentional and isolated?
- Are serialized scenes, prefabs, assets, Inspector listeners, static state, and player-backend constraints included in the evidence?
- Does every loaded or runtime-created resource have acquisition, readiness, failure cleanup, and release ownership?
- Are native and GPU resources released on every ownership exit?

### Scale

- Does a player-build profile prove the bottleneck?
- Is the simplest built-in batching, pooling, culling, or update-frequency solution sufficient?
- Are jobs and GPU-driven rendering isolated behind existing service/domain ownership?

## Verification

Verify the complete observable flow rather than compilation alone:

1. Start from the real bootstrap scene.
2. Confirm registration and dependency-sensitive initialization.
3. Exercise the changed user action, including its failure path.
4. Observe authoritative state mutation before presentation reactions.
5. Confirm expected direct results, requests/facts, and subscribers.
6. Change or reload scenes and check cleanup/recreation.
7. Save, reload, and verify state restoration when relevant.
8. Reset and verify storage plus memory when relevant.
9. Cancel or interrupt an in-flight operation when async/resource lifetime changed; verify rollback and release.
10. For performance work, compare representative player builds before and after on the target platform.

## Common architecture failures

- Hidden dependency on `Awake()` order.
- Core use-case dependencies hidden in global lookup.
- One interface, factory, event, or service per trivial class or operation.
- UI or event subscribers completing authoritative transactions.
- Static subscriptions or locators retaining destroyed objects.
- Scene events named contrary to their actual timing.
- Fire-and-forget initialization, persistence, or loading racing transitions, reset, destruction, or exit.
- Registration being treated as readiness, leaving a partially initialized application running after failure.
- Scene unload occurring while uncancelled tasks retain or mutate destroyed scene objects.
- Loaded handles, runtime-created materials/meshes/textures, operations, or subscriptions lacking one release owner.
- UI, save data, cached projections, or ScriptableObjects becoming competing authorities for runtime state.
- Serialized prefab/scene/Inspector wiring or static state being missed because discovery searched only C# references.
- Reset deleting storage without clearing runtime state.
- Mutable ScriptableObject state leaking across sessions or tests.
- Rewriting low-count gameplay as DOD without a measured bottleneck.
- Native containers or GPU buffers leaking across reset, unload, failure, or destruction.
