using UnrealBuildTool;

public class BrickGIProjectTarget : TargetRules
{
	public BrickGIProjectTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Game;
		DefaultBuildSettings = BuildSettingsVersion.Latest;
		IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
		ExtraModuleNames.Add("BrickGIProject");

		if (Target.Platform == UnrealTargetPlatform.IOS)
		{
			DisablePlugins.Add("OnlineSubsystemIOS");
			DisablePlugins.Add("RuntimeTelemetry");
			DisablePlugins.Add("DefaultInstallBundleManager");
		}
	}
}
