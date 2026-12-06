-- Migration 008: User Profile, Preferences, Active Session Metadata, TOTP 2FA, Email Change OTP, and Account Activity Logs

ALTER TABLE users
    ADD COLUMN username VARCHAR(64) NULL AFTER full_name,
    ADD COLUMN role VARCHAR(32) NOT NULL DEFAULT 'member' AFTER is_active,
    ADD COLUMN email_verified TINYINT(1) NOT NULL DEFAULT 1 AFTER role,
    ADD COLUMN email_verified_at DATETIME NULL AFTER email_verified,
    ADD COLUMN phone_number VARCHAR(32) NULL AFTER email_verified_at,
    ADD COLUMN date_of_birth DATE NULL AFTER phone_number,
    ADD COLUMN country VARCHAR(100) NULL AFTER date_of_birth,
    ADD COLUMN timezone VARCHAR(64) NOT NULL DEFAULT 'UTC' AFTER country,
    ADD COLUMN bio TEXT NULL AFTER timezone,
    ADD COLUMN avatar_file VARCHAR(255) NULL AFTER avatar_url,
    ADD COLUMN otp_login_enabled TINYINT(1) NOT NULL DEFAULT 1 AFTER avatar_file,
    ADD COLUMN two_factor_enabled TINYINT(1) NOT NULL DEFAULT 0 AFTER otp_login_enabled,
    ADD COLUMN two_factor_secret_enc TEXT NULL AFTER two_factor_enabled,
    ADD COLUMN two_factor_pending_secret_enc TEXT NULL AFTER two_factor_secret_enc,
    ADD COLUMN last_login_at DATETIME NULL AFTER two_factor_pending_secret_enc,
    ADD COLUMN last_login_ip VARCHAR(64) NULL AFTER last_login_at,
    ADD COLUMN last_profile_update_at DATETIME NULL AFTER last_login_ip,
    ADD UNIQUE KEY uq_users_username (username);

ALTER TABLE sessions
    ADD COLUMN last_active_at DATETIME NULL AFTER user_agent;

ALTER TABLE otp_codes
    ADD COLUMN target_email VARCHAR(255) NULL AFTER purpose;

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
