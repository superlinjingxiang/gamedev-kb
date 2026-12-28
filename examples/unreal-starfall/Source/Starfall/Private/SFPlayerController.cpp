#include "SFPlayerController.h"

#include "AKAbilityComponent.h"
#include "EnhancedInputComponent.h"
#include "EnhancedInputSubsystems.h"

void ASFPlayerController::BeginPlay()
{
	Super::BeginPlay();

	// The mapping context is added on the owning client only; servers never process input.
	if (ULocalPlayer* LocalPlayer = GetLocalPlayer())
	{
		if (auto* Subsystem = LocalPlayer->GetSubsystem<UEnhancedInputLocalPlayerSubsystem>())
		{
			Subsystem->AddMappingContext(DefaultMapping, /*Priority*/ 0);
		}
	}
}

void ASFPlayerController::SetupInputComponent()
{
	Super::SetupInputComponent();

	auto* Input = CastChecked<UEnhancedInputComponent>(InputComponent);
	for (int32 Slot = 0; Slot < AbilitySlotActions.Num(); ++Slot)
	{
		Input->BindAction(AbilitySlotActions[Slot], ETriggerEvent::Started, this, &ASFPlayerController::HandleAbilitySlot, Slot);
	}
}

void ASFPlayerController::HandleAbilitySlot(int32 SlotIndex)
{
	if (UAKAbilityComponent* Abilities = GetAbilityComponent())
	{
		Abilities->TryActivateSlot(SlotIndex);
	}
}

UAKAbilityComponent* ASFPlayerController::GetAbilityComponent() const
{
	const APawn* ControlledPawn = GetPawn();
	return ControlledPawn ? ControlledPawn->FindComponentByClass<UAKAbilityComponent>() : nullptr;
}
