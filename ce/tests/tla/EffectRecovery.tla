------------------------- MODULE EffectRecovery -------------------------
EXTENDS Naturals

\* One accepted non-idempotent tool call. The model may later choose a new
\* action; this model checks automatic recovery of this particular call.
CONSTANTS ReplayAmbiguous, SkipBarrier
VARIABLES phase, durable, effects, recorded, crashes

vars == <<phase, durable, effects, recorded, crashes>>
Phases == {"ready", "armed", "effected", "recorded", "ambiguous", "done"}

Init ==
    /\ phase = "ready"
    /\ durable = "ready"
    /\ effects = 0
    /\ recorded = FALSE
    /\ crashes = 0

Prepare ==
    /\ phase = "ready"
    /\ phase' = "armed"
    /\ durable' = IF SkipBarrier THEN durable ELSE "armed"
    /\ UNCHANGED <<effects, recorded, crashes>>

Execute ==
    /\ phase = "armed"
    /\ effects < 2
    /\ phase' = "effected"
    /\ effects' = effects + 1
    /\ UNCHANGED <<durable, recorded, crashes>>

Record ==
    /\ phase = "effected"
    /\ phase' = "recorded"
    /\ durable' = "recorded"
    /\ recorded' = TRUE
    /\ UNCHANGED <<effects, crashes>>

CrashAndRecover ==
    /\ phase \in {"armed", "effected", "recorded", "ambiguous"}
    /\ crashes < 2
    /\ phase' = CASE durable = "armed" ->
                        IF ReplayAmbiguous THEN "armed" ELSE "ambiguous"
                    [] OTHER -> durable
    /\ crashes' = crashes + 1
    /\ UNCHANGED <<durable, effects, recorded>>

Finish ==
    /\ phase \in {"recorded", "ambiguous"}
    /\ phase' = "done"
    /\ durable' = "done"
    /\ UNCHANGED <<effects, recorded, crashes>>

Finished ==
    /\ phase = "done"
    /\ UNCHANGED vars

Next == Prepare \/ Execute \/ Record \/ CrashAndRecover \/ Finish \/ Finished

TypeOK ==
    /\ phase \in Phases
    /\ durable \in Phases
    /\ effects \in 0..2
    /\ recorded \in BOOLEAN
    /\ crashes \in 0..2

NoAutomaticWriteReplay == effects <= 1
NoEffectBeforeBarrier == effects > 0 => durable # "ready"
RecordedResultSurvives == recorded => durable \in {"recorded", "done"}

Spec == Init /\ [][Next]_vars
=========================================================================
