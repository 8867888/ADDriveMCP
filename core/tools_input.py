"""Mouse & keyboard input simulation"""

from . import driver
from . import result


def register(mcp):
    @mcp.tool()
    def move_mouse(x: int, y: int, absolute: bool = False) -> str:
        """Move mouse. absolute=False relative, True absolute coords"""
        try:
            ok = driver.call(driver.MoveMouse, x, y, 1 if absolute else 0)
            if not ok:
                return result.fail("move mouse failed", data={"x": x, "y": y, "absolute": absolute})
            return result.ok({"x": x, "y": y, "absolute": absolute})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def click_mouse(button: int = 1, action: int = 2) -> str:
        """Mouse click. button: 1=left 2=right 3=middle 5=side_down 6=side_up. action: 0=down 1=up 2=click"""
        try:
            ok = driver.call(driver.ClicMouse, button, action)
            if not ok:
                return result.fail("click mouse failed", data={"button": button, "action": action})
            return result.ok({"button": button, "action": action})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def mouse_wheel(delta: int) -> str:
        """Mouse wheel. delta: positive=up, negative=down"""
        try:
            ok = driver.call(driver.MouseWheel, delta)
            if not ok:
                return result.fail("mouse wheel failed", data={"delta": delta})
            return result.ok({"delta": delta})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def press_key(vk_code: int, action: int = 0) -> str:
        """Keyboard key press. vk_code: virtual key code. action: 0=down 1=up"""
        try:
            ok = driver.call(driver.ClicKeyBoard, vk_code, action)
            if not ok:
                return result.fail("press key failed", data={"vk_code": vk_code, "action": action})
            return result.ok({"vk_code": vk_code, "action": action})
        except Exception as exc:
            return result.exception(exc)
