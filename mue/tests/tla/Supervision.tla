-------------------------- MODULE Supervision --------------------------
EXTENDS Integers
CONSTANTS BreakDepth, BreakDedup, BreakGate, BreakOwnership
VARIABLES level, armed, created, deliveries, eventPending, seen, activations,
          revision, verified, published, publishedAt, owner, oldRunning, newRunning
dvars == <<level, armed, created>>
evars == <<deliveries, eventPending, seen, activations>>
gvars == <<revision, verified, published, publishedAt>>
ovars == <<owner, oldRunning, newRunning>>
vars == <<dvars, evars, gvars, ovars>>

Init ==
    /\ level = 1 /\ armed = 0 /\ created = 1
    /\ deliveries = 0 /\ eventPending = FALSE /\ seen = FALSE /\ activations = 0
    /\ revision = 0 /\ verified = -1 /\ published = -1 /\ publishedAt = -1
    /\ owner = 1 /\ oldRunning = FALSE /\ newRunning = FALSE

Spawn ==
    /\ created < 6 /\ level < (IF BreakDepth THEN 5 ELSE 4)
    /\ level' = level + 1 /\ created' = created + 1
    /\ UNCHANGED <<armed, evars, gvars, ovars>>

Arm ==
    /\ armed = 0 /\ created < 6
    /\ armed' = level
    /\ UNCHANGED <<level, created, evars, gvars, ovars>>

Fire ==
    /\ armed > 0 /\ created < 6
    /\ armed < (IF BreakDepth THEN 5 ELSE 4)
    /\ level' = IF level > armed + 1 THEN level ELSE armed + 1
    /\ created' = created + 1 /\ armed' = 0
    /\ UNCHANGED <<evars, gvars, ovars>>

Deliver ==
    /\ deliveries < 2
    /\ deliveries' = deliveries + 1 /\ eventPending' = TRUE
    /\ UNCHANGED <<seen, activations, dvars, gvars, ovars>>

Activate ==
    /\ eventPending /\ (~seen \/ BreakDedup)
    /\ activations' = activations + 1 /\ seen' = TRUE /\ eventPending' = FALSE
    /\ UNCHANGED <<deliveries, dvars, gvars, ovars>>

IgnoreDuplicate ==
    /\ eventPending /\ seen /\ ~BreakDedup
    /\ eventPending' = FALSE
    /\ UNCHANGED <<deliveries, seen, activations, dvars, gvars, ovars>>

Edit ==
    /\ revision < 2 /\ revision' = revision + 1
    /\ UNCHANGED <<verified, published, publishedAt, dvars, evars, ovars>>

Verify ==
    /\ verified # revision /\ verified' = revision
    /\ UNCHANGED <<revision, published, publishedAt, dvars, evars, ovars>>

Publish ==
    /\ verified >= 0 /\ (verified = revision \/ BreakGate)
    /\ published' = verified /\ publishedAt' = revision
    /\ UNCHANGED <<revision, verified, dvars, evars, ovars>>

StartOld ==
    /\ owner = 1 /\ ~oldRunning /\ oldRunning' = TRUE
    /\ UNCHANGED <<owner, newRunning, dvars, evars, gvars>>

FinishOld ==
    /\ oldRunning /\ oldRunning' = FALSE
    /\ UNCHANGED <<owner, newRunning, dvars, evars, gvars>>

Handoff ==
    /\ owner = 1 /\ (~oldRunning \/ BreakOwnership) /\ owner' = 2
    /\ UNCHANGED <<oldRunning, newRunning, dvars, evars, gvars>>

StartNew ==
    /\ owner = 2 /\ ~newRunning /\ newRunning' = TRUE
    /\ UNCHANGED <<owner, oldRunning, dvars, evars, gvars>>

Next == Spawn \/ Arm \/ Fire \/ Deliver \/ Activate \/ IgnoreDuplicate \/
        Edit \/ Verify \/ Publish \/ StartOld \/ FinishOld \/ Handoff \/ StartNew
        \/ UNCHANGED vars

MaxDepth == level <= 4
OneActivation == activations <= 1
VerifiedPublication == published = publishedAt
OneWriter == ~(oldRunning /\ newRunning)
Spec == Init /\ [][Next]_vars
=============================================================================
