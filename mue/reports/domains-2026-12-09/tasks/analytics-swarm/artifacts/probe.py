from pathlib import Path
for n in ("events.csv", "fx.csv"):
    b = Path(n).read_bytes()
    print(n, len(b), b[:60], b[-40:], b"BOM" if b.startswith(b"\xef\xbb\xbf") else b"noBOM", b"\r\n" in b)
