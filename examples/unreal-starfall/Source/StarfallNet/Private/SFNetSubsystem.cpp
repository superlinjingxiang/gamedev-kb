#include "SFNetSubsystem.h"

#include "Engine/GameInstance.h"
#include "TimerManager.h"

static constexpr int32 MaxReconnectAttempts = 3;

void USFNetSubsystem::Initialize(FSubsystemCollectionBase& Collection)
{
	Super::Initialize(Collection);
	SetState(ESFNetState::Offline);
}

void USFNetSubsystem::Deinitialize()
{
	GetGameInstance()->GetTimerManager().ClearTimer(ReconnectTimer);
	Super::Deinitialize();
}

void USFNetSubsystem::Connect(const FString& Host, int32 Port, const FString& Ticket)
{
	SessionTicket = Ticket;
	ReconnectAttempts = 0;
	SetState(ESFNetState::Connecting);
	// Socket creation omitted in the example; on success the socket layer calls SetState(Online).
}

void USFNetSubsystem::HandleSocketClosed()
{
	if (State != ESFNetState::Online && State != ESFNetState::Reconnecting)
	{
		return;
	}
	if (++ReconnectAttempts > MaxReconnectAttempts)
	{
		// Give up: the UI layer listens for Offline and returns to the title screen.
		SetState(ESFNetState::Offline);
		return;
	}
	SetState(ESFNetState::Reconnecting);
	GetGameInstance()->GetTimerManager().SetTimer(
		ReconnectTimer, [this]() { SetState(ESFNetState::Connecting); }, 2.0f * ReconnectAttempts, false);
}

void USFNetSubsystem::SetState(ESFNetState Next)
{
	State = Next;
	OnStateChanged.Broadcast(Next);
}
