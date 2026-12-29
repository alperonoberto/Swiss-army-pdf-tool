import unittest

try:
    from unidor_pdfs.tooltip import tooltip_position
except ImportError as error:  # Python sin Tk, como en algunos servidores
    raise unittest.SkipTest(str(error)) from error


class TooltipPositionTests(unittest.TestCase):
    WINDOW = (100, 50, 520, 590)

    def test_is_centered_below_the_widget(self):
        self.assertEqual(
            tooltip_position((120, 300, 480, 40), self.WINDOW, (300, 60)),
            (210, 346),
        )

    def test_moves_above_when_it_does_not_fit_below(self):
        self.assertEqual(
            tooltip_position((120, 560, 480, 40), self.WINDOW, (300, 60)),
            (210, 494),
        )

    def test_aligns_with_the_widget_when_it_does_not_fit_centered(self):
        left = tooltip_position((120, 300, 60, 40), self.WINDOW, (300, 60))
        right = tooltip_position((560, 300, 60, 40), self.WINDOW, (300, 60))
        self.assertEqual((left[0], right[0]), (120, 320))

    def test_supports_monitors_to_the_left_of_the_main_one(self):
        x, _ = tooltip_position(
            (-1800, 300, 480, 40), (-1820, 50, 520, 590), (300, 60)
        )
        self.assertEqual(x, -1710)


if __name__ == "__main__":
    unittest.main()
