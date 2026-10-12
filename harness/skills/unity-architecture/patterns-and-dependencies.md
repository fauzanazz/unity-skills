# Patterns and Dependencies

Back to the entry point: `skill://unity-architecture`.

This is an internal reference module. Read it only when the Unity Architecture routing table selects pattern/dependency work.

## Scope

Dependency injection, serialized references, service locators, interfaces, abstract classes, factories, generics, ScriptableObjects, runtime-state classification, focused refactoring, loose coupling, cohesion, and modular AI boundaries.

## Discovery

Trace the real caller, owner, construction path, lifecycle, and required result. Identify the concrete variation or duplication the pattern would remove. Start with a direct reference, method call, plain class, existing pool, or platform feature and stop when it satisfies the requirement.

## Pattern selection: what, when, and how

Patterns are vocabulary, not mandatory layers. Start with a direct serialized reference, method call, plain class, or `Instantiate`/pool already used by the project. Introduce a pattern only when it removes a concrete source of variation, lifecycle ambiguity, duplicated behavior, or unwanted dependency direction. Do not assemble DI, locator, factories, interfaces, abstract bases, ScriptableObjects, and an event bus into every feature by default.

### Dependency injection

Dependency injection means the owner supplies a required dependency instead of the consumer searching for it. It does not require a DI container.

Use:

- constructor injection for plain C# domain objects;
- method or initialization injection when construction is owned by Unity;
- serialized references for scene/prefab-local collaborators;
- a composition root to connect application-level systems.

Prefer DI when a dependency is required for the object's use case, ordering matters, or tests need a controlled collaborator. Validate required dependencies during composition/initialization and keep them stable afterward. Do not add an interface solely to claim that a concrete serialized dependency is “injected.”

```text
Composition root
    -> creates/resolves Awareness, Movement, Weapon
    -> injects them into EnemyAI
    -> initializes EnemyAI
```

### Service locator

A service locator lets consumers look up application-owned services. It trades explicit dependencies for convenient global access, so restrict it to genuinely application-wide infrastructure or the repository's established service architecture.

Reasonable candidates may include audio coordination, logging, analytics, platform time, save coordination, or an application event bus. Input is not automatically global: player-specific, replay, AI, local multiplayer, and UI input often require explicit instances.

Rules:

- look up once during initialization, not repeatedly in `Update()`;
- fail loudly for required services;
- define duplicate registration, replacement, unregister, reset, and scene-recreation behavior;
- use a direct dependency when the use case needs an immediate result or explicit ordering;
- never hide a domain's core dependencies behind convenience lookups.

### Interfaces and abstract classes

Use an interface when consumers need a behavioral contract independent of implementation, when multiple real implementations exist, or when it protects a meaningful boundary. Typical narrow Unity contracts include `IDamageable`, `IInteractable`, query providers, and platform adapters.

Do not create `IThing` for every `Thing`. Loose coupling means depending on stable responsibilities, not maximizing interface count. A direct concrete dependency is correct when the concrete behavior is the contract and replacement is not a real requirement.

Use an abstract class only for a true is-a hierarchy with shared invariants, state, or lifecycle implementation. Prefer composition when subclasses would inherit unrelated fields, override most behavior, or combine orthogonal capabilities. Shared code alone is not sufficient reason for inheritance.

```text
Contract varies                    Shared identity and lifecycle
IDamageable                        EnemyBase
    -> Enemy                       -> Zombie
    -> DestructibleProp            -> Spider
```

### Factories and object creation

Use ordinary construction, `Instantiate`, or the project's existing pool until creation itself contains meaningful policy.

Use a factory when it must choose implementations, enforce setup, hide complex construction, or coordinate pooling/addressable loading. Use an abstract factory only when two or more real product families must remain mutually compatible, such as platform-specific services or genuinely interchangeable themed rule sets.

A generic factory or `Create<T>()` is useful only when creation is actually type-driven and the setup contract is identical. It is not automatically appropriate for spawning, repositories, or loaders. Avoid factories that merely wrap `new T()` or `Instantiate(prefab)` without adding policy. For Unity objects, preserve prefab, scene ownership, pooling, and destruction semantics rather than pretending construction is normal C# allocation.

### Generics

Use a generic class or method when one algorithm and its invariants are genuinely identical across types, such as a proven `ObjectPool<T>` or typed ID wrapper. Prefer a non-generic implementation when Unity serialization, Inspector authoring, AOT code generation, or type-specific behavior would make the generic API harder to use.

Generics remove real duplication; they must not create speculative flexibility. Do not introduce a generic repository or state machine merely because the pattern is reusable in theory.

### UnityEvent, C# instance events, and event bus

These are related observer mechanisms with different ownership:

- **UnityEvent** — Inspector-authored wiring for buttons, triggers, Timeline, cutscenes, and designer-controlled presentation reactions.
- **C# instance event** — a narrow one-to-many relationship with a known source and explicit lifetime.
- **Event bus** — cross-system requests or committed facts where publishers should not know subscribers.

Do not use UnityEvent as authoritative domain orchestration merely because it is convenient in the Inspector. Inspector listeners are harder to find through code references, can break after method renames, and must be checked in prefabs/scenes. Runtime listeners still require paired cleanup.

Do not route a direct one-owner request through a global bus when a method call provides the required result clearly. Do not broadcast mutable objects that subscribers are expected to complete. Follow the request/fact and subscription rules in the event-bus section below.

### ScriptableObjects

ScriptableObjects are project assets and are best used for designer-authored definitions and tuning: weapons, items, recipes, enemy parameters, scene groups, audio presets, and catalogs.

They can implement event channels or shared runtime variables, but that is an explicit architecture with costs—not a default extension of “data separated from logic.” If the project adopts mutable ScriptableObject runtime state, define:

- whether each consumer shares or clones the asset state;
- initialization and play-session reset behavior;
- scene and domain-reload lifetime;
- persistence ownership;
- test isolation;
- protection against editing the asset unintentionally in play mode.

Never store mutable player progress in a shared authored asset. Prefer plain runtime state owned by a service/domain and a separate save model.

### Modular and emergent AI

Split AI when awareness, decision/behavior, movement, combat, and presentation have independently meaningful responsibilities or implementations:

```text
Sensors/awareness
    -> decision or utility rules
    -> movement/combat commands
    -> animation/audio presentation
```

“Emergent” behavior comes from interactions between simple rules, environment, memory, priorities, and constraints. It does not mean the AI has no state. Use explicit state when gameplay, debugging, animation, save/load, networking, or deterministic transitions require it. Avoid one interface and one class per trivial rule; split only responsibilities that vary, need independent testing, or run at different frequencies.

### Coupling and cohesion

Aim for the least coupling that preserves a clear, traceable flow—not zero coupling. A dependency that is part of a use case should be visible. Events reduce knowledge of subscribers but increase global flow and ordering ambiguity; factories reduce construction knowledge but add indirection; interfaces isolate variation but add navigation cost.

Keep behavior and the state it owns cohesive. “One responsibility” means one reason to change at the chosen architectural scale, not one method per class. A `PlayerCombat` component may coherently own combo timing, attack validation, and hit execution; splitting each line into a service is lower cohesion, not better architecture.

### Decision guide

| Situation | Prefer | Avoid unless proven |
|---|---|---|
| Required core dependency | DI via constructor, method, or serialized reference | Global lookup |
| Application-wide infrastructure | Existing service locator or injected application service | Locator for scene-local/domain dependencies |
| Known scene/prefab relationship | Serialized reference | Global bus/locator |
| Immediate result or ordered transaction | Direct method call | Request/result event round trip |
| One source, known listeners | C# instance event | Global event bus |
| Inspector-authored presentation reaction | UnityEvent | UnityEvent as domain transaction owner |
| Cross-system committed notification | Fact event on established bus | Subscriber-driven mutation completion |
| Stable behavioral boundary or real alternatives | Interface | One interface per concrete class |
| True is-a hierarchy with shared invariants | Abstract class | Inheritance for code reuse alone |
| Authored shared definition/tuning | ScriptableObject | Mutable player progress in assets |
| Construction contains selection/setup/pooling policy | Factory | Wrapper around `new`/`Instantiate` only |
| Multiple compatible product families exist | Abstract factory | Speculative theme/platform flexibility |
| Same proven algorithm across types | Generic type/method | Generic abstraction before duplication exists |
| Complex AI with separable responsibilities | Modular sensors/decision/actions | Fragmenting every rule into its own subsystem |
| Hundreds/thousands of homogeneous numeric entities | DOD/Burst after profiling | Rewriting low-count bespoke actors |

## Domain module boundaries

A scalable domain module can use:

```text
Domain/
├── Service/
├── Logic/
├── Data/
├── Events/
├── Interface/
├── ScriptableObjects/
└── SaveData/
```

Responsibilities:

- `Service`: application use cases and orchestration.
- `Logic`: deterministic rules and state transitions.
- `Data`: IDs, enums, values, runtime DTOs.
- `Events`: stable cross-system contracts.
- `Interface`: public query/input/visual ports.
- `ScriptableObjects`: authored definitions and tuning.
- `SaveData`: serialized player state.

Folder structure is secondary to dependency direction. Avoid giant services by moving calculations, validation, registries, and state machines into plain C# objects. Do not split trivial logic into abstractions with no independent responsibility.

## Runtime state classification

Classify state before choosing storage, events, or abstractions:

| State kind | Examples | Ownership rule |
|---|---|---|
| Authoritative | Health, inventory, quest progress | Exactly one domain owner mutates it |
| Derived | DPS, total armor, completion percentage | Recompute from authoritative inputs |
| Cached | Path result, lookup table, visible-instance list | May be discarded and rebuilt |
| Presentation | Animation progress, panel visibility | Renders domain state; never decides domain outcome |
| Authored configuration | Item definition, balance tuning, scene group | Read-only at runtime by default |
| Persistent snapshot | Save record | Serialized representation, not a second runtime authority |

For every changed value, record:

```text
State
-> authoritative owner
-> allowed writers
-> readers
-> derived/cached projections
-> save snapshot
-> reset/default source
```

Do not let UI, save records, ScriptableObjects, and runtime services hold independently mutable copies of the same fact. Prefer:

```text
Runtime domain state = authority
UI                   = reader/presentation
Save data            = snapshot
ScriptableObject     = authored defaults/configuration
```

Derived and cached state must name its invalidation or recomputation rule. If two systems can both accept writes, the architecture has not identified a single authority.

## MonoBehaviour boundary

Use `MonoBehaviour` for Unity lifecycle and engine integration:

- input callbacks;
- frame updates;
- transforms and physics;
- coroutines;
- scene/prefab ownership;
- animation/audio/VFX adapters.

Use plain C# for:

- validation;
- pricing;
- inventory rules;
- recipe matching;
- state machines;
- progression calculations;
- serialization mapping.

This keeps rules deterministic and testable without requiring a scene or GameObject.

Do not mirror every MonoBehaviour with an interface. Add interfaces where there are multiple implementations, a meaningful boundary, or a test seam that protects real behavior.

## ScriptableObject boundary

ScriptableObjects are suitable for:

- catalog entries;
- item/recipe/customer definitions;
- balance values;
- animation/audio presets;
- scene group definitions;
- global domain configuration.

Keep the boundary:

```text
ScriptableObject = authored content and tuning
Plain C#         = rules and runtime state
Service         = orchestration
Save data       = mutable player progress
```

Do not store mutable player progress in shared ScriptableObject assets. In the Editor, asset mutations can survive play mode or leak between test runs depending on configuration.

Use stable typed IDs rather than relying on display names, asset instance IDs, or list indexes for persistence.

## Focused refactoring recipes

Apply the smallest recipe that restores ownership and traceability:

### Repeated locator lookup to explicit lifetime dependency

```text
Before: Update -> ServiceLocator.Get<T>()
After:  Initialize -> resolve once -> cache required reference -> Update
```

Use direct injection instead when the dependency is part of the domain use case rather than application infrastructure.

### Request/result event round trip to direct transaction

```text
Before: Publish SpendRequested -> unknown handler mutates money -> SpendResult
After:  economy.TrySpend(cost) -> on success publish MoneySpent
```

### Mutable ScriptableObject progress to runtime authority

```text
Before: PlayerData.asset.currentCoins mutates during play
After:  PlayerData.asset supplies startingCoins
        EconomyService owns currentCoins
        EconomySaveData stores a snapshot
```

### Polling to owner-maintained state

```text
Before: every frame scan whether all room enemies are inactive
After:  room owner tracks remaining enemies
        -> decrements on committed death
        -> publishes RoomCompleted once
```

Do not replace cheap, infrequent polling unless it is a measured or correctness problem.

### God MonoBehaviour to cohesive domain logic

```text
MonoBehaviour keeps Unity lifecycle, references, and presentation
-> plain C# object receives inputs and owns deterministic rules
-> service coordinates cross-domain work
```

Do not create an interface for every extracted class. Extract only independently meaningful rules or ownership.

### Duplicate state to one authority

```text
Choose one runtime owner
-> migrate all writers to it
-> expose read/query API
-> derive UI and save snapshots
-> delete obsolete mutable copies
```

## Focused review

- Is each required dependency visible at construction or initialization?
- Does every interface protect real variation or a meaningful boundary?
- Does inheritance express a true is-a relationship with shared invariants?
- Does a factory own real selection, setup, loading, or pooling policy?
- Are generics removing proven duplication without harming Inspector or AOT behavior?
- Is mutable ScriptableObject state intentional, resettable, isolated, and separate from player progress?
- Does modular AI keep sensors, decisions, actions, state, and presentation traceable?
- Is each runtime fact classified with one authoritative owner and explicit derived, cached, presentation, authored, and persistent projections?
- Do extracted abstractions and refactors remove a real ownership, variation, lifecycle, or duplication problem?

## Verification

Exercise one real creation and use flow through the selected pattern. Verify initialization failure, scene recreation, cleanup, and alternative implementations where they actually exist. Inspect prefabs and ScriptableObject assets when wiring is serialized rather than code-referenced. For state refactors, mutate through the authoritative owner and confirm UI, derived values, save snapshots, and reset defaults remain consistent without obsolete writers.
