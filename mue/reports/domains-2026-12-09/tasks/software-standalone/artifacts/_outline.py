import sys

for name in sys.argv[1:]:
    with open(name, encoding="utf-8") as handle:
        text = handle.read()
    print(name, len(text), "bytes")
    for number, line in enumerate(text.split("\n"), 1):
        stripped = line.lstrip()
        if line.startswith("class ") or stripped.startswith("def "):
            print(number, line)
