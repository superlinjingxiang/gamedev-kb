using System;
using System.Collections.Generic;
using System.Threading.Tasks;

namespace Starfall.Net
{
    /// <summary>
    /// Opcode-based message dispatch. Handlers are registered per message type; requests get a
    /// sequence number and complete when the reply with the same sequence arrives.
    /// </summary>
    public sealed class MessageRouter
    {
        private readonly Dictionary<ushort, Action<Message>> _handlers = new();
        private readonly Dictionary<uint, TaskCompletionSource<Message>> _pending = new();
        private readonly ITransport _transport;
        private uint _nextSeq = 1;

        public MessageRouter(ITransport transport) => _transport = transport;

        public void On<T>(Action<T> handler) where T : Message
        {
            _handlers[Opcodes.Of<T>()] = m => handler((T)m);
        }

        public void Send(Message message) => _transport.Send(Codec.Encode(message, 0));

        public async Task<T> Request<T>(Message request) where T : Message
        {
            var seq = _nextSeq++;
            var tcs = new TaskCompletionSource<Message>();
            _pending[seq] = tcs;
            _transport.Send(Codec.Encode(request, seq));
            var done = await Task.WhenAny(tcs.Task, Task.Delay(TimeSpan.FromSeconds(10)));
            _pending.Remove(seq);
            return done == tcs.Task ? tcs.Task.Result as T : null;
        }

        public void Dispatch(byte[] frame)
        {
            var (seq, message) = Codec.Decode(frame);
            if (seq != 0 && _pending.TryGetValue(seq, out var tcs))
            {
                tcs.TrySetResult(message);
                return;
            }
            if (_handlers.TryGetValue(message.Opcode, out var handler))
            {
                handler(message);
            }
        }
    }
}
