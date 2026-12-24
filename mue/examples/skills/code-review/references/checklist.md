# Review checklist

- Does the change preserve existing public contracts?
- Are outside inputs validated and resource use bounded?
- Can cancellation, failure, or restart repeat an unsafe side effect?
- Do tests cover the reported behavior rather than only internal helpers?
- Are credentials excluded from saved state and diagnostics?
