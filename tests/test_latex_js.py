"""LaTeX-Vorschau im Frage-Editor (web/latex.js, 0.37.1). Laeuft mit Node.js, sonst uebersprungen."""
import json
import pathlib
import shutil
import subprocess
import unittest

LATEX = pathlib.Path(__file__).resolve().parent.parent / "web" / "latex.js"


def umsetzen(*formeln):
    skript = "const L = require(%s); console.log(JSON.stringify(%s.map(f => L.formel(f))));" % (json.dumps(str(LATEX)), json.dumps(list(formeln)))
    return json.loads(subprocess.run(["node", "-e", skript], capture_output=True, text=True, check=True).stdout)


@unittest.skipUnless(shutil.which("node"), "Node.js fehlt")
class LatexVorschau(unittest.TestCase):
    def test_formeln(self):
        bruch, index, wurzel, grad, unbekannt = umsetzen(r"\frac{U}{I}", r"I_B = 6{,}7\,\text{mA}", r"\sqrt[3]{x^2}",
                                                          r"\alpha = 30^\circ", r"\foo")
        self.assertIn('<span class="fm-zaehler"><i>U</i></span><span class="fm-nenner"><i>I</i></span>', bruch)
        self.assertIn("<i>I</i><sub><i>B</i></sub>", index)
        self.assertIn("6,7", index)
        self.assertIn('<span class="fr-latex-text">mA</span>', index)
        self.assertIn('<sup>3</sup><span class="fm-wurzel">', wurzel)
        self.assertIn("α", grad)
        self.assertIn("30°", grad)
        self.assertIn('<span class="fm-fehler">\\foo</span>', unbekannt)

    def test_im_text(self):
        skript = ("const L = require(%s); console.log(JSON.stringify([L.imText('<p>A $$x &lt; 1$$ und \\\\(y\\\\)</p>'), "
                  "L.hat('ohne'), L.hat('mit $$x$$')]));" % json.dumps(str(LATEX)))
        text, ohne, mit = json.loads(subprocess.run(["node", "-e", skript], capture_output=True, text=True, check=True).stdout)
        self.assertTrue(text.startswith("<p>A <span class=\"fm-heft fr-latex\"><i>x</i><span class=\"fm-op\">&lt;</span>1</span> und "))
        self.assertIn("<i>y</i>", text)
        self.assertEqual((ohne, mit), (False, True))


if __name__ == "__main__":
    unittest.main()
