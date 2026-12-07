using UnrealBuildTool;

public class BrickGIProjectTarget : TargetRules
{
	public BrickGIProjectTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Game;
		DefaultBuildSettings = BuildSettingsVersion.Latest;
		IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
		ExtraModuleNames.Add("BrickGIProject");
	}
}
