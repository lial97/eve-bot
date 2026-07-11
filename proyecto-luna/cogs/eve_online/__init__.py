from .zkill import Zkill
from .prices import Prices
from .events_eve import EventsEve
from .fit_advisor import FitAdvisor

async def setup(bot):
    await bot.add_cog(Zkill(bot))
    await bot.add_cog(Prices(bot))
    await bot.add_cog(EventsEve(bot))
    await bot.add_cog(FitAdvisor(bot))
