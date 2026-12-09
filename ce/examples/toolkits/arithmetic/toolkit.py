"""A language-neutral c[e] command toolkit using only Python's standard library."""

import json
import math
import sys


def main():
    request = json.loads(sys.stdin.buffer.readline(262145))
    response = {"version": 1, "id": request.get("id", "")}
    try:
        if request.get("version") != 1 or request.get("tool") != "sum_numbers":
            raise ValueError("unsupported protocol or tool")
        data = request["input"]
        if set(data) != {"numbers"}:
            raise ValueError("expected only numbers")
        numbers = data["numbers"]
        if not isinstance(numbers, list) or len(numbers) > 1024:
            raise ValueError("expected at most 1024 numbers")
        if any(type(n) not in (int, float) or not math.isfinite(n) for n in numbers):
            raise ValueError("all values must be finite numbers")
        total = sum(numbers)
        if not math.isfinite(total):
            raise ValueError("sum is outside the supported range")
        response["result"] = {"sum": total}
    except (ValueError, KeyError, TypeError, OverflowError) as error:
        response["error"] = str(error)
    print(json.dumps(response, separators=(",", ":"), allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
