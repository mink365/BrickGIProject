#pragma once

#include "CoreMinimal.h"
#include "Commandlets/Commandlet.h"
#include "GenerateBrickGITestMapCommandlet.generated.h"

/**
 * Generates persistent UE 5.8.4 level asset /Game/Maps/L_BrickGI_Test.umap
 * and material instances /Game/Materials/MI_BrickGI_*.uasset containing all 4
 * MobileBrickGI test zones (Cornell, 0.5m ThinWall, Dynamic, Multi-Pillar Corridor).
 *
 * Usage:
 *   UnrealEditor-Cmd.exe BrickGIProject.uproject -run=GenerateBrickGITestMap
 */
UCLASS()
class BRICKGIPROJECT_API UGenerateBrickGITestMapCommandlet : public UCommandlet
{
	GENERATED_BODY()

public:
	UGenerateBrickGITestMapCommandlet();
	virtual int32 Main(const FString& Params) override;
};
