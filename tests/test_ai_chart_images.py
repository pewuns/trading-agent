import base64
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from ai.chart_images import generate_chart_image


class _Axes:
    def __init__(self):
        self.lines = []
        self.patches = []
        self.title = None

    def plot(self, *args, **kwargs):
        self.lines.append((args, kwargs))

    def add_patch(self, patch):
        self.patches.append(patch)

    def set_xlim(self, *args):
        self.xlim = args

    def set_title(self, title, **kwargs):
        self.title = title

    def set_xticks(self, ticks):
        self.xticks = ticks

    def grid(self, *args, **kwargs):
        pass


class _Figure:
    def __init__(self):
        self.saved_format = None

    def tight_layout(self):
        pass

    def savefig(self, buffer, format):
        self.saved_format = format
        buffer.write(b"png-test-payload")


class ChartImageRenderingTests(unittest.TestCase):
    def setUp(self):
        self.axes = _Axes()
        self.figure = _Figure()
        self.pyplot = SimpleNamespace(
            subplots=Mock(return_value=(self.figure, self.axes)),
            close=Mock(),
        )
        self.dependencies = {
            "CHART_AI_AVAILABLE": True,
            "plt": self.pyplot,
            "Rectangle": lambda *args, **kwargs: (args, kwargs),
        }
        self.data = {
            "opens": list(range(10)),
            "highs": [value + 2 for value in range(10)],
            "lows": [value - 1 for value in range(10)],
            "prices": [value + 1 for value in range(10)],
        }

    def test_unavailable_chart_renderer_returns_none(self):
        self.dependencies["CHART_AI_AVAILABLE"] = False

        self.assertIsNone(generate_chart_image(self.data, "DAX", dependencies=self.dependencies))
        self.pyplot.subplots.assert_not_called()

    def test_insufficient_or_misaligned_ohlcv_returns_none(self):
        short_data = {key: values[:9] for key, values in self.data.items()}
        self.assertIsNone(generate_chart_image(short_data, "DAX", dependencies=self.dependencies))

        misaligned = dict(self.data, highs=self.data["highs"][:-1])
        self.assertIsNone(generate_chart_image(misaligned, "DAX", dependencies=self.dependencies))
        self.pyplot.subplots.assert_not_called()

    def test_renders_only_last_requested_bars_and_returns_base64_png(self):
        result = generate_chart_image(
            self.data, "DAX 1h", max_bars=10, dependencies=self.dependencies
        )

        self.assertEqual(base64.b64decode(result), b"png-test-payload")
        self.assertEqual(len(self.axes.lines), 10)
        self.assertEqual(len(self.axes.patches), 10)
        self.assertEqual(self.axes.title, "DAX 1h")
        self.assertEqual(self.figure.saved_format, "png")
        self.pyplot.close.assert_called_once_with(self.figure)

    def test_zero_height_candles_receive_a_visible_minimum_body(self):
        flat = {
            "opens": [10] * 10,
            "highs": [11] * 10,
            "lows": [9] * 10,
            "prices": [10] * 10,
        }

        generate_chart_image(flat, "flat", dependencies=self.dependencies)

        _, kwargs = self.axes.patches[0]
        self.assertGreater(kwargs["height"], 0)


if __name__ == "__main__":
    unittest.main()
