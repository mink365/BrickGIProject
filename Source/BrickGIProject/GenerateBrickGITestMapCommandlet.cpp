#include "GenerateBrickGITestMapCommandlet.h"

#if WITH_EDITOR
#include "AssetRegistry/AssetRegistryModule.h"
#include "Camera/CameraActor.h"
#include "Camera/CameraComponent.h"
#include "Components/DirectionalLightComponent.h"
#include "Components/PointLightComponent.h"
#include "Components/SkyLightComponent.h"
#include "Components/SpotLightComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/DirectionalLight.h"
#include "Engine/PointLight.h"
#include "Engine/SkyLight.h"
#include "Engine/SpotLight.h"
#include "Engine/StaticMesh.h"
#include "Engine/StaticMeshActor.h"
#include "Engine/World.h"
#include "GameFramework/PlayerStart.h"
#include "GameFramework/WorldSettings.h"
#include "Materials/MaterialInstanceConstant.h"
#include "Materials/MaterialInterface.h"
#include "Misc/PackageName.h"
#include "UObject/Package.h"
#include "UObject/SavePackage.h"
#include "BrickGITestGameMode.h"
#endif

DEFINE_LOG_CATEGORY_STATIC(LogGenBrickGIMap, Log, All);

UGenerateBrickGITestMapCommandlet::UGenerateBrickGITestMapCommandlet()
{
	IsClient = false;
	IsEditor = true;
	IsServer = false;
	LogToConsole = true;
}

#if WITH_EDITOR
static UMaterialInstanceConstant* CreateAndSaveMaterial(
	const FString& AssetName,
	UMaterialInterface* ParentMat,
	const FLinearColor& Color,
	float Roughness = 0.92f)
{
	const FString PackageName = FString::Printf(TEXT("/Game/Materials/%s"), *AssetName);
	UPackage* Pkg = CreatePackage(*PackageName);
	Pkg->FullyLoad();

	UMaterialInstanceConstant* MIC = NewObject<UMaterialInstanceConstant>(Pkg, *AssetName, RF_Public | RF_Standalone);
	MIC->SetParentEditorOnly(ParentMat);
	MIC->SetVectorParameterValueEditorOnly(FMaterialParameterInfo(TEXT("Color")), Color);
	MIC->SetScalarParameterValueEditorOnly(FMaterialParameterInfo(TEXT("Roughness")), Roughness);
	MIC->PostEditChange();

	FAssetRegistryModule::AssetCreated(MIC);
	Pkg->MarkPackageDirty();

	const FString FilePath = FPackageName::LongPackageNameToFilename(PackageName, FPackageName::GetAssetPackageExtension());
	FSavePackageArgs SaveArgs;
	SaveArgs.TopLevelFlags = RF_Public | RF_Standalone;
	SaveArgs.SaveFlags = SAVE_NoError;
	const bool bSaved = UPackage::SavePackage(Pkg, MIC, *FilePath, SaveArgs);
	UE_LOG(LogGenBrickGIMap, Display, TEXT("Saved Material %s -> %s (%s)"), *PackageName, *FilePath, bSaved ? TEXT("OK") : TEXT("FAIL"));
	return MIC;
}
#endif

int32 UGenerateBrickGITestMapCommandlet::Main(const FString& Params)
{
#if WITH_EDITOR
	UStaticMesh* CubeMesh = LoadObject<UStaticMesh>(nullptr, TEXT("/Engine/BasicShapes/Cube.Cube"));
	UMaterialInterface* BaseShapeMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Engine/BasicShapes/BasicShapeMaterial.BasicShapeMaterial"));

	if (!CubeMesh || !BaseShapeMat)
	{
		UE_LOG(LogGenBrickGIMap, Error, TEXT("Failed to load /Engine/BasicShapes/Cube or BasicShapeMaterial!"));
		return 1;
	}

	// 1. Create persistent Material Instances in /Game/Materials/
	UMaterialInstanceConstant* MatWhite      = CreateAndSaveMaterial(TEXT("MI_BrickGI_White"),       BaseShapeMat, FLinearColor(0.84f, 0.84f, 0.82f));
	UMaterialInstanceConstant* MatRed        = CreateAndSaveMaterial(TEXT("MI_BrickGI_Red"),         BaseShapeMat, FLinearColor(0.92f, 0.05f, 0.04f));
	UMaterialInstanceConstant* MatGreen      = CreateAndSaveMaterial(TEXT("MI_BrickGI_Green"),       BaseShapeMat, FLinearColor(0.05f, 0.86f, 0.09f));
	UMaterialInstanceConstant* MatOrange     = CreateAndSaveMaterial(TEXT("MI_BrickGI_Orange"),      BaseShapeMat, FLinearColor(0.95f, 0.36f, 0.03f));
	UMaterialInstanceConstant* MatBlue       = CreateAndSaveMaterial(TEXT("MI_BrickGI_Blue"),        BaseShapeMat, FLinearColor(0.12f, 0.52f, 0.95f));
	UMaterialInstanceConstant* MatEndBlue    = CreateAndSaveMaterial(TEXT("MI_BrickGI_EndBlue"),     BaseShapeMat, FLinearColor(0.20f, 0.50f, 0.88f));
	UMaterialInstanceConstant* MatSandstone  = CreateAndSaveMaterial(TEXT("MI_BrickGI_Sandstone"),   BaseShapeMat, FLinearColor(0.88f, 0.68f, 0.42f));
	UMaterialInstanceConstant* MatSunDeck    = CreateAndSaveMaterial(TEXT("MI_BrickGI_SunDeck"),     BaseShapeMat, FLinearColor(0.92f, 0.68f, 0.30f));
	UMaterialInstanceConstant* MatExtSun     = CreateAndSaveMaterial(TEXT("MI_BrickGI_ExteriorSun"), BaseShapeMat, FLinearColor(0.95f, 0.35f, 0.05f));
	UMaterialInstanceConstant* MatGround     = CreateAndSaveMaterial(TEXT("MI_BrickGI_Ground"),      BaseShapeMat, FLinearColor(0.28f, 0.30f, 0.32f));

	// 2. Create persistent UWorld package /Game/Maps/L_BrickGI_Test
	const FString MapPackageName = TEXT("/Game/Maps/L_BrickGI_Test");
	UPackage* WorldPkg = CreatePackage(*MapPackageName);
	WorldPkg->FullyLoad();

	UWorld* World = UWorld::CreateWorld(EWorldType::Editor, false, TEXT("L_BrickGI_Test"), WorldPkg, true);
	if (!World)
	{
		UE_LOG(LogGenBrickGIMap, Error, TEXT("Failed to create UWorld for %s"), *MapPackageName);
		return 1;
	}
	World->SetFlags(RF_Public | RF_Standalone);

	if (AWorldSettings* WS = World->GetWorldSettings())
	{
		WS->DefaultGameMode = ABrickGITestGameMode::StaticClass();
	}

	FActorSpawnParameters SpawnParams;
	SpawnParams.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;

	auto SpawnBoxActor = [&](
		const FString& Label,
		const FName& FolderPath,
		const FVector& CenterCm,
		const FVector& SizeCm,
		UMaterialInterface* Mat,
		bool bMovable = false) -> AStaticMeshActor*
	{
		AStaticMeshActor* Actor = World->SpawnActor<AStaticMeshActor>(AStaticMeshActor::StaticClass(), CenterCm, FRotator::ZeroRotator, SpawnParams);
		if (!Actor)
		{
			return nullptr;
		}
		Actor->SetActorLabel(Label);
		Actor->SetFolderPath(FolderPath);
		Actor->Tags.Add(FName(*Label));

		UStaticMeshComponent* SMC = Actor->GetStaticMeshComponent();
		SMC->SetMobility(bMovable ? EComponentMobility::Movable : EComponentMobility::Static);
		SMC->SetStaticMesh(CubeMesh);
		SMC->SetWorldScale3D(SizeCm / 100.0);
		SMC->SetMaterial(0, Mat);
		SMC->SetCastShadow(true);
		return Actor;
	};

	auto SpawnCam = [&](const FString& Label, const FVector& Loc, const FRotator& Rot, float FOV = 82.0f)
	{
		if (ACameraActor* Cam = World->SpawnActor<ACameraActor>(ACameraActor::StaticClass(), Loc, Rot, SpawnParams))
		{
			Cam->SetActorLabel(Label);
			Cam->SetFolderPath(TEXT("Cameras"));
			Cam->GetCameraComponent()->bConstrainAspectRatio = false;
			Cam->GetCameraComponent()->FieldOfView = FOV;
		}
	};

	// Global Ground
	SpawnBoxActor(TEXT("GlobalGround"), TEXT("Environment"), FVector(700, 700, -50), FVector(5000, 5000, 100), MatGround);

	// =========================================================================
	// Global Lighting
	// =========================================================================
	if (ADirectionalLight* Sun = World->SpawnActor<ADirectionalLight>(ADirectionalLight::StaticClass(), FVector(0, 0, 1000), FRotator(-48.0f, -24.0f, 0.0f), SpawnParams))
	{
		Sun->SetActorLabel(TEXT("Sun_DirectionalLight"));
		Sun->SetFolderPath(TEXT("Lighting"));
		if (UDirectionalLightComponent* SunComp = Cast<UDirectionalLightComponent>(Sun->GetLightComponent()))
		{
			SunComp->SetMobility(EComponentMobility::Movable);
			SunComp->SetIntensity(4.5f);
			SunComp->SetLightColor(FLinearColor(1.0f, 0.95f, 0.86f));
			SunComp->SetCastShadows(true);
			SunComp->DynamicShadowDistanceMovableLight = 8000.0f;
			SunComp->DynamicShadowCascades = 3;
		}
	}

	if (ASkyLight* Sky = World->SpawnActor<ASkyLight>(ASkyLight::StaticClass(), FVector(0, 0, 1200), FRotator::ZeroRotator, SpawnParams))
	{
		Sky->SetActorLabel(TEXT("Sky_SkyLight"));
		Sky->SetFolderPath(TEXT("Lighting"));
		if (USkyLightComponent* SkyComp = Sky->GetLightComponent())
		{
			SkyComp->SetMobility(EComponentMobility::Movable);
			SkyComp->SetIntensity(0.05f);
			SkyComp->SetLightColor(FLinearColor(0.55f, 0.72f, 1.0f));
			SkyComp->SetCastShadows(false);
		}
	}

	// =========================================================================
	// ZONE 1: Cornell Color Bleed Chamber (X=0, Y=0)
	// =========================================================================
	const FName FZone1(TEXT("Zone1_Cornell"));
	SpawnBoxActor(TEXT("Z1_Floor"),      FZone1, FVector(0, 0, -25),      FVector(900, 900, 50),  MatWhite);
	SpawnBoxActor(TEXT("Z1_Ceiling"),    FZone1, FVector(250, 0, 475),    FVector(400, 900, 50),  MatWhite);
	SpawnBoxActor(TEXT("Z1_BackWall"),   FZone1, FVector(425, 0, 225),    FVector(50, 900, 500),  MatWhite);
	SpawnBoxActor(TEXT("Z1_LeftRed"),    FZone1, FVector(0, -425, 225),   FVector(900, 50, 500),  MatRed);
	SpawnBoxActor(TEXT("Z1_RightGreen"), FZone1, FVector(0, 425, 225),    FVector(900, 50, 500),  MatGreen);
	SpawnBoxActor(TEXT("Z1_CubeLeft"),   FZone1, FVector(140, -165, 100), FVector(140, 140, 200), MatWhite);
	SpawnBoxActor(TEXT("Z1_CubeRight"),  FZone1, FVector(170, 165, 75),   FVector(140, 140, 150), MatWhite);

	if (ASpotLight* RedSpot = World->SpawnActor<ASpotLight>(ASpotLight::StaticClass(), FVector(80, 0, 290), FRotator(-14.0f, -66.0f, 0.0f), SpawnParams))
	{
		RedSpot->SetActorLabel(TEXT("Z1_RedWallSpot"));
		RedSpot->SetFolderPath(TEXT("Lighting"));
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

	if (ASpotLight* GreenSpot = World->SpawnActor<ASpotLight>(ASpotLight::StaticClass(), FVector(80, 0, 290), FRotator(-14.0f, 66.0f, 0.0f), SpawnParams))
	{
		GreenSpot->SetActorLabel(TEXT("Z1_GreenWallSpot"));
		GreenSpot->SetFolderPath(TEXT("Lighting"));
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
	// ZONE 2: Thin-Wall 0.5m (50cm = 1 Voxel) Anti-Leak Chamber (X=0, Y=1400)
	// =========================================================================
	const FName FZone2(TEXT("Zone2_ThinWall_0.5m"));
	const FVector Z2(0, 1400, 0);
	SpawnBoxActor(TEXT("Z2_Floor"),       FZone2, Z2 + FVector(0, 0, -25),     FVector(800, 800, 50),  MatWhite);
	SpawnBoxActor(TEXT("Z2_Ceiling"),     FZone2, Z2 + FVector(0, 0, 425),     FVector(800, 800, 50),  MatWhite);
	SpawnBoxActor(TEXT("Z2_ThinWall"),    FZone2, Z2 + FVector(-325, 0, 200),  FVector(50, 800, 500),  MatWhite);
	SpawnBoxActor(TEXT("Z2_BackWall"),    FZone2, Z2 + FVector(325, 0, 200),   FVector(50, 800, 500),  MatWhite);
	SpawnBoxActor(TEXT("Z2_SideWallL"),   FZone2, Z2 + FVector(0, -325, 200),  FVector(800, 50, 500),  MatWhite);
	SpawnBoxActor(TEXT("Z2_SideWallR"),   FZone2, Z2 + FVector(0, 325, 200),   FVector(800, 50, 500),  MatWhite);
	SpawnBoxActor(TEXT("Z2_ExteriorSun"), FZone2, Z2 + FVector(-520, 0, 25),   FVector(350, 700, 50),  MatExtSun);
	SpawnBoxActor(TEXT("Z2_InnerBox"),    FZone2, Z2 + FVector(-80, 100, 75),  FVector(100, 100, 150), MatWhite);

	if (APointLight* DimBulb = World->SpawnActor<APointLight>(APointLight::StaticClass(), Z2 + FVector(210, 0, 310), FRotator::ZeroRotator, SpawnParams))
	{
		DimBulb->SetActorLabel(TEXT("Z2_DarkRoom_DimBulb"));
		DimBulb->SetFolderPath(TEXT("Lighting"));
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
	// ZONE 3: Dynamic Moving Wall & Occluder (X=1400, Y=0)
	// =========================================================================
	const FName FZone3(TEXT("Zone3_Dynamic"));
	const FVector Z3(1400, 0, 0);
	SpawnBoxActor(TEXT("Z3_Floor"),            FZone3, Z3 + FVector(0, 0, -25),     FVector(800, 800, 50),  MatWhite);
	SpawnBoxActor(TEXT("Z3_Ceiling"),          FZone3, Z3 + FVector(160, 0, 425),   FVector(480, 800, 50),  MatWhite);
	SpawnBoxActor(TEXT("Z3_BackWall"),         FZone3, Z3 + FVector(375, 0, 200),   FVector(50, 800, 450),  MatWhite);
	SpawnBoxActor(TEXT("Z3_SideWallR"),        FZone3, Z3 + FVector(0, 375, 200),   FVector(800, 50, 450),  MatWhite);
	SpawnBoxActor(TEXT("Z3_SideWallL"),        FZone3, Z3 + FVector(0, -375, 200),  FVector(800, 50, 450),  MatWhite);
	SpawnBoxActor(TEXT("Z3_DynamicColorWall"), FZone3, Z3 + FVector(60, -240, 170), FVector(280, 50, 320),  MatOrange, true);
	SpawnBoxActor(TEXT("Z3_DynamicOccluder"),  FZone3, Z3 + FVector(140, 140, 125), FVector(120, 120, 250), MatBlue, true);

	if (APointLight* DynLight = World->SpawnActor<APointLight>(APointLight::StaticClass(), Z3 + FVector(-20, -40, 260), FRotator::ZeroRotator, SpawnParams))
	{
		DynLight->SetActorLabel(TEXT("Z3_DynamicPointLight"));
		DynLight->SetFolderPath(TEXT("Lighting"));
		if (UPointLightComponent* PL = Cast<UPointLightComponent>(DynLight->GetLightComponent()))
		{
			PL->SetMobility(EComponentMobility::Movable);
			PL->SetIntensityUnits(ELightUnits::Candelas);
			PL->SetIntensity(20.0f);
			PL->SetAttenuationRadius(880.0f);
			PL->SetLightColor(FLinearColor(1.0f, 0.95f, 0.85f));
			PL->SetCastShadows(true);
		}
	}

	// =========================================================================
	// ZONE 4: Multi-Pillar Corridor (X=1400, Y=1400)
	// =========================================================================
	const FName FZone4(TEXT("Zone4_Corridor"));
	const FVector Z4(1400, 1400, 0);
	SpawnBoxActor(TEXT("Z4_Floor"),     FZone4, Z4 + FVector(0, 0, -25),    FVector(1200, 550, 50),  MatWhite);
	SpawnBoxActor(TEXT("Z4_Ceiling"),   FZone4, Z4 + FVector(0, 0, 425),    FVector(1200, 550, 50),  MatWhite);
	SpawnBoxActor(TEXT("Z4_SolidWall"), FZone4, Z4 + FVector(0, -250, 200), FVector(1200, 50, 450),  MatSandstone);
	SpawnBoxActor(TEXT("Z4_EndWall"),   FZone4, Z4 + FVector(575, 0, 200),  FVector(50, 550, 450),   MatEndBlue);
	for (int32 i = 0; i < 4; ++i)
	{
		const double PX = -360.0 + i * 240.0;
		SpawnBoxActor(FString::Printf(TEXT("Z4_Pillar_%d"), i), FZone4, Z4 + FVector(PX, 210, 200), FVector(70, 70, 420), MatWhite);
	}
	SpawnBoxActor(TEXT("Z4_SunDeck"), FZone4, Z4 + FVector(0, 480, -25), FVector(1200, 420, 50), MatSunDeck);

	// =========================================================================
	// PlayerStart & 4 Named Camera Bookmarks (Pilot in Editor in 1 click!)
	// =========================================================================
	if (APlayerStart* PS = World->SpawnActor<APlayerStart>(APlayerStart::StaticClass(), FVector(-320, 0, 120), FRotator::ZeroRotator, SpawnParams))
	{
		PS->SetActorLabel(TEXT("PlayerStart_Zone1_Cornell"));
		PS->SetFolderPath(TEXT("Cameras"));
	}

	SpawnCam(TEXT("Cam_Z1_Cornell"),  FVector(-320, 0, 195),    FRotator(-6.0f, 0.0f, 0.0f),   82.0f);
	SpawnCam(TEXT("Cam_Z2_ThinWall"), FVector(180, 1400, 180),  FRotator(-6.0f, 180.0f, 0.0f), 82.0f);
	SpawnCam(TEXT("Cam_Z3_Dynamic"),  FVector(1100, 0, 185),    FRotator(-7.0f, 0.0f, 0.0f),   82.0f);
	SpawnCam(TEXT("Cam_Z4_Corridor"), FVector(920, 1420, 175),  FRotator(-4.0f, 0.0f, 0.0f),   78.0f);

	// Save /Game/Maps/L_BrickGI_Test.umap
	FAssetRegistryModule::AssetCreated(World);
	WorldPkg->MarkPackageDirty();

	const FString MapFilePath = FPackageName::LongPackageNameToFilename(MapPackageName, FPackageName::GetMapPackageExtension());
	FSavePackageArgs MapSaveArgs;
	MapSaveArgs.TopLevelFlags = RF_Public | RF_Standalone;
	MapSaveArgs.SaveFlags = SAVE_NoError;
	const bool bMapSaved = UPackage::SavePackage(WorldPkg, World, *MapFilePath, MapSaveArgs);

	if (!bMapSaved)
	{
		UE_LOG(LogGenBrickGIMap, Error, TEXT("FAILED to save map to %s"), *MapFilePath);
		return 1;
	}

	UE_LOG(LogGenBrickGIMap, Display, TEXT("SUCCESS: Saved persistent UE 5.8.4 test map -> %s"), *MapFilePath);
	return 0;
#else
	return 0;
#endif
}
