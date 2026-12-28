using Starfall.Core.Tables;
using Starfall.Net;
using UnityEngine;

namespace Starfall.Gameplay.Combat
{
    /// <summary>
    /// Client side of ability casting. Performs only *predictive* checks (cooldown, energy,
    /// range) to give instant feedback; the server's AbilityResolver is authoritative and may
    /// still reject the cast. Ability numbers come from the AbilityDef table.
    /// </summary>
    public sealed class AbilityRunner
    {
        private readonly TableRegistry _tables;
        private readonly MessageRouter _net;
        private readonly CooldownBook _cooldowns = new();

        public AbilityRunner(TableRegistry tables, MessageRouter net)
        {
            _tables = tables;
            _net = net;
            _net.On<CastRejected>(OnCastRejected);
        }

        public CastResult TryCast(int abilityId, Actor caster, Actor target, float now)
        {
            var def = _tables.Get<AbilityDefTable>("AbilityDef")?.Find(abilityId);
            if (def == null)
            {
                return CastResult.UnknownAbility;
            }
            if (!_cooldowns.IsReady(abilityId, now))
            {
                return CastResult.OnCooldown;
            }
            if (caster.Energy < def.EnergyCost)
            {
                return CastResult.NotEnoughEnergy;
            }
            if (target != null && Vector3.Distance(caster.Position, target.Position) > def.Range)
            {
                return CastResult.OutOfRange;
            }

            _cooldowns.Start(abilityId, now, def.CooldownSeconds);
            caster.PlayCastAnimation(def.AnimationKey);
            _net.Send(new CastRequest { AbilityId = abilityId, TargetId = target?.Id ?? 0 });
            return CastResult.Sent;
        }

        private void OnCastRejected(CastRejected msg)
        {
            // Server disagreed (e.g. stale energy): roll back the predicted cooldown.
            _cooldowns.Reset(msg.AbilityId);
        }
    }
}
