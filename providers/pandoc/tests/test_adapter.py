"""Provider tests for Pandoc adapter."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
ADAPTER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "adapter.py")
SAMPLE_MD = os.path.join(ROOT, "conformance", "fixtures", "document", "sample.md")


class PandocTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def call(self, *requests):
        bin_dir = os.path.join(os.path.dirname(os.path.dirname(sys.executable)), "bin")
        env = {**os.environ, "CW_BIN_DIR": bin_dir}
        lines = "".join(json.dumps({"jsonrpc": "2.0", "id": i, **r}) + "\n" for i, r in enumerate(requests))
        out = subprocess.run([sys.executable, "-I", "-X", "utf8", ADAPTER], input=lines, capture_output=True, text=True,
                             encoding="utf-8", env=env).stdout
        return [json.loads(line) for line in out.splitlines()]

    def test_markdown_to_html_and_docx(self):
        html = self.call({"method": "invoke", "params": {
            "capability": "document.convert.markup@1", "settings": {"format": "html", "standalone": True},
            "inputs": {"document": {"path": SAMPLE_MD, "format": "md"}}, "output_dir": self.tmp,
        }})[0]["result"]["outputs"]["document"]
        with open(html["path"], encoding="utf-8") as f:
            self.assertIn("CreativeWorkshop Sample", f.read())

        docx = self.call({"method": "invoke", "params": {
            "capability": "document.convert.markup@1", "settings": {"format": "docx", "standalone": True},
            "inputs": {"document": {"path": SAMPLE_MD, "format": "md"}}, "output_dir": self.tmp,
        }})[0]["result"]["outputs"]["document"]
        self.assertGreater(os.path.getsize(docx["path"]), 1000)

    def test_html_uses_the_title_of_the_document(self):
        for front, title in (("---\ntitle: Annual report\n---\n\n", "Annual report"), ("", "Document")):
            source = os.path.join(self.tmp, "report.md")
            with open(source, "w", encoding="utf-8") as f:
                f.write(front + "Hello\n")
            html = self.call({"method": "invoke", "params": {
                "capability": "document.convert.markup@1", "settings": {"format": "html"},
                "inputs": {"document": {"path": source, "format": "md"}}, "output_dir": self.tmp,
            }})[0]["result"]["outputs"]["document"]
            with open(html["path"], encoding="utf-8") as f:
                self.assertIn(f"<title>{title}</title>", f.read())

    def test_docx_pictures_are_embedded_in_html(self):
        picture = os.path.join(self.tmp, "dot.svg")
        with open(picture, "w", encoding="utf-8") as f:
            f.write('<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><rect width="8" height="8"/></svg>')
        source = os.path.join(self.tmp, "picture.md")
        with open(source, "w", encoding="utf-8") as f:
            f.write(f"![dot]({picture.replace(os.sep, '/')})\n")

        def convert(path, fmt):
            return self.call({"method": "invoke", "params": {
                "capability": "document.convert.markup@1", "settings": {"format": fmt, "standalone": True},
                "inputs": {"document": {"path": path, "format": "md"}}, "output_dir": self.tmp,
            }})[0]["result"]["outputs"]["document"]["path"]

        with open(convert(convert(source, "docx"), "html"), encoding="utf-8") as f:
            self.assertIn('src="data:image/', f.read())


if __name__ == "__main__":
    unittest.main()
