using UnrealBuildTool;

public class BrickGIProjectEditorTarget : TargetRules
{
	public BrickGIProjectEditorTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Editor;
		DefaultBuildSettings = BuildSettingsVersion.Latest;
		IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
		ExtraModuleNames.Add("BrickGIProject");
	}
}
