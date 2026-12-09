import json

d = json.load(open("forecast.json"))
for name in ("base", "stress"):
    print("==", name)
    for row in d[name]["months"]:
        print(row)
    print({k: v for k, v in d[name].items() if k != "months"})
