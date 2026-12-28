using System;
using System.Collections.Generic;

namespace Starfall.Server.World
{
    /// <summary>
    /// Rolls a LootDrop group: each row has a weight; Guaranteed rows always drop.
    /// The group id is referenced from enemy and chest definitions, so balancing is purely
    /// data-driven - designers change LootDrop rows, not code.
    /// </summary>
    public sealed class LootRoller
    {
        private readonly Tables _tables;

        public LootRoller(Tables tables) => _tables = tables;

        public List<ItemGrant> Roll(int groupId, Random rng)
        {
            var result = new List<ItemGrant>();
            var rows = _tables.LootDrop.Group(groupId);
            var totalWeight = 0;
            foreach (var row in rows)
            {
                if (row.Guaranteed)
                {
                    result.Add(new ItemGrant(row.ItemId, row.Count));
                }
                else
                {
                    totalWeight += row.Weight;
                }
            }

            if (totalWeight <= 0)
            {
                return result;
            }

            var pick = rng.Next(totalWeight);
            foreach (var row in rows)
            {
                if (row.Guaranteed)
                {
                    continue;
                }
                pick -= row.Weight;
                if (pick < 0)
                {
                    result.Add(new ItemGrant(row.ItemId, row.Count));
                    break;
                }
            }
            return result;
        }
    }
}
