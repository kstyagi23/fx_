# C API conventions

Use `include/ce.h` for legacy or compatibility symbols. Their names begin
with `ce_`. Use `include/mue.h` for the current API.

Match the pointer type in the declaration. Single-engine calls use `mue_`.
Calls on a control handle use `mue_control_`. For a wrong call, change the
callee in the return statement. Leave signatures and `const` intact.
Include the enclosing function in `edit_file` when two calls look alike.

For a migration, update every legacy type and function in the code,
including the return type of each definition. Both the header and the
implementation must use the current spelling, even for typedef aliases.
Copy comments, whitespace and the final newline exactly.
