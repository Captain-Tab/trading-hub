import json
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def sample(folder):
    subprocess.run(["/usr/bin/swift", HERE/"sample.swift", folder],
                   timeout=90, check=True, stderr=subprocess.PIPE)


def probe(file):
    return json.loads(subprocess.run(["/usr/bin/swift", HERE.parent/"document.swift"],
                      input=file.read_bytes(), capture_output=True, check=True, timeout=90).stdout)


class LocalBackend(unittest.TestCase):
    def test_real_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            sample(d)
            for name in ("shot.png", "mixed.pdf", "report.pdf"):
                result = probe(d/name)
                self.assertFalse(result["missing"], result)
                text = "".join(result["pages"]).replace(" ","")
                self.assertIn("交易记录", text)
                self.assertIn("Market", text)
                if name.endswith("pdf"):
                    self.assertIn("Report", text)
                print(name, result)
            self.assertTrue(probe(d/"locked.pdf")["missing"])

    def test_active(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            for key in (b"/OpenAction", b"/EmbeddedFiles"):
                # 仅构造静态字典标记，不嵌入可执行内容。
                data = b"%PDF-1.4\n"
                offsets = []
                for i, obj in enumerate((
                    b"/Type /Catalog /Pages 2 0 R " + key + b" << >>",
                    b"/Type /Pages /Count 1 /Kids [3 0 R]",
                    b"/Type /Page /Parent 2 0 R /MediaBox [0 0 100 100]"
                ), 1):
                    offsets.append(len(data))
                    data += b"%d 0 obj\n<< %s >>\nendobj\n" % (i, obj)
                pos = len(data)
                data += b"xref\n0 4\n0000000000 65535 f \n"
                data += b"".join(b"%010d 00000 n \n" % n for n in offsets)
                data += b"trailer\n<< /Size 4 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % pos
                file = d/"marker.pdf"
                file.write_bytes(data)
                self.assertTrue(probe(file)["active"])
