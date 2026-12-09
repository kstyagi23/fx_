import re
t = open("REPORT.md", encoding="utf-8").read()
w = [x for x in re.split(r"\s+", t) if x.strip()]
print("strict tokens incl markup:", len(w))
print("citations:", sorted(set(re.findall(r"S[1-6]", t))))
