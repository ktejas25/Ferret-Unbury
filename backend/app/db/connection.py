import logging
import os
from contextlib import contextmanager
from typing import Generator
import pymysql
from pymysql.constants import CLIENT
from pymysql.cursors import DictCursor
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, Session

from app.config import settings

logger = logging.getLogger("file_archaeologist.db")

engine = create_engine(
    settings.database_url,
    pool_size=10,
    max_overflow=20,
    pool_recycle=3600,
    pool_pre_ping=True,
    echo=False
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


import queue
import re
import threading

class PooledConnectionWrapper:
    """Wraps a PyMySQL connection so .close() returns it to the pool instead of closing the TCP socket."""
    def __init__(self, raw_conn, pool):
        self._raw_conn = raw_conn
        self._pool = pool
        self._closed = False

    def close(self):
        if not self._closed:
            self._closed = True
            self._pool.return_connection(self._raw_conn)

    def __getattr__(self, item):
        return getattr(self._raw_conn, item)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


class PyMySQLConnectionPool:
    """Thread-safe connection pool for raw PyMySQL operations preventing WinError 10048."""
    def __init__(self, max_connections: int = 25):
        self._pool = queue.Queue(maxsize=max_connections)
        self._max = max_connections

    def _create(self) -> pymysql.Connection:
        return pymysql.connect(
            host=settings.MYSQL_HOST,
            port=settings.MYSQL_PORT,
            user=settings.MYSQL_USER,
            password=settings.MYSQL_PASSWORD,
            database=settings.MYSQL_DATABASE,
            charset="utf8mb4",
            autocommit=True,
            client_flag=CLIENT.MULTI_STATEMENTS,
            cursorclass=DictCursor
        )

    def get_connection(self) -> PooledConnectionWrapper:
        conn = None
        attempts = 0
        while not conn:
            try:
                conn = self._pool.get_nowait()
                try:
                    conn.ping(reconnect=True)
                except Exception:
                    try:
                        conn.close()
                    except Exception:
                        pass
                    conn = None
            except queue.Empty:
                try:
                    conn = self._create()
                except Exception as e:
                    attempts += 1
                    if attempts >= 3:
                        logger.error(f"Cannot establish MySQL connection after {attempts} attempts: {e}")
                        raise
                    import time
                    time.sleep(0.4)
        return PooledConnectionWrapper(conn, self)

    def return_connection(self, raw_conn: pymysql.Connection):
        try:
            self._pool.put_nowait(raw_conn)
        except queue.Full:
            try:
                raw_conn.close()
            except Exception:
                pass


_mysql_pool = PyMySQLConnectionPool(max_connections=25)


def get_raw_connection() -> PooledConnectionWrapper:
    """Provides a pooled raw PyMySQL connection with multi-statement support."""
    return _mysql_pool.get_connection()


def get_db() -> Generator[Session, None, None]:
    """Dependency injection helper for FastAPI routes."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def db_session_scope() -> Generator[Session, None, None]:
    """Context manager for background workers and services."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_database_health() -> bool:
    """Verifies that the database is reachable and responsive."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception as e:
        logger.error(f"Database health check failed: {e}")
        return False


def init_database() -> None:
    """Initializes schema and stored procedures if not present."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    migrations_dir = os.path.join(base_dir, "migrations")

    # Connect to MySQL server (without selecting DB initially in case DB needs creating)
    try:
        server_conn = pymysql.connect(
            host=settings.MYSQL_HOST,
            port=settings.MYSQL_PORT,
            user=settings.MYSQL_USER,
            password=settings.MYSQL_PASSWORD,
            charset="utf8mb4",
            autocommit=True
        )
        with server_conn.cursor() as cur:
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{settings.MYSQL_DATABASE}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;")
        server_conn.close()
    except Exception as e:
        logger.warning(f"Could not verify/create database directly: {e}")

    # Now apply schema migration 001
    init_sql_path = os.path.join(migrations_dir, "001_init.sql")
    if os.path.exists(init_sql_path):
        try:
            with open(init_sql_path, "r", encoding="utf-8") as f:
                schema_sql = f.read()
            raw_conn = get_raw_connection()
            with raw_conn.cursor() as cur:
                cur.execute(schema_sql)
            raw_conn.close()
            logger.info("Database schema initialized successfully.")
        except Exception as e:
            logger.error(f"Failed executing schema migration: {e}")

    # Apply stored procedures migration 002
    proc_sql_path = os.path.join(migrations_dir, "002_procedures.sql")
    if os.path.exists(proc_sql_path):
        try:
            with open(proc_sql_path, "r", encoding="utf-8") as f:
                proc_sql = f.read()

            raw_conn = get_raw_connection()
            with raw_conn.cursor() as cur:
                blocks = proc_sql.split("DELIMITER //")
                for block in blocks:
                    parts = block.split("//")
                    for part in parts:
                        clean = part.replace("DELIMITER ;", "").strip()
                        if clean and not clean.startswith("--"):
                            if "CREATE PROCEDURE" in clean:
                                m = re.search(r"CREATE\s+PROCEDURE\s+`?([a-zA-Z0-9_]+)`?", clean, re.IGNORECASE)
                                if m:
                                    proc_name = m.group(1)
                                    try:
                                        cur.execute(f"DROP PROCEDURE IF EXISTS `{proc_name}`;")
                                    except Exception:
                                        pass
                                cur.execute(clean)
                            else:
                                for stmt in clean.split(";"):
                                    stmt = stmt.strip()
                                    if stmt and not stmt.startswith("--"):
                                        cur.execute(stmt)
            raw_conn.close()
            logger.info("Stored procedures initialized successfully.")
        except Exception as e:
            logger.error(f"Failed executing stored procedures migration: {e}")

    # Apply platform enhancements migration 003
    enhancement_sql_path = os.path.join(migrations_dir, "003_platform_enhancements.sql")
    try:
        raw_conn = get_raw_connection()
        with raw_conn.cursor() as cur:
            # 1. Safely add columns to `files`
            cur.execute("""
                SELECT COLUMN_NAME
                FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'files';
            """, (settings.MYSQL_DATABASE,))
            existing_cols = {r["COLUMN_NAME"] for r in cur.fetchall()}

            cols_to_add = [
                ("is_favorite", "TINYINT(1) NOT NULL DEFAULT 0"),
                ("category", "VARCHAR(64) NULL"),
                ("category_confidence", "FLOAT NULL"),
                ("category_model", "VARCHAR(64) NULL"),
                ("category_user_override", "VARCHAR(64) NULL"),
                ("category_updated_at", "DATETIME NULL"),
            ]
            for col_name, col_def in cols_to_add:
                if col_name not in existing_cols:
                    try:
                        cur.execute(f"ALTER TABLE `files` ADD COLUMN `{col_name}` {col_def};")
                        logger.info(f"Added column {col_name} to files table.")
                    except Exception as e:
                        logger.warning(f"Could not add column {col_name}: {e}")

            # 2. Execute CREATE TABLE statements from 003
            if os.path.exists(enhancement_sql_path):
                with open(enhancement_sql_path, "r", encoding="utf-8") as f:
                    enh_sql = f.read()
                for stmt in enh_sql.split(";"):
                    lines = [l for l in stmt.split("\n") if not l.strip().startswith("--")]
                    clean = "\n".join(lines).strip()
                    if clean:
                        cur.execute(clean)

        raw_conn.close()
        logger.info("Platform enhancements schema (003) initialized successfully.")
    except Exception as e:
        logger.error(f"Failed executing platform enhancements migration: {e}")

    # Apply auth, OTP, sessions, OAuth, and Google Drive migration 004
    auth_sql_path = os.path.join(migrations_dir, "004_auth_and_drive.sql")
    if os.path.exists(auth_sql_path):
        try:
            with open(auth_sql_path, "r", encoding="utf-8") as f:
                auth_sql = f.read()
            raw_conn = get_raw_connection()
            with raw_conn.cursor() as cur:
                for stmt in auth_sql.split(";"):
                    lines = [l for l in stmt.split("\n") if not l.strip().startswith("--")]
                    clean = "\n".join(lines).strip()
                    if clean:
                        cur.execute(clean)
            raw_conn.close()
            logger.info("Auth and Google Drive schema (004) initialized successfully.")
        except Exception as e:
            logger.error(f"Failed executing auth and Drive migration (004): {e}")

    # Apply Google login migration 005 idempotently
    try:
        raw_conn = get_raw_connection()
        with raw_conn.cursor() as cur:
            # 1. Update users table for Google OIDC login
            cur.execute(
                """
                SELECT COLUMN_NAME, IS_NULLABLE
                FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'users';
                """,
                (settings.MYSQL_DATABASE,),
            )
            user_cols = {r["COLUMN_NAME"]: r for r in cur.fetchall()}

            if user_cols.get("password_hash", {}).get("IS_NULLABLE") == "NO":
                cur.execute("ALTER TABLE `users` MODIFY COLUMN `password_hash` VARCHAR(255) NULL;")

            for col_name, col_def in [
                ("google_sub", "VARCHAR(255) NULL"),
                ("auth_provider", "VARCHAR(32) NOT NULL DEFAULT 'local'"),
                ("avatar_url", "VARCHAR(512) NULL"),
            ]:
                if col_name not in user_cols:
                    cur.execute(f"ALTER TABLE `users` ADD COLUMN `{col_name}` {col_def};")

            cur.execute(
                """
                SELECT INDEX_NAME FROM INFORMATION_SCHEMA.STATISTICS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'users' AND INDEX_NAME = 'uq_users_google_sub';
                """,
                (settings.MYSQL_DATABASE,),
            )
            if not cur.fetchone():
                cur.execute("ALTER TABLE `users` ADD UNIQUE KEY `uq_users_google_sub` (`google_sub`);")

            # 2. Update oauth_states table to allow pre-login state records (user_id NULL) + flow_type
            cur.execute(
                """
                SELECT CONSTRAINT_NAME FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'oauth_states' AND CONSTRAINT_NAME = 'fk_oauth_state_user';
                """,
                (settings.MYSQL_DATABASE,),
            )
            if cur.fetchone():
                cur.execute("ALTER TABLE `oauth_states` DROP FOREIGN KEY `fk_oauth_state_user`;")

            cur.execute(
                """
                SELECT COLUMN_NAME, IS_NULLABLE
                FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'oauth_states';
                """,
                (settings.MYSQL_DATABASE,),
            )
            state_cols = {r["COLUMN_NAME"]: r for r in cur.fetchall()}

            if state_cols.get("user_id", {}).get("IS_NULLABLE") == "NO":
                cur.execute("ALTER TABLE `oauth_states` MODIFY COLUMN `user_id` BIGINT UNSIGNED NULL;")

            if "flow_type" not in state_cols:
                cur.execute("ALTER TABLE `oauth_states` ADD COLUMN `flow_type` VARCHAR(32) NOT NULL DEFAULT 'drive_connect' AFTER `provider`;")

        raw_conn.close()
        logger.info("Google login schema (005) initialized successfully.")
    except Exception as e:
        logger.error(f"Failed executing Google login migration (005): {e}")

    # Apply pending signups migration 006 idempotently
    try:
        raw_conn = get_raw_connection()
        with raw_conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS pending_signups (
                    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
                    email VARCHAR(255) NOT NULL,
                    full_name VARCHAR(255) NOT NULL,
                    password_hash VARCHAR(255) NOT NULL,
                    expires_at DATETIME NOT NULL,
                    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                    UNIQUE KEY uq_pending_signup_email (email),
                    KEY idx_pending_signup_expires (expires_at)
                ) ENGINE=InnoDB;
                """
            )

            cur.execute(
                """
                SELECT COLUMN_NAME, IS_NULLABLE
                FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'otp_codes';
                """,
                (settings.MYSQL_DATABASE,),
            )
            otp_cols = {r["COLUMN_NAME"]: r for r in cur.fetchall()}

            if otp_cols.get("user_id", {}).get("IS_NULLABLE") == "NO":
                cur.execute(
                    """
                    SELECT CONSTRAINT_NAME FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS
                    WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'otp_codes' AND CONSTRAINT_NAME = 'fk_otp_user';
                    """,
                    (settings.MYSQL_DATABASE,),
                )
                has_fk_otp_user = bool(cur.fetchone())
                if has_fk_otp_user:
                    cur.execute("ALTER TABLE `otp_codes` DROP FOREIGN KEY `fk_otp_user`;")
                cur.execute("ALTER TABLE `otp_codes` MODIFY COLUMN `user_id` BIGINT UNSIGNED NULL;")
                if has_fk_otp_user:
                    cur.execute(
                        "ALTER TABLE `otp_codes` ADD CONSTRAINT `fk_otp_user` "
                        "FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE;"
                    )

            if "pending_signup_id" not in otp_cols:
                cur.execute(
                    "ALTER TABLE `otp_codes` ADD COLUMN `pending_signup_id` BIGINT UNSIGNED NULL AFTER `user_id`;"
                )

            cur.execute(
                """
                SELECT INDEX_NAME FROM INFORMATION_SCHEMA.STATISTICS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'otp_codes' AND INDEX_NAME = 'idx_otp_pending_purpose';
                """,
                (settings.MYSQL_DATABASE,),
            )
            if not cur.fetchone():
                cur.execute(
                    "ALTER TABLE `otp_codes` ADD KEY `idx_otp_pending_purpose` (`pending_signup_id`, `purpose`, `created_at`);"
                )

            cur.execute(
                """
                SELECT CONSTRAINT_NAME FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'otp_codes' AND CONSTRAINT_NAME = 'fk_otp_pending_signup';
                """,
                (settings.MYSQL_DATABASE,),
            )
            if not cur.fetchone():
                cur.execute(
                    "ALTER TABLE `otp_codes` ADD CONSTRAINT `fk_otp_pending_signup` "
                    "FOREIGN KEY (`pending_signup_id`) REFERENCES `pending_signups`(`id`) ON DELETE CASCADE;"
                )

        raw_conn.close()
        logger.info("Pending signups schema (006) initialized successfully.")
    except Exception as e:
        logger.error(f"Failed executing pending signups migration (006): {e}")

    # Apply per-user data isolation migration 007 idempotently
    try:
        raw_conn = get_raw_connection()
        with raw_conn.cursor() as cur:
            def _has_col(tbl: str, col: str) -> bool:
                cur.execute(
                    """
                    SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND COLUMN_NAME = %s;
                    """,
                    (settings.MYSQL_DATABASE, tbl, col),
                )
                return bool(cur.fetchone())

            def _has_idx(tbl: str, idx: str) -> bool:
                cur.execute(
                    """
                    SELECT INDEX_NAME FROM INFORMATION_SCHEMA.STATISTICS
                    WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND INDEX_NAME = %s;
                    """,
                    (settings.MYSQL_DATABASE, tbl, idx),
                )
                return bool(cur.fetchone())

            def _has_fk(tbl: str, fk: str) -> bool:
                cur.execute(
                    """
                    SELECT CONSTRAINT_NAME FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS
                    WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND CONSTRAINT_NAME = %s;
                    """,
                    (settings.MYSQL_DATABASE, tbl, fk),
                )
                return bool(cur.fetchone())

            is_first_isolation_upgrade = not _has_col("indexed_folders", "user_id")

            # 1. indexed_folders
            if not _has_col("indexed_folders", "user_id"):
                cur.execute("ALTER TABLE `indexed_folders` ADD COLUMN `user_id` BIGINT UNSIGNED NULL AFTER `id`;")
            if _has_idx("indexed_folders", "uq_folder_path_hash"):
                cur.execute("ALTER TABLE `indexed_folders` DROP INDEX `uq_folder_path_hash`;")
            if not _has_idx("indexed_folders", "uq_folder_user_path_hash"):
                cur.execute("ALTER TABLE `indexed_folders` ADD UNIQUE KEY `uq_folder_user_path_hash` (`user_id`, `path_hash`);")
            if not _has_idx("indexed_folders", "idx_folder_user"):
                cur.execute("ALTER TABLE `indexed_folders` ADD KEY `idx_folder_user` (`user_id`, `is_active`);")
            if not _has_fk("indexed_folders", "fk_folder_user"):
                cur.execute(
                    "ALTER TABLE `indexed_folders` ADD CONSTRAINT `fk_folder_user` "
                    "FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE;"
                )

            # 2. files
            if not _has_col("files", "user_id"):
                cur.execute("ALTER TABLE `files` ADD COLUMN `user_id` BIGINT UNSIGNED NULL AFTER `id`;")
            if _has_idx("files", "uq_file_path_hash"):
                cur.execute("ALTER TABLE `files` DROP INDEX `uq_file_path_hash`;")
            if not _has_idx("files", "uq_file_user_path_hash"):
                cur.execute("ALTER TABLE `files` ADD UNIQUE KEY `uq_file_user_path_hash` (`user_id`, `path_hash`);")
            if not _has_idx("files", "idx_file_user"):
                cur.execute("ALTER TABLE `files` ADD KEY `idx_file_user` (`user_id`, `is_deleted`, `extraction_status`);")
            if not _has_fk("files", "fk_file_user"):
                cur.execute(
                    "ALTER TABLE `files` ADD CONSTRAINT `fk_file_user` "
                    "FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE;"
                )

            # 3. search_history
            if not _has_col("search_history", "user_id"):
                cur.execute("ALTER TABLE `search_history` ADD COLUMN `user_id` BIGINT UNSIGNED NULL AFTER `id`;")
            if not _has_idx("search_history", "idx_search_history_user"):
                cur.execute("ALTER TABLE `search_history` ADD KEY `idx_search_history_user` (`user_id`, `searched_at`);")
            if not _has_fk("search_history", "fk_search_history_user"):
                cur.execute(
                    "ALTER TABLE `search_history` ADD CONSTRAINT `fk_search_history_user` "
                    "FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE;"
                )

            # 4. tags
            if not _has_col("tags", "user_id"):
                cur.execute("ALTER TABLE `tags` ADD COLUMN `user_id` BIGINT UNSIGNED NULL AFTER `id`;")
            if _has_idx("tags", "name"):
                cur.execute("ALTER TABLE `tags` DROP INDEX `name`;")
            if not _has_idx("tags", "uq_tags_user_name"):
                cur.execute("ALTER TABLE `tags` ADD UNIQUE KEY `uq_tags_user_name` (`user_id`, `name`);")
            if not _has_fk("tags", "fk_tags_user"):
                cur.execute(
                    "ALTER TABLE `tags` ADD CONSTRAINT `fk_tags_user` "
                    "FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE;"
                )

            # 5. collections
            if not _has_col("collections", "user_id"):
                cur.execute("ALTER TABLE `collections` ADD COLUMN `user_id` BIGINT UNSIGNED NULL AFTER `id`;")
            if not _has_idx("collections", "idx_collections_user"):
                cur.execute("ALTER TABLE `collections` ADD KEY `idx_collections_user` (`user_id`);")
            if not _has_fk("collections", "fk_collections_user"):
                cur.execute(
                    "ALTER TABLE `collections` ADD CONSTRAINT `fk_collections_user` "
                    "FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE;"
                )

            # 6. ai_conversations
            if not _has_col("ai_conversations", "user_id"):
                cur.execute("ALTER TABLE `ai_conversations` ADD COLUMN `user_id` BIGINT UNSIGNED NULL AFTER `id`;")
            if not _has_idx("ai_conversations", "idx_ai_conv_user"):
                cur.execute("ALTER TABLE `ai_conversations` ADD KEY `idx_ai_conv_user` (`user_id`, `updated_at`);")
            if not _has_fk("ai_conversations", "fk_ai_conv_user"):
                cur.execute(
                    "ALTER TABLE `ai_conversations` ADD CONSTRAINT `fk_ai_conv_user` "
                    "FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE;"
                )

            # 7. saved_searches
            if not _has_col("saved_searches", "user_id"):
                cur.execute("ALTER TABLE `saved_searches` ADD COLUMN `user_id` BIGINT UNSIGNED NULL AFTER `id`;")
            if not _has_idx("saved_searches", "idx_saved_searches_user"):
                cur.execute("ALTER TABLE `saved_searches` ADD KEY `idx_saved_searches_user` (`user_id`, `created_at`);")
            if not _has_fk("saved_searches", "fk_saved_searches_user"):
                cur.execute(
                    "ALTER TABLE `saved_searches` ADD CONSTRAINT `fk_saved_searches_user` "
                    "FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE;"
                )

            # 8. operation_logs
            if not _has_col("operation_logs", "user_id"):
                cur.execute("ALTER TABLE `operation_logs` ADD COLUMN `user_id` BIGINT UNSIGNED NULL AFTER `id`;")
            if not _has_idx("operation_logs", "idx_operation_user"):
                cur.execute("ALTER TABLE `operation_logs` ADD KEY `idx_operation_user` (`user_id`, `created_at`);")
            if not _has_fk("operation_logs", "fk_operation_user"):
                cur.execute(
                    "ALTER TABLE `operation_logs` ADD CONSTRAINT `fk_operation_user` "
                    "FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE;"
                )

            # 9. One-time ownership assignment of pre-isolation data to the original earliest user
            #    so existing data remains intact for the original account while new users start empty.
            if is_first_isolation_upgrade:
                cur.execute("SELECT id FROM users ORDER BY created_at ASC, id ASC LIMIT 1;")
                owner_row = cur.fetchone()
                if owner_row:
                    owner_id = owner_row["id"]
                    for tbl in (
                        "indexed_folders",
                        "files",
                        "search_history",
                        "tags",
                        "collections",
                        "ai_conversations",
                        "saved_searches",
                        "operation_logs",
                    ):
                        cur.execute(f"UPDATE `{tbl}` SET `user_id` = %s WHERE `user_id` IS NULL;", (owner_id,))

        raw_conn.close()
        logger.info("User data isolation schema (007) initialized successfully.")
    except Exception as e:
        logger.error(f"Failed executing user data isolation migration (007): {e}")

    # Apply user profile, preferences, TOTP 2FA, and account activity migration 008 idempotently
    try:
        raw_conn = get_raw_connection()
        with raw_conn.cursor() as cur:
            def _has_col_008(tbl: str, col: str) -> bool:
                cur.execute(
                    """
                    SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND COLUMN_NAME = %s;
                    """,
                    (settings.MYSQL_DATABASE, tbl, col),
                )
                return bool(cur.fetchone())

            def _has_idx_008(tbl: str, idx: str) -> bool:
                cur.execute(
                    """
                    SELECT INDEX_NAME FROM INFORMATION_SCHEMA.STATISTICS
                    WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND INDEX_NAME = %s;
                    """,
                    (settings.MYSQL_DATABASE, tbl, idx),
                )
                return bool(cur.fetchone())

            user_cols_008 = [
                ("username", "VARCHAR(64) NULL AFTER `full_name`"),
                ("role", "VARCHAR(32) NOT NULL DEFAULT 'member' AFTER `is_active`"),
                ("email_verified", "TINYINT(1) NOT NULL DEFAULT 1 AFTER `role`"),
                ("email_verified_at", "DATETIME NULL AFTER `email_verified`"),
                ("phone_number", "VARCHAR(32) NULL AFTER `email_verified_at`"),
                ("date_of_birth", "DATE NULL AFTER `phone_number`"),
                ("country", "VARCHAR(100) NULL AFTER `date_of_birth`"),
                ("timezone", "VARCHAR(64) NOT NULL DEFAULT 'UTC' AFTER `country`"),
                ("bio", "TEXT NULL AFTER `timezone`"),
                ("avatar_file", "VARCHAR(255) NULL AFTER `avatar_url`"),
                ("otp_login_enabled", "TINYINT(1) NOT NULL DEFAULT 1 AFTER `avatar_file`"),
                ("two_factor_enabled", "TINYINT(1) NOT NULL DEFAULT 0 AFTER `otp_login_enabled`"),
                ("two_factor_secret_enc", "TEXT NULL AFTER `two_factor_enabled`"),
                ("two_factor_pending_secret_enc", "TEXT NULL AFTER `two_factor_secret_enc`"),
                ("last_login_at", "DATETIME NULL AFTER `two_factor_pending_secret_enc`"),
                ("last_login_ip", "VARCHAR(64) NULL AFTER `last_login_at`"),
                ("last_profile_update_at", "DATETIME NULL AFTER `last_login_ip`"),
            ]
            for col_name, col_def in user_cols_008:
                if not _has_col_008("users", col_name):
                    cur.execute(f"ALTER TABLE `users` ADD COLUMN `{col_name}` {col_def};")

            if not _has_idx_008("users", "uq_users_username"):
                cur.execute("ALTER TABLE `users` ADD UNIQUE KEY `uq_users_username` (`username`);")

            if not _has_col_008("sessions", "last_active_at"):
                cur.execute("ALTER TABLE `sessions` ADD COLUMN `last_active_at` DATETIME NULL AFTER `user_agent`;")

            if not _has_col_008("otp_codes", "target_email"):
                cur.execute("ALTER TABLE `otp_codes` ADD COLUMN `target_email` VARCHAR(255) NULL AFTER `purpose`;")

            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS user_preferences (
                    user_id BIGINT UNSIGNED PRIMARY KEY,
                    language VARCHAR(16) NOT NULL DEFAULT 'en',
                    theme ENUM('light', 'dark', 'system') NOT NULL DEFAULT 'dark',
                    date_format VARCHAR(32) NOT NULL DEFAULT 'YYYY-MM-DD',
                    time_format ENUM('12h', '24h') NOT NULL DEFAULT '24h',
                    timezone VARCHAR(64) NOT NULL DEFAULT 'UTC',
                    email_notifications TINYINT(1) NOT NULL DEFAULT 1,
                    security_alerts TINYINT(1) NOT NULL DEFAULT 1,
                    product_updates TINYINT(1) NOT NULL DEFAULT 0,
                    default_dashboard_view VARCHAR(32) NOT NULL DEFAULT 'overview',
                    compact_mode TINYINT(1) NOT NULL DEFAULT 0,
                    items_per_page SMALLINT UNSIGNED NOT NULL DEFAULT 24,
                    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                    CONSTRAINT fk_user_prefs_user FOREIGN KEY (user_id)
                        REFERENCES users(id) ON DELETE CASCADE
                ) ENGINE=InnoDB;
                """
            )

            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS account_activity_logs (
                    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
                    user_id BIGINT UNSIGNED NOT NULL,
                    event_type VARCHAR(64) NOT NULL,
                    category VARCHAR(32) NOT NULL DEFAULT 'security',
                    description VARCHAR(512) NOT NULL,
                    ip_address VARCHAR(64) NULL,
                    user_agent VARCHAR(512) NULL,
                    metadata_json JSON NULL,
                    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    KEY idx_activity_user_created (user_id, created_at),
                    KEY idx_activity_user_cat (user_id, category, created_at),
                    KEY idx_activity_user_type (user_id, event_type, created_at),
                    CONSTRAINT fk_activity_user FOREIGN KEY (user_id)
                        REFERENCES users(id) ON DELETE CASCADE
                ) ENGINE=InnoDB;
                """
            )

        raw_conn.close()
        logger.info("User profile and account management schema (008) initialized successfully.")
    except Exception as e:
        logger.error(f"Failed executing user profile migration (008): {e}")
