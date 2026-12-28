using System.Collections.Generic;
using Starfall.Net;

namespace Starfall.Gameplay.Inventory
{
    /// <summary>
    /// Client mirror of the server-owned inventory. Never mutated locally: it only applies
    /// InventoryDelta messages in sequence order and requests a full snapshot on a gap.
    /// </summary>
    public sealed class InventoryCache
    {
        private readonly Dictionary<long, ItemStack> _slots = new();
        private readonly MessageRouter _net;
        private uint _lastSeq;

        public InventoryCache(MessageRouter net)
        {
            _net = net;
            _net.On<InventorySnapshot>(OnSnapshot);
            _net.On<InventoryDelta>(OnDelta);
        }

        public IReadOnlyDictionary<long, ItemStack> Slots => _slots;

        private void OnSnapshot(InventorySnapshot snapshot)
        {
            _slots.Clear();
            foreach (var stack in snapshot.Stacks)
            {
                _slots[stack.Uid] = stack;
            }
            _lastSeq = snapshot.Seq;
        }

        private void OnDelta(InventoryDelta delta)
        {
            if (delta.Seq != _lastSeq + 1)
            {
                // Missed a delta (e.g. during reconnect): resync instead of guessing.
                _net.Send(new InventorySnapshotRequest());
                return;
            }
            foreach (var change in delta.Changes)
            {
                if (change.Count <= 0)
                {
                    _slots.Remove(change.Uid);
                }
                else
                {
                    _slots[change.Uid] = new ItemStack(change.Uid, change.ItemId, change.Count);
                }
            }
            _lastSeq = delta.Seq;
        }
    }
}
