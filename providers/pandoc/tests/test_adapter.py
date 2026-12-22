"""Provider tests for Pandoc adapter."""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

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

    def test_docx_pictures_are_embedded_in_html(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><rect width="8" height="8"/></svg>'
        picture = "data:image/svg+xml;base64," + base64.b64encode(svg).decode()
        source = os.path.join(self.tmp, "picture.md")
        with open(source, "w", encoding="utf-8") as f:
            f.write(f"![dot]({picture})\n")

        def convert(path, fmt):
            return self.call({"method": "invoke", "params": {
                "capability": "document.convert.markup@1", "settings": {"format": fmt, "standalone": True},
                "inputs": {"document": {"path": path, "format": "md"}}, "output_dir": self.tmp,
            }})[0]["result"]["outputs"]["document"]["path"]

        with open(convert(convert(source, "docx"), "html"), encoding="utf-8") as f:
            self.assertIn('src="data:image/', f.read())

    def test_a_document_cannot_read_other_files(self):
        private = os.path.join(self.tmp, "private.txt").replace(os.sep, "/")
        with open(private, "w", encoding="utf-8") as f:
            f.write("TOP-SECRET")
        photo = os.path.join(self.tmp, "private.svg").replace(os.sep, "/")
        with open(photo, "w", encoding="utf-8") as f:
            f.write('<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><desc>TOP-SECRET</desc></svg>')
        for ext, fmt, text in (("rst", "html", f"Title\n\n.. include:: {private}\n"),
                               ("rst", "html", f"Title\n\n.. csv-table:: x\n   :file: {private}\n"),
                               ("tex", "html", f"Title \\input{{{private}}}\n"),
                               ("org", "html", f'Title\n\n#+INCLUDE: "{private}"\n'),
                               ("md", "epub", f"Title\n\n![x]({photo})\n")):
            source, out_dir = os.path.join(self.tmp, f"doc.{ext}"), tempfile.mkdtemp(dir=self.tmp)
            with open(source, "w", encoding="utf-8") as f:
                f.write(text)
            self.call({"method": "invoke", "params": {
                "capability": "document.convert.markup@1", "settings": {"format": fmt},
                "inputs": {"document": {"path": source, "format": ext}}, "output_dir": out_dir}})
            for name in os.listdir(out_dir):
                path = os.path.join(out_dir, name)
                if zipfile.is_zipfile(path):
                    with zipfile.ZipFile(path) as z:
                        made = b"".join(z.read(n) for n in z.namelist())
                else:
                    with open(path, "rb") as f:
                        made = f.read()
                self.assertNotIn(b"TOP-SECRET", made, (ext, text))


if __name__ == "__main__":
    unittest.main()
