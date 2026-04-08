-- 将 chat_run_tasks 从“session 单行覆盖”迁移为“session 多 run 历史”
-- 目标：同一 session 保留多个 run_id(task_id) 记录

ALTER TABLE `chat_run_tasks`
    DROP PRIMARY KEY,
    ADD PRIMARY KEY (`session_id`, `task_id`);

ALTER TABLE `chat_run_tasks`
    ADD INDEX `idx_chat_run_tasks_session_updated` (`session_id`, `updated_at`),
    ADD INDEX `idx_chat_run_tasks_user_created` (`user_id`, `created_at`);

