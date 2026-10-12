# Runtime Lifecycle and Persistence

Back to the entry point: `skill://unity-architecture`.

This is an internal reference module. Read it only when the Unity Architecture routing table selects bootstrap, initialization, async/resource lifetime, scene, serialization, persistence, migration, observability, or reset work.

## Scope

Bootstrap and composition roots, transactional initialization and rollback, async cancellation, resource ownership, additive scene ownership, Unity serialization boundaries, save/load, migrations, observability, and coordinated reset.

## Discovery

Find the actual first build scene, bootstrap component, persistent objects/scenes, service registration and readiness code, async operation owners, acquired resources, scene transition coordinator, serialized scenes/prefabs/assets, save backend, domain save models, migration steps, and reset entry points. Confirm behavior from lifecycle methods, assets, and call sites rather than folder names.

## Bootstrap and composition root

A bootstrap should be the single place that wires application-level dependencies.

Typical startup sequence:

1. Unity loads a small bootstrap scene.
2. Bootstrap object becomes persistent if required.
3. Long-lived services are instantiated.
4. Instances register or are injected.
5. Persistent scenes are loaded.
6. Services perform dependency-sensitive initialization.
7. Initial gameplay/menu scene loads.
8. Temporary bootstrap-only objects are removed.

Keep `Awake()` narrow. It is suitable for:

- self-registration;
- local field initialization;
- invariants that do not depend on another object's `Awake()` order.

Use a separate initialization phase for:

- loading configuration;
- loading save data;
- resolving dependencies;
- building registries;
- subscribing to application events;
- operations that must be awaited.

Do not rely on incidental prefab enumeration or Unity `Awake()` ordering for cross-service dependencies. Use explicit execution order only as a narrow registration guarantee, not as the entire dependency model.

## Service lifecycle

A service lifecycle should make ownership and cleanup obvious:

```text
Construct/Instantiate
    -> Register or inject dependencies
    -> Initialize
    -> Run
    -> Unsubscribe/Dispose
    -> Destroy
```

If initialization priorities exist, document their semantics and initialize them deterministically. Services sharing one priority must not silently depend on each other's completed initialization.

Prefer serial initialization when dependencies exist. Parallelize only services proven independent, and surface initialization failure instead of allowing a partially started application.

Every subscription made by a destroyable object must have a matching unsubscription. Static event sources are especially dangerous because they can keep destroyed Unity objects alive through delegates.

## Initialization transaction and rollback

Registration does not mean readiness. Distinguish at least these semantic phases even if the project does not model them as an enum:

```text
Constructed
-> Registered
-> Initializing
-> Running
-> Stopping
-> Disposed

Any phase may instead enter Failed
```

Treat application startup or feature loading as a transaction:

```text
discover/construct
-> register or inject
-> initialize dependencies
-> initialize dependents
-> commit running state
```

If initialization fails:

```text
stop startup
-> cancel outstanding initialization
-> dispose successfully initialized dependents in reverse order
-> unregister partial registrations
-> release loaded scenes/assets/resources
-> surface the failure
```

Do not let callers retrieve or run a service merely because it has been registered. Parallelize initialization only for services proven independent, and retain enough ownership information to clean up each successful branch if another branch fails.

## Async and cancellation lifecycle

Coroutine, `Task`, and job completion follow different lifetime rules. None should outlive its owner accidentally.

For every asynchronous operation identify:

- the owner that starts it;
- the owner of cancellation;
- whether duplicate or overlapping operations are allowed;
- which thread/context resumes the continuation;
- how success, cancellation, and failure are observed;
- what state may still be committed after cancellation;
- cleanup when the scene unloads, reset begins, or the owner is destroyed.

Preferred lifecycle:

```text
Initialize owner
-> create/receive cancellation scope
-> start observable operation
-> owner stops, resets, or unloads
-> request cancellation
-> await or otherwise observe completion
-> release operation resources
-> destroy owner
```

Scene unload does not automatically cancel arbitrary tasks. After an `await`, revalidate cancellation and Unity object lifetime before touching scene-owned objects. Unity destroyed-object fake-null behavior is not a substitute for cancellation.

Avoid fire-and-forget operations for scene transitions, initialization, persistence, reset, or resource loading. `async void` is acceptable only at a true Unity/event entry point that catches and routes failures into an observable task-owning flow.

Block or serialize overlapping transitions, saves, loads, and resets when their mutations conflict. Cancellation is a distinct outcome, not an error to log as failure.

## Resource ownership

Map nontrivial resources independently from the object that merely references them:

| Resource | Typical owner | Required release path |
|---|---|---|
| Scene/prefab instance | Scene or feature controller | Unload, pool return, or destroy |
| Pooled object | Pool | Return, then pool disposal |
| Loaded asset/handle | Loader, service, or pool that acquired it | Matching release/unload |
| Runtime material clone | Component/subsystem that creates the clone | Destroy/release |
| Runtime mesh, texture, or render target | Creating presentation subsystem | Destroy/release |
| Native container or graphics buffer | Simulation/rendering subsystem | Complete work, then dispose/release |
| Coroutine/task/cancellation source | Operation owner | Stop/cancel and observe completion |
| Event subscription or locator registration | Subscriber/registrant owner | Unsubscribe/unregister |

For each resource answer:

```text
Who acquires it?
Who owns it?
May it be shared?
What proves it is ready?
When is it released?
What cleans it up on partial initialization failure?
What happens on reset, scene unload, and domain reload?
```

Do not release a shared resource from an arbitrary consumer, retain scene-owned references in persistent services without an explicit recreation contract, or access APIs that implicitly clone resources without owning the clone.

## Scene architecture

Distinguish:

- bootstrap scene;
- persistent infrastructure scenes;
- active gameplay/menu scene;
- additive support scenes;
- scene groups or feature slices.

A scene transition coordinator should define:

1. transition overlay behavior;
2. which scenes survive;
3. unload ordering;
4. load ordering;
5. active-scene selection;
6. post-load initialization;
7. cancellation/error behavior;
8. duplicate-load protection.

For additive scene groups, a typical flow is:

```text
Show transition
-> determine target group
-> unload unused non-persistent scenes
-> load primary scene
-> load additional scenes
-> set active scene
-> announce completed scene change
-> hide transition
```

Name events according to timing. An event fired after loading should be `SceneChanged` or `SceneLoaded`, not `SceneChanging`.

Do not use `buildIndex == 0` as the sole persistence contract unless the project intentionally fixes bootstrap ownership to that index. Explicit persistent-scene registration is safer.

## Unity serialization and Editor/runtime boundary

Architecture discovery must inspect serialized assets as well as C# references:

```text
Scenes
Prefabs and prefab overrides
ScriptableObject assets
Inspector-wired events
Build settings
Serialized save/configuration data
```

Verify:

- required serialized references and behavior when they are missing;
- field/type rename compatibility and existing serialized data;
- Inspector event targets after method or component changes;
- prefab overrides that replace intended defaults;
- runtime mutation of authored assets;
- static fields when domain reload is disabled;
- Editor-only APIs and assemblies excluded from player builds;
- polymorphic/interface serialization support of the serializer actually in use;
- generic/AOT code paths on relevant player backends;
- reset behavior across play sessions and tests.

Do not assume entering Play Mode reconstructs all static or asset state. Do not infer an Inspector connection from code references alone. Prefer explicit stable IDs for persistence and content links rather than display names, indexes, instance IDs, or object names.

## Persistence

Each domain should own the shape and migration of its persistent state. A save coordinator may handle storage, encryption/obfuscation, backups, and platform differences.

Verify:

- file path or platform key;
- default-data behavior;
- corrupted-data behavior;
- backup recovery;
- schema/version migration;
- atomicity;
- concurrent save behavior;
- application-exit flushing;
- WebGL/IL2CPP serialization constraints.

Unity `JsonUtility` does not serialize dictionaries or polymorphic graphs naturally. Use explicit serializable lists/records or a permitted serializer already adopted by the project.

An API returning `Task` is not automatically non-blocking. `File.ReadAllText` and `File.WriteAllText` still block even when wrapped in an async method ending with `Task.CompletedTask`.

Avoid fire-and-forget `async void` persistence except true Unity event entry points. Prefer returning `Task` so callers can await completion and tests can observe failures.

Client-side encryption keys embedded in a game binary provide obfuscation, not security against a user controlling the client.

### Versioned migration procedure

Keep serialization models separate from mutable runtime services. Use a versioned envelope or equivalent explicit version marker:

```text
read bytes/value
-> validate envelope and version
-> recover backup or create defaults when policy allows
-> migrate one version step at a time
-> validate migrated model
-> construct authoritative runtime state
-> atomically persist the current version when appropriate
```

Rules:

- each migration step accepts one known prior version and produces the next;
- never use display names, list positions, or transient instance IDs as persistent identity;
- reject or safely preserve unknown newer versions instead of interpreting them as older data;
- validate before replacing the last known-good backup;
- keep migration distinct from reset and default creation;
- test representative old versions, corrupted input, interrupted writes, and the current round trip;
- keep native container packing and scene object layout out of the save contract.

Migration ownership belongs to the domain that understands the data meaning; storage coordination may sequence, back up, and atomically commit the migrated records.

## Reset lifecycle

Resetting save files is insufficient if services retain in-memory state.

A coordinated reset should:

1. identify the reset category;
2. request confirmation when appropriate;
3. block overlapping reset operations;
4. clear matching persistent data;
5. reset matching runtime services in deterministic order;
6. restore defaults;
7. announce success or failure;
8. refresh or reload presentation as required.

Useful categories include gameplay progress, settings, profile, and all/factory reset. Preserve settings during New Game unless the product contract says otherwise.

Define a reset interface only for systems with actual mutable runtime state. Include priority only when reset dependencies exist.

## Runtime observability

Make startup, transitions, persistence, and reset diagnosable without coupling them to a telemetry framework.

Useful development evidence includes:

- startup phase and service identity;
- operation/correlation ID for scene, save, load, and reset flows;
- transition source, target, cancellation, and completion;
- save model version and migration path without sensitive payloads;
- initialization owner and reverse-cleanup actions on failure;
- resource acquisition/release counts for leak-prone systems;
- invariant assertions for impossible running states.

Prefer structured, phase-oriented messages over scattered `Debug.Log` calls. Never log secrets or entire save payloads. Avoid per-frame logs. Diagnostics observe the authoritative flow; they must not become required subscribers that complete it.

## Focused review

- Is there one composition root and an explicit startup sequence?
- Are cross-service dependencies initialized deterministically?
- Can startup fail visibly without leaving a partially running application?
- Are persistent and replaceable scenes owned explicitly?
- Are duplicate loads, transition errors, and active-scene selection handled?
- Does each domain own its save shape and migration?
- Can important saves be awaited and flushed before exit or transition?
- Does reset clear persistent and in-memory state in deterministic order?
- Are subscriptions, registrations, native resources, and scene-owned objects cleaned up with their owner?
- Does partial initialization cancel outstanding work and roll back successful branches in reverse ownership order?
- Does every async operation define overlap, cancellation, completion observation, and owner-destruction behavior?
- Does every acquired or runtime-created resource have one readiness, failure-cleanup, and release owner?
- Are serialized scenes, prefabs, assets, Inspector listeners, static/domain-reload behavior, and player-backend constraints inspected where relevant?
- Are save versions migrated stepwise and validated before replacing the last known-good data?
- Do diagnostics identify phases, owners, correlation IDs, and cleanup without exposing sensitive payloads or creating required side effects?

## Verification

Start from the real bootstrap scene. Exercise successful startup and an initialization failure with rollback; start then cancel an in-flight operation during unload/reset; verify acquired resources release exactly once. Exercise the target scene transition, service recreation, serialized wiring, save round-trip, representative migration/corruption/default handling, and reset. Verify both storage and live state, then return to the menu or next scene and check cleanup and diagnostic evidence.
