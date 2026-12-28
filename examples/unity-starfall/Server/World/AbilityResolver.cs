using System;

namespace Starfall.Server.World
{
    /// <summary>
    /// Authoritative ability resolution. Re-validates everything the client predicted
    /// (cooldown, energy, range) against server state, then applies damage using the
    /// AbilityDef table and the global constants table.
    /// </summary>
    public sealed class AbilityResolver
    {
        private readonly Tables _tables;
        private readonly CooldownStore _cooldowns;

        public AbilityResolver(Tables tables, CooldownStore cooldowns)
        {
            _tables = tables;
            _cooldowns = cooldowns;
        }

        public CastOutcome Resolve(Entity caster, Entity target, int abilityId, long nowMs)
        {
            var def = _tables.AbilityDef.Find(abilityId);
            if (def == null || !_cooldowns.IsReady(caster.Id, abilityId, nowMs))
            {
                return CastOutcome.Rejected("cooldown");
            }
            if (caster.Energy < def.EnergyCost)
            {
                return CastOutcome.Rejected("energy");
            }
            if (target != null && caster.DistanceTo(target) > def.Range + _tables.Constants.RangeTolerance)
            {
                return CastOutcome.Rejected("range");
            }

            caster.Energy -= def.EnergyCost;
            _cooldowns.Start(caster.Id, abilityId, nowMs + (long)(def.CooldownSeconds * 1000));
            if (target == null)
            {
                return CastOutcome.Applied(0);
            }

            var damage = ComputeDamage(def, caster, target);
            target.Health = Math.Max(0, target.Health - damage);
            return CastOutcome.Applied(damage);
        }

        /// <summary>Damage = base * (1 + power / 100) * (1 - armor mitigation), crit doubles.</summary>
        private int ComputeDamage(AbilityDefRow def, Entity caster, Entity target)
        {
            var mitigation = target.Armor / (target.Armor + _tables.Constants.ArmorCurveK);
            var raw = def.BaseDamage * (1f + caster.Power / 100f) * (1f - mitigation);
            if (caster.Rng.NextDouble() < def.CritChance)
            {
                raw *= _tables.Constants.CritMultiplier;
            }
            return (int)MathF.Round(raw);
        }
    }
}
