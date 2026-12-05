-- Migration 006: Defer user creation until signup OTP confirmation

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

ALTER TABLE otp_codes
    DROP FOREIGN KEY fk_otp_user;

ALTER TABLE otp_codes
    MODIFY COLUMN user_id BIGINT UNSIGNED NULL,
    ADD COLUMN pending_signup_id BIGINT UNSIGNED NULL AFTER user_id,
    ADD KEY idx_otp_pending_purpose (pending_signup_id, purpose, created_at),
    ADD CONSTRAINT fk_otp_user FOREIGN KEY (user_id)
        REFERENCES users(id) ON DELETE CASCADE,
    ADD CONSTRAINT fk_otp_pending_signup FOREIGN KEY (pending_signup_id)
        REFERENCES pending_signups(id) ON DELETE CASCADE;
