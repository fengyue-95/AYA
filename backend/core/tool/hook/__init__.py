"""工具方法钩子子包。"""

from backend.core.tool.hook.browser_session_start_hook import BrowserSessionStartHookProcessor
from backend.core.tool.hook.maps_weather_hook import MapsWeatherHookProcessor

__all__ = ["BrowserSessionStartHookProcessor", "MapsWeatherHookProcessor"]
