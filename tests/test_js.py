# SPDX-License-Identifier: GPL-2.0-or-later
# © Cédric COCHART
"""Essais JavaScript sans navigateur (node), lancés avec les essais Python."""

import pathlib
import shutil
import subprocess
import unittest

RACINE = pathlib.Path(__file__).resolve().parent.parent


class EssaisJavaScript(unittest.TestCase):
    def test_calage_ortho(self):
        if shutil.which("node") is None:
            self.skipTest("node absent : essais JavaScript sautés")
        resultat = subprocess.run(
            ["node", "tests/test_calage_ortho.mjs"],
            cwd=RACINE,
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(
            resultat.returncode,
            0,
            f"test_calage_ortho.mjs en échec\nstdout :\n{resultat.stdout}\nstderr :\n{resultat.stderr}",
        )


if __name__ == "__main__":
    unittest.main()
