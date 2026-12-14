#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "BrickGITestHarness.generated.h"

class ACameraActor;
class UStaticMesh;
class UMaterialInterface;
class UStaticMeshComponent;
class UPointLightComponent;

UCLASS()
class BRICKGIPROJECT_API ABrickGITestHarness : public AActor
{
	GENERATED_BODY()

public:
	ABrickGITestHarness();

	virtual void BeginPlay() override;
	virtual void Tick(float DeltaSeconds) override;

private:
	void BuildTestScene();
	UStaticMeshComponent* SpawnBox(
		const FString& Label,
		const FVector& CenterCm,
		const FVector& SizeCm,
		const FLinearColor& Color,
		bool bMovable = false,
		const FLinearColor& Emissive = FLinearColor::Black);

	void ConfigureCamera(const FVector& Location, const FRotator& Rotation, float FOV = 80.0f);
	void SetCVarInt(const TCHAR* Name, int32 Value);
	void SetCVarFloat(const TCHAR* Name, float Value);
	void ExecCmd(const FString& Cmd);
	void RequestBenchScreenshot(const FString& Name);

	struct FBenchStep
	{
		FString Name;
		int32 WaitFrames = 14;
		TFunction<void()> Action;
		float WaitSeconds = 0.0f; // >0: wall-clock hold (overrides WaitFrames) for fixed-length Metal Trace segments
	};

	struct FSkyPose
	{
		FString Tag;
		float TargetFraction = 0.0f;
		float MeasuredFraction = 0.0f;
		FVector Location = FVector::ZeroVector;
		FRotator Rotation = FRotator::ZeroRotator;
	};
	float EstimateSkyFraction(const FVector& Location, const FRotator& Rotation, float FOV, int32 GridX, int32 GridY) const;
	void SolveSkyPoses();
	void BuildSkyCullABSequence();
	void BuildAdaptiveDynSequence();
	void BuildHemiProbeSequence();
	void BuildJitterSequence();
	void ApplyHideOverride();
	void SetZone1SpotsVisible(bool bVisible);
	void SetSunVisible(bool bVisible);
	void BuildBenchmarkSequence();
	void BuildVoxelRTABSequence();
	void BuildBrixelizerABSequence(bool bOctaSuite = false);
	void BuildOctaOptABSequence();
	void BuildAdaptiveABSequence();
	void BuildSponzaBenchSequence();
	void BuildHwVoxABSequence();
	void SpawnCurvedNormalDetailProps();
	void SpawnSubProbeReliefProps();

	UPROPERTY()
	TObjectPtr<UStaticMesh> CubeMesh;

	UPROPERTY()
	TObjectPtr<UStaticMesh> SphereMesh;

	UPROPERTY()
	TObjectPtr<UStaticMesh> CylinderMesh;

	UPROPERTY()
	TObjectPtr<UMaterialInterface> BaseShapeMat;

	UPROPERTY()
	TObjectPtr<ACameraActor> BenchCamera;

	UPROPERTY()
	TObjectPtr<UStaticMeshComponent> DynamicOccluderComp;

	UPROPERTY()
	TObjectPtr<UStaticMeshComponent> DynamicColorWallComp;

	UPROPERTY()
	TObjectPtr<UPointLightComponent> DynamicLightComp;

	TArray<FBenchStep> BenchSteps;
	int32 CurrentStepIndex = -1;
	int32 StepFrameCounter = 0;
	float StepElapsedSeconds = 0.0f;
	TArray<FSkyPose> SkyPoses;
	bool bBenchEnabled = false;
	bool bAnimateDynamic = false;
	bool bAnimateCamMotion = false;
	int32 CamMotionFrame = 0;
	float DynamicAnimTime = 0.0f;
	FString BenchOutputDir;

	// Hemisphere probe: surface point picked by a line trace through a screen pixel (-BrickGIHemiPixel=u,v).
	FVector HemiPickLoc = FVector::ZeroVector;
	FVector HemiPickNormal = FVector::ForwardVector;
	FString FeatureLevelTag;
};
