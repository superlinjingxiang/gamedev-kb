#pragma once

#include "CoreMinimal.h"
#include "GameFramework/PlayerController.h"
#include "SFPlayerController.generated.h"

class UInputMappingContext;
class UInputAction;
class UAKAbilityComponent;

/** Binds Enhanced Input actions to ability slots on the possessed pawn. */
UCLASS()
class STARFALL_API ASFPlayerController : public APlayerController
{
	GENERATED_BODY()

protected:
	virtual void BeginPlay() override;
	virtual void SetupInputComponent() override;

	UPROPERTY(EditDefaultsOnly, Category = "Input")
	TObjectPtr<UInputMappingContext> DefaultMapping;

	UPROPERTY(EditDefaultsOnly, Category = "Input")
	TArray<TObjectPtr<UInputAction>> AbilitySlotActions;

private:
	void HandleAbilitySlot(int32 SlotIndex);
	UAKAbilityComponent* GetAbilityComponent() const;
};
