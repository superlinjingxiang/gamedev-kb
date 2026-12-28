# Engine adapters

`gdkb scan <project>` detects the engine and reports its module structure. `gdkb init` uses the
scan to draft routes and a scan-boundary file.

```bash
gdkb scan /path/to/Game --scope                    # module graph + files inside the default boundary
gdkb scan /path/to/Game --emit-routes routes.yaml  # one draft route per module/assembly
gdkb scan /path/to/Game --emit-ignore .openwikiignore
```

## Unity

Detection: `Assets/` and `ProjectSettings/` exist.

The scan reports:

- the editor version from `ProjectSettings/ProjectVersion.txt`;
- every `.asmdef` under `Assets/` and `Packages/`: its name, folder, root namespace, references (`GUID:` references are resolved through `.asmdef.meta`), kind (`runtime`, `editor`, or `test` when it has `UNITY_INCLUDE_TESTS` or `TestAssemblies`) and its C# file count;
- `Packages/manifest.json` dependencies, including local `file:` packages.

Draft routes are created for runtime and editor assemblies; test assemblies are skipped.

The default boundary keeps C#, asmdefs, package manifests and docs. It drops `Library/`, `Temp/`,
`Logs/`, `*.meta`, serialized assets (`*.unity`, `*.prefab`, `*.asset`, `*.mat`, `*.anim`,
`*.controller`, …), binary media and `Assets/Plugins/`. Document the contracts that serialized
assets follow (for example "panels are prefabs under …, bound by …") instead of indexing the assets
themselves.

## Unreal Engine

Detection: a `*.uproject` file in the root.

The scan reports:

- `EngineAssociation`, declared modules (type and loading phase) and enabled engine plugins;
- every `*.Build.cs` under `Source/` and under project plugins: `Public` and `Private` `DependencyModuleNames`, from both `AddRange(new string[] {...})` and `Add("...")`, ignoring comments;
- plugins (`*.uplugin`): their friendly name, category and modules;
- targets (`Source/*.Target.cs`).

The default boundary drops `Binaries/`, `Intermediate/`, `DerivedDataCache/`, `Saved/`,
plugin build output, `ThirdParty/` and binary content (`*.uasset`, `*.umap`, `*.pak`, …). It keeps
`Config/*.ini` and CSV exports. To make DataTables searchable, export them as CSV and add them as a
table source (see [tables.md](tables.md)).

## Server and tools repositories

Server code (.NET, Go, Java, C++ …) and tool repositories use the generic boundary. Point a separate
domain's `source_root` at that repository in `kb.yaml`:

```yaml
domains:
  server:
    root: server
    source_root: ../../game-server   # repo:// links in this domain resolve here
```
