import forecast

# half-up: exact .5 rounds up in magnitude
assert forecast.div_half_up(1, 2) == 1
assert forecast.div_half_up(3, 2) == 2
assert forecast.div_half_up(-1, 2) == -1
assert forecast.div_half_up(-3, 2) == -2
assert forecast.div_half_up(1, 3) == 0
assert forecast.div_half_up(2, 3) == 1
# bps helpers on borderline values
assert forecast.bps(25, 100) == 0          # 0.25 -> 0
assert forecast.bps(50, 100) == 1          # 0.5  -> 1
assert forecast.bps(150, 100) == 2         # 1.5  -> 2
assert forecast.bps(5500000, 10000) == 5500000
assert forecast.bps(4000000, 8000) == 3200000
assert forecast.bps(1275000, 100) == 12750
assert forecast.bps(987750, 100) == 9878   # 9877.5 -> half-up 9878
assert forecast.bps(2000000, 100) == 20000
print("rounding OK")
