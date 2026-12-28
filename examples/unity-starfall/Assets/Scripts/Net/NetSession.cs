using System;
using System.Threading.Tasks;
using UnityEngine;

namespace Starfall.Net
{
    /// <summary>
    /// Client connection lifecycle: connect -> login handshake -> heartbeat -> reconnect.
    /// A reconnect re-sends the session ticket; if the gateway rejects it the client must go
    /// back to the login screen (the server has already released the session).
    /// </summary>
    public sealed class NetSession : IDisposable
    {
        public enum State { Disconnected, Connecting, LoggingIn, Online, Reconnecting }

        private const float HeartbeatInterval = 5f;
        private const int MaxReconnectAttempts = 3;

        private readonly ITransport _transport;
        private readonly MessageRouter _router;
        private string _ticket;
        private float _lastHeartbeat;

        public State Current { get; private set; } = State.Disconnected;
        public event Action<State> StateChanged;

        public NetSession(ITransport transport, MessageRouter router)
        {
            _transport = transport;
            _router = router;
            _transport.Received += _router.Dispatch;
            _transport.Closed += OnTransportClosed;
        }

        public async Task<bool> LoginAsync(string host, int port, string account, string token)
        {
            SetState(State.Connecting);
            if (!await _transport.ConnectAsync(host, port))
            {
                SetState(State.Disconnected);
                return false;
            }

            SetState(State.LoggingIn);
            var reply = await _router.Request<LoginReply>(new LoginRequest { Account = account, Token = token });
            if (reply == null || !reply.Ok)
            {
                SetState(State.Disconnected);
                return false;
            }

            _ticket = reply.SessionTicket;
            SetState(State.Online);
            return true;
        }

        public void Tick(float now)
        {
            if (Current == State.Online && now - _lastHeartbeat >= HeartbeatInterval)
            {
                _lastHeartbeat = now;
                _router.Send(new Heartbeat());
            }
        }

        private async void OnTransportClosed()
        {
            if (Current != State.Online)
            {
                return;
            }

            SetState(State.Reconnecting);
            for (var attempt = 1; attempt <= MaxReconnectAttempts; attempt++)
            {
                await Task.Delay(TimeSpan.FromSeconds(attempt * 2));
                if (await _transport.ReconnectAsync() &&
                    await _router.Request<ResumeReply>(new ResumeRequest { SessionTicket = _ticket }) is { Ok: true })
                {
                    SetState(State.Online);
                    return;
                }
            }

            Debug.LogWarning("Reconnect failed; returning to login");
            SetState(State.Disconnected);
        }

        private void SetState(State next)
        {
            Current = next;
            StateChanged?.Invoke(next);
        }

        public void Dispose()
        {
            _transport.Received -= _router.Dispatch;
            _transport.Closed -= OnTransportClosed;
        }
    }
}
