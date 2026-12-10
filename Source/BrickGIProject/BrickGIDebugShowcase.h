#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "BrickGIDebugShowcase.generated.h"

class ACameraActor;
class SWidget;
class SBrickGIDebugOverlay;

UCLASS()
class BRICKGIPROJECT_API ABrickGIDebugShowcase : public AActor
{
	GENERATED_BODY()

public:
	ABrickGIDebugShowcase();

	virtual void BeginPlay() override;
	virtual void EndPlay(const EEndPlayReason::Type EndPlayReason) override;
	virtual void Tick(float DeltaSeconds) override;

	// Called by Slate UI callbacks
	void SetDebugView(int32 Mode);
	void SetProbeMode(int32 ProbeModeIndex);
	void SetTestCase(int32 CaseIndex);
	void SelectCameraPreset(int32 CameraIndex);
	void ToggleCursorMode();
	void ToggleOverlayVisible();
	void ResetVoxels();
	void DumpStats();

	int32 GetCVarInt(const TCHAR* Name, int32 DefaultVal = 0) const;
	void SetCVarInt(const TCHAR* Name, int32 Value);
	float GetCVarFloat(const TCHAR* Name, float DefaultVal = 1.0f) const;
	void SetCVarFloat(const TCHAR* Name, float Value);

	bool HasSponzaShowcase() const { return bHasSponzaShowcase; }
	int32 GetActiveTestCase() const { return ActiveTestCaseIndex; }
	int32 GetActiveCameraIndex() const { return ActiveCameraIndex; }
	bool IsCursorModeUI() const { return bCursorModeUI; }
	bool IsSunAnimated() const { return bAnimateSun; }
	void SetSunAnimated(bool bEnable) { bAnimateSun = bEnable; }
	float GetSunOrbitSpeed() const { return SunOrbitSpeed; }
	void SetSunOrbitSpeed(float Speed) { SunOrbitSpeed = FMath::Clamp(Speed, 0.05f, 3.0f); }
	const TArray<FString>& GetCameraLabels() const { return CameraLabels; }

private:
	void ScanLevelActors();
	void ApplyInputMode();
	void ConfigureFreeFlyPawn();
	void SetActorGroupVisible(const FName& Tag, bool bVisible);
	void SetSponzaBaseLighting(bool bSunVisible, float SunIntensity, const FRotator& SunRot, float SkyIntensity);
	void MoveViewToCameraActor(ACameraActor* CamActor);

	bool bHasSponzaShowcase = false;
	bool bCursorModeUI = true;
	bool bOverlayVisible = true;
	bool bPawnConfigured = false;
	bool bAnimateSun = false;
	float SunOrbitTime = 0.0f;
	float SunOrbitSpeed = 0.55f;
	int32 ActiveTestCaseIndex = 0;
	int32 ActiveCameraIndex = 0;

	UPROPERTY()
	TArray<TObjectPtr<ACameraActor>> LevelCameras;

	TArray<FString> CameraLabels;

	TSharedPtr<SBrickGIDebugOverlay> DebugOverlayWidget;
	TSharedPtr<SWidget> ViewportContainer;
};
