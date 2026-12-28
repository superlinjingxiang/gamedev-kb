#include "AKAbilityComponent.h"

#include "Net/UnrealNetwork.h"

UAKAbilityComponent::UAKAbilityComponent()
{
	SetIsReplicatedByDefault(true);
}

void UAKAbilityComponent::TryActivateSlot(int32 SlotIndex)
{
	// Owning client forwards to the server; listen-server / standalone validate directly.
	if (GetOwnerRole() < ROLE_Authority)
	{
		ServerActivateSlot(SlotIndex);
		return;
	}
	ServerActivateSlot_Implementation(SlotIndex);
}

void UAKAbilityComponent::ServerActivateSlot_Implementation(int32 SlotIndex)
{
	if (!SlotRows.IsValidIndex(SlotIndex) || WeaponData == nullptr)
	{
		return;
	}
	const FAKWeaponRow* Row = WeaponData->FindRow<FAKWeaponRow>(SlotRows[SlotIndex], TEXT("ActivateSlot"));
	if (Row == nullptr)
	{
		return;
	}
	const float Now = GetWorld()->GetTimeSeconds();
	if (CooldownEndTimes.IsValidIndex(SlotIndex) && CooldownEndTimes[SlotIndex] > Now)
	{
		return; // still cooling down - silently ignored, the replicated end time drives the UI
	}
	CooldownEndTimes.SetNum(SlotRows.Num());
	CooldownEndTimes[SlotIndex] = Now + Row->CooldownSeconds;
	// Damage application lives in the projectile actor, which reads Row->Damage.
}

void UAKAbilityComponent::GetLifetimeReplicatedProps(TArray<FLifetimeProperty>& OutLifetimeProps) const
{
	Super::GetLifetimeReplicatedProps(OutLifetimeProps);
	DOREPLIFETIME_CONDITION(UAKAbilityComponent, CooldownEndTimes, COND_OwnerOnly);
}
