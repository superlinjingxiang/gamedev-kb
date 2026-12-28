#pragma once

#include "CoreMinimal.h"
#include "Components/ActorComponent.h"
#include "Engine/DataTable.h"
#include "AKAbilityComponent.generated.h"

/** One row of DT_Weapons (exported to Content/Data/DT_Weapons.csv for review). */
USTRUCT(BlueprintType)
struct FAKWeaponRow : public FTableRowBase
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere) FText DisplayName;
	UPROPERTY(EditAnywhere) float Damage = 0.f;
	UPROPERTY(EditAnywhere) float FireRate = 1.f;
	UPROPERTY(EditAnywhere) FName AmmoType;
	UPROPERTY(EditAnywhere) float CooldownSeconds = 0.f;
};

/** Server-authoritative ability slots. Clients request activation; the server validates and replicates. */
UCLASS(ClassGroup = (Abilities), meta = (BlueprintSpawnableComponent))
class ABILITYKIT_API UAKAbilityComponent : public UActorComponent
{
	GENERATED_BODY()

public:
	UAKAbilityComponent();

	void TryActivateSlot(int32 SlotIndex);

protected:
	UFUNCTION(Server, Reliable)
	void ServerActivateSlot(int32 SlotIndex);

	virtual void GetLifetimeReplicatedProps(TArray<FLifetimeProperty>& OutLifetimeProps) const override;

	UPROPERTY(EditDefaultsOnly)
	TObjectPtr<UDataTable> WeaponData;

	UPROPERTY(EditDefaultsOnly)
	TArray<FName> SlotRows;

	UPROPERTY(Replicated)
	TArray<float> CooldownEndTimes;
};
