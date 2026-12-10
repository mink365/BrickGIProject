#include "BrickGITestGameMode.h"
#include "BrickGIDebugShowcase.h"
#include "BrickGITestHarness.h"
#include "Engine/World.h"
#include "GameFramework/DefaultPawn.h"
#include "Misc/CommandLine.h"

namespace
{
	bool IsAutomatedBenchMode()
	{
		return FParse::Param(FCommandLine::Get(), TEXT("BrickGIBench")) ||
			FParse::Param(FCommandLine::Get(), TEXT("BrickGIABTest")) ||
			FParse::Param(FCommandLine::Get(), TEXT("BrickGIBrixelABTest")) ||
			FParse::Param(FCommandLine::Get(), TEXT("BrickGIOctaABTest")) ||
			FParse::Param(FCommandLine::Get(), TEXT("BrickGIOctaOptABTest")) ||
			FParse::Param(FCommandLine::Get(), TEXT("BrickGIAdaptiveABTest")) ||
			FParse::Param(FCommandLine::Get(), TEXT("BrickGISponzaTest")) ||
			FParse::Param(FCommandLine::Get(), TEXT("BrickGIHwVoxABTest")) ||
			FParse::Param(FCommandLine::Get(), TEXT("BrickGISkyCullTest")) ||
			FParse::Param(FCommandLine::Get(), TEXT("BrickGIAdaptiveDynTest"));
	}
}

ABrickGITestGameMode::ABrickGITestGameMode()
{
	DefaultPawnClass = IsAutomatedBenchMode() ? nullptr : ADefaultPawn::StaticClass();
}

void ABrickGITestGameMode::BeginPlay()
{
	Super::BeginPlay();

	if (UWorld* World = GetWorld())
	{
		FActorSpawnParameters SpawnParams;
		SpawnParams.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
		World->SpawnActor<ABrickGITestHarness>(ABrickGITestHarness::StaticClass(), FVector::ZeroVector, FRotator::ZeroRotator, SpawnParams);

		if (!IsAutomatedBenchMode())
		{
			World->SpawnActor<ABrickGIDebugShowcase>(ABrickGIDebugShowcase::StaticClass(), FVector::ZeroVector, FRotator::ZeroRotator, SpawnParams);
		}
	}
}
