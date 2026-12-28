using NUnit.Framework;
using Starfall.Gameplay.Combat;

namespace Starfall.Tests
{
    public sealed class AbilityRunnerTests
    {
        [Test]
        public void CastIsRejectedLocallyWhileOnCooldown()
        {
            var fixture = AbilityFixture.Create(abilityId: 1001, cooldown: 3f);
            Assert.AreEqual(CastResult.Sent, fixture.Runner.TryCast(1001, fixture.Caster, null, now: 0f));
            Assert.AreEqual(CastResult.OnCooldown, fixture.Runner.TryCast(1001, fixture.Caster, null, now: 1f));
        }
    }
}
