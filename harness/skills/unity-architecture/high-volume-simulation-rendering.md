# High-Volume Simulation and Rendering

Back to the entry point: `skill://unity-architecture`.

This is an internal reference module. Read it only when the Unity Architecture routing table selects measured scale or performance work.

## Scope

Data-oriented design, Burst jobs, native containers, simulation LOD, spatial culling, GPU instancing, indirect rendering, `BatchRendererGroup`, and high-volume selection/picking. This is not a default replacement for GameObject architecture.

## Discovery gate

Record active entity counts, operation frequency, allocations, main-thread and render-thread hotspots, draw/SetPass counts, GPU time, render pipeline, and target-platform feature support. Identify one repeated homogeneous bottleneck before changing data layout or rendering ownership.

## Data-oriented simulation and high-volume rendering

Data-oriented design (DOD), Burst jobs, native containers, and indirect rendering are specialized scale tools, not a replacement architecture. Add them inside the existing domain/service boundaries only after a player-build profile identifies repeated homogeneous work as a bottleneck.

Use this adoption ladder and stop at the first rung that meets the measured target:

1. Remove avoidable per-frame work and allocations.
2. Reduce update frequency or process only active spatial regions.
3. Pool objects and cache stable references.
4. Use built-in batching, SRP Batcher, GPU instancing, LOD, and Unity culling.
5. Move a proven numeric hot loop into Burst-compiled jobs over persistent native containers.
6. Use `CullingGroup` or spatial chunks for high-volume visibility and distance bands.
7. Use `Graphics.RenderMeshInstanced`, then `Graphics.RenderMeshIndirect` or `BatchRendererGroup` when ordinary instancing is measurably insufficient.
8. Adopt Entities/DOTS only when its broader lifecycle and authoring model pays for itself; NativeArray + jobs do not require an ECS migration.

Good DOD candidates have all of these traits:

- hundreds or thousands of similarly shaped entities;
- the same numeric operation runs across most entities repeatedly;
- data can be represented as unmanaged structs and stable IDs;
- work can run independently or with explicit job dependencies;
- the result does not require immediate per-item `GameObject`, `Animator`, UI, or managed-event access.

Typical candidates include crowd steering, projectile/swarm movement, target scoring, broad-phase spatial queries, procedural generation, visibility classification, and repeated environmental instances. Inventory, menus, dialog, scene orchestration, persistence coordination, and a handful of bespoke actors usually remain clearer and fast enough as managed domain code and MonoBehaviours.

### Ownership and lifecycle

One service or subsystem must own each native container, job chain, and graphics buffer:

```text
Initialize
    -> allocate persistent native data and GPU buffers
Run
    -> collect inputs
    -> schedule jobs with explicit dependencies
    -> complete as late as consumers allow
    -> commit results
    -> update only required presentation
Reset/scene change
    -> complete outstanding jobs
    -> clear or rebuild authoritative state
Dispose/OnDestroy
    -> complete jobs
    -> dispose containers and release buffers
```

Never allocate persistent-scale `NativeArray`, `NativeList`, or `GraphicsBuffer` every frame. Never dispose or resize data while a scheduled job can access it. Make capacity growth, stable handle reuse, duplicate registration, and teardown behavior explicit. Prefer unmanaged records containing typed IDs and numeric state; keep Unity object references in a separate main-thread presentation map.

Do not schedule a job and immediately call `Complete()` unless the result is genuinely needed at that point. That serializes the work while retaining job overhead. Schedule early, chain dependencies, and complete late. Measure scheduling and synchronization costs as well as the loop itself.

Burst code cannot use managed objects or reference types. Ordinary `GameObject`, `Transform`, `Animator`, delegates, strings, service locators, and managed event buses stay outside the job. Standard Unity physics APIs are main-thread APIs; use existing batched query commands only when they match the use case, otherwise collect or apply physics results at the boundary.

### Hybrid simulation and presentation

For high entity counts, keep authoritative simulation separate from presentation:

```text
Input/service request
    -> native simulation state
    -> Burst jobs compute next state
    -> owning service validates and commits results
    -> nearby/important GameObjects receive presentation updates
    -> committed hit/death/state facts notify UI/audio/VFX
```

A far entity can be a native record plus an instanced visual, while a nearby entity is promoted to a full GameObject with Animator, Rigidbody, Collider, and interaction adapters. Promotion and demotion must preserve stable identity, authoritative state, save/reset semantics, and event ordering.

Do not publish per-entity, per-frame event-bus messages to mirror native state. Presentation should read batches or query a provider. Publish only meaningful committed facts such as hits, deaths, spawns, or state transitions.

### Culling, batching, indirect rendering, and picking

Batching keys normally include compatible mesh, material, submesh, shader state, shadow settings, and render layer—not merely “same shader.” Combining meshes or atlasing materials can reduce groups, but do not destroy useful culling granularity or authoring flexibility without profiler evidence.

For indirect rendering:

- verify compute-shader and target-platform support;
- store instance transforms and properties in GPU-readable buffers;
- partition instances into spatial rooms/chunks so `worldBounds` remains tight;
- cull per chunk or compact a visible-instance list on CPU/GPU;
- use correct indirect argument layouts rather than assuming an array of integers;
- release every buffer during reset, scene unload, domain reload, and destruction;
- preserve a mapping from visible instance ID to stable simulation/entity ID when selection or interaction is required.

A single huge indirect batch is culled and sorted through its declared aggregate bounds; it does not automatically provide fine per-instance CPU culling. `CullingGroup` supplies sphere-based visibility and distance bands and is often the simpler choice for GameObject promotion, simulation LOD, or chunk activation. Use jobified frustum/OBB tests or GPU culling only when tighter bounds or much larger counts justify them.

For mouse picking across many instances, use a staged query:

```text
screen ray
-> spatial-grid/chunk broad phase
-> Burst parallel ray-versus-AABB/OBB narrow phase
-> deterministic nearest-hit reduction
-> stable entity ID
-> main-thread interaction request
```

Do not test every object or read GPU data back synchronously if a spatial index or existing Unity physics query already meets the measured requirement.

### Correctness and performance invariants

- Establish whether simulation state or GameObject state is authoritative; never let both mutate independently.
- Use explicit job dependencies for all reads and writes to shared native data.
- Avoid structural changes while parallel jobs iterate; queue them and apply at a synchronization point.
- Define deterministic tie-breaking for selection, targeting, and reductions when gameplay depends on the result.
- Keep save models independent from native container layout so capacity and packing can change without save migration.
- Treat ScriptableObjects as authored configuration, not mutable job state.
- Recheck safety with Burst enabled, collection safety checks enabled during development, and the actual target backend/platform.

## Focused review

- Does profiling prove the bottleneck and required scale?
- Is there one owner for native containers, job handles, stable IDs, and graphics buffers?
- Are jobs scheduled early, dependency-chained, and completed only where required?
- Is authoritative state unambiguous across native simulation and GameObject presentation?
- Are structural changes queued to explicit synchronization points?
- Are render batches compatible and partitioned into tight spatial bounds?
- Are selection and picking deterministic and mapped back to stable entity IDs?
- Are every native container and GPU buffer released on reset, unload, failure, destruction, and domain reload?

## Verification

Compare representative player builds before and after. Verify Burst compilation, worker utilization, main-thread waits, allocations, draw calls, SetPass calls, CPU/GPU time, visible-instance counts, and target-platform support. Compare jobified culling or picking against a small trusted implementation, then test camera cuts, moving instances, scene unload, reset, and domain reload.
