-- Migration 007: Per-user data isolation across indexed folders, files, history, tags, collections, AI conversations, saved searches, and operation logs

ALTER TABLE indexed_folders
    ADD COLUMN user_id BIGINT UNSIGNED NULL AFTER id,
    DROP INDEX uq_folder_path_hash,
    ADD UNIQUE KEY uq_folder_user_path_hash (user_id, path_hash),
    ADD KEY idx_folder_user (user_id, is_active),
    ADD CONSTRAINT fk_folder_user FOREIGN KEY (user_id)
        REFERENCES users(id) ON DELETE CASCADE;

ALTER TABLE files
    ADD COLUMN user_id BIGINT UNSIGNED NULL AFTER id,
    DROP INDEX uq_file_path_hash,
    ADD UNIQUE KEY uq_file_user_path_hash (user_id, path_hash),
    ADD KEY idx_file_user (user_id, is_deleted, extraction_status),
    ADD CONSTRAINT fk_file_user FOREIGN KEY (user_id)
        REFERENCES users(id) ON DELETE CASCADE;

ALTER TABLE search_history
    ADD COLUMN user_id BIGINT UNSIGNED NULL AFTER id,
    ADD KEY idx_search_history_user (user_id, searched_at),
    ADD CONSTRAINT fk_search_history_user FOREIGN KEY (user_id)
        REFERENCES users(id) ON DELETE CASCADE;

ALTER TABLE tags
    ADD COLUMN user_id BIGINT UNSIGNED NULL AFTER id,
    DROP INDEX name,
    ADD UNIQUE KEY uq_tags_user_name (user_id, name),
    ADD CONSTRAINT fk_tags_user FOREIGN KEY (user_id)
        REFERENCES users(id) ON DELETE CASCADE;

ALTER TABLE collections
    ADD COLUMN user_id BIGINT UNSIGNED NULL AFTER id,
    ADD KEY idx_collections_user (user_id),
    ADD CONSTRAINT fk_collections_user FOREIGN KEY (user_id)
        REFERENCES users(id) ON DELETE CASCADE;

ALTER TABLE ai_conversations
    ADD COLUMN user_id BIGINT UNSIGNED NULL AFTER id,
    ADD KEY idx_ai_conv_user (user_id, updated_at),
    ADD CONSTRAINT fk_ai_conv_user FOREIGN KEY (user_id)
        REFERENCES users(id) ON DELETE CASCADE;

ALTER TABLE saved_searches
    ADD COLUMN user_id BIGINT UNSIGNED NULL AFTER id,
    ADD KEY idx_saved_searches_user (user_id, created_at),
    ADD CONSTRAINT fk_saved_searches_user FOREIGN KEY (user_id)
        REFERENCES users(id) ON DELETE CASCADE;

ALTER TABLE operation_logs
    ADD COLUMN user_id BIGINT UNSIGNED NULL AFTER id,
    ADD KEY idx_operation_user (user_id, created_at),
    ADD CONSTRAINT fk_operation_user FOREIGN KEY (user_id)
        REFERENCES users(id) ON DELETE CASCADE;
