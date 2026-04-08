CREATE TABLE `chat_sessions` (
    `session_id` VARCHAR(64) NOT NULL COMMENT '会话唯一标识(由UUID或业务生成)',
    `user_id` VARCHAR(64) NOT NULL COMMENT '用户ID',
    `title` VARCHAR(255) DEFAULT NULL COMMENT '会话标题(默认取首条提问)',
    `last_domain` VARCHAR(32) DEFAULT NULL COMMENT '最后一次命中的业务域(finance/it/hr)',
    `status` TINYINT DEFAULT '1' COMMENT '状态: 1-活跃, 2-已归档, 3-已逻辑删除',
    `app_id` VARCHAR(32) DEFAULT 'default' COMMENT '所属应用/客户端ID',
    `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '会话创建时间',
    `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '最后更新时间',
    PRIMARY KEY (`session_id`),
    INDEX `idx_user_time` (`user_id`, `created_at` DESC),
    INDEX `idx_updated_at` (`updated_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='AI会话管理表';



CREATE TABLE `chat_messages` (
    `message_id` BIGINT UNSIGNED NOT NULL COMMENT '消息唯一ID(雪花算法)',
    `session_id` VARCHAR(64) NOT NULL COMMENT '关联会话ID',
    `task_id` VARCHAR(64) DEFAULT NULL COMMENT '关联运行ID(run_id)',
    `role` ENUM('user', 'assistant', 'system', 'tool') NOT NULL COMMENT '发送者角色',
    `content` TEXT NOT NULL COMMENT '原始对话内容',
    `domain_id` VARCHAR(32) DEFAULT NULL COMMENT '本次命中领域',
    `parent_id` BIGINT UNSIGNED DEFAULT NULL COMMENT '父消息ID(用于多分支或重新生成追踪)',
    `tokens` INT DEFAULT '0' COMMENT '单条消息Token总消耗',

    -- 核心：决策元数据，采用JSON类型，便于后期灵活增加字段
    `extra_info` JSON DEFAULT NULL COMMENT '决策详情(包含StandaloneQuery、RAG得分、路由分值、耗时等)',

    `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '消息产生时间',
    PRIMARY KEY (`message_id`),
    INDEX `idx_session_time` (`session_id`, `created_at`),
    INDEX `idx_chat_messages_session_task` (`session_id`, `task_id`),
    INDEX `idx_parent_id` (`parent_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='AI对话明细表';


CREATE TABLE `chat_run_tasks` (
    `session_id` VARCHAR(64) NOT NULL COMMENT '会话唯一标识(由UUID或业务生成)',
    `task_id` VARCHAR(64) NOT NULL COMMENT '运行cycle ID(run_id)',
    `user_id` VARCHAR(64) NOT NULL COMMENT '用户ID',
    `status` TINYINT DEFAULT '1' COMMENT '状态: 1-活跃, 2-已归档, 3-已逻辑删除',
    `app_id` VARCHAR(32) DEFAULT 'default' COMMENT '所属应用/客户端ID',
    `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '最后更新时间',
    PRIMARY KEY (`session_id`, `task_id`),
    INDEX `idx_chat_run_tasks_session_updated` (`session_id`, `updated_at`),
    INDEX `idx_chat_run_tasks_user_created` (`user_id`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='会话与运行任务关联表';
