"""Render cron: is the hourly truck refresh still running?

Writes one sync_log row per run:
  ok=true  source=health  when the last refresh is recent (or it is night time)
  ok=false source=health  when no refresh has worked for STALE_AFTER_MINUTES
Also deletes sync_log rows older than 90 days.
"""
import sys
from datetime import timedelta

from logistics.config import load_settings
from logistics.store import Store
from logistics.transform import iso, is_stale, utcnow


def run(store: Store, settings, now=None) -> dict:
    now = now or utcnow()
    last = store.last_ok_sync(source="refresh")
    stale = is_stale(last, now, settings.stale_after_minutes, settings.active_hours, settings.app_timezone)
    if stale:
        store.add_sync_log(ok=False, source="health",
                           error=f"No successful data refresh since {last or 'ever'}. "
                                 "Check the hourly refresh in Vivek's Claude session.")
    else:
        store.add_sync_log(ok=True, source="health", summary=f"Data refresh is on time (last {last}).")
    store.prune_sync_log(iso(now - timedelta(days=90)))
    return {"stale": stale, "last_ok": last}


def main() -> int:
    settings = load_settings()
    try:
        result = run(Store(settings.supabase_url, settings.supabase_service_role_key), settings)
    except Exception as e:  # report and fail the cron run so Render shows it
        print(f"health check failed: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    print(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
