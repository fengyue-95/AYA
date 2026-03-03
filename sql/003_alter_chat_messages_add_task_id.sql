-- 为 chat_messages 增加 task_id（run_id）字段
-- 目标：每条消息可直接关联任务运行ID，便于按 run 回放/检索

ALTER TABLE `chat_messages`
    ADD COLUMN `task_id` VARCHAR(64) NULL COMMENT '关联运行ID(run_id)' AFTER `session_id`;

ALTER TABLE `chat_messages`
    ADD INDEX `idx_chat_messages_session_task` (`session_id`, `task_id`);

