# Events and State Flow

Back to the entry point: `skill://unity-architecture`.

This is an internal reference module. Read it only when the Unity Architecture routing table selects communication or state-flow work.

## Scope

Direct calls, C# events, UnityEvents, event buses, request/fact semantics, state authority, gameplay transitions, update scheduling, error ownership, observability, subscriptions, and UI/audio/VFX reactions.

## Discovery

Trace one real action from input to authoritative mutation and every subscriber reaction. Establish whether delivery is synchronous or queued, exact-type or polymorphic, main-thread-bound or thread-safe, ordered or unordered, and how subscriptions are cleaned up across disable, destruction, scene unload, and domain reload.

## Event bus semantics

Before using or modifying an event bus, establish:

- exact-type or polymorphic dispatch;
- synchronous or queued delivery;
- main-thread requirements;
- exception behavior;
- ordering guarantees;
- replay or no replay;
- duplicate-subscription behavior;
- cleanup behavior across scene changes and domain reloads.

### Request events

A request asks one owning system to attempt an operation:

```text
RequestPurchase
RequestStartBrew
RequestChangeState
RequestReset
```

Request events should normally have one authoritative handler. If the caller requires a return value immediately, prefer a direct API instead of manufacturing a request/result event round trip.

### Fact/result events

A fact reports something that already happened:

```text
PurchaseCompleted
IngredientAdded
BrewStarted
GameStateChanged
ResetCompleted
```

Facts can be consumed independently by UI, audio, VFX, achievements, tutorials, and telemetry.

Publish facts only after the owning state mutation succeeds. The event should describe the committed result, not invite subscribers to complete the core transaction.

### Synchronous buses

For a synchronous bus:

- handlers run on the publisher's thread;
- slow handlers block the publisher;
- nested publication is possible;
- unhandled subscriber exceptions may abort delivery;
- event ordering must not become hidden business logic.

Avoid high-cost handlers on per-frame progress events. If isolation is required, catch and report exceptions per subscriber or move to an explicit queued dispatcher—but do not change semantics casually.

### Subscription lifecycle

Follow a consistent pair:

```csharp
private void OnEnable()
{
    bus.Subscribe<SomeEvent>(Handle);
}

private void OnDisable()
{
    bus.Unsubscribe<SomeEvent>(Handle);
}
```

or service lifecycle equivalents using `Initialize()` and `OnDestroy()`/`Dispose()`.

Choose one pair according to object lifetime. Do not subscribe in `Start()` and unsubscribe in an unrelated lifecycle method without a reason.

## Three communication paths

Use these deliberately:

1. **Direct method call** — immediate result and explicit dependency.
2. **Event bus** — decoupled command or broadcast fact.
3. **C# instance event** — narrow relationship to a known source instance.

Examples:

- Inventory asks economy to spend: direct call.
- Successful purchase notifies money UI and SFX: fact event.
- Scene coordinator exposes scene-changed state to a few known infrastructure subscribers: instance event.

Do not make UI or audio handlers responsible for completing domain transactions.

## Game state versus scene state

Scene navigation and gameplay state are separate concerns.

Examples:

- Scene flow: MainMenu -> Tutorial -> InGame.
- In-game state: Shop -> Crafting -> Storefront.

Do not reload scenes merely to switch panels or phases that belong to one gameplay session.

For a state transition:

1. validate target state;
2. prevent or define re-entrant transitions;
3. publish a before-change event only if consumers need it;
4. commit state;
5. publish an after-change fact;
6. update presentation from the committed state.

If opening/cutscene presentation must appear before gameplay logic starts, separate visual state from logical state explicitly rather than relying on timing accidents.

## State authority and projections

Events notify consumers about authoritative transitions; they do not create additional authorities.

```text
Authoritative owner commits state
-> fact includes stable identity and committed result
-> projections update
-> UI/audio/VFX react
```

Subscribers may maintain derived or cached projections, but those projections must be rebuildable from authoritative state or committed history. A subscriber must not silently correct, complete, or reject an already-published fact.

When late subscribers require current state, use a query/provider or an explicit replayable state model. Do not assume a non-replaying event bus will reconstruct state for newly loaded scenes.

## UI, input, audio, and VFX

Treat these as adapters around domain behavior.

UI should:

- translate player input into service calls or request events;
- render authoritative state or fact events;
- show validation failures returned by the owning domain;
- avoid owning prices, inventory counts, or progression rules.

Audio and VFX should normally react to committed fact events. Domain services should not know individual sound clips, particle systems, or panel animations.

For frame-frequency events such as progress bars, consider direct polling or a visual provider if publishing every frame creates unnecessary dispatch and allocation. Choose based on measured behavior and existing conventions.

## Runtime scheduling decisions

Choose scheduling from semantics and frequency, not from a preference for centralized or distributed updates:

| Work | Prefer |
|---|---|
| Input and camera-facing presentation every frame | Local presentation update/input callback |
| Physics mutation | Fixed-step path owned by the physics adapter |
| Rare domain transition | Direct call plus committed fact |
| Continuous progress display | Query/provider or batched read |
| Timer for a few scene-owned objects | Coroutine or owner update |
| Large distant AI population | Reduced-frequency or spatially partitioned tick |
| Deterministic simulation | Explicit simulation tick and ordering |
| Homogeneous high-volume numeric work | Jobs only after profiling |

Do not introduce a global tick manager merely to remove a few ordinary `Update()` methods. Central scheduling is justified when it owns real ordering, frequency control, batching, pause semantics, or measurable overhead reduction.

If one frame phase depends on another, make the ordering explicit through ownership or a scheduler contract. Do not hide business ordering in incidental Script Execution Order.

## Error ownership and communication

Route failures according to who can make the recovery decision:

| Failure | Preferred path |
|---|---|
| Expected validation failure | Structured result/value returned to caller |
| Missing required dependency | Fail initialization visibly |
| Infrastructure or save failure | Propagate to the orchestrating owner |
| Optional presentation failure | Report and isolate without changing domain state |
| Cancelled operation | Distinguish from failure |
| Broken invariant/programmer error | Fail loudly with owning context |

An event subscriber cannot roll back an authoritative transaction that was already committed and published. Validate and perform required work before publishing the fact.

Do not turn every failure into `Debug.LogError` and continue with inconsistent state. Do not use exceptions for ordinary validation results. Define whether synchronous event dispatch stops, isolates, or aggregates subscriber failures, then verify that behavior.

## Flow observability

Important cross-system flows should be traceable without logging every frame. Prefer stable operation/entity IDs and phase-oriented records:

```text
Request/operation ID
-> accepted or rejected
-> authoritative mutation
-> persistence result when required
-> committed fact
-> presentation reaction
```

Log or expose event type, publisher/owner, timing phase, and failure context in development diagnostics. Avoid logging entire mutable payloads, secrets, or per-frame progress. Observability must describe the flow without becoming a second event bus or source of state.

## Decision guide

| Need | Prefer |
|---|---|
| Immediate result, validation, or ordered transaction | Direct method call |
| Known source and narrow one-to-many listeners | C# instance event |
| Inspector-authored presentation reaction | UnityEvent |
| One authoritative owner receives decoupled intent | Request event, only if a direct API is not clearer |
| Multiple systems react after committed mutation | Fact event |
| Frame-frequency presentation state | Provider/query or batched read, not per-frame bus messages |

## Focused review

- Is every message clearly a request or a committed fact?
- Does a direct call replace any unnecessary request/result round trip?
- Is the owning domain the only system completing the transaction?
- Does every runtime subscription have matching cleanup?
- Are synchronous exceptions, nested publication, and ordering understood?
- Does presentation render authoritative state rather than mutate it?
- Are Inspector listeners checked in their scenes and prefabs?
- Are derived/cached projections rebuildable without becoming competing authorities?
- Does scheduling match frequency, ordering, pause, and physics semantics without an unnecessary global scheduler?
- Are validation, cancellation, infrastructure failure, subscriber failure, and broken invariants routed to the owner that can act?
- Can an important cross-system flow be traced without per-frame logging or mutable diagnostic state?

## Verification

Exercise success, validation failure, cancellation where applicable, duplicate input, re-entrant transition, disabled subscriber, scene reload, and subscriber failure. Observe authoritative state before checking projections and UI/audio/VFX reactions. Confirm scheduling order where behavior depends on it and verify diagnostic evidence identifies the operation and failure phase without becoming part of the transaction.
