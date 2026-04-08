CREATE TABLE `users` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '用户ID',
    `mobile` VARCHAR(32) NOT NULL COMMENT '手机号',
    `email` VARCHAR(255) NOT NULL COMMENT '邮箱',
    `username` VARCHAR(64) NOT NULL COMMENT '用户名',
    `password_hash` VARCHAR(255) NOT NULL COMMENT '密码哈希',
    `status` TINYINT NOT NULL DEFAULT 1 COMMENT '状态：1启用，0禁用',
    `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_users_mobile` (`mobile`),
    UNIQUE KEY `uk_users_email` (`email`),
    UNIQUE KEY `uk_users_username` (`username`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='AYA 用户表';

CREATE TABLE `invite_codes` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '邀请码ID',
    `code` VARCHAR(64) NOT NULL COMMENT '邀请码',
    `max_uses` INT NOT NULL COMMENT '最大可使用次数',
    `used_count` INT NOT NULL DEFAULT 0 COMMENT '已使用次数',
    `status` TINYINT NOT NULL DEFAULT 1 COMMENT '状态：1启用，0停用',
    `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_invite_codes_code` (`code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='邀请码表';

CREATE TABLE `invite_code_usages` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '使用记录ID',
    `invite_code_id` BIGINT UNSIGNED NOT NULL COMMENT '邀请码ID',
    `invite_code` VARCHAR(64) NOT NULL COMMENT '邀请码快照',
    `user_id` BIGINT UNSIGNED NOT NULL COMMENT '使用邀请码注册的用户ID',
    `used_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '使用时间',
    PRIMARY KEY (`id`),
    KEY `idx_invite_code_usages_invite` (`invite_code_id`),
    KEY `idx_invite_code_usages_user` (`user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='邀请码使用记录表';
