#include "BrickGITestGameMode.h"
#include "BrickGITestHarness.h"
#include "Engine/World.h"
#include "GameFramework/DefaultPawn.h"
#include "Misc/CommandLine.h"

ABrickGITestGameMode::ABrickGITestGameMode()
{
	const bool bAutomated = FParse::Param(FCommandLine::Get(), TEXT("BrickGIBench")) ||
		FParse::Param(FCommandLine::Get(), TEXT("BrickGIABTest")) ||
		FParse::Param(FCommandLine::Get(), TEXT("BrickGIBrixelABTest")) ||
		FParse::Param(FCommandLine::Get(), TEXT("BrickGIOctaABTest")) ||
		FParse::Param(FCommandLine::Get(), TEXT("BrickGIOctaOptABTest")) ||
		FParse::Param(FCommandLine::Get(), TEXT("BrickGIAdaptiveABTest")) ||
		FParse::Param(FCommandLine::Get(), TEXT("BrickGISponzaTest")) ||
		FParse::Param(FCommandLine::Get(), TEXT("BrickGIHwVoxABTest"));
	DefaultPawnClass = bAutomated ? nullptr : ADefaultPawn::StaticClass();
}

void ABrickGITestGameMode::BeginPlay()
{
	Super::BeginPlay();

	if (UWorld* World = GetWorld())
	{
		FActorSpawnParameters SpawnParams;
		SpawnParams.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
		World->SpawnActor<ABrickGITestHarness>(ABrickGITestHarness::StaticClass(), FVector::ZeroVector, FRotator::ZeroRotator, SpawnParams);
	}
}
