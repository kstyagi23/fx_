------------------------------ MODULE Delivery ------------------------------
\* One required reporting workflow, one possible later reporter, one artifact.
\* Disabled and cancelled are also possible when restoring an older run.
CONSTANTS WaiveCancellation, AllowReporter
VARIABLES root, check, extra, status, report
vars == <<root, check, extra, status, report>>

Init ==
    /\ root = "working"
    /\ check \in {"armed", "disabled", "cancelled"}
    /\ extra = "absent"
    /\ status = "running" /\ report = "none"

Install ==
    /\ root = "working" /\ extra = "absent" /\ AllowReporter
    /\ extra' = "armed"
    /\ UNCHANGED <<root, check, status, report>>

Submit ==
    /\ root = "working"
    /\ root' \in {"verified", "rejected"}
    /\ UNCHANGED <<check, extra, status, report>>

Activate ==
    /\ root = "verified" /\ check = "armed"
    /\ check' = "active"
    /\ UNCHANGED <<root, extra, status, report>>

CompleteCheck ==
    /\ check = "active"
    /\ check' \in {"passed", "failed"}
    /\ UNCHANGED <<root, extra, status, report>>

CompleteExtra ==
    /\ extra = "armed" /\ check = "passed"
    /\ extra' = "passed"
    /\ UNCHANGED <<root, check, status, report>>

Finalize ==
    /\ root # "working" /\ check \notin {"armed", "active"}
    /\ status' = IF root = "verified" /\ check # "failed" /\
                    (WaiveCancellation \/ check \notin {"disabled", "cancelled"})
                 THEN "completed" ELSE "failed"
    /\ report' = IF extra = "passed" THEN "extra"
                 ELSE IF check = "passed" THEN "required" ELSE "root"
    /\ UNCHANGED <<root, check, extra>>

Next == (status = "running" /\
         (Install \/ Submit \/ Activate \/ CompleteCheck \/ CompleteExtra \/ Finalize))
        \/ UNCHANGED vars

RequiredCompletion == status = "completed" => (root = "verified" /\ check = "passed")
RequiredReport == (status = "completed" /\ check = "passed") => report = "required"
Spec == Init /\ [][Next]_vars
=============================================================================
