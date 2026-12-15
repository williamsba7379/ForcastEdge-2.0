# Week 15 private staging

Use Python 3.11+ and ReportLab for rendering. From a private empty directory run python3 /path/to/ops/nfl40/build.py. This packages source only, with no credentials, historical files or picks. Verify the worker hash separately before executing a restored copy.

On December 16, 2026 from 10 until 11 AM Eastern, run python3 -I NFL40-Worker.zip prepare once. Save the exact resulting file off-host before cutoff, retaining its checksum and independent creation timestamp. The fallback collector uses ESPN directly and does not need a running GitHub, Render or Supabase service. It does require connectivity and the task host. Reject missing, invalid or stale inputs. A conflicting archive requires manual reconciliation. Never use this to modify a frozen prediction.

For private output during the delivery window, prefer the original staging card, then its matching mirror, then the verified independent staging archive. Require a trusted pre-cutoff save timestamp and digest outside the worker. Run python3 -I NFL40-Worker.zip print FILE SHA256. Never regenerate after cutoff. If another sender already delivered this slot, suppress duplicates. Verify both files and check the clock again before releasing. The worker has no outbound messaging or official publishing privileges.

The preview and rehearse commands are December 15 rehearsal paths. Never represent a printed PDF or database receipt as a user's confirmation. No weather or QB adjustment is asserted. The KILLA B page is a suggestion sheet, never an entry or an override.
