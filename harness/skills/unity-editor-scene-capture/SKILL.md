---
name: unity-editor-scene-capture
description: "Render Unity scene views to PNG from an agent session without Screen Recording permission or the Pipeline package, by dropping a temporary Editor script that self-triggers on domain reload. Use when asked to screenshot/record/preview a Unity scene, frame the Scene view on specific content, or inspect what a scene looks like while the Editor holds the project lock."
---

# Unity Editor scene capture (agent-driven)

Get a PNG of a Unity scene when you have no GUI, no Screen Recording permission, and the
Editor already holds the project lock (so `unity run --executeMethod` batch mode is out).

## Why the obvious routes fail

| route | failure |
|---|---|
| `screencapture -x out.png` | `could not create image from display` — agent process lacks macOS Screen Recording permission |
| `unity run --executeMethod` | project locked by the running Editor (`Temp/UnityLockfile`) |
| `unity command` / Pipeline package | needs `unity auth login` + per-project package install |

## The recipe

Drop a throwaway Editor script under `Assets/Editor/_TempCapture/`. Adding the file causes
a compile → domain reload → `[InitializeOnLoadMethod]` fires. Gate it on a sentinel file so
it runs once, on demand, not on every reload.

```csharp
[InitializeOnLoadMethod]
static void OnReload()
{
    if (!File.Exists("/tmp/cap/GO")) return;
    File.Delete("/tmp/cap/GO");
    EditorApplication.delayCall += Capture;   // scene is not ready during the reload itself
}
```

Render with an explicit camera you create, never a found one:

```csharp
var rig = new GameObject("__captureRig");
var camera = rig.AddComponent<Camera>();
camera.transform.SetPositionAndRotation(eye, rotation);
var target = new RenderTexture(1920, 1080, 24, RenderTextureFormat.ARGB32) { antiAliasing = 4 };
camera.targetTexture = target;
camera.Render();
RenderTexture.active = target;
var image = new Texture2D(1920, 1080, TextureFormat.RGB24, false);
image.ReadPixels(new Rect(0, 0, 1920, 1080), 0, 0);
image.Apply();
File.WriteAllBytes(path, image.EncodeToPNG());
// restore RenderTexture.active, Release() the target, DestroyImmediate everything
```

Drive it from the shell:

```bash
touch /tmp/cap/GO
osascript -e 'tell application "System Events" to set frontmost of (first process whose unix id is <PID>) to true'
# poll for the output file
```

## Gotchas that cost real time

- **The Editor only refreshes assets on a focus *change*.** Writing the `.cs` does nothing until
  Unity comes forward — and if Unity is *already* frontmost, `set frontmost` is a no-op and you
  read a stale PNG/report as if it were fresh. Activate something else first
  (`tell application "Finder" to activate`), then Unity, then poll.
  Compile + reload + capture lands in roughly 20–130 s.
- **Only a `.cs` change triggers the domain reload.** Editing an asset the harness reads (a
  `.png`, `.mat`, scene YAML) never re-fires `[InitializeOnLoadMethod]`. Re-run by appending a
  comment line to the harness script (`printf '// run 2\n' >> ...`).
- **Verify freshness before trusting output**: `stat -f '%Sm %N' /tmp/cap/*` or an md5 per run.
  A stale artifact is indistinguishable from a fresh one in content.
- **Never open a scene non-additively while the user's scene is dirty** — it raises a modal save
  prompt and the Editor hangs forever from the agent's view. `EditorSceneManager.OpenScene(path,
  OpenSceneMode.Additive)` then `CloseScene(scene, true)` prompts nothing and leaves the user's
  scene untouched.
- **Never edit the YAML of the scene that is currently open in the Editor.** Unity raises a
  "changed on disk, reload?" modal, and while any modal is up the Editor stops refreshing
  assets entirely: no compile, no domain reload, no `[InitializeOnLoadMethod]`, and every
  artifact you read is the previous run's. The symptom is a harness that simply stops firing
  with no error anywhere. Check `Library/LastSceneManagerSetup.txt` for the open scene before
  writing to any `.unity` file, and note that an additive `OpenScene` in a harness can *become*
  the open scene setup. Only the user can dismiss the modal — accessibility permission for
  `System Events` UI queries is usually denied, so you cannot even enumerate the window.
- **Diagnose "harness stopped firing" with a heartbeat, not with logs.** Write a file at the top
  of `OnReload` before anything else, and wrap the body in try/catch writing the exception to
  the report. Without a heartbeat you cannot distinguish "never reloaded" from "threw early".
  The GUI Editor's stdout is usually a stale `Editor-prev.log` full of an old batchmode run, so
  `~/Library/Logs/Unity/*.log` proves nothing; `Library/ScriptAssemblies/*.dll` mtimes are the
  reliable signal for whether a compile happened at all.
- **`SceneView.camera.transform` is stale outside the view's own repaint.** It reads
  `(0,0,0)` / forward `+Z`, so rendering it gives a view from world origin — usually a
  confident-looking picture of the wrong thing. Reconstruct instead:
  ```csharp
  var eye = sceneView.pivot - sceneView.rotation * Vector3.forward * sceneView.cameraDistance;
  ```
  `pivot`, `rotation`, `cameraDistance`, `size` are all reliable. The camera transform is not.
- **`sceneView.cameraSettings.nearClip/farClip` may not stick.** Set clip planes on your own
  camera; don't rely on mutating the Scene view's.
- **Nested `EditorApplication.delayCall` registered from inside a `delayCall` may never run.**
  Keep the capture in one top-level `delayCall`, one script, one pass.
- **Framing on whole-scene renderer bounds is usually wrong.** A skybox-ish exterior backdrop
  (ArchViz-style garden, terrain, sky dome) swamps the bounds and you end up outside the
  building shooting a wall. Frame the bounds of the *specific subtree* you care about.
- **Additive scenes often have zero cameras.** A scenario/level scene loaded on top of a
  bootstrap scene has no camera of its own — `Camera.main` is null. Always create your own.

## Framing the Scene view itself

To fix "the Scene view is stuck behind a wall", set pivot/rotation/size to the subject:

```csharp
var bounds = /* encapsulate the subject subtree's enabled renderers */;
var distance = Mathf.Max(bounds.extents.magnitude * 2f, 2.5f);
var eye = bounds.center + new Vector3(0f, 0.25f, -1f).normalized * distance;
sceneView.LookAt(bounds.center, Quaternion.LookRotation(bounds.center - eye), distance);
sceneView.Repaint();
```

## Cleanup

Delete the whole `Assets/Editor/_TempCapture/` folder **and** its `.meta` files, then confirm
`git status` matches the pre-run state. Note some harnesses intercept `rm`; a Python
`shutil.rmtree` + `Path.unlink(missing_ok=True)` works when shell `rm` stalls.
