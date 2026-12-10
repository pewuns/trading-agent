"""Chart image rendering for the AI vision pipeline."""

import base64
import io
from types import SimpleNamespace


def generate_chart_image(data, title, max_bars=80, dependencies=None):
    """Render recent OHLC candles as a base64-encoded PNG image."""
    deps = dependencies if not isinstance(dependencies, dict) else SimpleNamespace(**dependencies)
    if not deps.CHART_AI_AVAILABLE:
        return None
    opens = (data.get("opens") or [])[-max_bars:]
    highs = (data.get("highs") or [])[-max_bars:]
    lows = (data.get("lows") or [])[-max_bars:]
    closes = (data.get("prices") or [])[-max_bars:]
    count = len(closes)
    if count < 10 or len(opens) != count or len(highs) != count or len(lows) != count:
        return None

    figure, axes = deps.plt.subplots(figsize=(8, 4), dpi=100)
    for index in range(count):
        up = closes[index] >= opens[index]
        color = "#26a69a" if up else "#ef5350"
        axes.plot([index, index], [lows[index], highs[index]], color=color, linewidth=0.8)
        body_bottom = min(opens[index], closes[index])
        body_height = abs(closes[index] - opens[index])
        if body_height <= 0:
            body_height = max((highs[index] - lows[index]) * 0.01, 1e-9)
        axes.add_patch(
            deps.Rectangle((index - 0.3, body_bottom), 0.6, body_height, color=color)
        )
    axes.set_xlim(-1, count)
    axes.set_title(title, fontsize=10)
    axes.set_xticks([])
    axes.grid(True, alpha=0.2)
    figure.tight_layout()
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png")
    deps.plt.close(figure)
    buffer.seek(0)
    return base64.b64encode(buffer.read()).decode("utf-8")
