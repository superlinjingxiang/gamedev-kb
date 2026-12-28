using UnrealBuildTool;

public class Starfall : ModuleRules
{
	public Starfall(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;

		PublicDependencyModuleNames.AddRange(new string[] { "Core", "CoreUObject", "Engine", "InputCore", "EnhancedInput" });
		// Gameplay depends on the ability plugin and the networking module, never the reverse.
		PrivateDependencyModuleNames.AddRange(new string[] { "AbilityKit", "StarfallNet" });
	}
}
