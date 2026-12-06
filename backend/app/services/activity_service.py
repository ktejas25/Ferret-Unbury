"""Account activity & security audit log service."""
import json
import logging
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.db.connection import get_raw_connection

logger = logging.getLogger("file_archaeologist.activity")

ALLOWED_CATEGORIES = {"auth", "profile", "security", "oauth", "preferences"}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def parse_user_agent_summary(user_agent: Optional[str]) -> str:
    """Convert raw User-Agent string into a concise browser/OS label."""
    ua = (user_agent or "").strip()
    if not ua:
        return "Unknown Device"

    ua_low = ua.lower()
    if "edg/" in ua_low:
        browser = "Microsoft Edge"
    elif "opr/" in ua_low or "opera" in ua_low:
        browser = "Opera"
    elif "chrome/" in ua_low and "chromium" not in ua_low:
        browser = "Chrome"
    elif "firefox/" in ua_low:
        browser = "Firefox"
    elif "safari/" in ua_low and "chrome/" not in ua_low:
        browser = "Safari"
    elif "testclient" in ua_low or "httpx" in ua_low:
        browser = "API Client"
    elif "curl/" in ua_low:
        browser = "cURL"
    else:
        browser = "Web Browser"

    if "windows" in ua_low:
        os_name = "Windows"
    elif "iphone" in ua_low or "ipad" in ua_low:
        os_name = "iOS"
    elif "android" in ua_low:
        os_name = "Android"
    elif "mac os" in ua_low or "macintosh" in ua_low:
        os_name = "macOS"
    elif "linux" in ua_low:
        os_name = "Linux"
    else:
        os_name = ""

    return f"{browser} on {os_name}" if os_name else browser


class ActivityService:
    """Records and queries user account security and profile audit logs."""

    def record(
        self,
        user_id: int,
        event_type: str,
        category: str,
        description: str,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        if not user_id:
            return
        safe_category = category if category in ALLOWED_CATEGORIES else "security"
        safe_meta = None
        if metadata:
            # Strip any accidental sensitive keys before serializing
            forbidden = {"password", "password_hash", "token", "secret", "otp", "code", "refresh_token", "access_token"}
            filtered = {k: v for k, v in metadata.items() if str(k).lower() not in forbidden}
            if filtered:
                safe_meta = json.dumps(filtered, default=str)

        try:
            conn = get_raw_connection()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO account_activity_logs
                        (user_id, event_type, category, description, ip_address, user_agent, metadata_json, created_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            user_id,
                            (event_type or "unknown")[:64],
                            safe_category,
                            (description or "")[:512],
                            (ip_address or "")[:64] or None,
                            (user_agent or "")[:512] or None,
                            safe_meta,
                            _utc_now(),
                        ),
                    )
            finally:
                conn.close()
        except Exception as exc:
            logger.warning("Failed to record account activity (%s): %s", event_type, exc)

    def list_activity(
        self,
        user_id: int,
        page: int = 1,
        page_size: int = 15,
        category: Optional[str] = None,
        event_type: Optional[str] = None,
        search: Optional[str] = None,
    ) -> Dict[str, Any]:
        safe_page = max(1, page)
        safe_size = max(1, min(100, page_size))
        offset = (safe_page - 1) * safe_size

        where_clauses: List[str] = ["user_id = %s"]
        params: List[Any] = [user_id]

        if category and category != "all":
            where_clauses.append("category = %s")
            params.append(category)

        if event_type and event_type != "all":
            where_clauses.append("event_type = %s")
            params.append(event_type)

        if search and search.strip():
            term = f"%{search.strip()}%"
            where_clauses.append("(description LIKE %s OR event_type LIKE %s OR ip_address LIKE %s)")
            params.extend([term, term, term])

        where_sql = " AND ".join(where_clauses)

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(f"SELECT COUNT(*) AS cnt FROM account_activity_logs WHERE {where_sql}", tuple(params))
                total_row = cur.fetchone()
                total = int(total_row["cnt"]) if total_row else 0

                cur.execute(
                    f"""
                    SELECT id, event_type, category, description, ip_address, user_agent, metadata_json, created_at
                    FROM account_activity_logs
                    WHERE {where_sql}
                    ORDER BY created_at DESC, id DESC
                    LIMIT %s OFFSET %s
                    """,
                    tuple(params + [safe_size, offset]),
                )
                rows = cur.fetchall() or []
        finally:
            conn.close()

        items = []
        for row in rows:
            meta = row.get("metadata_json")
            if isinstance(meta, str):
                try:
                    meta = json.loads(meta)
                except Exception:
                    meta = None
            items.append(
                {
                    "id": row["id"],
                    "event_type": row["event_type"],
                    "category": row["category"],
                    "description": row["description"],
                    "ip_address": row.get("ip_address"),
                    "device_summary": parse_user_agent_summary(row.get("user_agent")),
                    "metadata": meta if isinstance(meta, dict) else None,
                    "created_at": row["created_at"],
                }
            )

        total_pages = max(1, math.ceil(total / safe_size)) if total > 0 else 1
        return {
            "items": items,
            "total": total,
            "page": safe_page,
            "page_size": safe_size,
            "total_pages": total_pages,
        }


activity_service = ActivityService()
