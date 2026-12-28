using System.Collections.Generic;
using System.Threading.Tasks;

namespace Starfall.Server.World
{
    /// <summary>
    /// Server-owned inventory. All mutations go through Apply(), which validates stack limits
    /// from ItemDef, persists the change and pushes a sequenced InventoryDelta to the client.
    /// </summary>
    public sealed class InventoryService
    {
        private readonly Tables _tables;
        private readonly IInventoryStore _store;
        private readonly IClientPush _push;

        public InventoryService(Tables tables, IInventoryStore store, IClientPush push)
        {
            _tables = tables;
            _store = store;
            _push = push;
        }

        public async Task<bool> GrantAsync(long playerId, IReadOnlyList<ItemGrant> grants, string reason)
        {
            var inventory = await _store.LoadAsync(playerId);
            var changes = new List<SlotChange>();
            foreach (var grant in grants)
            {
                var def = _tables.ItemDef.Find(grant.ItemId);
                if (def == null)
                {
                    return false;
                }
                if (!inventory.TryAdd(grant.ItemId, grant.Count, def.MaxStack, changes))
                {
                    // Bag full: overflow goes to the mailbox instead of being dropped.
                    await _push.SendToMailboxAsync(playerId, grant, reason);
                }
            }

            await _store.SaveAsync(playerId, inventory);
            inventory.Seq++;
            await _push.SendAsync(playerId, new InventoryDelta { Seq = inventory.Seq, Changes = changes });
            return true;
        }
    }
}
