#include "BrickGITestGameMode.h"
#include "BrickGITestHarness.h"
#include "Engine/World.h"
#include "GameFramework/DefaultPawn.h"
#include "Misc/CommandLine.h"

ABrickGITestGameMode::ABrickGITestGameMode()
{
	DefaultPawnClass = FParse::Param(FCommandLine::Get(), TEXT("BrickGIBench")) ? nullptr : ADefaultPawn::StaticClass();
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
