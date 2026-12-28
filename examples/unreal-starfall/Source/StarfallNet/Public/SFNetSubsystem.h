#pragma once

#include "CoreMinimal.h"
#include "Subsystems/GameInstanceSubsystem.h"
#include "SFNetSubsystem.generated.h"

UENUM()
enum class ESFNetState : uint8
{
	Offline,
	Connecting,
	Online,
	Reconnecting
};

DECLARE_MULTICAST_DELEGATE_OneParam(FOnSFNetStateChanged, ESFNetState);

/** Owns the backend connection for the whole game instance (survives map travel). */
UCLASS()
class STARFALLNET_API USFNetSubsystem : public UGameInstanceSubsystem
{
	GENERATED_BODY()

public:
	virtual void Initialize(FSubsystemCollectionBase& Collection) override;
	virtual void Deinitialize() override;

	void Connect(const FString& Host, int32 Port, const FString& Ticket);
	ESFNetState GetState() const { return State; }

	FOnSFNetStateChanged OnStateChanged;

private:
	void HandleSocketClosed();
	void SetState(ESFNetState Next);

	ESFNetState State = ESFNetState::Offline;
	FString SessionTicket;
	int32 ReconnectAttempts = 0;
	FTimerHandle ReconnectTimer;
};
