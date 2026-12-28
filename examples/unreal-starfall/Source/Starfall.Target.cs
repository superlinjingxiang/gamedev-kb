using UnrealBuildTool;

public class StarfallTarget : TargetRules
{
	public StarfallTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Game;
		DefaultBuildSettings = BuildSettingsVersion.Latest;
		ExtraModuleNames.AddRange(new string[] { "Starfall", "StarfallNet" });
	}
}
