#include "BrickGITestHarness.h"
#include "BrickGIDebugShowcase.h"
#include "Camera/CameraActor.h"
#include "Camera/CameraComponent.h"
#include "Components/DirectionalLightComponent.h"
#include "Components/PointLightComponent.h"
#include "Components/SkyLightComponent.h"
#include "Components/SpotLightComponent.h"
#include "Components/StaticMeshComponent.h"
#include "CollisionQueryParams.h"
#include "Engine/DirectionalLight.h"
#include "Engine/Engine.h"
#include "Engine/GameViewportClient.h"
#include "Engine/PointLight.h"
#include "Engine/SkyLight.h"
#include "Engine/SpotLight.h"
#include "Engine/StaticMesh.h"
#include "Engine/StaticMeshActor.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "GameFramework/PlayerController.h"
#include "HAL/IConsoleManager.h"
#include "HAL/PlatformFileManager.h"
#include "Kismet/GameplayStatics.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Misc/CommandLine.h"
#include "Misc/Paths.h"
#include "RHI.h"
#include "UnrealClient.h"
#if WITH_EDITOR
#include "ShaderCompiler.h"
#endif

DEFINE_LOG_CATEGORY_STATIC(LogBrickGIBench, Log, All);

ABrickGITestHarness::ABrickGITestHarness()
{
	PrimaryActorTick.bCanEverTick = true;
	PrimaryActorTick.bStartWithTickEnabled = true;

	USceneComponent* Root = CreateDefaultSubobject<USceneComponent>(TEXT("Root"));
	SetRootComponent(Root);
}

void ABrickGITestHarness::BeginPlay()
{
	Super::BeginPlay();

	CubeMesh = LoadObject<UStaticMesh>(nullptr, TEXT("/Engine/BasicShapes/Cube.Cube"));
	SphereMesh = LoadObject<UStaticMesh>(nullptr, TEXT("/Engine/BasicShapes/Sphere.Sphere"));
	CylinderMesh = LoadObject<UStaticMesh>(nullptr, TEXT("/Engine/BasicShapes/Cylinder.Cylinder"));
	BaseShapeMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Engine/BasicShapes/BasicShapeMaterial.BasicShapeMaterial"));

	if (GMaxRHIFeatureLevel <= ERHIFeatureLevel::ES3_1)
	{
		FeatureLevelTag = TEXT("MobileES31");
	}
	else if (GMaxRHIFeatureLevel == ERHIFeatureLevel::SM5)
	{
		FeatureLevelTag = TEXT("DesktopSM5");
	}
	else
	{
		FeatureLevelTag = TEXT("DesktopSM6");
	}

	BenchOutputDir = FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("Screenshots"), TEXT("BrickGI_Bench"), FeatureLevelTag);
	IFileManager::Get().MakeDirectory(*BenchOutputDir, true);

	// Reuse persistent level actors if L_BrickGI_Test.umap is loaded; otherwise spawn procedurally
	bool bHasPersistentScene = false;
	for (TActorIterator<AStaticMeshActor> It(GetWorld()); It; ++It)
	{
		AStaticMeshActor* SMA = *It;
		if (!SMA)
		{
			continue;
		}
		if (SMA->Tags.Contains(FName(TEXT("Z1_Floor"))) || SMA->Tags.Contains(FName(TEXT("SponzaGeometry"))))
		{
			bHasPersistentScene = true;
		}
		if (SMA->Tags.Contains(FName(TEXT("Z3_DynamicColorWall"))))
		{
			DynamicColorWallComp = SMA->GetStaticMeshComponent();
		}
		else if (SMA->Tags.Contains(FName(TEXT("Z3_DynamicOccluder"))))
		{
			DynamicOccluderComp = SMA->GetStaticMeshComponent();
		}
	}

	if (!bHasPersistentScene)
	{
		BuildTestScene();
	}
	else
	{
		UE_LOG(LogBrickGIBench, Display, TEXT("Detected persistent L_BrickGI_Test level actors; skipping procedural duplication."));
	}

	// -BrickGIHide=<label substring>: hide matching level actors (lights are also made non-visible) for ablation tests.
	// Also re-applied by the jitter sequence after the showcase switched test cases (it re-enables the lights).
	ApplyHideOverride();

	// Diagnostic overrides for the level's lights: -BrickGISunScale=<multiplier> rescales the DirectionalLight,
	// -BrickGINoSky zeroes the SkyLight intensity.
	{
		float SunScale = 1.0f;
		const bool bScaleSun = FParse::Value(FCommandLine::Get(), TEXT("BrickGISunScale="), SunScale);
		const bool bNoSky = FParse::Param(FCommandLine::Get(), TEXT("BrickGINoSky"));
		if (bScaleSun)
		{
			for (TActorIterator<ALight> It(GetWorld()); It; ++It)
			{
				if (UDirectionalLightComponent* Dir = Cast<UDirectionalLightComponent>(It->GetLightComponent()))
				{
					Dir->SetIntensity(Dir->Intensity * SunScale);
				}
			}
		}
		if (bNoSky)
		{
			for (TActorIterator<ASkyLight> It(GetWorld()); It; ++It)
			{
				if (USkyLightComponent* SkyComp = It->GetLightComponent())
				{
					SkyComp->SetIntensity(0.0f);
				}
			}
		}
	}

	const bool bABTest = FParse::Param(FCommandLine::Get(), TEXT("BrickGIABTest"));
	const bool bBrixelABTest = FParse::Param(FCommandLine::Get(), TEXT("BrickGIBrixelABTest"));
	const bool bOctaABTest = FParse::Param(FCommandLine::Get(), TEXT("BrickGIOctaABTest"));
	const bool bOctaOptABTest = FParse::Param(FCommandLine::Get(), TEXT("BrickGIOctaOptABTest"));
	const bool bAdaptiveABTest = FParse::Param(FCommandLine::Get(), TEXT("BrickGIAdaptiveABTest"));
	const bool bSponzaTest = FParse::Param(FCommandLine::Get(), TEXT("BrickGISponzaTest"));
	const bool bHwVoxABTest = FParse::Param(FCommandLine::Get(), TEXT("BrickGIHwVoxABTest"));
	const bool bSkyCullTest = FParse::Param(FCommandLine::Get(), TEXT("BrickGISkyCullTest"));
	const bool bAdaptiveDynTest = FParse::Param(FCommandLine::Get(), TEXT("BrickGIAdaptiveDynTest"));
	const bool bHemiProbe = FParse::Param(FCommandLine::Get(), TEXT("BrickGIHemiProbe"));
	const bool bJitterTest = FParse::Param(FCommandLine::Get(), TEXT("BrickGIJitterTest"));
	bBenchEnabled = bJitterTest || bHemiProbe || bABTest || bBrixelABTest || bOctaABTest || bOctaOptABTest || bAdaptiveABTest || bSponzaTest || bHwVoxABTest || bSkyCullTest || bAdaptiveDynTest || FParse::Param(FCommandLine::Get(), TEXT("BrickGIBench"));
	if (bBenchEnabled)
	{
		if (bJitterTest)
		{
			BenchOutputDir = FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("Screenshots"), TEXT("BrickGI_Jitter"), FeatureLevelTag);
			IFileManager::Get().MakeDirectory(*BenchOutputDir, true);
		}
		else if (bHemiProbe)
		{
			BenchOutputDir = FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("Screenshots"), TEXT("BrickGI_HemiProbe"), FeatureLevelTag);
			IFileManager::Get().MakeDirectory(*BenchOutputDir, true);
		}
		else if (bAdaptiveDynTest)
		{
			BenchOutputDir = FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("Screenshots"), TEXT("BrickGI_AdaptiveDyn"), FeatureLevelTag);
			IFileManager::Get().MakeDirectory(*BenchOutputDir, true);
		}
		else if (bSkyCullTest)
		{
			BenchOutputDir = FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("Screenshots"), TEXT("BrickGI_SkyCullAB"), FeatureLevelTag);
			IFileManager::Get().MakeDirectory(*BenchOutputDir, true);
		}
		else if (bHwVoxABTest)
		{
			bool bIsSponzaMap = false;
			for (TActorIterator<AStaticMeshActor> It(GetWorld()); It; ++It)
			{
				if (*It && (*It)->Tags.Contains(FName(TEXT("SponzaGeometry"))))
				{
					bIsSponzaMap = true;
					break;
				}
			}
			BenchOutputDir = FPaths::Combine(
				FPaths::ProjectSavedDir(),
				TEXT("Screenshots"),
				bIsSponzaMap ? TEXT("BrickGI_HwVoxAB_Sponza") : TEXT("BrickGI_HwVoxAB_Test"),
				FeatureLevelTag);
			IFileManager::Get().MakeDirectory(*BenchOutputDir, true);
		}
		else if (bSponzaTest)
		{
			BenchOutputDir = FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("Screenshots"), TEXT("BrickGI_Sponza"), FeatureLevelTag);
			IFileManager::Get().MakeDirectory(*BenchOutputDir, true);
		}
		else if (bAdaptiveABTest)
		{
			BenchOutputDir = FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("Screenshots"), TEXT("BrickGI_AdaptiveAB"), FeatureLevelTag);
			IFileManager::Get().MakeDirectory(*BenchOutputDir, true);
		}
		else if (bOctaOptABTest)
		{
			BenchOutputDir = FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("Screenshots"), TEXT("BrickGI_OctaOptAB"), FeatureLevelTag);
			IFileManager::Get().MakeDirectory(*BenchOutputDir, true);
		}
		else if (bOctaABTest)
		{
			BenchOutputDir = FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("Screenshots"), TEXT("BrickGI_OctaAB"), FeatureLevelTag);
			IFileManager::Get().MakeDirectory(*BenchOutputDir, true);
		}
		else if (bBrixelABTest)
		{
			BenchOutputDir = FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("Screenshots"), TEXT("BrickGI_BrixelAB"), FeatureLevelTag);
			IFileManager::Get().MakeDirectory(*BenchOutputDir, true);
		}
		else if (bABTest)
		{
			BenchOutputDir = FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("Screenshots"), TEXT("BrickGI_AB"), FeatureLevelTag);
			IFileManager::Get().MakeDirectory(*BenchOutputDir, true);
		}
		FActorSpawnParameters SpawnParams;
		SpawnParams.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
		BenchCamera = GetWorld()->SpawnActor<ACameraActor>(ACameraActor::StaticClass(), FVector(-300.0, 0.0, 190.0), FRotator(-4.0, 0.0, 0.0), SpawnParams);
		if (BenchCamera)
		{
			BenchCamera->GetCameraComponent()->bConstrainAspectRatio = false;
			BenchCamera->GetCameraComponent()->FieldOfView = 80.0f;
		}
		if (APlayerController* PC = UGameplayStatics::GetPlayerController(GetWorld(), 0))
		{
			PC->SetViewTarget(BenchCamera);
			PC->bShowMouseCursor = false;
		}

		UE_LOG(LogBrickGIBench, Display, TEXT("BrickGI Automated %s ENABLED (%s). Output: %s"),
			bSkyCullTest ? TEXT("Composite Sky-Cull A/B Test") : bAdaptiveDynTest ? TEXT("Adaptive Lighting Dynamic Convergence Test") : bHwVoxABTest ? TEXT("Spec 006 3-Axis HW Voxelizer A/B Test") : (bSponzaTest ? TEXT("Crytek Sponza GI Test") : (bAdaptiveABTest ? TEXT("Spec 005 Adaptive Probes A/B Test") : (bOctaOptABTest ? TEXT("Octa Lumen-Opt (SH3+Stochastic) A/B Test") : (bOctaABTest ? TEXT("Octa Direction-Level Probe A/B Test") : (bBrixelABTest ? TEXT("Brixelizer L1SH+HalfRes A/B Test") : (bABTest ? TEXT("VoxelRT A/B Test") : TEXT("Benchmark"))))))),
			*FeatureLevelTag, *BenchOutputDir);
		if (bJitterTest)
		{
			BuildJitterSequence();
		}
		else if (bHemiProbe)
		{
			BuildHemiProbeSequence();
		}
		else if (bAdaptiveDynTest)
		{
			BuildAdaptiveDynSequence();
		}
		else if (bSkyCullTest)
		{
			BuildSkyCullABSequence();
		}
		else if (bHwVoxABTest)
		{
			BuildHwVoxABSequence();
		}
		else if (bSponzaTest)
		{
			BuildSponzaBenchSequence();
		}
		else if (bAdaptiveABTest)
		{
			BuildAdaptiveABSequence();
		}
		else if (bOctaOptABTest)
		{
			BuildOctaOptABSequence();
		}
		else if (bOctaABTest)
		{
			BuildBrixelizerABSequence(true);
		}
		else if (bBrixelABTest)
		{
			BuildBrixelizerABSequence(false);
		}
		else if (bABTest)
		{
			BuildVoxelRTABSequence();
		}
		else
		{
			BuildBenchmarkSequence();
		}
		CurrentStepIndex = 0;
		StepFrameCounter = 0;
	}
}

UStaticMeshComponent* ABrickGITestHarness::SpawnBox(
	const FString& Label,
	const FVector& CenterCm,
	const FVector& SizeCm,
	const FLinearColor& Color,
	bool bMovable,
	const FLinearColor& Emissive)
{
	UStaticMeshComponent* Comp = NewObject<UStaticMeshComponent>(this, *Label);
	Comp->SetStaticMesh(CubeMesh);
	Comp->SetMobility(bMovable ? EComponentMobility::Movable : EComponentMobility::Static);
	Comp->SetWorldLocation(CenterCm);
	// /Engine/BasicShapes/Cube is 100x100x100 cm at scale 1
	Comp->SetWorldScale3D(SizeCm / 100.0);
	Comp->SetCastShadow(true);

	if (BaseShapeMat)
	{
		UMaterialInstanceDynamic* MID = UMaterialInstanceDynamic::Create(BaseShapeMat, this);
		MID->SetVectorParameterValue(TEXT("Color"), Color);
		MID->SetScalarParameterValue(TEXT("Roughness"), 0.92f);
		if (!Emissive.IsAlmostBlack())
		{
			MID->SetVectorParameterValue(TEXT("EmissiveColor"), Emissive);
		}
		Comp->SetMaterial(0, MID);
	}

	Comp->AttachToComponent(RootComponent, FAttachmentTransformRules::KeepWorldTransform);
	Comp->RegisterComponent();
	return Comp;
}

void ABrickGITestHarness::BuildTestScene()
{
	FActorSpawnParameters SpawnParams;
	SpawnParams.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;

	// =========================================================================
	// Global Lighting: Angled Sunlight (+X, -Y, -Z) + Subtle Cool Sky Ambient
	// Calibrated for AutoExposure=False (fixed EV100=0): Dir=4.2, Candelas=18..35
	// =========================================================================
	if (ADirectionalLight* Sun = GetWorld()->SpawnActor<ADirectionalLight>(ADirectionalLight::StaticClass(), FVector(0, 0, 1000), FRotator(-48.0f, -24.0f, 0.0f), SpawnParams))
	{
		UDirectionalLightComponent* SunComp = Cast<UDirectionalLightComponent>(Sun->GetLightComponent());
		if (SunComp)
		{
			SunComp->SetMobility(EComponentMobility::Movable);
			SunComp->SetIntensity(4.5f);
			SunComp->SetLightColor(FLinearColor(1.0f, 0.95f, 0.86f));
			SunComp->SetCastShadows(true);
			SunComp->DynamicShadowDistanceMovableLight = 8000.0f;
			SunComp->DynamicShadowCascades = 3;
		}
	}

	if (ASkyLight* Sky = GetWorld()->SpawnActor<ASkyLight>(ASkyLight::StaticClass(), FVector(0, 0, 1200), FRotator::ZeroRotator, SpawnParams))
	{
		USkyLightComponent* SkyComp = Sky->GetLightComponent();
		if (SkyComp)
		{
			SkyComp->SetMobility(EComponentMobility::Movable);
			SkyComp->SetIntensity(0.05f);
			SkyComp->SetLightColor(FLinearColor(0.55f, 0.72f, 1.0f));
			SkyComp->SetCastShadows(false);
		}
	}

	// Ground plane connecting all 4 zones
	SpawnBox(TEXT("GlobalGround"), FVector(700, 700, -50), FVector(5000, 5000, 100), FLinearColor(0.28f, 0.30f, 0.32f));

	// =========================================================================
	// ZONE 1: Cornell Color Bleed Chamber (Centered at X=0, Y=0, Z=0..450)
	// Open front (-X) + large skylight (X=-450..+80) so angled sun brightly hits
	// the Left Red Wall (Y=-425) & Floor, while a calibrated SpotLight hits the
	// Right Green Wall (Y=+425). White ceiling & shadowed cube faces receive
	// vivid, unmistakable Red/Green indirect color bleeding!
	// =========================================================================
	const FLinearColor WhiteWall(0.84f, 0.84f, 0.82f);
	const FLinearColor RedWall(0.92f, 0.05f, 0.04f);
	const FLinearColor GreenWall(0.05f, 0.86f, 0.09f);

	SpawnBox(TEXT("Z1_Floor"),      FVector(0, 0, -25),       FVector(900, 900, 50),  WhiteWall);
	// Rear half ceiling (X = +50..+450) in pure indirect shadow to showcase rich Red/Green color bounce!
	SpawnBox(TEXT("Z1_Ceiling"),    FVector(250, 0, 475),     FVector(400, 900, 50),  WhiteWall);
	SpawnBox(TEXT("Z1_BackWall"),   FVector(425, 0, 225),     FVector(50, 900, 500),  WhiteWall);
	SpawnBox(TEXT("Z1_LeftRed"),    FVector(0, -425, 225),    FVector(900, 50, 500),  RedWall);
	SpawnBox(TEXT("Z1_RightGreen"), FVector(0, 425, 225),     FVector(900, 50, 500),  GreenWall);

	// Two neutral white interior cubes inside the chamber
	SpawnBox(TEXT("Z1_CubeLeft"),   FVector(140, -165, 100),  FVector(140, 140, 200), WhiteWall);
	SpawnBox(TEXT("Z1_CubeRight"),  FVector(170, 165, 75),    FVector(140, 140, 150), WhiteWall);

	// Calibrated symmetric SpotLights hitting Left Red Wall & Right Green Wall -> vivid Red/Green bounce!
	if (ASpotLight* RedSpot = GetWorld()->SpawnActor<ASpotLight>(ASpotLight::StaticClass(), FVector(80, 0, 290), FRotator(-14.0f, -66.0f, 0.0f), SpawnParams))
	{
		if (USpotLightComponent* SpotComp = Cast<USpotLightComponent>(RedSpot->GetLightComponent()))
		{
			SpotComp->SetMobility(EComponentMobility::Movable);
			SpotComp->SetIntensityUnits(ELightUnits::Candelas);
			SpotComp->SetIntensity(55.0f);
			SpotComp->SetAttenuationRadius(1100.0f);
			SpotComp->SetOuterConeAngle(62.0f);
			SpotComp->SetInnerConeAngle(36.0f);
			SpotComp->SetLightColor(FLinearColor(1.0f, 0.98f, 0.94f));
			SpotComp->SetCastShadows(true);
		}
	}

	if (ASpotLight* GreenSpot = GetWorld()->SpawnActor<ASpotLight>(ASpotLight::StaticClass(), FVector(80, 0, 290), FRotator(-14.0f, 66.0f, 0.0f), SpawnParams))
	{
		if (USpotLightComponent* SpotComp = Cast<USpotLightComponent>(GreenSpot->GetLightComponent()))
		{
			SpotComp->SetMobility(EComponentMobility::Movable);
			SpotComp->SetIntensityUnits(ELightUnits::Candelas);
			SpotComp->SetIntensity(55.0f);
			SpotComp->SetAttenuationRadius(1100.0f);
			SpotComp->SetOuterConeAngle(62.0f);
			SpotComp->SetInnerConeAngle(36.0f);
			SpotComp->SetLightColor(FLinearColor(1.0f, 0.98f, 0.94f));
			SpotComp->SetCastShadows(true);
		}
	}

	// =========================================================================
	// ZONE 2: Thin-Wall (0.5m = 50cm) Anti-Leak Chamber (Centered at X=0, Y=1400)
	// Sunlit exterior hits the 50cm thin wall at X=[-350,-300]; interior MUST stay dark!
	// =========================================================================
	const FVector Z2(0, 1400, 0);
	SpawnBox(TEXT("Z2_Floor"),       Z2 + FVector(0, 0, -25),     FVector(800, 800, 50),  WhiteWall);
	SpawnBox(TEXT("Z2_Ceiling"),     Z2 + FVector(0, 0, 425),     FVector(800, 800, 50),  WhiteWall);
	// EXACT 50cm (0.5m = 1 Voxel, X in [-350, -300]) thin sunlit partition wall, sealed to floor/ceiling!
	SpawnBox(TEXT("Z2_ThinWall"),    Z2 + FVector(-325, 0, 200),  FVector(50, 800, 500),  WhiteWall);
	SpawnBox(TEXT("Z2_BackWall"),    Z2 + FVector(325, 0, 200),   FVector(50, 800, 500),  WhiteWall);
	SpawnBox(TEXT("Z2_SideWallL"),   Z2 + FVector(0, -325, 200),  FVector(800, 50, 500),  WhiteWall);
	SpawnBox(TEXT("Z2_SideWallR"),   Z2 + FVector(0, 325, 200),   FVector(800, 50, 500),  WhiteWall);
	// Bright red/orange exterior floor & sun-blasted reflector right outside the 0.5m thin wall
	SpawnBox(TEXT("Z2_ExteriorSun"), Z2 + FVector(-520, 0, 25),   FVector(350, 700, 50),  FLinearColor(0.95f, 0.35f, 0.05f));
	// Small interior reference pillar inside the dark room
	SpawnBox(TEXT("Z2_InnerBox"),    Z2 + FVector(-80, 100, 75),  FVector(100, 100, 150), WhiteWall);

	// Very dim cool interior reference point light on the far side so geometry silhouette is readable
	if (APointLight* DimBulb = GetWorld()->SpawnActor<APointLight>(APointLight::StaticClass(), Z2 + FVector(210, 0, 310), FRotator::ZeroRotator, SpawnParams))
	{
		if (UPointLightComponent* PL = Cast<UPointLightComponent>(DimBulb->GetLightComponent()))
		{
			PL->SetMobility(EComponentMobility::Movable);
			PL->SetIntensityUnits(ELightUnits::Candelas);
			PL->SetIntensity(1.2f);
			PL->SetAttenuationRadius(520.0f);
			PL->SetLightColor(FLinearColor(0.35f, 0.58f, 1.0f));
			PL->SetCastShadows(true);
		}
	}

	// =========================================================================
	// ZONE 3: Dynamic Moving Object & Sliding Colored Wall (Centered at X=1400, Y=0)
	// =========================================================================
	const FVector Z3(1400, 0, 0);
	SpawnBox(TEXT("Z3_Floor"),     Z3 + FVector(0, 0, -25),     FVector(800, 800, 50),  WhiteWall);
	SpawnBox(TEXT("Z3_Ceiling"),   Z3 + FVector(160, 0, 425),   FVector(480, 800, 50),  WhiteWall);
	SpawnBox(TEXT("Z3_BackWall"),  Z3 + FVector(375, 0, 200),   FVector(50, 800, 450),  WhiteWall);
	SpawnBox(TEXT("Z3_SideWallR"), Z3 + FVector(0, 375, 200),   FVector(800, 50, 450),  WhiteWall);
	SpawnBox(TEXT("Z3_SideWallL"), Z3 + FVector(0, -375, 200),  FVector(800, 50, 450),  WhiteWall);

	// Dynamic sliding vivid orange bounce wall + moving blue occluder block
	DynamicColorWallComp = SpawnBox(TEXT("Z3_DynamicColorWall"), Z3 + FVector(60, -240, 170), FVector(280, 50, 320), FLinearColor(0.95f, 0.36f, 0.03f), true);
	DynamicOccluderComp  = SpawnBox(TEXT("Z3_DynamicOccluder"),  Z3 + FVector(140, 140, 125), FVector(120, 120, 250), FLinearColor(0.12f, 0.52f, 0.95f), true);

	if (APointLight* DynLight = GetWorld()->SpawnActor<APointLight>(APointLight::StaticClass(), Z3 + FVector(-20, -40, 260), FRotator::ZeroRotator, SpawnParams))
	{
		DynamicLightComp = Cast<UPointLightComponent>(DynLight->GetLightComponent());
		if (DynamicLightComp)
		{
			DynamicLightComp->SetMobility(EComponentMobility::Movable);
			DynamicLightComp->SetIntensityUnits(ELightUnits::Candelas);
			DynamicLightComp->SetIntensity(20.0f);
			DynamicLightComp->SetAttenuationRadius(880.0f);
			DynamicLightComp->SetLightColor(FLinearColor(1.0f, 0.95f, 0.85f));
			DynamicLightComp->SetCastShadows(true);
		}
	}

	// =========================================================================
	// ZONE 4: Multi-Pillar Corridor (Centered at X=1400, Y=1400)
	// Sun comes from +Y toward -Y -> pillars on +Y side, sandstone wall on -Y side!
	// Tests PLANE_WEIGHTING Screen Probe upsampling & corner anti-bleeding
	// =========================================================================
	const FVector Z4(1400, 1400, 0);
	SpawnBox(TEXT("Z4_Floor"),     Z4 + FVector(0, 0, -25),     FVector(1200, 550, 50), WhiteWall);
	SpawnBox(TEXT("Z4_Ceiling"),   Z4 + FVector(0, 0, 425),     FVector(1200, 550, 50), WhiteWall);
	SpawnBox(TEXT("Z4_SolidWall"), Z4 + FVector(0, -250, 200),  FVector(1200, 50, 450), FLinearColor(0.88f, 0.68f, 0.42f));
	SpawnBox(TEXT("Z4_EndWall"),   Z4 + FVector(575, 0, 200),   FVector(50, 550, 450),  FLinearColor(0.20f, 0.50f, 0.88f));
	// 4 sunlit corridor pillars along +Y = +210 facing the incoming sun
	for (int32 i = 0; i < 4; ++i)
	{
		const double PX = -360.0 + i * 240.0;
		SpawnBox(FString::Printf(TEXT("Z4_Pillar_%d"), i), Z4 + FVector(PX, 210, 200), FVector(70, 70, 420), WhiteWall);
	}
	// Exterior warm sunlit bounce deck on +Y side outside corridor openings
	SpawnBox(TEXT("Z4_SunDeck"),   Z4 + FVector(0, 480, -25),   FVector(1200, 420, 50), FLinearColor(0.92f, 0.68f, 0.30f));

	UE_LOG(LogBrickGIBench, Display, TEXT("Built 4-zone BrickGI test scene (Cornell, 0.5m ThinWall, Dynamic, Multi-Pillar Corridor)."));
}

void ABrickGITestHarness::ConfigureCamera(const FVector& Location, const FRotator& Rotation, float FOV)
{
	if (!BenchCamera)
	{
		return;
	}
	BenchCamera->SetActorLocationAndRotation(Location, Rotation);
	BenchCamera->GetCameraComponent()->FieldOfView = FOV;
	if (APlayerController* PC = UGameplayStatics::GetPlayerController(GetWorld(), 0))
	{
		PC->SetViewTarget(BenchCamera);
	}
}

void ABrickGITestHarness::ApplyHideOverride()
{
	FString HideStr;
	if (!FParse::Value(FCommandLine::Get(), TEXT("BrickGIHide="), HideStr) || HideStr.IsEmpty())
	{
		return;
	}
	FString Labels;
	for (TActorIterator<AActor> It(GetWorld()); It; ++It)
	{
		AActor* Actor = *It;
		if (!Actor || Actor == this || !Actor->GetActorNameOrLabel().Contains(HideStr))
		{
			continue;
		}
		TInlineComponentArray<ULightComponentBase*> LightComps;
		Actor->GetComponents(LightComps);
		for (ULightComponentBase* LightComp : LightComps)
		{
			if (LightComp)
			{
				LightComp->SetVisibility(false);
			}
		}
		Actor->SetActorHiddenInGame(true);
		Labels += Actor->GetActorNameOrLabel() + TEXT(" ");
	}
	UE_LOG(LogBrickGIBench, Display, TEXT("BrickGIHide '%s' hid: %s"), *HideStr, *Labels);
}

void ABrickGITestHarness::SetCVarInt(const TCHAR* Name, int32 Value)
{
	// -BrickGIOff: the benchmark steps normally (re-)enable BrickGI; with this switch they leave it disabled so the
	// same captures can measure another GI renderer (Lumen, path tracer) on its own.
	if (Value != 0 && FCString::Strcmp(Name, TEXT("r.BrickGI.Enable")) == 0 && FParse::Param(FCommandLine::Get(), TEXT("BrickGIOff")))
	{
		return;
	}
	if (IConsoleVariable* Var = IConsoleManager::Get().FindConsoleVariable(Name))
	{
		Var->Set(Value, ECVF_SetByCode);
	}
}

void ABrickGITestHarness::SetCVarFloat(const TCHAR* Name, float Value)
{
	if (IConsoleVariable* Var = IConsoleManager::Get().FindConsoleVariable(Name))
	{
		Var->Set(Value, ECVF_SetByCode);
	}
}

void ABrickGITestHarness::ExecCmd(const FString& Cmd)
{
	if (UWorld* World = GetWorld())
	{
		if (APlayerController* PC = UGameplayStatics::GetPlayerController(World, 0))
		{
			PC->ConsoleCommand(Cmd, true);
		}
		else if (GEngine)
		{
			GEngine->Exec(World, *Cmd);
		}
	}
}

void ABrickGITestHarness::RequestBenchScreenshot(const FString& Name)
{
	// FScreenshotRequest readback can stall indefinitely while a Metal System Trace is attached (the trace keeps the
	// drawable alive), which leaves xctrace unable to finalize. -BrickGINoScreenshot skips captures for trace-only runs.
	if (FParse::Param(FCommandLine::Get(), TEXT("BrickGINoScreenshot")))
	{
		return;
	}
	// -BrickGIHdrShots: linear HDR (.exr) captures instead of tonemapped 8-bit PNG, for absolute intensity comparisons.
	if (FParse::Param(FCommandLine::Get(), TEXT("BrickGIHdrShots")))
	{
		const FString HdrPath = FPaths::Combine(BenchOutputDir, Name + TEXT(".exr"));
		FScreenshotRequest::RequestScreenshot(HdrPath, false, false, /*bHdrScreenshot*/ true);
		UE_LOG(LogBrickGIBench, Display, TEXT("Requested HDR screenshot: %s"), *HdrPath);
		return;
	}
	const FString FullPath = FPaths::Combine(BenchOutputDir, Name + TEXT(".png"));
	FScreenshotRequest::RequestScreenshot(FullPath, false, false);
	UE_LOG(LogBrickGIBench, Display, TEXT("Requested screenshot: %s"), *FullPath);
}

// Ground-truth incoming-light capture: from sample points in Zone 1, shoot the six faces of a cube with a
// 90-degree FOV (run with a square resolution, e.g. -ResX=512 -ResY=512, and -BrickGIHdrShots for linear EXR).
// Offline, E = sum(L * max(0, n.d) * dOmega) over the six faces gives the true cosine-weighted irradiance
// seen from that point, independent of any GI algorithm.
void ABrickGITestHarness::BuildHemiProbeSequence()
{
	BenchSteps.Reset();

	auto AddStep = [this](const FString& Name, int32 WaitFrames, TFunction<void()> Action)
	{
		BenchSteps.Add({ Name, WaitFrames, MoveTemp(Action) });
	};

	struct FHemiPoint
	{
		const TCHAR* Tag;
		FVector Location;
	};
	const FHemiPoint Points[] = {
		{ TEXT("Wall"), FVector(395.0, 0.0, 250.0) },    // Zone 1 back wall, 5 cm in front of its inner face (x = 400)
		{ TEXT("Ceiling"), FVector(400.0, 0.0, 445.0) },  // Zone 1 ceiling, 5 cm below its inner face (z = 450)
	};
	const FRotator FaceRotations[6] = {
		FRotator(0.0f, 0.0f, 0.0f), FRotator(0.0f, 180.0f, 0.0f), FRotator(0.0f, 90.0f, 0.0f),
		FRotator(0.0f, -90.0f, 0.0f), FRotator(90.0f, 0.0f, 0.0f), FRotator(-90.0f, 0.0f, 0.0f) };

	// -BrickGIHemiDirect: force direct-only scene lighting (first-bounce ground truth). Otherwise the renderer
	// configuration given on the command line (-dpcvars) is kept, so the same probe also measures the incoming
	// light of a scene already lit by Lumen or BrickGI. -BrickGIHemiWarmup=N sets the settle time in frames.
	int32 HemiWarmupFrames = 40;
	FParse::Value(FCommandLine::Get(), TEXT("BrickGIHemiWarmup="), HemiWarmupFrames);

	// -BrickGIJitterCam=x,y,z,pitch,yaw,roll,fov also works here: place the bench camera so that
	// -BrickGIHemiPixel=u,v (0..1 from the top-left) can pick a surface point visible from it.
	FString HemiCamSpec;
	TArray<FString> HemiCamParts;
	if (FParse::Value(FCommandLine::Get(), TEXT("BrickGIJitterCam="), HemiCamSpec, /*bShouldStopOnSeparator*/ false) && HemiCamSpec.ParseIntoArrayWS(HemiCamParts, TEXT(",")) >= 7)
	{
		AddStep(TEXT("Hemi_Camera"), 2, [this, HemiCamParts]()
		{
			ConfigureCamera(
				FVector(FCString::Atof(*HemiCamParts[0]), FCString::Atof(*HemiCamParts[1]), FCString::Atof(*HemiCamParts[2])),
				FRotator(FCString::Atof(*HemiCamParts[3]), FCString::Atof(*HemiCamParts[4]), FCString::Atof(*HemiCamParts[5])),
				FCString::Atof(*HemiCamParts[6]));
		});
	}

	FVector2D HemiPixel(-1.0, -1.0);
	FString HemiPixelSpec;
	TArray<FString> HemiPixelParts;
	if (FParse::Value(FCommandLine::Get(), TEXT("BrickGIHemiPixel="), HemiPixelSpec, /*bShouldStopOnSeparator*/ false) && HemiPixelSpec.ParseIntoArrayWS(HemiPixelParts, TEXT(",")) >= 2)
	{
		HemiPixel = FVector2D(FCString::Atof(*HemiPixelParts[0]), FCString::Atof(*HemiPixelParts[1]));
	}
	const bool bHasHemiPixel = HemiPixel.X >= 0.0 && HemiPixel.Y >= 0.0;

	AddStep(TEXT("Hemi_Warmup"), FMath::Max(1, HemiWarmupFrames), [this]()
	{
		if (FParse::Param(FCommandLine::Get(), TEXT("BrickGIHemiDirect")))
		{
			SetCVarInt(TEXT("r.BrickGI.Enable"), 0);
			SetCVarInt(TEXT("r.DynamicGlobalIlluminationMethod"), 0);
		}
	});

	// With a picked pixel the camera must still be on -BrickGIJitterCam when the pick traces its ray,
	// so the built-in Zone 1 points are skipped in that case.
	if (!bHasHemiPixel)
	for (const FHemiPoint& P : Points)
	{
		for (int32 f = 0; f < 6; ++f)
		{
			AddStep(FString::Printf(TEXT("Hemi_%s_%d"), P.Tag, f), 4, [this, P, f, FaceRotations]()
			{
				ConfigureCamera(P.Location, FaceRotations[f], 90.0f);
				const FRotationMatrix M(FaceRotations[f]);
				const FVector Fwd = M.GetUnitAxis(EAxis::X);
				const FVector Right = M.GetUnitAxis(EAxis::Y);
				const FVector Up = M.GetUnitAxis(EAxis::Z);
				UE_LOG(LogBrickGIBench, Display, TEXT("HEMI_AXES %s %d fwd=%.4f,%.4f,%.4f right=%.4f,%.4f,%.4f up=%.4f,%.4f,%.4f"),
					P.Tag, f, Fwd.X, Fwd.Y, Fwd.Z, Right.X, Right.Y, Right.Z, Up.X, Up.Y, Up.Z);
			});
			AddStep(FString::Printf(TEXT("Hemi_%s_%d_Cap"), P.Tag, f), 4, [this, P, f]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("Hemi_%s_%d"), P.Tag, f));
			});
		}
	}

	if (bHasHemiPixel)
	{
		AddStep(TEXT("Hemi_Pick"), 4, [this, HemiPixel]()
		{
			APlayerController* PC = UGameplayStatics::GetPlayerController(GetWorld(), 0);
			APlayerCameraManager* CamMgr = PC ? PC->PlayerCameraManager : nullptr;
			if (!CamMgr)
			{
				return;
			}
			const FVector CamLoc = CamMgr->GetCameraLocation();
			const FRotator CamRot = CamMgr->GetCameraRotation();
			const FRotationMatrix M(CamRot);
			const float TanHalf = FMath::Tan(FMath::DegreesToRadians(CamMgr->GetFOVAngle() * 0.5f));
			// Square probe viewport (use -ResX=512 -ResY=512): horizontal and vertical half-angles are equal.
			const float X = (HemiPixel.X * 2.0 - 1.0) * TanHalf;
			const float Y = (1.0 - HemiPixel.Y * 2.0) * TanHalf;
			const FVector Dir = (M.GetUnitAxis(EAxis::X) + M.GetUnitAxis(EAxis::Y) * X + M.GetUnitAxis(EAxis::Z) * Y).GetSafeNormal();

			FHitResult Hit;
			FCollisionQueryParams Query(SCENE_QUERY_STAT(BrickGIHemiPick), false);
			// The camera can sit inside a collision volume: step the ray start forward until it leaves it.
			for (float StartOffset = 0.0f; StartOffset <= 300.0f; StartOffset += 20.0f)
			{
				const FVector Start = CamLoc + Dir * StartOffset;
				Hit = FHitResult();
				GetWorld()->LineTraceSingleByChannel(Hit, Start, CamLoc + Dir * 100000.0f, ECC_Visibility, Query);
				if (Hit.bBlockingHit && Hit.Distance > 5.0f)
				{
					break;
				}
				Hit.bBlockingHit = false;
			}
			if (!Hit.bBlockingHit)
			{
				UE_LOG(LogBrickGIBench, Display, TEXT("HEMI_PICK missed."));
				return;
			}
			HemiPickNormal = Hit.ImpactNormal;
			HemiPickLoc = Hit.ImpactPoint + Hit.ImpactNormal * 5.0;
			UE_LOG(LogBrickGIBench, Display, TEXT("HEMI_PICK loc=%.1f,%.1f,%.1f normal=%.4f,%.4f,%.4f distance=%.1f"),
				Hit.ImpactPoint.X, Hit.ImpactPoint.Y, Hit.ImpactPoint.Z, Hit.ImpactNormal.X, Hit.ImpactNormal.Y, Hit.ImpactNormal.Z, Hit.Distance);
		});

		for (int32 f = 0; f < 6; ++f)
		{
			AddStep(FString::Printf(TEXT("Hemi_Pick_%d"), f), 4, [this, f, FaceRotations]()
			{
				ConfigureCamera(HemiPickLoc, FaceRotations[f], 90.0f);
				const FRotationMatrix M(FaceRotations[f]);
				const FVector Fwd = M.GetUnitAxis(EAxis::X);
				const FVector Right = M.GetUnitAxis(EAxis::Y);
				const FVector Up = M.GetUnitAxis(EAxis::Z);
				UE_LOG(LogBrickGIBench, Display, TEXT("HEMI_AXES Pick %d fwd=%.4f,%.4f,%.4f right=%.4f,%.4f,%.4f up=%.4f,%.4f,%.4f"),
					f, Fwd.X, Fwd.Y, Fwd.Z, Right.X, Right.Y, Right.Z, Up.X, Up.Y, Up.Z);
			});
			AddStep(FString::Printf(TEXT("Hemi_Pick_%d_Cap"), f), 4, [this, f]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("Hemi_Pick_%d"), f));
			});
		}
	}

	AddStep(TEXT("Hemi_Finish"), 6, [this]()
	{
		UE_LOG(LogBrickGIBench, Display, TEXT("=== BRICKGI_HEMI_PROBE_COMPLETE (%s) ==="), *FeatureLevelTag);
		FPlatformMisc::RequestExit(false);
	});
}

void ABrickGITestHarness::BuildBenchmarkSequence()
{
	BenchSteps.Reset();

	auto AddStep = [this](const FString& Name, int32 WaitFrames, TFunction<void()> Action)
	{
		BenchSteps.Add({ Name, WaitFrames, MoveTemp(Action) });
	};

	// Warmup at Zone 1 (Cornell Chamber) with Radiosity=0 first so 02_RadOff measures pure 1-bounce cleanly!
	AddStep(TEXT("Warmup_Zone1"), 45, [this]()
	{
		ConfigureCamera(FVector(-320, 0, 195), FRotator(-6.0f, 0.0f, 0.0f), 82.0f);
		SetCVarInt(TEXT("r.BrickGI.Enable"), 1);
		SetCVarInt(TEXT("r.BrickGI.Radiosity"), 0);
		SetCVarInt(TEXT("r.BrickGI.QuarterRate"), 1);
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
	});

	// --- ZONE 1: CORNELL COLOR BLEED + STEADY-STATE GPU PROFILE ---
	AddStep(TEXT("Z1_DumpStats"), 8, [this]()
	{
		ExecCmd(TEXT("BrickGI.DumpStats"));
	});

	AddStep(TEXT("Z1_DirectOnly"), 14, [this]()
	{
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 4);
	});
	AddStep(TEXT("Z1_Cap_DirectOnly"), 6, [this]() { RequestBenchScreenshot(TEXT("01_Z1_Cornell_DirectOnly")); });

	AddStep(TEXT("Z1_BrickGI_RadOff"), 20, [this]()
	{
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
		SetCVarInt(TEXT("r.BrickGI.Radiosity"), 0);
		SetCVarInt(TEXT("r.BrickGI.QuarterRate"), 1);
	});
	AddStep(TEXT("Z1_Profile_RadOff"), 6, [this]()
	{
		UE_LOG(LogBrickGIBench, Display, TEXT("=== PROFILE_MARKER: STEADY_STATE_RADIOSITY_OFF_QUARTER_RATE ==="));
		ExecCmd(TEXT("ProfileGPU"));
		RequestBenchScreenshot(TEXT("02_Z1_Cornell_BrickGI_RadOff"));
	});

	AddStep(TEXT("Z1_BrickGI_RadOn"), 55, [this]()
	{
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
		SetCVarInt(TEXT("r.BrickGI.Radiosity"), 1);
		SetCVarInt(TEXT("r.BrickGI.QuarterRate"), 1);
	});
	AddStep(TEXT("Z1_Profile_RadOn"), 3, [this]()
	{
		UE_LOG(LogBrickGIBench, Display, TEXT("=== PROFILE_MARKER: STEADY_STATE_RADIOSITY_ON_QUARTER_RATE ==="));
		ExecCmd(TEXT("ProfileGPU"));
		RequestBenchScreenshot(TEXT("03_Z1_Cornell_BrickGI_RadOn"));
	});
	AddStep(TEXT("Z1_Cap_RadOn_T3"), 3, [this]() { RequestBenchScreenshot(TEXT("03b_Z1_Cornell_BrickGI_RadOn_T3")); });
	AddStep(TEXT("Z1_Cap_RadOn_T6"), 4, [this]() { RequestBenchScreenshot(TEXT("03c_Z1_Cornell_BrickGI_RadOn_T6")); });

	// Long-horizon convergence check (+45 frames -> proves Radiosity converges monotonically, never explodes/drifts!)
	AddStep(TEXT("Z1_LongHorizonWait"), 45, [this]() {});
	AddStep(TEXT("Z1_Cap_RadOn_LongHorizon"), 4, [this]() { RequestBenchScreenshot(TEXT("03d_Z1_Cornell_RadOn_T55")); });

	AddStep(TEXT("Z1_FullRate_Prep"), 14, [this]()
	{
		SetCVarInt(TEXT("r.BrickGI.QuarterRate"), 0);
	});
	AddStep(TEXT("Z1_Profile_FullRate"), 6, [this]()
	{
		UE_LOG(LogBrickGIBench, Display, TEXT("=== PROFILE_MARKER: STEADY_STATE_RADIOSITY_ON_FULL_RATE ==="));
		ExecCmd(TEXT("ProfileGPU"));
		SetCVarInt(TEXT("r.BrickGI.QuarterRate"), 1);
	});

	// Pure Indirect-Only (DebugView 1) 8 consecutive frames across 2 complete 4-frame QuarterRate cycles!
	AddStep(TEXT("Z1_IndirectOnly"), 16, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
	AddStep(TEXT("Z1_Cap_Indir_T0"), 2, [this]() { RequestBenchScreenshot(TEXT("04_Z1_Cornell_IndirectOnly")); });
	AddStep(TEXT("Z1_Cap_Indir_T1"), 2, [this]() { RequestBenchScreenshot(TEXT("04_Indir_T1")); });
	AddStep(TEXT("Z1_Cap_Indir_T2"), 2, [this]() { RequestBenchScreenshot(TEXT("04_Indir_T2")); });
	AddStep(TEXT("Z1_Cap_Indir_T3"), 2, [this]() { RequestBenchScreenshot(TEXT("04_Indir_T3")); });
	AddStep(TEXT("Z1_Cap_Indir_T4"), 2, [this]() { RequestBenchScreenshot(TEXT("04_Indir_T4")); });
	AddStep(TEXT("Z1_Cap_Indir_T5"), 2, [this]() { RequestBenchScreenshot(TEXT("04_Indir_T5")); });
	AddStep(TEXT("Z1_Cap_Indir_T6"), 2, [this]() { RequestBenchScreenshot(TEXT("04_Indir_T6")); });
	AddStep(TEXT("Z1_Cap_Indir_T7"), 3, [this]() { RequestBenchScreenshot(TEXT("04_Indir_T7")); });

	AddStep(TEXT("Z1_Voxel6Face"), 10, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 2); });
	AddStep(TEXT("Z1_Cap_Voxel6Face"), 5, [this]() { RequestBenchScreenshot(TEXT("05_Z1_Cornell_Voxel6FaceDebug")); });

	AddStep(TEXT("Z1_VoxelNormals"), 8, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 5); });
	AddStep(TEXT("Z1_Cap_VoxelNormals"), 5, [this]() { RequestBenchScreenshot(TEXT("05b_Z1_Cornell_VoxelNormals")); });

	AddStep(TEXT("Z1_ScreenProbes"), 10, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 3); });
	AddStep(TEXT("Z1_Cap_ScreenProbes"), 5, [this]() { RequestBenchScreenshot(TEXT("06_Z1_Cornell_ScreenProbes")); });

	// Camera motion + disocclusion stability sweep inside Zone 1 (DebugView 0)
	AddStep(TEXT("Z1_CamMotion_Start"), 10, [this]()
	{
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
		bAnimateCamMotion = true;
		CamMotionFrame = 0;
	});
	AddStep(TEXT("Z1_CamMotion_CapMid"), 8, [this]() { RequestBenchScreenshot(TEXT("14a_CamMotion_Mid")); });
	AddStep(TEXT("Z1_CamMotion_Stop"), 2, [this]()
	{
		bAnimateCamMotion = false;
		RequestBenchScreenshot(TEXT("14b_CamMotion_End"));
	});
	AddStep(TEXT("Z1_CamMotion_Settle"), 10, [this]() {});
	AddStep(TEXT("Z1_CamMotion_CapSettled"), 4, [this]() { RequestBenchScreenshot(TEXT("14c_CamMotion_Settled")); });

	// --- ZONE 2: THIN-WALL 0.5m ANTI-LEAK (Inside dark room looking at 0.5m sunlit wall) ---
	AddStep(TEXT("Z2_MoveCam_Direct"), 18, [this]()
	{
		// Camera inside dark room at X=+180 looking straight at the 50cm thin wall at X=-300
		ConfigureCamera(FVector(180, 1400, 180), FRotator(-6.0f, 180.0f, 0.0f), 82.0f);
		SetCVarInt(TEXT("r.BrickGI.Radiosity"), 1);
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 4);
	});
	AddStep(TEXT("Z2_Cap_Direct"), 6, [this]() { RequestBenchScreenshot(TEXT("07_Z2_ThinWall_DirectOnly")); });

	AddStep(TEXT("Z2_BrickGI"), 18, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });
	AddStep(TEXT("Z2_Cap_BrickGI"), 6, [this]() { RequestBenchScreenshot(TEXT("08_Z2_ThinWall_BrickGI_AntiLeak")); });

	AddStep(TEXT("Z2_IndirectOnly"), 12, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
	AddStep(TEXT("Z2_Cap_IndirectOnly"), 6, [this]() { RequestBenchScreenshot(TEXT("09_Z2_ThinWall_IndirectOnly")); });

	AddStep(TEXT("Z2_Voxel6Face"), 8, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 2); });
	AddStep(TEXT("Z2_Cap_Voxel6Face"), 5, [this]() { RequestBenchScreenshot(TEXT("09b_Z2_ThinWall_Voxel6FaceDebug")); });

	AddStep(TEXT("Z2_VoxelNormals"), 8, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 5); });
	AddStep(TEXT("Z2_Cap_VoxelNormals"), 5, [this]() { RequestBenchScreenshot(TEXT("09c_Z2_ThinWall_VoxelNormals")); });

	// --- ZONE 3: DYNAMIC MOVING OBJECTS + LIVE RE-VOXELIZATION PROFILE ---
	AddStep(TEXT("Z3_BeforeMove"), 22, [this]()
	{
		ConfigureCamera(FVector(1100, 0, 185), FRotator(-7.0f, 0.0f, 0.0f), 82.0f);
		SetCVarInt(TEXT("r.BrickGI.Radiosity"), 1);
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
	});
	AddStep(TEXT("Z3_Cap_Before"), 5, [this]() { RequestBenchScreenshot(TEXT("10_Z3_Dynamic_BeforeMove")); });
	AddStep(TEXT("Z3_Before_Indir"), 8, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
	AddStep(TEXT("Z3_Cap_Before_Indir"), 5, [this]() { RequestBenchScreenshot(TEXT("10b_Z3_Before_IndirectOnly")); SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });

	AddStep(TEXT("Z3_AnimateAndProfile"), 12, [this]()
	{
		bAnimateDynamic = true;
	});
	AddStep(TEXT("Z3_Profile_DynamicActive"), 4, [this]()
	{
		UE_LOG(LogBrickGIBench, Display, TEXT("=== PROFILE_MARKER: DYNAMIC_REVOXELIZE_ACTIVE ==="));
		ExecCmd(TEXT("ProfileGPU"));
	});
	AddStep(TEXT("Z3_SettleAfterMove"), 26, [this]()
	{
		bAnimateDynamic = false;
		if (DynamicColorWallComp)
		{
			DynamicColorWallComp->SetWorldLocation(FVector(1400 + 40, 240, 180));
		}
		if (DynamicOccluderComp)
		{
			DynamicOccluderComp->SetWorldLocation(FVector(1400 + 80, -140, 125));
		}
	});
	AddStep(TEXT("Z3_Cap_After"), 5, [this]() { RequestBenchScreenshot(TEXT("11_Z3_Dynamic_AfterMove")); });
	AddStep(TEXT("Z3_After_Indir"), 8, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
	AddStep(TEXT("Z3_Cap_After_Indir"), 5, [this]() { RequestBenchScreenshot(TEXT("11b_Z3_After_IndirectOnly")); SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });

	// --- ZONE 4: MULTI-PILLAR CORRIDOR (PLANE_WEIGHTING Upsampling) ---
	AddStep(TEXT("Z4_Direct"), 18, [this]()
	{
		ConfigureCamera(FVector(920, 1420, 175), FRotator(-4.0f, 0.0f, 0.0f), 78.0f);
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 4);
	});
	AddStep(TEXT("Z4_Cap_Direct"), 6, [this]() { RequestBenchScreenshot(TEXT("12_Z4_Corridor_DirectOnly")); });

	AddStep(TEXT("Z4_BrickGI"), 18, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });
	AddStep(TEXT("Z4_Cap_BrickGI"), 6, [this]() { RequestBenchScreenshot(TEXT("13_Z4_Corridor_BrickGI")); });

	AddStep(TEXT("Z4_FinalStats_Exit"), 10, [this]()
	{
		ExecCmd(TEXT("BrickGI.DumpStats"));
		UE_LOG(LogBrickGIBench, Display, TEXT("=== BRICKGI_BENCHMARK_COMPLETE (%s) ==="), *FeatureLevelTag);
		FPlatformMisc::RequestExit(false);
	});
}

void ABrickGITestHarness::BuildVoxelRTABSequence()
{
	BenchSteps.Reset();

	auto AddStep = [this](const FString& Name, int32 WaitFrames, TFunction<void()> Action)
	{
		BenchSteps.Add({ Name, WaitFrames, MoveTemp(Action) });
	};

	// Warmup & full voxelization on Zone 1 (populates both legacy OpacityAtlas AND VoxelRT 256KB BrickVoxelBitMask)
	AddStep(TEXT("AB_Warmup"), 65, [this]()
	{
		ConfigureCamera(FVector(-320, 0, 195), FRotator(-6.0f, 0.0f, 0.0f), 82.0f);
		SetCVarInt(TEXT("r.BrickGI.Enable"), 1);
		SetCVarInt(TEXT("r.BrickGI.Radiosity"), 1);
		SetCVarInt(TEXT("r.BrickGI.QuarterRate"), 1);
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
		SetCVarInt(TEXT("r.BrickGI.HDDAOpt"), 0);
		SetCVarInt(TEXT("r.BrickGI.LightingBricksPerFrame"), 32);
		SetCVarInt(TEXT("r.BrickGI.RadiosityRays"), 16);
	});

	AddStep(TEXT("AB_DumpStats"), 6, [this]() { ExecCmd(TEXT("BrickGI.DumpStats")); });

	// ---- CONDITION 1: ZONE 1 STANDARD LOAD (32 Bricks, 16 RadRays, QuarterRate=1) ----
	for (int32 Opt = 0; Opt <= 1; ++Opt)
	{
		AddStep(FString::Printf(TEXT("AB_Z1_Std_Opt%d_Prep"), Opt), 20, [this, Opt]()
		{
			SetCVarInt(TEXT("r.BrickGI.HDDAOpt"), Opt);
			SetCVarInt(TEXT("r.BrickGI.LightingBricksPerFrame"), 32);
			SetCVarInt(TEXT("r.BrickGI.RadiosityRays"), 16);
			SetCVarInt(TEXT("r.BrickGI.QuarterRate"), 1);
			SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
		});
		for (int32 s = 1; s <= 3; ++s)
		{
			AddStep(FString::Printf(TEXT("AB_Z1_Std_Opt%d_Prof%d"), Opt, s), 6, [this, Opt, s]()
			{
				UE_LOG(LogBrickGIBench, Display, TEXT("=== AB_MARKER: Z1_STD_OPT%d_S%d ==="), Opt, s);
				ExecCmd(TEXT("ProfileGPU"));
			});
		}
		AddStep(FString::Printf(TEXT("AB_Z1_Opt%d_CapFinal"), Opt), 4, [this, Opt]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("AB_Z1_Opt%d_Final"), Opt));
		});
		AddStep(FString::Printf(TEXT("AB_Z1_Opt%d_Indir"), Opt), 10, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
		AddStep(FString::Printf(TEXT("AB_Z1_Opt%d_CapIndir"), Opt), 4, [this, Opt]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("AB_Z1_Opt%d_Indirect"), Opt));
		});
		AddStep(FString::Printf(TEXT("AB_Z1_Opt%d_Heat"), Opt), 8, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 6); });
		AddStep(FString::Printf(TEXT("AB_Z1_Opt%d_CapHeat"), Opt), 4, [this, Opt]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("AB_Z1_Opt%d_ItersHeatmap"), Opt));
		});
		AddStep(FString::Printf(TEXT("AB_Z1_Opt%d_ExitHeat"), Opt), 4, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });
	}

	// ---- CONDITION 2: ZONE 1 HIGH-RAY STRESS (64 Bricks, 32 RadRays, FullRate=0 -> ~450K rays/frame!) ----
	for (int32 Opt = 0; Opt <= 1; ++Opt)
	{
		AddStep(FString::Printf(TEXT("AB_Z1_Stress_Opt%d_Prep"), Opt), 14, [this, Opt]()
		{
			SetCVarInt(TEXT("r.BrickGI.HDDAOpt"), Opt);
			SetCVarInt(TEXT("r.BrickGI.LightingBricksPerFrame"), 64);
			SetCVarInt(TEXT("r.BrickGI.RadiosityRays"), 32);
			SetCVarInt(TEXT("r.BrickGI.QuarterRate"), 0);
			SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
		});
		for (int32 s = 1; s <= 3; ++s)
		{
			AddStep(FString::Printf(TEXT("AB_Z1_Stress_Opt%d_Prof%d"), Opt, s), 6, [this, Opt, s]()
			{
				UE_LOG(LogBrickGIBench, Display, TEXT("=== AB_MARKER: Z1_STRESS_OPT%d_S%d ==="), Opt, s);
				ExecCmd(TEXT("ProfileGPU"));
			});
		}
	}

	// ---- CONDITION 3: ZONE 4 CORRIDOR HIGH-RAY STRESS (Deep multi-pillar + open sky rays) ----
	AddStep(TEXT("AB_Z4_Move"), 16, [this]()
	{
		ConfigureCamera(FVector(920, 1420, 175), FRotator(-4.0f, 0.0f, 0.0f), 78.0f);
	});
	for (int32 Opt = 0; Opt <= 1; ++Opt)
	{
		AddStep(FString::Printf(TEXT("AB_Z4_Stress_Opt%d_Prep"), Opt), 14, [this, Opt]()
		{
			SetCVarInt(TEXT("r.BrickGI.HDDAOpt"), Opt);
			SetCVarInt(TEXT("r.BrickGI.LightingBricksPerFrame"), 64);
			SetCVarInt(TEXT("r.BrickGI.RadiosityRays"), 32);
			SetCVarInt(TEXT("r.BrickGI.QuarterRate"), 0);
			SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
		});
		for (int32 s = 1; s <= 3; ++s)
		{
			AddStep(FString::Printf(TEXT("AB_Z4_Stress_Opt%d_Prof%d"), Opt, s), 6, [this, Opt, s]()
			{
				UE_LOG(LogBrickGIBench, Display, TEXT("=== AB_MARKER: Z4_STRESS_OPT%d_S%d ==="), Opt, s);
				ExecCmd(TEXT("ProfileGPU"));
			});
		}
		AddStep(FString::Printf(TEXT("AB_Z4_Opt%d_CapFinal"), Opt), 4, [this, Opt]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("AB_Z4_Opt%d_Final"), Opt));
		});
		AddStep(FString::Printf(TEXT("AB_Z4_Opt%d_Heat"), Opt), 8, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 6); });
		AddStep(FString::Printf(TEXT("AB_Z4_Opt%d_CapHeat"), Opt), 4, [this, Opt]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("AB_Z4_Opt%d_ItersHeatmap"), Opt));
		});
		AddStep(FString::Printf(TEXT("AB_Z4_Opt%d_ExitHeat"), Opt), 4, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });
	}

	// ---- SANITY: ZONE 2 0.5m THIN-WALL ANTI-LEAK WITH OPT=1 ----
	AddStep(TEXT("AB_Z2_Opt1_Prep"), 18, [this]()
	{
		ConfigureCamera(FVector(180, 1400, 180), FRotator(-6.0f, 180.0f, 0.0f), 82.0f);
		SetCVarInt(TEXT("r.BrickGI.HDDAOpt"), 1);
		SetCVarInt(TEXT("r.BrickGI.LightingBricksPerFrame"), 32);
		SetCVarInt(TEXT("r.BrickGI.RadiosityRays"), 16);
		SetCVarInt(TEXT("r.BrickGI.QuarterRate"), 1);
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
	});
	AddStep(TEXT("AB_Z2_Opt1_Cap"), 4, [this]() { RequestBenchScreenshot(TEXT("AB_Z2_Opt1_AntiLeak")); });

	AddStep(TEXT("AB_Finish"), 6, [this]()
	{
		ExecCmd(TEXT("BrickGI.DumpStats"));
		UE_LOG(LogBrickGIBench, Display, TEXT("=== BRICKGI_AB_COMPLETE (%s) ==="), *FeatureLevelTag);
		FPlatformMisc::RequestExit(false);
	});
}

void ABrickGITestHarness::SpawnCurvedNormalDetailProps()
{
	auto SpawnProp = [this](const FString& Label, UStaticMesh* Mesh, const FVector& Loc, const FVector& Scale)
	{
		if (!Mesh) return;
		UStaticMeshComponent* Comp = NewObject<UStaticMeshComponent>(this, *Label);
		Comp->SetStaticMesh(Mesh);
		Comp->SetMobility(EComponentMobility::Movable);
		Comp->SetWorldLocation(Loc);
		Comp->SetWorldScale3D(Scale);
		Comp->SetCastShadow(true);
		if (BaseShapeMat)
		{
			UMaterialInstanceDynamic* MID = UMaterialInstanceDynamic::Create(BaseShapeMat, this);
			MID->SetVectorParameterValue(TEXT("Color"), FLinearColor(0.85f, 0.85f, 0.85f));
			MID->SetScalarParameterValue(TEXT("Roughness"), 0.92f);
			Comp->SetMaterial(0, MID);
		}
		Comp->AttachToComponent(RootComponent, FAttachmentTransformRules::KeepWorldTransform);
		Comp->RegisterComponent();
	};

	// Central matte white sphere + twin fine cylinders right between Zone 1 red (-Y) & green (+Y) walls
	// Tests full 180-degree directional normal shading within small Screen Probe tiles!
	SpawnProp(TEXT("Brixel_CenterSphere"), SphereMesh, FVector(20.0, 0.0, 155.0), FVector(1.35, 1.35, 1.35));
	SpawnProp(TEXT("Brixel_CylL"), CylinderMesh, FVector(-55.0, -45.0, 95.0), FVector(0.32, 0.32, 1.70));
	SpawnProp(TEXT("Brixel_CylR"), CylinderMesh, FVector(-55.0,  45.0, 95.0), FVector(0.32, 0.32, 1.70));
}

void ABrickGITestHarness::SpawnSubProbeReliefProps()
{
	if (!CubeMesh) return;

	// High-frequency sub-probe (+/-45 deg alternating facets, ~6.9px per facet / 13.9px period at Dist=225cm,
	// strictly incommensurate with the 16px Screen Probe grid) placed under Zone 1 ceiling (X=320, Z=220)
	// in indirect shadow between Red (-Y) & Green (+Y) walls. Mid-gray albedo (0.45) avoids ACES clipping.
	const double SideCm = 2.6;
	const double StepYCm = SideCm * 1.41421356; // 3.677 cm per sawtooth tooth
	for (int32 i = -16; i <= 16; ++i)
	{
		const FString Label = FString::Printf(TEXT("Brixel_ReliefRib_%d"), i + 16);
		UStaticMeshComponent* Comp = NewObject<UStaticMeshComponent>(this, *Label);
		Comp->SetStaticMesh(CubeMesh);
		Comp->SetMobility(EComponentMobility::Movable);
		Comp->SetWorldLocation(FVector(320.0, double(i) * StepYCm, 220.0));
		Comp->SetWorldRotation(FRotator(0.0f, 45.0f, 0.0f));
		Comp->SetWorldScale3D(FVector(SideCm / 100.0, SideCm / 100.0, 1.60));
		Comp->SetCastShadow(true);
		if (BaseShapeMat)
		{
			UMaterialInstanceDynamic* MID = UMaterialInstanceDynamic::Create(BaseShapeMat, this);
			MID->SetVectorParameterValue(TEXT("Color"), FLinearColor(0.45f, 0.45f, 0.45f));
			MID->SetScalarParameterValue(TEXT("Roughness"), 0.94f);
			Comp->SetMaterial(0, MID);
		}
		Comp->AttachToComponent(RootComponent, FAttachmentTransformRules::KeepWorldTransform);
		Comp->RegisterComponent();
	}
}

void ABrickGITestHarness::BuildBrixelizerABSequence(bool bOctaSuite)
{
	BenchSteps.Reset();

	auto AddStep = [this](const FString& Name, int32 WaitFrames, TFunction<void()> Action)
	{
		BenchSteps.Add({ Name, WaitFrames, MoveTemp(Action) });
	};

	// Directional-probe mode switch: the Brixelizer suite toggles L1 SH, the Octa suite (Spec 004)
	// toggles the direction-level atlas instead. Both suites keep the other directional mode off.
	auto ApplyDir = [this, bOctaSuite](int32 Dir)
	{
		SetCVarInt(TEXT("r.BrickGI.L1SH"), bOctaSuite ? 0 : Dir);
		SetCVarInt(TEXT("r.BrickGI.Octa"), bOctaSuite ? Dir : 0);
	};

	// Warmup Zone 1 Cornell Box so multi-bounce BrickGI radiosity is 100% converged
	AddStep(TEXT("Brixel_Warmup"), 55, [this, ApplyDir]()
	{
		ConfigureCamera(FVector(-320, 0, 195), FRotator(-6.0f, 0.0f, 0.0f), 82.0f);
		SetCVarInt(TEXT("r.BrickGI.Enable"), 1);
		SetCVarInt(TEXT("r.BrickGI.Radiosity"), 1);
		SetCVarInt(TEXT("r.BrickGI.QuarterRate"), 1);
		SetCVarInt(TEXT("r.BrickGI.HDDAOpt"), 1);
		ApplyDir(0);
		SetCVarInt(TEXT("r.BrickGI.HalfRes"), 0);
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
	});

	struct FBrixelMode
	{
		const TCHAR* Tag;
		int32 L1SH;
		int32 HalfRes;
	};
	const FBrixelMode Modes[4] = {
		{ TEXT("M0_Base"), 0, 0 },
		{ bOctaSuite ? TEXT("M1_Octa") : TEXT("M1_L1SH"), 1, 0 },
		{ TEXT("M2_Half"), 0, 1 },
		{ bOctaSuite ? TEXT("M3_OctaHalf") : TEXT("M3_FullOpt"), 1, 1 }
	};

	// ---- PART A: ZONE 1 CORNELL 4-WAY ABLATION (VRAM + ProfileGPU + Visual Parity) ----
	for (const FBrixelMode& M : Modes)
	{
		const FString Tag(M.Tag);
		const int32 L1 = M.L1SH;
		const int32 HR = M.HalfRes;
		AddStep(FString::Printf(TEXT("Z1_%s_Prep"), *Tag), 24, [this, ApplyDir, L1, HR]()
		{
			ApplyDir(L1);
			SetCVarInt(TEXT("r.BrickGI.HalfRes"), HR);
			SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
		});
		AddStep(FString::Printf(TEXT("Z1_%s_Stats"), *Tag), 4, [this, Tag]()
		{
			UE_LOG(LogBrickGIBench, Display, TEXT("=== BRIXEL_VRAM_MARKER: %s ==="), *Tag);
			ExecCmd(TEXT("BrickGI.DumpStats"));
		});
		for (int32 s = 1; s <= 3; ++s)
		{
			AddStep(FString::Printf(TEXT("Z1_%s_Prof%d"), *Tag, s), 6, [this, Tag, s]()
			{
				UE_LOG(LogBrickGIBench, Display, TEXT("=== BRIXEL_MARKER: Z1_%s_S%d ==="), *Tag, s);
				ExecCmd(TEXT("ProfileGPU"));
			});
		}
		AddStep(FString::Printf(TEXT("Z1_%s_CapFinal"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Z1_Final"), *Tag));
		});
		AddStep(FString::Printf(TEXT("Z1_%s_Indir"), *Tag), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
		AddStep(FString::Printf(TEXT("Z1_%s_CapIndir"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Z1_Indirect"), *Tag));
		});
		AddStep(FString::Printf(TEXT("Z1_%s_ExitIndir"), *Tag), 4, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });
	}

	// ---- PART B: TEMPORAL STABILITY CHECK ON M3_FullOpt (8 consecutive frames, DebugView 1) ----
	AddStep(TEXT("M3_Stab_Prep"), 16, [this, ApplyDir]()
	{
		ApplyDir(1);
		SetCVarInt(TEXT("r.BrickGI.HalfRes"), 1);
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 1);
	});
	for (int32 t = 0; t < 8; ++t)
	{
		AddStep(FString::Printf(TEXT("M3_Stab_T%d"), t), 2, [this, t]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("M3_Stab_T%d"), t));
		});
	}
	AddStep(TEXT("M3_Stab_Exit"), 4, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });

	// ---- PART C: CURVED-NORMAL DIRECTIONAL DETAIL TEST (M0_Base vs M1_L1SH vs M3_FullOpt) ----
	AddStep(TEXT("Curved_Spawn"), 14, [this]()
	{
		SpawnCurvedNormalDetailProps();
		ConfigureCamera(FVector(-250, 0, 165), FRotator(-6.0f, 0.0f, 0.0f), 74.0f);
	});
	const FBrixelMode CurvedModes[3] = {
		{ TEXT("M0_Base"), 0, 0 },
		{ bOctaSuite ? TEXT("M1_Octa") : TEXT("M1_L1SH"), 1, 0 },
		{ bOctaSuite ? TEXT("M3_OctaHalf") : TEXT("M3_FullOpt"), 1, 1 }
	};
	for (const FBrixelMode& M : CurvedModes)
	{
		const FString Tag(M.Tag);
		const int32 L1 = M.L1SH;
		const int32 HR = M.HalfRes;
		AddStep(FString::Printf(TEXT("Curved_%s_Prep"), *Tag), 22, [this, ApplyDir, L1, HR]()
		{
			ApplyDir(L1);
			SetCVarInt(TEXT("r.BrickGI.HalfRes"), HR);
			SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
		});
		AddStep(FString::Printf(TEXT("Curved_%s_CapFinal"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Curved_Final"), *Tag));
		});
		AddStep(FString::Printf(TEXT("Curved_%s_Indir"), *Tag), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
		AddStep(FString::Printf(TEXT("Curved_%s_CapIndir"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Curved_Indirect"), *Tag));
		});
		AddStep(FString::Printf(TEXT("Curved_%s_ExitIndir"), *Tag), 4, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });
	}

	// ---- PART C.5: SUB-PROBE HIGH-FREQUENCY CORRUGATED RELIEF TEST (~6.9px facets < 16px probe) ----
	AddStep(TEXT("Relief_Spawn"), 14, [this]()
	{
		SpawnSubProbeReliefProps();
		ConfigureCamera(FVector(95, 0, 220), FRotator(0.0f, 0.0f, 0.0f), 74.0f);
	});
	for (const FBrixelMode& M : CurvedModes)
	{
		const FString Tag(M.Tag);
		const int32 L1 = M.L1SH;
		const int32 HR = M.HalfRes;
		AddStep(FString::Printf(TEXT("Relief_%s_Prep"), *Tag), 22, [this, ApplyDir, L1, HR]()
		{
			ApplyDir(L1);
			SetCVarInt(TEXT("r.BrickGI.HalfRes"), HR);
			SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
		});
		AddStep(FString::Printf(TEXT("Relief_%s_CapFinal"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Relief_Final"), *Tag));
		});
		AddStep(FString::Printf(TEXT("Relief_%s_Indir"), *Tag), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
		AddStep(FString::Printf(TEXT("Relief_%s_CapIndir"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Relief_Indirect"), *Tag));
		});
		AddStep(FString::Printf(TEXT("Relief_%s_ExitIndir"), *Tag), 4, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });
	}

	// ---- PART D: ZONE 4 MULTI-PILLAR CORRIDOR (4-Way Ablation ProfileGPU + Edge Parity) ----
	AddStep(TEXT("Z4_Move"), 16, [this]()
	{
		ConfigureCamera(FVector(920, 1420, 175), FRotator(-4.0f, 0.0f, 0.0f), 78.0f);
	});
	for (const FBrixelMode& M : Modes)
	{
		const FString Tag(M.Tag);
		const int32 L1 = M.L1SH;
		const int32 HR = M.HalfRes;
		AddStep(FString::Printf(TEXT("Z4_%s_Prep"), *Tag), 20, [this, ApplyDir, L1, HR]()
		{
			ApplyDir(L1);
			SetCVarInt(TEXT("r.BrickGI.HalfRes"), HR);
			SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
		});
		for (int32 s = 1; s <= 3; ++s)
		{
			AddStep(FString::Printf(TEXT("Z4_%s_Prof%d"), *Tag, s), 6, [this, Tag, s]()
			{
				UE_LOG(LogBrickGIBench, Display, TEXT("=== BRIXEL_MARKER: Z4_%s_S%d ==="), *Tag, s);
				ExecCmd(TEXT("ProfileGPU"));
			});
		}
		AddStep(FString::Printf(TEXT("Z4_%s_CapFinal"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Z4_Final"), *Tag));
		});
		AddStep(FString::Printf(TEXT("Z4_%s_Indir"), *Tag), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
		AddStep(FString::Printf(TEXT("Z4_%s_CapIndir"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Z4_Indirect"), *Tag));
		});
		AddStep(FString::Printf(TEXT("Z4_%s_ExitIndir"), *Tag), 4, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });
	}

	// ---- PART E: ZONE 2 0.5m THIN-WALL ANTI-LEAK WITH M3_FullOpt ----
	AddStep(TEXT("Z2_M3_Prep"), 20, [this, ApplyDir]()
	{
		ConfigureCamera(FVector(180, 1400, 180), FRotator(-6.0f, 180.0f, 0.0f), 82.0f);
		ApplyDir(1);
		SetCVarInt(TEXT("r.BrickGI.HalfRes"), 1);
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
	});
	AddStep(TEXT("Z2_M3_Cap"), 4, [this]() { RequestBenchScreenshot(TEXT("M3_FullOpt_Z2_AntiLeak")); });

	AddStep(TEXT("Brixel_Finish"), 6, [this]()
	{
		ExecCmd(TEXT("BrickGI.DumpStats"));
		UE_LOG(LogBrickGIBench, Display, TEXT("=== BRICKGI_BRIXEL_AB_COMPLETE (%s) ==="), *FeatureLevelTag);
		FPlatformMisc::RequestExit(false);
	});
}

void ABrickGITestHarness::BuildOctaOptABSequence()
{
	BenchSteps.Reset();

	auto AddStep = [this](const FString& Name, int32 WaitFrames, TFunction<void()> Action)
	{
		BenchSteps.Add({ Name, WaitFrames, MoveTemp(Action) });
	};

	struct FOctaOptMode
	{
		const TCHAR* Tag;
		int32 Octa;
		int32 HalfRes;
		int32 SHConv;
		int32 Stoch;
	};
	const FOctaOptMode Modes[6] = {
		{ TEXT("M0_Base"),     0, 0, 0, 0 },
		{ TEXT("O0_OctaV2"),   1, 0, 0, 0 },
		{ TEXT("O1_SHConv"),   1, 0, 1, 0 },
		{ TEXT("O2_Stoch"),    1, 0, 0, 1 },
		{ TEXT("O3_BothFull"), 1, 0, 1, 1 },
		{ TEXT("O4_BothHalf"), 1, 1, 1, 1 }
	};

	auto ApplyMode = [this](const FOctaOptMode& M)
	{
		SetCVarInt(TEXT("r.BrickGI.L1SH"), 0);
		SetCVarInt(TEXT("r.BrickGI.Octa"), M.Octa);
		SetCVarInt(TEXT("r.BrickGI.HalfRes"), M.HalfRes);
		SetCVarInt(TEXT("r.BrickGI.OctaSHConv"), M.SHConv);
		SetCVarInt(TEXT("r.BrickGI.OctaStochastic"), M.Stoch);
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
	};

	// Warmup Zone 1 Cornell Box
	AddStep(TEXT("OctaOpt_Warmup"), 55, [this, ApplyMode, M0 = Modes[0]]()
	{
		ConfigureCamera(FVector(-320, 0, 195), FRotator(-6.0f, 0.0f, 0.0f), 82.0f);
		SetCVarInt(TEXT("r.BrickGI.Enable"), 1);
		SetCVarInt(TEXT("r.BrickGI.Radiosity"), 1);
		SetCVarInt(TEXT("r.BrickGI.QuarterRate"), 1);
		SetCVarInt(TEXT("r.BrickGI.HDDAOpt"), 1);
		ApplyMode(M0);
	});

	// ---- PART A: ZONE 1 6-WAY ABLATION ----
	for (const FOctaOptMode& M : Modes)
	{
		const FString Tag(M.Tag);
		AddStep(FString::Printf(TEXT("Z1_%s_Prep"), *Tag), 24, [ApplyMode, M]() { ApplyMode(M); });
		for (int32 s = 1; s <= 3; ++s)
		{
			AddStep(FString::Printf(TEXT("Z1_%s_Prof%d"), *Tag, s), 6, [this, Tag, s]()
			{
				UE_LOG(LogBrickGIBench, Display, TEXT("=== BRIXEL_MARKER: Z1_%s_S%d ==="), *Tag, s);
				ExecCmd(TEXT("ProfileGPU"));
			});
		}
		AddStep(FString::Printf(TEXT("Z1_%s_CapFinal"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Z1_Final"), *Tag));
		});
		AddStep(FString::Printf(TEXT("Z1_%s_Indir"), *Tag), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
		AddStep(FString::Printf(TEXT("Z1_%s_CapIndir"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Z1_Indirect"), *Tag));
		});
		AddStep(FString::Printf(TEXT("Z1_%s_ExitIndir"), *Tag), 4, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });
	}

	// ---- PART B: TEMPORAL STABILITY (8 frames each on O2_Stoch & O4_BothHalf, DebugView 1) ----
	const FOctaOptMode StabModes[2] = { Modes[3], Modes[5] };
	for (const FOctaOptMode& SM : StabModes)
	{
		const FString Tag(SM.Tag);
		AddStep(FString::Printf(TEXT("%s_Stab_Prep"), *Tag), 20, [this, ApplyMode, SM]()
		{
			ApplyMode(SM);
			SetCVarInt(TEXT("r.BrickGI.DebugView"), 1);
		});
		for (int32 t = 0; t < 8; ++t)
		{
			AddStep(FString::Printf(TEXT("%s_Stab_T%d"), *Tag, t), 2, [this, Tag, t]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("%s_Stab_T%d"), *Tag, t));
			});
		}
		AddStep(FString::Printf(TEXT("%s_Stab_Exit"), *Tag), 4, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });
	}

	// ---- PART C: CURVED SPHERE + SUB-PROBE RELIEF ----
	const FOctaOptMode DetailModes[5] = { Modes[0], Modes[1], Modes[2], Modes[4], Modes[5] };
	AddStep(TEXT("Curved_Spawn"), 14, [this]()
	{
		SpawnCurvedNormalDetailProps();
		ConfigureCamera(FVector(-250, 0, 165), FRotator(-6.0f, 0.0f, 0.0f), 74.0f);
	});
	for (const FOctaOptMode& M : DetailModes)
	{
		const FString Tag(M.Tag);
		AddStep(FString::Printf(TEXT("Curved_%s_Prep"), *Tag), 22, [ApplyMode, M]() { ApplyMode(M); });
		AddStep(FString::Printf(TEXT("Curved_%s_Indir"), *Tag), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
		AddStep(FString::Printf(TEXT("Curved_%s_CapIndir"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Curved_Indirect"), *Tag));
		});
		AddStep(FString::Printf(TEXT("Curved_%s_ExitIndir"), *Tag), 4, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });
	}

	AddStep(TEXT("Relief_Spawn"), 14, [this]()
	{
		SpawnSubProbeReliefProps();
		ConfigureCamera(FVector(95, 0, 220), FRotator(0.0f, 0.0f, 0.0f), 74.0f);
	});
	for (const FOctaOptMode& M : DetailModes)
	{
		const FString Tag(M.Tag);
		AddStep(FString::Printf(TEXT("Relief_%s_Prep"), *Tag), 22, [ApplyMode, M]() { ApplyMode(M); });
		AddStep(FString::Printf(TEXT("Relief_%s_CapFinal"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Relief_Final"), *Tag));
		});
	}

	// ---- PART D: ZONE 4 6-WAY ABLATION ----
	AddStep(TEXT("Z4_Move"), 16, [this]()
	{
		ConfigureCamera(FVector(920, 1420, 175), FRotator(-4.0f, 0.0f, 0.0f), 78.0f);
	});
	for (const FOctaOptMode& M : Modes)
	{
		const FString Tag(M.Tag);
		AddStep(FString::Printf(TEXT("Z4_%s_Prep"), *Tag), 20, [ApplyMode, M]() { ApplyMode(M); });
		for (int32 s = 1; s <= 3; ++s)
		{
			AddStep(FString::Printf(TEXT("Z4_%s_Prof%d"), *Tag, s), 6, [this, Tag, s]()
			{
				UE_LOG(LogBrickGIBench, Display, TEXT("=== BRIXEL_MARKER: Z4_%s_S%d ==="), *Tag, s);
				ExecCmd(TEXT("ProfileGPU"));
			});
		}
		AddStep(FString::Printf(TEXT("Z4_%s_CapFinal"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Z4_Final"), *Tag));
		});
	}

	// ---- PART E: ZONE 2 ANTI-LEAK ON O4_BothHalf ----
	AddStep(TEXT("Z2_O4_Prep"), 20, [this, ApplyMode, M5 = Modes[5]]()
	{
		ConfigureCamera(FVector(180, 1400, 180), FRotator(-6.0f, 180.0f, 0.0f), 82.0f);
		ApplyMode(M5);
	});
	AddStep(TEXT("Z2_O4_Cap"), 4, [this]() { RequestBenchScreenshot(TEXT("O4_BothHalf_Z2_AntiLeak")); });

	AddStep(TEXT("OctaOpt_Finish"), 6, [this]()
	{
		ExecCmd(TEXT("BrickGI.DumpStats"));
		UE_LOG(LogBrickGIBench, Display, TEXT("=== BRICKGI_OCTAOPT_AB_COMPLETE (%s) ==="), *FeatureLevelTag);
		FPlatformMisc::RequestExit(false);
	});
}

void ABrickGITestHarness::BuildAdaptiveABSequence()
{
	BenchSteps.Reset();
	auto AddStep = [this](const FString& Name, int32 WaitFrames, TFunction<void()> Action)
	{
		BenchSteps.Add({ Name, WaitFrames, MoveTemp(Action) });
	};

	struct FAdaptiveMode
	{
		const TCHAR* Tag;
		int32 Octa;
		int32 SHConv;
		int32 Stoch;
		int32 HalfRes;
		int32 Adaptive;
	};
	const FAdaptiveMode Modes[5] = {
		{ TEXT("A0_ScalarBase"),     0, 0, 0, 0, 0 },
		{ TEXT("A1_ScalarAdapt"),    0, 0, 0, 0, 1 },
		{ TEXT("A2_StochNoAdapt"),   1, 1, 1, 0, 0 },
		{ TEXT("A3_StochAdapt"),     1, 1, 1, 0, 1 },
		{ TEXT("A4_StochAdaptHalf"), 1, 1, 1, 1, 1 },
	};

	auto ApplyMode = [this](const FAdaptiveMode& M)
	{
		SetCVarInt(TEXT("r.BrickGI.L1SH"), 0);
		SetCVarInt(TEXT("r.BrickGI.Octa"), M.Octa);
		SetCVarInt(TEXT("r.BrickGI.OctaSHConv"), M.SHConv);
		SetCVarInt(TEXT("r.BrickGI.OctaStochastic"), M.Stoch);
		SetCVarInt(TEXT("r.BrickGI.HalfRes"), M.HalfRes);
		SetCVarInt(TEXT("r.BrickGI.AdaptiveProbes"), M.Adaptive);
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
	};

	// Warmup Zone 1 Cornell Box
	AddStep(TEXT("Adapt_Warmup"), 55, [this, ApplyMode, M0 = Modes[0]]()
	{
		ConfigureCamera(FVector(-320, 0, 195), FRotator(-6.0f, 0.0f, 0.0f), 82.0f);
		SetCVarInt(TEXT("r.BrickGI.Enable"), 1);
		SetCVarInt(TEXT("r.BrickGI.Radiosity"), 1);
		SetCVarInt(TEXT("r.BrickGI.QuarterRate"), 1);
		SetCVarInt(TEXT("r.BrickGI.HDDAOpt"), 1);
		ApplyMode(M0);
	});

	// ---- PART A: ZONE 1 5-WAY ABLATION (VRAM + ProfileGPU x3 + Final + Indirect) ----
	for (const FAdaptiveMode& M : Modes)
	{
		const FString Tag(M.Tag);
		AddStep(FString::Printf(TEXT("Z1_%s_Prep"), *Tag), 24, [ApplyMode, M]() { ApplyMode(M); });
		AddStep(FString::Printf(TEXT("Z1_%s_Stats"), *Tag), 4, [this, Tag]()
		{
			UE_LOG(LogBrickGIBench, Display, TEXT("=== BRIXEL_STATS: %s ==="), *Tag);
			ExecCmd(TEXT("BrickGI.DumpStats"));
		});
		for (int32 s = 1; s <= 3; ++s)
		{
			AddStep(FString::Printf(TEXT("Z1_%s_Prof%d"), *Tag, s), 6, [this, Tag, s]()
			{
				UE_LOG(LogBrickGIBench, Display, TEXT("=== BRIXEL_MARKER: Z1_%s_S%d ==="), *Tag, s);
				ExecCmd(TEXT("ProfileGPU"));
			});
		}
		AddStep(FString::Printf(TEXT("Z1_%s_CapFinal"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Z1_Final"), *Tag));
		});
		AddStep(FString::Printf(TEXT("Z1_%s_Indir"), *Tag), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
		AddStep(FString::Printf(TEXT("Z1_%s_CapIndir"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Z1_Indirect"), *Tag));
		});
		AddStep(FString::Printf(TEXT("Z1_%s_ExitIndir"), *Tag), 4, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });
	}

	// ---- PART B: TEMPORAL STABILITY (8 consecutive frames on A3_StochAdapt & A4_StochAdaptHalf) ----
	const FAdaptiveMode StabModes[2] = { Modes[3], Modes[4] };
	for (const FAdaptiveMode& SM : StabModes)
	{
		const FString Tag(SM.Tag);
		AddStep(FString::Printf(TEXT("%s_Stab_Prep"), *Tag), 20, [this, ApplyMode, SM]()
		{
			ApplyMode(SM);
			SetCVarInt(TEXT("r.BrickGI.DebugView"), 1);
		});
		for (int32 t = 0; t < 8; ++t)
		{
			AddStep(FString::Printf(TEXT("%s_Stab_T%d"), *Tag, t), 2, [this, Tag, t]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("%s_Stab_T%d"), *Tag, t));
			});
		}
		AddStep(FString::Printf(TEXT("%s_Stab_Exit"), *Tag), 4, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });
	}

	// ---- PART C: CURVED SPHERE + SUB-PROBE (+/-45 deg) CORRUGATED RELIEF ----
	AddStep(TEXT("Curved_Spawn"), 14, [this]()
	{
		SpawnCurvedNormalDetailProps();
		ConfigureCamera(FVector(-250, 0, 165), FRotator(-6.0f, 0.0f, 0.0f), 74.0f);
	});
	for (const FAdaptiveMode& M : Modes)
	{
		const FString Tag(M.Tag);
		AddStep(FString::Printf(TEXT("Curved_%s_Prep"), *Tag), 22, [ApplyMode, M]() { ApplyMode(M); });
		AddStep(FString::Printf(TEXT("Curved_%s_Indir"), *Tag), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
		AddStep(FString::Printf(TEXT("Curved_%s_CapIndir"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Curved_Indirect"), *Tag));
		});
		AddStep(FString::Printf(TEXT("Curved_%s_ExitIndir"), *Tag), 4, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });
	}

	AddStep(TEXT("Relief_Spawn"), 14, [this]()
	{
		SpawnSubProbeReliefProps();
		ConfigureCamera(FVector(95, 0, 220), FRotator(0.0f, 0.0f, 0.0f), 74.0f);
	});
	for (const FAdaptiveMode& M : Modes)
	{
		const FString Tag(M.Tag);
		AddStep(FString::Printf(TEXT("Relief_%s_Prep"), *Tag), 22, [ApplyMode, M]() { ApplyMode(M); });
		AddStep(FString::Printf(TEXT("Relief_%s_CapFinal"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Relief_Final"), *Tag));
		});
		AddStep(FString::Printf(TEXT("Relief_%s_Indir"), *Tag), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
		AddStep(FString::Printf(TEXT("Relief_%s_CapIndir"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Relief_Indirect"), *Tag));
		});
		AddStep(FString::Printf(TEXT("Relief_%s_ExitIndir"), *Tag), 4, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });
	}

	// ---- PART D: ZONE 4 MULTI-PILLAR CORRIDOR (ProfileGPU x3 + Final) ----
	AddStep(TEXT("Z4_Move"), 16, [this]()
	{
		ConfigureCamera(FVector(920, 1420, 175), FRotator(-4.0f, 0.0f, 0.0f), 78.0f);
	});
	for (const FAdaptiveMode& M : Modes)
	{
		const FString Tag(M.Tag);
		AddStep(FString::Printf(TEXT("Z4_%s_Prep"), *Tag), 20, [ApplyMode, M]() { ApplyMode(M); });
		for (int32 s = 1; s <= 3; ++s)
		{
			AddStep(FString::Printf(TEXT("Z4_%s_Prof%d"), *Tag, s), 6, [this, Tag, s]()
			{
				UE_LOG(LogBrickGIBench, Display, TEXT("=== BRIXEL_MARKER: Z4_%s_S%d ==="), *Tag, s);
				ExecCmd(TEXT("ProfileGPU"));
			});
		}
		AddStep(FString::Printf(TEXT("Z4_%s_CapFinal"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_Z4_Final"), *Tag));
		});
	}

	// ---- PART E: ZONE 2 THIN-WALL ANTI-LEAK ----
	AddStep(TEXT("Z2_A3_Prep"), 20, [this, ApplyMode, M3 = Modes[3]]()
	{
		ConfigureCamera(FVector(180, 1400, 180), FRotator(-6.0f, 180.0f, 0.0f), 82.0f);
		ApplyMode(M3);
	});
	AddStep(TEXT("Z2_A3_Cap"), 4, [this]() { RequestBenchScreenshot(TEXT("A3_StochAdapt_Z2_AntiLeak")); });

	AddStep(TEXT("Z2_A4_Prep"), 16, [ApplyMode, M4 = Modes[4]]() { ApplyMode(M4); });
	AddStep(TEXT("Z2_A4_Cap"), 4, [this]() { RequestBenchScreenshot(TEXT("A4_StochAdaptHalf_Z2_AntiLeak")); });

	AddStep(TEXT("Adapt_Finish"), 6, [this]()
	{
		SetCVarInt(TEXT("r.BrickGI.AdaptiveProbes"), 0);
		UE_LOG(LogBrickGIBench, Display, TEXT("=== BRICKGI_ADAPTIVE_AB_COMPLETE (%s) ==="), *FeatureLevelTag);
		FPlatformMisc::RequestExit(false);
	});
}

// Temporal-stability capture for the Sponza showcase test cases: -BrickGIJitterTest -BrickGITestCase=N
// (-BrickGIJitterWarmup=frames, -BrickGIJitterFrames=count, -BrickGIJitterView=r.BrickGI.DebugView).
// Switches the showcase to test case N, parks the camera on that case's camera, lets radiosity settle, then shoots
// one HDR frame per step with the camera static so frame-to-frame variance can be measured offline.
void ABrickGITestHarness::BuildJitterSequence()
{
	BenchSteps.Reset();

	auto AddStep = [this](const FString& Name, int32 WaitFrames, TFunction<void()> Action)
	{
		BenchSteps.Add({ Name, WaitFrames, MoveTemp(Action) });
	};

	int32 TestCase = 1;
	FParse::Value(FCommandLine::Get(), TEXT("BrickGITestCase="), TestCase);
	int32 WarmupFrames = 600;
	FParse::Value(FCommandLine::Get(), TEXT("BrickGIJitterWarmup="), WarmupFrames);
	int32 CaptureFrames = 24;
	FParse::Value(FCommandLine::Get(), TEXT("BrickGIJitterFrames="), CaptureFrames);
	int32 DebugView = 1;
	FParse::Value(FCommandLine::Get(), TEXT("BrickGIJitterView="), DebugView);
	// -BrickGIJitterIndirect=<x>: override r.BrickGI.IndirectIntensity after the showcase applied its per-case value
	// (use 1 for the physically computed result). -BrickGIJitterLightBricks=<n>: steady-state LightingBricksPerFrame.
	float IndirectIntensity = 0.0f;
	const bool bOverrideIndirect = FParse::Value(FCommandLine::Get(), TEXT("BrickGIJitterIndirect="), IndirectIntensity) && IndirectIntensity > 0.0f;
	int32 LightBricks = 32;
	FParse::Value(FCommandLine::Get(), TEXT("BrickGIJitterLightBricks="), LightBricks);
	// -BrickGIJitterSky=<x>: override r.BrickGI.SkyIntensity after the showcase applied its per-case value.
	float SkyIntensity = 0.0f;
	const bool bOverrideSky = FParse::Value(FCommandLine::Get(), TEXT("BrickGIJitterSky="), SkyIntensity) && SkyIntensity > 0.0f;
	// -BrickGIJitterRadiosity=0/1: applied after the setup step, which otherwise always enables radiosity.
	int32 Radiosity = 1;
	FParse::Value(FCommandLine::Get(), TEXT("BrickGIJitterRadiosity="), Radiosity);

	static const FName CaseCamTags[] = {
		NAME_None, FName(TEXT("Cam_Case_EmissiveMaterials")), FName(TEXT("Cam_Case_AreaLight")),
		FName(TEXT("Cam_Case_TeaserDragon")), FName(TEXT("Cam_Case_TeaserTrio")) };
	const FName CamTag = CaseCamTags[FMath::Clamp(TestCase, 0, 4)];

	// -BrickGIJitterCam=x,y,z,pitch,yaw,roll,fov (world cm / degrees): explicit camera, overriding the case camera.
	FString CamSpec;
	TArray<FString> CamParts;
	const bool bCustomCam = FParse::Value(FCommandLine::Get(), TEXT("BrickGIJitterCam="), CamSpec, /*bShouldStopOnSeparator*/ false) && CamSpec.ParseIntoArrayWS(CamParts, TEXT(",")) >= 7;

	AddStep(TEXT("Jit_Setup"), 2, [this, TestCase, CamTag, bOverrideIndirect, IndirectIntensity, LightBricks, bCustomCam, CamParts, bOverrideSky, SkyIntensity, Radiosity]()
	{
		for (TActorIterator<ABrickGIDebugShowcase> It(GetWorld()); It; ++It)
		{
			It->SetTestCase(TestCase);
			UE_LOG(LogBrickGIBench, Display, TEXT("Jitter test: showcase test case %d."), TestCase);
		}
		ApplyHideOverride();
		if (bOverrideSky)
		{
			SetCVarFloat(TEXT("r.BrickGI.SkyIntensity"), SkyIntensity);
			UE_LOG(LogBrickGIBench, Display, TEXT("Jitter test: r.BrickGI.SkyIntensity overridden to %.2f."), SkyIntensity);
		}
		if (bOverrideIndirect)
		{
			SetCVarFloat(TEXT("r.BrickGI.IndirectIntensity"), IndirectIntensity);
			UE_LOG(LogBrickGIBench, Display, TEXT("Jitter test: r.BrickGI.IndirectIntensity overridden to %.2f."), IndirectIntensity);
		}

		FVector CamLoc(-950.0, 0.0, 220.0);
		FRotator CamRot(-4.0f, 0.0f, 0.0f);
		float CamFOV = 78.0f;
		if (!CamTag.IsNone())
		{
			for (TActorIterator<ACameraActor> It(GetWorld()); It; ++It)
			{
				if (It->Tags.Contains(CamTag))
				{
					CamLoc = It->GetActorLocation();
					CamRot = It->GetActorRotation();
					if (UCameraComponent* CamComp = It->GetCameraComponent())
					{
						CamFOV = CamComp->FieldOfView;
					}
					break;
				}
			}
		}
		if (bCustomCam)
		{
			CamLoc = FVector(FCString::Atof(*CamParts[0]), FCString::Atof(*CamParts[1]), FCString::Atof(*CamParts[2]));
			CamRot = FRotator(FCString::Atof(*CamParts[3]), FCString::Atof(*CamParts[4]), FCString::Atof(*CamParts[5]));
			CamFOV = FCString::Atof(*CamParts[6]);
		}
		UE_LOG(LogBrickGIBench, Display, TEXT("Jitter test camera: loc=(%.0f, %.0f, %.0f) rot=(%.1f, %.1f, %.1f) fov=%.1f"), CamLoc.X, CamLoc.Y, CamLoc.Z, CamRot.Pitch, CamRot.Yaw, CamRot.Roll, CamFOV);
		ConfigureCamera(CamLoc, CamRot, CamFOV);

		SetCVarInt(TEXT("r.BrickGI.Enable"), 1);
		SetCVarInt(TEXT("r.BrickGI.Radiosity"), Radiosity);
		SetCVarInt(TEXT("r.BrickGI.QuarterRate"), 1);
		SetCVarFloat(TEXT("r.BrickGI.VoxelSizeCm"), 25.0f);
		SetCVarInt(TEXT("r.BrickGI.BricksPerFrame"), 64);
		SetCVarInt(TEXT("r.BrickGI.LightingBricksPerFrame"), FMath::Max(96, LightBricks));
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
		UE_LOG(LogBrickGIBench, Display, TEXT("Jitter test: radiosity=%d"), Radiosity);
	});

	AddStep(TEXT("Jit_Warmup"), FMath::Max(1, WarmupFrames), [this, LightBricks]()
	{
		SetCVarInt(TEXT("r.BrickGI.BricksPerFrame"), 15);
		SetCVarInt(TEXT("r.BrickGI.LightingBricksPerFrame"), LightBricks);
	});

	AddStep(TEXT("Jit_View"), 30, [this, DebugView]()
	{
		SetCVarInt(TEXT("r.BrickGI.DebugView"), DebugView);
		ExecCmd(TEXT("BrickGI.DumpStats"));
	});

	if (FParse::Param(FCommandLine::Get(), TEXT("BrickGIJitterProfile")))
	{
		for (int32 p = 0; p < 3; ++p)
		{
			AddStep(FString::Printf(TEXT("Jit_Prof_%02d"), p), 8, [this]()
			{
				ExecCmd(TEXT("ProfileGPU"));
			});
		}
	}

	if (!FParse::Param(FCommandLine::Get(), TEXT("BrickGINoScreenshot")))
	{
		for (int32 i = 0; i < FMath::Max(1, CaptureFrames); ++i)
		{
			AddStep(FString::Printf(TEXT("Jit_Cap_%03d"), i), 2, [this, i]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("Jit_%03d"), i));
			});
		}
	}

	AddStep(TEXT("Jit_Finish"), 6, [this]()
	{
		UE_LOG(LogBrickGIBench, Display, TEXT("=== BRICKGI_JITTER_COMPLETE (%s) ==="), *FeatureLevelTag);
		FPlatformMisc::RequestExit(false);
	});
}

void ABrickGITestHarness::BuildSponzaBenchSequence()
{
	BenchSteps.Reset();
	auto AddStep = [this](const FString& Name, int32 WaitFrames, TFunction<void()> Action)
	{
		BenchSteps.Add({ Name, WaitFrames, MoveTemp(Action) });
	};

	struct FSponzaMode
	{
		const TCHAR* Tag;
		int32 Octa;
		int32 SHConv;
		int32 Stoch;
		int32 HalfRes;
		int32 Adaptive;
	};
	const FSponzaMode Modes[4] = {
		{ TEXT("S0_ScalarBase"),        0, 0, 0, 0, 0 },
		{ TEXT("S1_ScalarHalf"),        0, 0, 0, 1, 0 },
		{ TEXT("S2_OctaStochAdapt"),    1, 1, 1, 0, 1 },
		{ TEXT("S3_OctaStochAdaptHalf"),1, 1, 1, 1, 1 },
	};

	auto ApplyMode = [this](const FSponzaMode& M)
	{
		SetCVarInt(TEXT("r.BrickGI.L1SH"), 0);
		SetCVarInt(TEXT("r.BrickGI.Octa"), M.Octa);
		SetCVarInt(TEXT("r.BrickGI.OctaSHConv"), M.SHConv);
		SetCVarInt(TEXT("r.BrickGI.OctaStochastic"), M.Stoch);
		SetCVarInt(TEXT("r.BrickGI.HalfRes"), M.HalfRes);
		SetCVarInt(TEXT("r.BrickGI.AdaptiveProbes"), M.Adaptive);
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
	};

	struct FSponzaCam
	{
		const TCHAR* Tag;
		FVector Loc;
		FRotator Rot; // C++ FRotator(Pitch, Yaw, Roll)
		float FOV;
	};
	const FSponzaCam Cams[4] = {
		{ TEXT("Cam1_Atrium"),    FVector(-950.0,   0.0, 220.0), FRotator( -4.0f,   0.0f, 0.0f), 78.0f },
		{ TEXT("Cam2_Curtains"),  FVector(-320.0, 120.0, 200.0), FRotator( -2.0f, -35.0f, 0.0f), 74.0f },
		{ TEXT("Cam3_Colonnade"), FVector(-520.0, 320.0, 185.0), FRotator( -2.0f, -38.0f, 0.0f), 78.0f },
		{ TEXT("Cam4_Gallery"),   FVector(-720.0, 290.0, 560.0), FRotator(-16.0f, -28.0f, 0.0f), 78.0f },
	};

	// Warmup: voxelize entire ~30m Crytek Sponza at 25cm voxels (1 brick = 2m) and converge multi-bounce radiosity
	AddStep(TEXT("Sponza_Warmup"), 65, [this, ApplyMode, M2 = Modes[2], C0 = Cams[0]]()
	{
		ConfigureCamera(C0.Loc, C0.Rot, C0.FOV);
		SetCVarInt(TEXT("r.BrickGI.Enable"), 1);
		SetCVarInt(TEXT("r.BrickGI.Radiosity"), 1);
		SetCVarInt(TEXT("r.BrickGI.QuarterRate"), 1);
		SetCVarInt(TEXT("r.BrickGI.HDDAOpt"), 1);
		SetCVarFloat(TEXT("r.BrickGI.VoxelSizeCm"), 25.0f);
		SetCVarFloat(TEXT("r.BrickGI.SkyIntensity"), 2.5f);
		SetCVarFloat(TEXT("r.BrickGI.IndirectIntensity"), 1.6f);
		SetCVarInt(TEXT("r.BrickGI.BricksPerFrame"), 64);
		SetCVarInt(TEXT("r.BrickGI.LightingBricksPerFrame"), 96);
		ApplyMode(M2);
	});

	// Restore steady-state budgets for honest profiling
	AddStep(TEXT("Sponza_SteadyBudget"), 12, [this]()
	{
		SetCVarInt(TEXT("r.BrickGI.BricksPerFrame"), 15);
		SetCVarInt(TEXT("r.BrickGI.LightingBricksPerFrame"), 32);
	});

	// ---- PART A: Cam1_Atrium 4-MODE BENCHMARK (VRAM + ProfileGPU x3 + Direct/Final/Indirect/Voxel) ----
	AddStep(TEXT("Cam1_Direct_Prep"), 10, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 4); });
	AddStep(TEXT("Cam1_Direct_Cap"),  4,  [this]() { RequestBenchScreenshot(TEXT("Cam1_Atrium_DirectOnly")); });

	for (const FSponzaMode& M : Modes)
	{
		const FString Tag(M.Tag);
		AddStep(FString::Printf(TEXT("Cam1_%s_Prep"), *Tag), 24, [ApplyMode, M]() { ApplyMode(M); });
		AddStep(FString::Printf(TEXT("Cam1_%s_Stats"), *Tag), 4, [this, Tag]()
		{
			UE_LOG(LogBrickGIBench, Display, TEXT("=== BRIXEL_STATS: %s ==="), *Tag);
			ExecCmd(TEXT("BrickGI.DumpStats"));
		});
		for (int32 s = 1; s <= 3; ++s)
		{
			AddStep(FString::Printf(TEXT("Cam1_%s_Prof%d"), *Tag, s), 6, [this, Tag, s]()
			{
				UE_LOG(LogBrickGIBench, Display, TEXT("=== BRIXEL_MARKER: Cam1_%s_S%d ==="), *Tag, s);
				ExecCmd(TEXT("ProfileGPU"));
			});
		}
		AddStep(FString::Printf(TEXT("Cam1_%s_CapFinal"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("Cam1_Atrium_%s_Final"), *Tag));
		});
		if (Tag == TEXT("S2_OctaStochAdapt"))
		{
			AddStep(TEXT("Cam1_S2_Indir"), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
			AddStep(TEXT("Cam1_S2_CapIndir"), 4, [this]() { RequestBenchScreenshot(TEXT("Cam1_Atrium_S2_IndirectOnly")); });
			AddStep(TEXT("Cam1_S2_Voxel"), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 2); });
			AddStep(TEXT("Cam1_S2_CapVoxel"), 4, [this]() { RequestBenchScreenshot(TEXT("Cam1_Atrium_S2_Voxel6Face")); });
			AddStep(TEXT("Cam1_S2_Exit"), 4, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });
		}
	}

	// ---- PART B: Cam2_Curtains & Cam3_Colonnade (DirectOnly vs S2_OctaStochAdapt Final & Indirect) ----
	for (int32 ci = 1; ci <= 2; ++ci)
	{
		const FSponzaCam C = Cams[ci];
		const FString CTag(C.Tag);
		AddStep(FString::Printf(TEXT("%s_MoveDirect"), *CTag), 16, [this, C]()
		{
			ConfigureCamera(C.Loc, C.Rot, C.FOV);
			SetCVarInt(TEXT("r.BrickGI.DebugView"), 4);
		});
		AddStep(FString::Printf(TEXT("%s_CapDirect"), *CTag), 4, [this, CTag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_DirectOnly"), *CTag));
		});
		AddStep(FString::Printf(TEXT("%s_S2_Prep"), *CTag), 24, [ApplyMode, M2 = Modes[2]]() { ApplyMode(M2); });
		AddStep(FString::Printf(TEXT("%s_S2_CapFinal"), *CTag), 4, [this, CTag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_S2_OctaStochAdapt_Final"), *CTag));
		});
		AddStep(FString::Printf(TEXT("%s_S2_Indir"), *CTag), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
		AddStep(FString::Printf(TEXT("%s_S2_CapIndir"), *CTag), 4, [this, CTag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("%s_S2_IndirectOnly"), *CTag));
		});
		AddStep(FString::Printf(TEXT("%s_S2_Exit"), *CTag), 4, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 0); });
	}

	// ---- PART C: Cam4_Gallery 4-MODE BENCHMARK (DirectOnly + ProfileGPU x3 + Final) ----
	AddStep(TEXT("Cam4_MoveDirect"), 16, [this, C3 = Cams[3]]()
	{
		ConfigureCamera(C3.Loc, C3.Rot, C3.FOV);
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 4);
	});
	AddStep(TEXT("Cam4_CapDirect"), 4, [this]() { RequestBenchScreenshot(TEXT("Cam4_Gallery_DirectOnly")); });

	for (const FSponzaMode& M : Modes)
	{
		const FString Tag(M.Tag);
		AddStep(FString::Printf(TEXT("Cam4_%s_Prep"), *Tag), 22, [ApplyMode, M]() { ApplyMode(M); });
		for (int32 s = 1; s <= 3; ++s)
		{
			AddStep(FString::Printf(TEXT("Cam4_%s_Prof%d"), *Tag, s), 6, [this, Tag, s]()
			{
				UE_LOG(LogBrickGIBench, Display, TEXT("=== BRIXEL_MARKER: Cam4_%s_S%d ==="), *Tag, s);
				ExecCmd(TEXT("ProfileGPU"));
			});
		}
		AddStep(FString::Printf(TEXT("Cam4_%s_CapFinal"), *Tag), 4, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("Cam4_Gallery_%s_Final"), *Tag));
		});
	}

	AddStep(TEXT("Sponza_Finish"), 6, [this]()
	{
		UE_LOG(LogBrickGIBench, Display, TEXT("=== BRICKGI_SPONZA_COMPLETE (%s) ==="), *FeatureLevelTag);
		FPlatformMisc::RequestExit(false);
	});
}

void ABrickGITestHarness::BuildHwVoxABSequence()
{
	BenchSteps.Reset();

	auto AddStep = [this](const FString& Name, int32 WaitFrames, TFunction<void()> Action)
	{
		BenchSteps.Add({ Name, WaitFrames, MoveTemp(Action) });
	};

	bool bIsSponza = false;
	for (TActorIterator<AStaticMeshActor> It(GetWorld()); It; ++It)
	{
		if (*It && (*It)->Tags.Contains(FName(TEXT("SponzaGeometry"))))
		{
			bIsSponza = true;
			break;
		}
	}

	auto ApplyBasePreset = [this, bIsSponza](int32 HwVoxMode)
	{
		SetCVarInt(TEXT("r.BrickGI.Enable"), 1);
		SetCVarInt(TEXT("r.BrickGI.Radiosity"), 1);
		SetCVarInt(TEXT("r.BrickGI.QuarterRate"), 1);
		SetCVarInt(TEXT("r.BrickGI.HDDAOpt"), 1);
		SetCVarInt(TEXT("r.BrickGI.L1SH"), 0);
		SetCVarInt(TEXT("r.BrickGI.Octa"), 1);
		SetCVarInt(TEXT("r.BrickGI.OctaSHConv"), 1);
		SetCVarInt(TEXT("r.BrickGI.OctaStochastic"), 1);
		SetCVarInt(TEXT("r.BrickGI.AdaptiveProbes"), 1);
		SetCVarInt(TEXT("r.BrickGI.HalfRes"), 0);
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
		SetCVarFloat(TEXT("r.BrickGI.VoxelSizeCm"), bIsSponza ? 25.0f : 50.0f);
		SetCVarFloat(TEXT("r.BrickGI.SkyIntensity"), bIsSponza ? 2.5f : 0.15f);
		SetCVarFloat(TEXT("r.BrickGI.IndirectIntensity"), bIsSponza ? 1.6f : 1.0f);
		SetCVarInt(TEXT("r.BrickGI.HwVoxelize"), HwVoxMode);
	};

	struct FHwVoxMode
	{
		const TCHAR* Tag;
		int32 HwVox;
	};
	const FHwVoxMode Modes[2] = {
		{ TEXT("H0_ComputeVox"),    0 },
		{ TEXT("H1_HwRaster3Axis"), 1 },
	};

	if (bIsSponza)
	{
		const FVector  Cam1Loc(-950.0,   0.0, 220.0);
		const FRotator Cam1Rot( -4.0f,   0.0f, 0.0f);
		const FVector  Cam2Loc(-320.0, 120.0, 200.0);
		const FRotator Cam2Rot( -2.0f, -35.0f, 0.0f);

		for (const FHwVoxMode& M : Modes)
		{
			const FString Tag(M.Tag);

			// 0. For HW Raster, trigger on-demand FBrickHwVoxelVS/PS compile & wait for ShaderCompileWorker before timing!
			if (M.HwVox != 0)
			{
				AddStep(FString::Printf(TEXT("Sponza_%s_ShaderTrigger"), *Tag), 6, [this, ApplyBasePreset, M, Cam1Loc, Cam1Rot]()
				{
					ConfigureCamera(Cam1Loc, Cam1Rot, 78.0f);
					SetCVarInt(TEXT("r.BrickGI.BricksPerFrame"), 15);
					SetCVarInt(TEXT("r.BrickGI.LightingBricksPerFrame"), 16);
					ApplyBasePreset(M.HwVox);
					SetCVarInt(TEXT("r.BrickGI.ForceReset"), 1);
				});
				AddStep(FString::Printf(TEXT("Sponza_%s_ShaderSync"), *Tag), 4, []()
				{
#if WITH_EDITOR
					if (GShaderCompilingManager)
					{
						GShaderCompilingManager->FinishAllCompilation();
					}
#endif
				});
			}

			// 1. Active real-time voxelization benchmark (k=15 bricks/frame, exact SIGGRAPH 2024 budget)
			AddStep(FString::Printf(TEXT("Sponza_%s_ActiveReset"), *Tag), 4, [this, ApplyBasePreset, M, Cam1Loc, Cam1Rot]()
			{
				ConfigureCamera(Cam1Loc, Cam1Rot, 78.0f);
				SetCVarInt(TEXT("r.BrickGI.BricksPerFrame"), 15);
				SetCVarInt(TEXT("r.BrickGI.LightingBricksPerFrame"), 32);
				ApplyBasePreset(M.HwVox);
				SetCVarInt(TEXT("r.BrickGI.ForceReset"), 1);
			});
			for (int32 s = 1; s <= 3; ++s)
			{
				AddStep(FString::Printf(TEXT("Sponza_%s_ActiveProf%d"), *Tag, s), 3, [this, Tag, s]()
				{
					UE_LOG(LogBrickGIBench, Display, TEXT("=== BRIXEL_MARKER: Sponza_ActiveVox15_%s_S%d ==="), *Tag, s);
					ExecCmd(TEXT("ProfileGPU"));
				});
			}

			// 2. Converge entire Sponza (25cm voxels, ~1000-1120 bricks) + multi-bounce radiosity
			AddStep(FString::Printf(TEXT("Sponza_%s_Converge"), *Tag), 90, [this]()
			{
				SetCVarInt(TEXT("r.BrickGI.BricksPerFrame"), 64);
				SetCVarInt(TEXT("r.BrickGI.LightingBricksPerFrame"), 96);
			});
			AddStep(FString::Printf(TEXT("Sponza_%s_SteadyBudget"), *Tag), 12, [this]()
			{
				SetCVarInt(TEXT("r.BrickGI.BricksPerFrame"), 15);
				SetCVarInt(TEXT("r.BrickGI.LightingBricksPerFrame"), 32);
			});
			AddStep(FString::Printf(TEXT("Sponza_%s_Stats"), *Tag), 4, [this, Tag]()
			{
				UE_LOG(LogBrickGIBench, Display, TEXT("=== BRIXEL_STATS: Sponza_%s ==="), *Tag);
				ExecCmd(TEXT("BrickGI.DumpStats"));
			});
			for (int32 s = 1; s <= 2; ++s)
			{
				AddStep(FString::Printf(TEXT("Sponza_%s_SteadyProf%d"), *Tag, s), 5, [this, Tag, s]()
				{
					UE_LOG(LogBrickGIBench, Display, TEXT("=== BRIXEL_MARKER: Sponza_Steady_%s_S%d ==="), *Tag, s);
					ExecCmd(TEXT("ProfileGPU"));
				});
			}

			// 3. Cam1_Atrium captures (Final, IndirectOnly, Voxel6Face, VoxelNormal)
			AddStep(FString::Printf(TEXT("Sponza_Cam1_%s_CapFinal"), *Tag), 4, [this, Tag]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("Sponza_Cam1_%s_Final"), *Tag));
			});
			AddStep(FString::Printf(TEXT("Sponza_Cam1_%s_Indir"), *Tag), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
			AddStep(FString::Printf(TEXT("Sponza_Cam1_%s_CapIndir"), *Tag), 4, [this, Tag]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("Sponza_Cam1_%s_IndirectOnly"), *Tag));
			});
			AddStep(FString::Printf(TEXT("Sponza_Cam1_%s_Vox"), *Tag), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 2); });
			AddStep(FString::Printf(TEXT("Sponza_Cam1_%s_CapVox"), *Tag), 4, [this, Tag]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("Sponza_Cam1_%s_Voxel6Face"), *Tag));
			});
			AddStep(FString::Printf(TEXT("Sponza_Cam1_%s_VoxNorm"), *Tag), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 5); });
			AddStep(FString::Printf(TEXT("Sponza_Cam1_%s_CapVoxNorm"), *Tag), 4, [this, Tag]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("Sponza_Cam1_%s_VoxelNormal"), *Tag));
			});

			// 4. Cam2_Curtains captures (Final, IndirectOnly, Voxel6Face — proves per-pixel textured curtains & AlphaTest foliage!)
			AddStep(FString::Printf(TEXT("Sponza_Cam2_%s_Move"), *Tag), 20, [this, Cam2Loc, Cam2Rot]()
			{
				ConfigureCamera(Cam2Loc, Cam2Rot, 74.0f);
				SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
			});
			AddStep(FString::Printf(TEXT("Sponza_Cam2_%s_CapFinal"), *Tag), 4, [this, Tag]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("Sponza_Cam2_%s_Final"), *Tag));
			});
			AddStep(FString::Printf(TEXT("Sponza_Cam2_%s_Indir"), *Tag), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
			AddStep(FString::Printf(TEXT("Sponza_Cam2_%s_CapIndir"), *Tag), 4, [this, Tag]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("Sponza_Cam2_%s_IndirectOnly"), *Tag));
			});
			AddStep(FString::Printf(TEXT("Sponza_Cam2_%s_Vox"), *Tag), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 2); });
			AddStep(FString::Printf(TEXT("Sponza_Cam2_%s_CapVox"), *Tag), 4, [this, Tag]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("Sponza_Cam2_%s_Voxel6Face"), *Tag));
			});
			AddStep(FString::Printf(TEXT("Sponza_Cam2_%s_Exit"), *Tag), 2, [this]()
			{
				SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
			});
		}

		AddStep(TEXT("HwVoxAB_Sponza_Finish"), 6, [this]()
		{
			UE_LOG(LogBrickGIBench, Display, TEXT("=== BRICKGI_HWVOX_AB_COMPLETE (Sponza, %s) ==="), *FeatureLevelTag);
			FPlatformMisc::RequestExit(false);
		});
	}
	else
	{
		// L_BrickGI_Test: Zone 1 Cornell + Zone 2 0.5m ThinWall Anti-Leak + Zone 3 Dynamic Moving Re-Voxelization
		for (const FHwVoxMode& M : Modes)
		{
			const FString Tag(M.Tag);

			if (M.HwVox != 0)
			{
				AddStep(FString::Printf(TEXT("Test_%s_ShaderTrigger"), *Tag), 6, [this, ApplyBasePreset, M]()
				{
					ConfigureCamera(FVector(-320, 0, 195), FRotator(-6.0f, 0.0f, 0.0f), 82.0f);
					SetCVarInt(TEXT("r.BrickGI.BricksPerFrame"), 15);
					SetCVarInt(TEXT("r.BrickGI.LightingBricksPerFrame"), 16);
					ApplyBasePreset(M.HwVox);
					SetCVarInt(TEXT("r.BrickGI.ForceReset"), 1);
				});
				AddStep(FString::Printf(TEXT("Test_%s_ShaderSync"), *Tag), 4, []()
				{
#if WITH_EDITOR
					if (GShaderCompilingManager)
					{
						GShaderCompilingManager->FinishAllCompilation();
					}
#endif
				});
			}

			AddStep(FString::Printf(TEXT("Test_Z1_%s_Prep"), *Tag), 60, [this, ApplyBasePreset, M]()
			{
				ConfigureCamera(FVector(-320, 0, 195), FRotator(-6.0f, 0.0f, 0.0f), 82.0f);
				SetCVarInt(TEXT("r.BrickGI.BricksPerFrame"), 32);
				SetCVarInt(TEXT("r.BrickGI.LightingBricksPerFrame"), 64);
				ApplyBasePreset(M.HwVox);
				SetCVarInt(TEXT("r.BrickGI.ForceReset"), 1);
			});
			AddStep(FString::Printf(TEXT("Test_Z1_%s_Steady"), *Tag), 12, [this, Tag]()
			{
				SetCVarInt(TEXT("r.BrickGI.BricksPerFrame"), 15);
				SetCVarInt(TEXT("r.BrickGI.LightingBricksPerFrame"), 32);
				UE_LOG(LogBrickGIBench, Display, TEXT("=== BRIXEL_STATS: Test_%s ==="), *Tag);
				ExecCmd(TEXT("BrickGI.DumpStats"));
			});
			AddStep(FString::Printf(TEXT("Test_Z1_%s_CapFinal"), *Tag), 4, [this, Tag]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("Test_Z1_%s_Final"), *Tag));
			});
			AddStep(FString::Printf(TEXT("Test_Z1_%s_Indir"), *Tag), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
			AddStep(FString::Printf(TEXT("Test_Z1_%s_CapIndir"), *Tag), 4, [this, Tag]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("Test_Z1_%s_IndirectOnly"), *Tag));
			});
			AddStep(FString::Printf(TEXT("Test_Z1_%s_Vox"), *Tag), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 2); });
			AddStep(FString::Printf(TEXT("Test_Z1_%s_CapVox"), *Tag), 4, [this, Tag]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("Test_Z1_%s_Voxel6Face"), *Tag));
			});

			// Zone 2: 0.5m ThinWall Anti-Leak
			AddStep(FString::Printf(TEXT("Test_Z2_%s_Move"), *Tag), 22, [this]()
			{
				ConfigureCamera(FVector(180, 1400, 180), FRotator(-6.0f, 180.0f, 0.0f), 82.0f);
				SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
			});
			AddStep(FString::Printf(TEXT("Test_Z2_%s_CapAntiLeak"), *Tag), 4, [this, Tag]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("Test_Z2_%s_AntiLeak"), *Tag));
			});
			AddStep(FString::Printf(TEXT("Test_Z2_%s_Indir"), *Tag), 6, [this]() { SetCVarInt(TEXT("r.BrickGI.DebugView"), 1); });
			AddStep(FString::Printf(TEXT("Test_Z2_%s_CapIndir"), *Tag), 4, [this, Tag]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("Test_Z2_%s_IndirectOnly"), *Tag));
			});

			// Zone 3: Dynamic Moving Objects live re-voxelization ProfileGPU x3
			AddStep(FString::Printf(TEXT("Test_Z3_%s_MoveAnim"), *Tag), 12, [this]()
			{
				ConfigureCamera(FVector(1100, 0, 185), FRotator(-7.0f, 0.0f, 0.0f), 82.0f);
				SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
				DynamicAnimTime = 0.0f;
				bAnimateDynamic = true;
			});
			for (int32 s = 1; s <= 3; ++s)
			{
				AddStep(FString::Printf(TEXT("Test_Z3_%s_DynProf%d"), *Tag, s), 4, [this, Tag, s]()
				{
					UE_LOG(LogBrickGIBench, Display, TEXT("=== BRIXEL_MARKER: Test_Z3_DynVox_%s_S%d ==="), *Tag, s);
					ExecCmd(TEXT("ProfileGPU"));
				});
			}
			AddStep(FString::Printf(TEXT("Test_Z3_%s_CapDyn"), *Tag), 4, [this, Tag]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("Test_Z3_%s_Dynamic"), *Tag));
				bAnimateDynamic = false;
			});
		}

		AddStep(TEXT("HwVoxAB_Test_Finish"), 6, [this]()
		{
			UE_LOG(LogBrickGIBench, Display, TEXT("=== BRICKGI_HWVOX_AB_COMPLETE (Test, %s) ==="), *FeatureLevelTag);
			FPlatformMisc::RequestExit(false);
		});
	}
}

float ABrickGITestHarness::EstimateSkyFraction(const FVector& Location, const FRotator& Rotation, float FOV, int32 GridX, int32 GridY) const
{
	UWorld* World = GetWorld();
	if (!World || GridX <= 0 || GridY <= 0)
	{
		return 0.0f;
	}

	// Pixel-center ray grid matching the camera frustum (UE default AspectRatio_MaintainXFOV: FOV is horizontal).
	FVector2D ViewportSize(1434.0, 660.0);
	if (GEngine && GEngine->GameViewport)
	{
		FVector2D Size;
		GEngine->GameViewport->GetViewportSize(Size);
		if (Size.X > 1.0 && Size.Y > 1.0)
		{
			ViewportSize = Size;
		}
	}
	const double TanH = FMath::Tan(FMath::DegreesToRadians(double(FOV) * 0.5));
	const double TanV = TanH * (ViewportSize.Y / ViewportSize.X);
	const FRotationMatrix RotM(Rotation);
	const FVector Fwd = RotM.GetScaledAxis(EAxis::X);
	const FVector Right = RotM.GetScaledAxis(EAxis::Y);
	const FVector Up = RotM.GetScaledAxis(EAxis::Z);

	// Sky == ray escapes the scene (no SkySphere/SkyAtmosphere in L_BrickGI_Test -> cleared DeviceZ == 0).
	constexpr double MaxDistCm = 1.0e6;
	FCollisionQueryParams Params(SCENE_QUERY_STAT(BrickGISkyFraction), false);
	int32 SkyCount = 0;
	for (int32 Y = 0; Y < GridY; ++Y)
	{
		const double NdcY = 1.0 - 2.0 * ((double(Y) + 0.5) / double(GridY));
		for (int32 X = 0; X < GridX; ++X)
		{
			const double NdcX = 2.0 * ((double(X) + 0.5) / double(GridX)) - 1.0;
			const FVector Dir = (Fwd + Right * (NdcX * TanH) + Up * (NdcY * TanV)).GetSafeNormal();
			if (!World->LineTraceTestByChannel(Location, Location + Dir * MaxDistCm, ECC_Visibility, Params))
			{
				++SkyCount;
			}
		}
	}
	return float(SkyCount) / float(GridX * GridY);
}

void ABrickGITestHarness::SolveSkyPoses()
{
	// Open-ground vantage point on the -X side of the 4-zone layout: Zone 1/2/4 buildings and the ground plane fill
	// the lower view, open void (sky) fills the upper view. Pitch is solved per target via monotonic bisection.
	const FVector Loc(-900.0, 700.0, 260.0);
	const float Yaw = 20.0f;
	const float FOV = 82.0f;
	const float Targets[] = { 0.0f, 0.25f, 0.50f, 0.75f, 0.90f };

	SkyPoses.Reset();
	for (const float Target : Targets)
	{
		// Find max pitch with SkyFraction <= Target (SkyFraction grows with pitch at this vantage point).
		float Lo = -85.0f;
		float Hi = 85.0f;
		for (int32 Iter = 0; Iter < 14; ++Iter)
		{
			const float Mid = 0.5f * (Lo + Hi);
			if (EstimateSkyFraction(Loc, FRotator(Mid, Yaw, 0.0f), FOV, 64, 30) <= Target + 0.002f)
			{
				Lo = Mid;
			}
			else
			{
				Hi = Mid;
			}
		}

		FSkyPose& Pose = SkyPoses.AddDefaulted_GetRef();
		Pose.Tag = FString::Printf(TEXT("S%02d"), FMath::RoundToInt(Target * 100.0f));
		Pose.TargetFraction = Target;
		Pose.Location = Loc;
		Pose.Rotation = FRotator(Lo, Yaw, 0.0f);
		Pose.MeasuredFraction = EstimateSkyFraction(Loc, Pose.Rotation, FOV, 192, 88);
		UE_LOG(LogBrickGIBench, Display, TEXT("=== SKYCULL_POSE %s target=%.2f measured=%.4f loc=(%.0f,%.0f,%.0f) rot=(P=%.3f,Y=%.1f) fov=%.0f ==="),
			*Pose.Tag, Pose.TargetFraction, Pose.MeasuredFraction, Loc.X, Loc.Y, Loc.Z, Pose.Rotation.Pitch, Pose.Rotation.Yaw, FOV);
	}
}

void ABrickGITestHarness::BuildSkyCullABSequence()
{
	BenchSteps.Reset();

	auto AddTimed = [this](const FString& Name, float Seconds, TFunction<void()> Action)
	{
		FBenchStep& Step = BenchSteps.AddDefaulted_GetRef();
		Step.Name = Name;
		Step.WaitFrames = 1;
		Step.WaitSeconds = Seconds;
		Step.Action = MoveTemp(Action);
	};

	// C0 = standalone BrickGIComposite (reference), C1 = merged into LightingAndFog without depth test, C2 = merged + Early-Z sky cull.
	struct FCfg { const TCHAR* Tag; int32 TileComposite; int32 SkyCull; };
	static const FCfg Cfgs[] = { { TEXT("C0_Tile0"), 0, 0 }, { TEXT("C1_Tile1Cull0"), 1, 0 }, { TEXT("C2_Tile1Cull1"), 1, 1 } };

	// -BrickGIUsePackagedConfig: keep whatever GI optimization switches the package was built with (ECVF_SetByCode
	// overrides ini values, so the test must not touch them). Only Enable/DebugView/Radiosity are still driven here.
	const bool bUsePackaged = FParse::Param(FCommandLine::Get(), TEXT("BrickGIUsePackagedConfig"));
	auto ApplyCfg = [this, bUsePackaged](const FCfg& Cfg)
	{
		if (!bUsePackaged)
		{
			SetCVarInt(TEXT("r.BrickGI.TileComposite"), Cfg.TileComposite);
			SetCVarInt(TEXT("r.BrickGI.CompositeSkyCull"), Cfg.SkyCull);
		}
	};

	constexpr int32 NumPoses = 5;
	constexpr float GapSeconds = 0.4f;     // r.BrickGI.Enable=0 -> no BrickGI encoders -> unambiguous segment boundary in the trace
	constexpr float SettleSeconds = 1.5f;
	constexpr float MeasureSeconds = 3.0f;

	AddTimed(TEXT("SkyCull_Warmup"), 6.0f, [this, bUsePackaged]()
	{
		// Opt2 + FP16 steady-state config (spec-007 section 8.3 / 8.5).
		SetCVarInt(TEXT("r.BrickGI.Enable"), 1);
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
		SetCVarInt(TEXT("r.BrickGI.Radiosity"), 1);
		if (!bUsePackaged)
		{
			SetCVarInt(TEXT("r.BrickGI.QuarterRate"), 1);
			SetCVarInt(TEXT("r.BrickGI.HalfRes"), 1);
			SetCVarInt(TEXT("r.BrickGI.HwVoxelize"), 1);
			SetCVarInt(TEXT("r.BrickGI.L1SH"), 0);
			SetCVarInt(TEXT("r.BrickGI.Octa"), 0);
			SetCVarInt(TEXT("r.BrickGI.AdaptiveProbes"), 0);
			SetCVarInt(TEXT("r.BrickGI.HalfProbeRays"), 1);
			SetCVarInt(TEXT("r.BrickGI.LightingUpdateInterval"), 2);
			SetCVarInt(TEXT("r.BrickGI.TileComposite"), 1);
			SetCVarInt(TEXT("r.BrickGI.CompositeSkyCull"), 1);
		}
		UE_LOG(LogBrickGIBench, Display, TEXT("SkyCull warmup: packaged GI config = %d"), bUsePackaged ? 1 : 0);
		SolveSkyPoses();
		if (SkyPoses.Num() > 0)
		{
			ConfigureCamera(SkyPoses[0].Location, SkyPoses[0].Rotation, 82.0f);
		}
		ExecCmd(TEXT("BrickGI.DumpStats"));
	});

	// Measurement loop: per pose, 2 reps with forward/reverse config order to cancel DVFS drift.
	int32 SegmentIndex = 0;
	for (int32 PoseIdx = 0; PoseIdx < NumPoses; ++PoseIdx)
	{
		for (int32 Rep = 0; Rep < 2; ++Rep)
		{
			for (int32 k = 0; k < 3; ++k)
			{
				const FCfg& Cfg = Cfgs[Rep == 0 ? k : 2 - k];
				const int32 Seg = SegmentIndex++;
				AddTimed(FString::Printf(TEXT("SkyCull_Gap_%02d"), Seg), GapSeconds, [this, PoseIdx, Cfg, ApplyCfg]()
				{
					SetCVarInt(TEXT("r.BrickGI.Enable"), 0);
					if (SkyPoses.IsValidIndex(PoseIdx))
					{
						ConfigureCamera(SkyPoses[PoseIdx].Location, SkyPoses[PoseIdx].Rotation, 82.0f);
					}
					ApplyCfg(Cfg);
				});
				AddTimed(FString::Printf(TEXT("SkyCull_Settle_%02d"), Seg), SettleSeconds, [this]()
				{
					SetCVarInt(TEXT("r.BrickGI.Enable"), 1);
				});
				AddTimed(FString::Printf(TEXT("SkyCull_Measure_%02d"), Seg), MeasureSeconds, [this, PoseIdx, Rep, Cfg, Seg]()
				{
					const FSkyPose* Pose = SkyPoses.IsValidIndex(PoseIdx) ? &SkyPoses[PoseIdx] : nullptr;
					UE_LOG(LogBrickGIBench, Display, TEXT("=== SKYCULL_SEGMENT seg=%02d pose=%s sky=%.4f cfg=%s rep=%d t=%.3f ==="),
						Seg, Pose ? *Pose->Tag : TEXT("?"), Pose ? Pose->MeasuredFraction : -1.0f, Cfg.Tag, Rep, FPlatformTime::Seconds());
				});
			}
		}
	}

	// Image-consistency tail (screenshots kept out of the timed segments to avoid readback hitches in the trace).
	// Skipped entirely with -BrickGINoScreenshot so trace-only runs stay short and never touch the readback path.
	const bool bCaptureShots = !FParse::Param(FCommandLine::Get(), TEXT("BrickGINoScreenshot"));
	for (int32 PoseIdx = 0; bCaptureShots && PoseIdx < NumPoses; ++PoseIdx)
	{
		for (const FCfg& Cfg : Cfgs)
		{
			AddTimed(FString::Printf(TEXT("SkyCull_ShotPrep_%d_%s"), PoseIdx, Cfg.Tag), 1.2f, [this, PoseIdx, Cfg, ApplyCfg]()
			{
				SetCVarInt(TEXT("r.BrickGI.Enable"), 1);
				if (SkyPoses.IsValidIndex(PoseIdx))
				{
					ConfigureCamera(SkyPoses[PoseIdx].Location, SkyPoses[PoseIdx].Rotation, 82.0f);
				}
				ApplyCfg(Cfg);
			});
			AddTimed(FString::Printf(TEXT("SkyCull_Shot_%d_%s"), PoseIdx, Cfg.Tag), 0.3f, [this, PoseIdx, Cfg]()
			{
				const FString Tag = SkyPoses.IsValidIndex(PoseIdx) ? SkyPoses[PoseIdx].Tag : FString::Printf(TEXT("P%d"), PoseIdx);
				RequestBenchScreenshot(FString::Printf(TEXT("SkyCull_%s_%s"), *Tag, Cfg.Tag));
			});
		}

		// Indirect-only (DebugView=1) capture: the most sensitive view for radiosity convergence, used to bound the
		// quality cost of r.BrickGI.AdaptiveLightingInterval (camera has been static at this pose for ~4.5 s here).
		AddTimed(FString::Printf(TEXT("SkyCull_IndirPrep_%d"), PoseIdx), 1.2f, [this]()
		{
			SetCVarInt(TEXT("r.BrickGI.DebugView"), 1);
		});
		AddTimed(FString::Printf(TEXT("SkyCull_IndirShot_%d"), PoseIdx), 0.3f, [this, PoseIdx]()
		{
			const FString Tag = SkyPoses.IsValidIndex(PoseIdx) ? SkyPoses[PoseIdx].Tag : FString::Printf(TEXT("P%d"), PoseIdx);
			RequestBenchScreenshot(FString::Printf(TEXT("SkyCull_%s_Indirect"), *Tag));
		});
		AddTimed(FString::Printf(TEXT("SkyCull_IndirDone_%d"), PoseIdx), 0.2f, [this]()
		{
			SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
		});
	}

	AddTimed(TEXT("SkyCull_Exit"), 0.5f, [this, bUsePackaged]()
	{
		if (!bUsePackaged)
		{
			SetCVarInt(TEXT("r.BrickGI.TileComposite"), 0);
		}
		ExecCmd(TEXT("BrickGI.DumpStats"));
		UE_LOG(LogBrickGIBench, Display, TEXT("=== BRICKGI_SKYCULL_COMPLETE (%s) ==="), *FeatureLevelTag);
		FPlatformMisc::RequestExit(false);
	});
}

void ABrickGITestHarness::SetZone1SpotsVisible(bool bVisible)
{
	int32 Count = 0;
	for (TActorIterator<ASpotLight> It(GetWorld()); It; ++It)
	{
		ASpotLight* Spot = *It;
		if (Spot && Spot->GetLightComponent() &&
			FVector::DistSquared(Spot->GetActorLocation(), FVector(80.0, 0.0, 290.0)) < FMath::Square(300.0))
		{
			Spot->GetLightComponent()->SetVisibility(bVisible);
			++Count;
		}
	}
	UE_LOG(LogBrickGIBench, Display, TEXT("Zone1 spot lights visible=%d (count=%d)"), bVisible ? 1 : 0, Count);
}

void ABrickGITestHarness::SetSunVisible(bool bVisible)
{
	int32 Count = 0;
	for (TActorIterator<ADirectionalLight> It(GetWorld()); It; ++It)
	{
		if (*It && (*It)->GetLightComponent())
		{
			(*It)->GetLightComponent()->SetVisibility(bVisible);
			++Count;
		}
	}
	UE_LOG(LogBrickGIBench, Display, TEXT("Sun visible=%d (count=%d)"), bVisible ? 1 : 0, Count);
}

void ABrickGITestHarness::BuildAdaptiveDynSequence()
{
	BenchSteps.Reset();

	auto AddFrames = [this](const FString& Name, int32 Frames, TFunction<void()> Action)
	{
		FBenchStep& Step = BenchSteps.AddDefaulted_GetRef();
		Step.Name = Name;
		Step.WaitFrames = FMath::Max(1, Frames);
		Step.Action = MoveTemp(Action);
	};

	// Frame-based schedule (platform frame rate independent). Captures relative to the change frame.
	static const int32 CaptureFrames[] = { 10, 20, 40, 60, 90, 120, 160, 200, 260, 340, 440, 560, 720, 900, 1100, 1400 };
	constexpr int32 SettleFrames = 900;
	constexpr int32 FinalFrame = 2000; // late enough that even a 3x-stretched interval has converged

	AddFrames(TEXT("Dyn_Warmup"), 30, [this]()
	{
		// Same steady-state config as -BrickGISkyCullTest (spec-007 Opt2 + FP16); only Adaptive* differ per run.
		SetCVarInt(TEXT("r.BrickGI.Enable"), 1);
		SetCVarInt(TEXT("r.BrickGI.Radiosity"), 1);
		SetCVarInt(TEXT("r.BrickGI.QuarterRate"), 1);
		SetCVarInt(TEXT("r.BrickGI.HalfRes"), 1);
		SetCVarInt(TEXT("r.BrickGI.HwVoxelize"), 1);
		SetCVarInt(TEXT("r.BrickGI.L1SH"), 0);
		SetCVarInt(TEXT("r.BrickGI.Octa"), 0);
		SetCVarInt(TEXT("r.BrickGI.AdaptiveProbes"), 0);
		SetCVarInt(TEXT("r.BrickGI.HalfProbeRays"), 1);
		SetCVarInt(TEXT("r.BrickGI.LightingUpdateInterval"), 2);
		SetCVarInt(TEXT("r.BrickGI.TileComposite"), 0);
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 1);
		ConfigureCamera(FVector(-320, 0, 195), FRotator(-6.0f, 0.0f, 0.0f), 82.0f);
	});

	struct FScenario
	{
		const TCHAR* Tag;
		FVector CamLoc;
		FRotator CamRot;
		TFunction<void()> Change;
	};
	TArray<FScenario> Scenarios;
	Scenarios.Add({ TEXT("LightOff"), FVector(-320, 0, 195), FRotator(-6.0f, 0.0f, 0.0f), [this]() { SetZone1SpotsVisible(false); } });
	Scenarios.Add({ TEXT("LightOn"),  FVector(-320, 0, 195), FRotator(-6.0f, 0.0f, 0.0f), [this]() { SetZone1SpotsVisible(true); } });
	Scenarios.Add({ TEXT("SunOff"),   FVector(-320, 0, 195), FRotator(-6.0f, 0.0f, 0.0f), [this]() { SetSunVisible(false); } });
	Scenarios.Add({ TEXT("SunOn"),    FVector(-320, 0, 195), FRotator(-6.0f, 0.0f, 0.0f), [this]() { SetSunVisible(true); } });
	Scenarios.Add({ TEXT("WallMove"), FVector(1100, 0, 185), FRotator(-7.0f, 0.0f, 0.0f), [this]()
	{
		if (DynamicColorWallComp)
		{
			DynamicColorWallComp->SetWorldLocation(FVector(1400 + 40, 240, 180));
		}
		UE_LOG(LogBrickGIBench, Display, TEXT("Zone3 dynamic wall moved (valid=%d)"), DynamicColorWallComp ? 1 : 0);
	} });

	for (const FScenario& Sc : Scenarios)
	{
		const FString Tag = Sc.Tag;
		const FVector Loc = Sc.CamLoc;
		const FRotator Rot = Sc.CamRot;
		AddFrames(FString::Printf(TEXT("Dyn_%s_Settle"), *Tag), SettleFrames, [this, Loc, Rot]()
		{
			ConfigureCamera(Loc, Rot, 82.0f);
		});
		AddFrames(FString::Printf(TEXT("Dyn_%s_Pre"), *Tag), 1, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("Dyn_%s_pre"), *Tag));
		});
		// Change fires on frame 0 of this step; the step lasts CaptureFrames[0] frames.
		TFunction<void()> Change = Sc.Change;
		AddFrames(FString::Printf(TEXT("Dyn_%s_Change"), *Tag), CaptureFrames[0], [this, Tag, Change]()
		{
			UE_LOG(LogBrickGIBench, Display, TEXT("=== ADAPTDYN_CHANGE %s frame=%llu ==="), *Tag, GFrameCounter);
			Change();
		});
		for (int32 i = 0; i < UE_ARRAY_COUNT(CaptureFrames); ++i)
		{
			const int32 F = CaptureFrames[i];
			const int32 Next = (i + 1 < UE_ARRAY_COUNT(CaptureFrames)) ? CaptureFrames[i + 1] : FinalFrame;
			AddFrames(FString::Printf(TEXT("Dyn_%s_f%03d"), *Tag, F), Next - F, [this, Tag, F]()
			{
				RequestBenchScreenshot(FString::Printf(TEXT("Dyn_%s_f%04d"), *Tag, F));
			});
		}
		AddFrames(FString::Printf(TEXT("Dyn_%s_Final"), *Tag), 2, [this, Tag]()
		{
			RequestBenchScreenshot(FString::Printf(TEXT("Dyn_%s_final"), *Tag));
		});
	}

	AddFrames(TEXT("Dyn_Exit"), 10, [this]()
	{
		SetCVarInt(TEXT("r.BrickGI.DebugView"), 0);
		UE_LOG(LogBrickGIBench, Display, TEXT("=== BRICKGI_ADAPTDYN_COMPLETE (%s) ==="), *FeatureLevelTag);
		FPlatformMisc::RequestExit(false);
	});
}

void ABrickGITestHarness::Tick(float DeltaSeconds)
{
	Super::Tick(DeltaSeconds);

	if (bAnimateCamMotion)
	{
		CamMotionFrame++;
		const float Alpha = FMath::Clamp(float(CamMotionFrame) / 18.0f, 0.0f, 1.0f);
		const FVector Loc = FMath::Lerp(FVector(-320, 0, 195), FVector(-170, 95, 205), Alpha);
		const FRotator Rot = FMath::Lerp(FRotator(-6.0f, 0.0f, 0.0f), FRotator(-9.0f, -18.0f, 0.0f), Alpha);
		ConfigureCamera(Loc, Rot, 82.0f);
	}

	if (bAnimateDynamic)
	{
		DynamicAnimTime += DeltaSeconds;
		const double Offset = FMath::Sin(DynamicAnimTime * 5.0) * 180.0;
		if (DynamicColorWallComp)
		{
			DynamicColorWallComp->SetWorldLocation(FVector(1440.0, -80.0 + Offset, 180.0));
		}
		if (DynamicOccluderComp)
		{
			DynamicOccluderComp->SetWorldLocation(FVector(1520.0, 80.0 - Offset, 125.0));
		}
	}

	if (!bBenchEnabled || CurrentStepIndex < 0 || CurrentStepIndex >= BenchSteps.Num())
	{
		return;
	}

	if (StepFrameCounter == 0)
	{
		UE_LOG(LogBrickGIBench, Display, TEXT("[Bench Step %d/%d] %s"),
			CurrentStepIndex + 1, BenchSteps.Num(), *BenchSteps[CurrentStepIndex].Name);
		if (BenchSteps[CurrentStepIndex].Action)
		{
			BenchSteps[CurrentStepIndex].Action();
		}
	}

	const FBenchStep& Step = BenchSteps[CurrentStepIndex];
	StepFrameCounter++;
	if (StepFrameCounter > 1)
	{
		StepElapsedSeconds += DeltaSeconds;
	}
	const bool bStepDone = (Step.WaitSeconds > 0.0f)
		? (StepFrameCounter > 1 && StepElapsedSeconds >= Step.WaitSeconds)
		: (StepFrameCounter >= Step.WaitFrames);
	if (bStepDone)
	{
		CurrentStepIndex++;
		StepFrameCounter = 0;
		StepElapsedSeconds = 0.0f;
	}
}
