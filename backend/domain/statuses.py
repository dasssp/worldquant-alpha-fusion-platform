from __future__ import annotations

GENERATED = "generated"
REJECTED = "rejected"
STAGE1_READY = "stage1_ready"
STAGE1_PRUNED_OUT = "stage1_pruned_out"
QUEUED = "queued"
ROUND_DONE = "round_done"
ROUND_FILTERED = "round_filtered"
ROUND_DROPPED = "round_dropped"
ROUND_PROMOTED = "round_promoted"
CHECK_READY = "check_ready"
REPAIR_NEEDED = "repair_needed"
GOLD = "gold"
CHECK_FAILED = "check_failed"
FAILED = "failed"

PENDING = "pending"
COMPLETED = "completed"
RUNNING = "running"

PASS = "PASS"
FAIL = "FAIL"
UNKNOWN = "UNKNOWN"

# Historical statuses still present in older flows/logs. Keep them centralized so
# compatibility code can refer to one source while the new UI moves to the stable set.
STAGE1_PREFILTERED = "stage1_prefiltered"
STAGE1_FILTERED_OUT = "stage1_filtered_out"

ALL_CANDIDATE_STATUSES = (
    GENERATED,
    REJECTED,
    STAGE1_READY,
    STAGE1_PRUNED_OUT,
    QUEUED,
    ROUND_DONE,
    ROUND_FILTERED,
    ROUND_DROPPED,
    ROUND_PROMOTED,
    CHECK_READY,
    REPAIR_NEEDED,
    GOLD,
    CHECK_FAILED,
    FAILED,
)

