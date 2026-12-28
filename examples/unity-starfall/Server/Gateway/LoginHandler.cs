using System;
using System.Threading.Tasks;

namespace Starfall.Server.Gateway
{
    /// <summary>
    /// Gateway login: validate the platform token, kick any older session of the same account,
    /// issue a session ticket and route the player to the world node that owns their shard.
    /// </summary>
    public sealed class LoginHandler
    {
        private readonly ITokenValidator _tokens;
        private readonly SessionTable _sessions;
        private readonly WorldDirectory _worlds;

        public LoginHandler(ITokenValidator tokens, SessionTable sessions, WorldDirectory worlds)
        {
            _tokens = tokens;
            _sessions = sessions;
            _worlds = worlds;
        }

        public async Task<LoginReply> HandleAsync(Connection conn, LoginRequest request)
        {
            var account = await _tokens.ValidateAsync(request.Account, request.Token);
            if (account == null)
            {
                return LoginReply.Fail("invalid_token");
            }

            // One session per account: the newest login wins and the old connection is closed.
            if (_sessions.TryGet(account.Id, out var previous))
            {
                await previous.Connection.CloseAsync("logged_in_elsewhere");
                _sessions.Remove(account.Id);
            }

            var session = _sessions.Create(account.Id, conn, ttl: TimeSpan.FromMinutes(2));
            var world = _worlds.Resolve(account.ShardId);
            await world.EnterAsync(account.Id, session.Ticket);
            return LoginReply.Success(session.Ticket, world.Address);
        }

        public Task<ResumeReply> ResumeAsync(Connection conn, ResumeRequest request)
        {
            // A ticket survives a short disconnect (ttl) so mobile clients can reconnect.
            if (!_sessions.TryResume(request.SessionTicket, conn))
            {
                return Task.FromResult(ResumeReply.Fail("session_expired"));
            }
            return Task.FromResult(ResumeReply.Success());
        }
    }
}
