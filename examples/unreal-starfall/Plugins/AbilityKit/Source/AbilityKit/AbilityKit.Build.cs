using UnrealBuildTool;

public class AbilityKit : ModuleRules
{
	public AbilityKit(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
		PublicDependencyModuleNames.AddRange(new string[] { "Core", "CoreUObject", "Engine", "GameplayTags" });
		PrivateDependencyModuleNames.AddRange(new string[] { "NetCore" });
	}
}
