#pragma once

#include "CoreMinimal.h"
#include "GameFramework/GameModeBase.h"
#include "BrickGITestGameMode.generated.h"

UCLASS()
class BRICKGIPROJECT_API ABrickGITestGameMode : public AGameModeBase
{
	GENERATED_BODY()

public:
	ABrickGITestGameMode();
	virtual void BeginPlay() override;
};
