-- Migration 005: Google OAuth Login (OIDC) support on users and pre-login oauth_states

ALTER TABLE users
    MODIFY COLUMN password_hash VARCHAR(255) NULL,
    ADD COLUMN google_sub VARCHAR(255) NULL AFTER password_hash,
    ADD COLUMN auth_provider VARCHAR(32) NOT NULL DEFAULT 'local' AFTER google_sub,
    ADD COLUMN avatar_url VARCHAR(512) NULL AFTER auth_provider,
    ADD UNIQUE KEY uq_users_google_sub (google_sub);

ALTER TABLE oauth_states
    DROP FOREIGN KEY fk_oauth_state_user;

ALTER TABLE oauth_states
    MODIFY COLUMN user_id BIGINT UNSIGNED NULL,
    ADD COLUMN flow_type VARCHAR(32) NOT NULL DEFAULT 'drive_connect' AFTER provider;
