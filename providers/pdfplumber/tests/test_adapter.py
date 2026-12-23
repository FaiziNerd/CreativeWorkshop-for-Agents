"""Provider tests for pdfplumber adapter."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
ADAPTER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "adapter.py")
TABLE_PDF = os.path.join(ROOT, "conformance", "fixtures", "document", "table.pdf")

sys.path.insert(0, os.path.dirname(ADAPTER))
import adapter  # noqa: E402

LOCK = b"/ID[<00><00>]/Encrypt<</Filter/Standard/V 1/R 2/P -4/O<" + b"00" * 32 + b">/U<" + b"00" * 32 + b">>>"


class PdfplumberTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def call(self, *requests):
        lines = "".join(json.dumps({"jsonrpc": "2.0", "id": i, **r}) + "\n" for i, r in enumerate(requests))
        env = {**os.environ, "PYTHONUTF8": "1"}
        out = subprocess.run([sys.executable, "-I", "-X", "utf8", ADAPTER], input=lines, capture_output=True,
                             text=True, encoding="utf-8", env=env).stdout
        return [json.loads(line) for line in out.splitlines()]

    def write_pdf(self, content, page=b"", trailer=b""):
        """A one-page PDF with the given drawing commands."""
        path = os.path.join(self.tmp, "drawn.pdf")
        objects = [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 400 400]%s/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>" % page,
            b"<</Length %d>>stream\n%s\nendstream" % (len(content), content),
            b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
        ]
        with open(path, "wb") as f:
            f.write(b"%PDF-1.7\n" + b"".join(b"%d 0 obj\n%s\nendobj\n" % (n, body) for n, body in enumerate(objects, 1))
                    + b"trailer\n<</Root 1 0 R/Size 6%s>>\n%%%%EOF" % trailer)
        return path

    def rows(self, path):
        out = adapter.extract_tables(path, {}, self.tmp)["tables"]
        with open(out["path"], encoding="utf-8") as f:
            return [table["rows"] for table in json.load(f)["tables"]]

    def test_bold_text_drawn_twice_is_read_once(self):
        grid = b"".join(b"%d 100 m %d 160 l S " % (x, x) for x in (50, 150, 250))
        grid += b"".join(b"50 %d m 250 %d l S " % (y, y) for y in (100, 130, 160))
        words = ((60, 140, b"Till"), (160, 140, b"Total"), (60, 110, b"Allie"), (160, 110, b"1100"))
        text = b"".join(b"BT /F1 9 Tf %.2f %d Td (%s) Tj ET " % (x + shift, y, word)
                        for x, y, word in words for shift in ((0, .4) if y == 140 else (0,)))
        upright = self.write_pdf(grid + text)
        self.assertEqual(self.rows(upright), [[["Till", "Total"], ["Allie", "1100"]]])
        sideways = self.write_pdf(b"0 1 -1 0 400 0 cm " + grid + text, b"/Rotate 90")
        self.assertEqual(self.rows(sideways), [[["Till", "Total"], ["Allie", "1100"]]])

    def test_locked_pdf_says_what_to_do(self):
        with self.assertRaisesRegex(ValueError, "document.pdf.decrypt"):
            adapter.extract_tables(self.write_pdf(b"", trailer=LOCK), {}, self.tmp)

    def test_rejects_empty_page_in_nonempty_selection(self):
        response = self.call({"method": "invoke", "params": {
            "capability": "document.extract.tables@1", "settings": {"pages": "1,,1"},
            "inputs": {"document": {"path": TABLE_PDF}}, "output_dir": self.tmp,
        }})[0]
        self.assertIn("empty page", response["error"]["message"])

    def test_extracts_tables_as_json_and_csv(self):
        res_json = self.call({"method": "invoke", "params": {
            "capability": "document.extract.tables@1", "settings": {"format": "json", "pages": ""},
            "inputs": {"document": {"path": TABLE_PDF, "format": "pdf"}}, "output_dir": tempfile.mkdtemp(dir=self.tmp),
        }})[0]["result"]["outputs"]["tables"]
        self.assertGreaterEqual(res_json["props"]["table_count"], 1)
        with open(res_json["path"], encoding="utf-8") as f:
            data = json.load(f)
        self.assertIn("Blur", json.dumps(data))

        res_csv = self.call({"method": "invoke", "params": {
            "capability": "document.extract.tables@1", "settings": {"format": "csv", "pages": "1"},
            "inputs": {"document": {"path": TABLE_PDF, "format": "pdf"}}, "output_dir": tempfile.mkdtemp(dir=self.tmp),
        }})[0]["result"]["outputs"]["tables"]
        self.assertEqual(res_csv["format"], "csv")
        with open(res_csv["path"], encoding="utf-8") as f:
            self.assertIn("Blur", f.read())

    def test_accepts_open_ended_page_ranges(self):
        for pages in ("1-", "-1"):
            response = self.call({"method": "invoke", "params": {
                "capability": "document.extract.tables@1", "settings": {"pages": pages},
                "inputs": {"document": {"path": TABLE_PDF}}, "output_dir": tempfile.mkdtemp(dir=self.tmp),
            }})[0]
            self.assertGreaterEqual(response["result"]["outputs"]["tables"]["props"]["table_count"], 1, pages)

    def test_open_ended_ranges_select_only_requested_pages(self):
        self.assertEqual(adapter._parse_pages("-2", 5), [1, 2])
        self.assertEqual(adapter._parse_pages("3-", 5), [3, 4, 5])
        self.assertEqual(adapter._parse_pages("4-, -2", 5), [4, 5, 1, 2])
        for pages in ("0-", "-0", "6-", "-6"):
            with self.subTest(pages=pages), self.assertRaises(ValueError):
                adapter._parse_pages(pages, 5)

    def test_rejects_range_with_no_numbers(self):
        response = self.call({"method": "invoke", "params": {
            "capability": "document.extract.tables@1", "settings": {"pages": "-"},
            "inputs": {"document": {"path": TABLE_PDF}}, "output_dir": self.tmp,
        }})[0]
        self.assertIn("page range '-'", response["error"]["message"])


if __name__ == "__main__":
    unittest.main()
