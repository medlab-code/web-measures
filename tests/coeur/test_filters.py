# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests de core/filters.py (filtrage des fiches STAC)."""

import unittest

from support import module

filters = module("core.filters")


class PhotoFilterTest(unittest.TestCase):
    """Tests de PhotoFilter.describe et des filtres de métadonnées."""

    def test_describe_max_gps_entier(self):
        """Les valeurs entières se terminant par 0 ne doivent pas perdre leur zéro final."""
        attendus = [
            (10, "GPS ≤ 10 m"),
            (20, "GPS ≤ 20 m"),
            (0, "GPS ≤ 0 m"),
            (2.0, "GPS ≤ 2 m"),
            (2.5, "GPS ≤ 2,5 m"),
            (0.5, "GPS ≤ 0,5 m"),
        ]
        for val, texte in attendus:
            with self.subTest(max_gps=val):
                self.assertEqual(filters.PhotoFilter(max_gps=val).describe(), texte)


if __name__ == "__main__":
    unittest.main()
