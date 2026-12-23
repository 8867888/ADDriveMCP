"""Screen info"""

from . import driver
from . import result


def register(mcp):
    @mcp.tool()
    def get_screen_info() -> str:
        """Get physical screen size and mouse position"""
        try:
            w = driver.call(driver.GetPhysicalScreenWidth)
            h = driver.call(driver.GetPhysicalScreenHeight)
            mx = driver.call(driver.GetPhysicalMouseX)
            my = driver.call(driver.GetPhysicalMouseY)
            return result.ok({"screen": {"width": w, "height": h}, "mouse": {"x": mx, "y": my}})
        except Exception as exc:
            return result.exception(exc)
