# Deliver public replies

Run the helper from the dossier-owned worktree with the Arcanum CLI installed. Use one manifest and journal per approved wave. The helper sends public replies as the current CLI user; the approved package and external-write restrictions in SKILL.md govern its use.

During analysis, capture the discussions used to decide this package (use a new filename for each snapshot):

    python3 "$SKILL_DIR/scripts/deliver_replies.py" snapshot 12345 > "$ROUND/discussions.json"

On continuation without a helper snapshot, compare the current discussions with the approved source snapshots, including later replies, before adopting a fresh snapshot. Reconcile earlier deliveries using their public reply IDs and include only outstanding targets. Keep the approved PR's publication and commit checks in the shared delivery checklist.

Prepare UTF-8 reply files with the exact intended bytes, including final newlines. Example round-local manifest `replies.json`:

    {
      "pr": 12345,
      "head": "<verified remote commit>",
      "diff_set": 67890,
      "diff_set_status": "published",
      "author": "<sending login>",
      "snapshot": "discussions.json",
      "replies": [
        {"target": -123, "file": "reply--123.md"},
        {"target": 456, "file": "reply-456.md"}
      ]
    }

Use the verified latest iteration and its actual status, including draft where applicable. For reply-only delivery use the current verified head and iteration. Target IDs are the original comment IDs, including negative PR-level IDs and nested comments.

    python3 "$SKILL_DIR/scripts/deliver_replies.py" send "$ROUND/replies.json"

The command sends sequentially and records receipts in `replies.delivery.json` beside the manifest. Resume using the same files after a timeout, 429 or interruption. An outstanding attempt is reconciled by reading the target, matching the exact public text and author, checking any returned reply ID and excluding comments present before the attempt. An unresolved attempt stops the batch. Inspect it before any further send; retain the journal across retries. If requirements or the delivered revision changed, reconcile prior attempts first and prepare a new manifest for the remaining authorized work. Link the journal in the dossier.
