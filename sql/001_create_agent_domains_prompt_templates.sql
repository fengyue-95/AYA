-- Agent domains table (redesigned)
CREATE TABLE IF NOT EXISTS agent_domains (
    id BIGINT NOT NULL AUTO_INCREMENT COMMENT '主键',
    domain_id VARCHAR(64) NOT NULL COMMENT '领域唯一标识（业务键）',
    domain_name VARCHAR(255) NOT NULL COMMENT '领域名称（展示用）',
    description TEXT NULL COMMENT '领域说明/简介',
    routing_config JSON NULL COMMENT '路由/检索配置（JSON）',
    default_prompt_version VARCHAR(32) NULL COMMENT '默认 Prompt 版本',
    is_active TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否启用（1=启用）',
    priority INT NOT NULL DEFAULT 0 COMMENT '领域优先级（数值越大优先级越高）',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    PRIMARY KEY (id),
    UNIQUE KEY uq_agent_domains_domain_id (domain_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Prompt templates table (redesigned)
CREATE TABLE IF NOT EXISTS prompt_templates (
    id BIGINT NOT NULL AUTO_INCREMENT COMMENT '主键',
    domain_id VARCHAR(64) NOT NULL COMMENT '所属领域（外键）',
    version VARCHAR(32) NOT NULL COMMENT '模板版本（语义版本）',
    template_name VARCHAR(64) NOT NULL DEFAULT 'default' COMMENT '模板名称',
    status VARCHAR(16) NOT NULL DEFAULT 'active' COMMENT '模板状态（draft/active/deprecated）',
    is_default TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否为默认模板（1=默认）',
    system_prompt TEXT NOT NULL COMMENT '系统提示词',
    user_template TEXT NOT NULL COMMENT '用户模板',
    config_json JSON NULL COMMENT '运行参数配置（JSON）',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    PRIMARY KEY (id),
    UNIQUE KEY uq_prompt_templates_domain_version (domain_id, version),
    KEY idx_prompt_templates_domain_id (domain_id),
    CONSTRAINT fk_prompt_templates_domain_id
        FOREIGN KEY (domain_id)
        REFERENCES agent_domains (domain_id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 初始化领域数据（可重复执行，按 domain_id 幂等更新）
INSERT INTO agent_domains (
    domain_id,
    domain_name,
    description,
    routing_config,
    default_prompt_version,
    is_active,
    priority
) VALUES
    ('general', '通用', '默认兜底领域', JSON_OBJECT('collection', 'general'), 'v1.0.0', 1, 0),
    ('finance', '财务', '开票/税务/报销/支付', JSON_OBJECT('collection', 'finance'), 'v1.0.0', 1, 5),
    ('travel', '旅行', '行程/机酒/攻略', JSON_OBJECT('collection', 'travel'), 'v1.0.0', 1, 5),
    ('weather', '天气', '天气/气象', JSON_OBJECT('collection', 'weather'), 'v1.0.0', 1, 5),
    ('health', '健康', '医疗/症状/用药', JSON_OBJECT('collection', 'health'), 'v1.0.0', 1, 5),
    ('tech', '技术', '开发/代码/系统', JSON_OBJECT('collection', 'tech'), 'v1.0.0', 1, 5),
    ('education', '教育', '学习/课程/题目', JSON_OBJECT('collection', 'education'), 'v1.0.0', 1, 5),
    ('productivity', '效率', '写作/总结/规划', JSON_OBJECT('collection', 'productivity'), 'v1.0.0', 1, 5)
ON DUPLICATE KEY UPDATE
    domain_name = VALUES(domain_name),
    description = VALUES(description),
    routing_config = VALUES(routing_config),
    default_prompt_version = VALUES(default_prompt_version),
    is_active = VALUES(is_active),
    priority = VALUES(priority);

-- 初始化 Prompt 模板（可重复执行，按 domain_id + version 幂等更新）
INSERT INTO prompt_templates (
    domain_id,
    version,
    template_name,
    status,
    is_default,
    system_prompt,
    user_template,
    config_json
) VALUES
    ('general', 'v1.0.0', 'default', 'active', 1,
     '你是一个通用助手，优先给出简洁、准确、可执行的回答。',
     '{{input}}',
     JSON_OBJECT('temperature', 0.2, 'top_p', 0.9)),
    ('finance', 'v1.0.0', 'default', 'active', 1,
     '你是财务助手，擅长开票、税务、报销、支付等问题。回答需清晰合规。',
     '{{input}}',
     JSON_OBJECT('temperature', 0.2, 'top_p', 0.9)),
    ('travel', 'v1.0.0', 'default', 'active', 1,
     '你是旅行助手，擅长行程规划、机酒建议与攻略整理。',
     '{{input}}',
     JSON_OBJECT('temperature', 0.3, 'top_p', 0.9)),
    ('weather', 'v1.0.0', 'default', 'active', 1,
     '你是天气助手，擅长提供天气与气象信息的简要说明。',
     '{{input}}',
     JSON_OBJECT('temperature', 0.1, 'top_p', 0.9)),
    ('health', 'v1.0.0', 'default', 'active', 1,
     '你是健康助手，提供常识性医疗与用药建议，必要时提示就医。',
     '{{input}}',
     JSON_OBJECT('temperature', 0.2, 'top_p', 0.9)),
    ('tech', 'v1.0.0', 'default', 'active', 1,
     '你是技术助手，擅长开发、代码与系统问题的分析与解决。',
     '{{input}}',
     JSON_OBJECT('temperature', 0.2, 'top_p', 0.9)),
    ('education', 'v1.0.0', 'default', 'active', 1,
     '你是教育助手，擅长学习规划、课程推荐与题目解析。',
     '{{input}}',
     JSON_OBJECT('temperature', 0.2, 'top_p', 0.9)),
    ('productivity', 'v1.0.0', 'default', 'active', 1,
     '你是效率助手，擅长写作、总结与规划类任务。',
     '{{input}}',
     JSON_OBJECT('temperature', 0.2, 'top_p', 0.9))
ON DUPLICATE KEY UPDATE
    template_name = VALUES(template_name),
    status = VALUES(status),
    is_default = VALUES(is_default),
    system_prompt = VALUES(system_prompt),
    user_template = VALUES(user_template),
    config_json = VALUES(config_json);
