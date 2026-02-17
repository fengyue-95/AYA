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
    ('general', '通用', '通用兜底与多领域切换，适合未明确领域的提问与综合问题，覆盖闲聊、概念解释、跨领域整合、通用流程指导。关键词：常见问答、综合查询、跨领域、解释说明、对话闲聊、指令规划、对比分析。', JSON_OBJECT('collection', 'general', 'seed_queries', JSON_ARRAY('常见问题', '综合查询', '跨领域对比', '概念解释', '操作流程', '对话闲聊', '指令规划')), 'v1.0.0', 1, 0),
    ('finance', '财务', '开票/税务/报销/支付/对账/成本/预算/资金流管理等财务问题，强调合规与流程性说明。关键词：发票、税号、报销流程、税率、个税/增值税、付款、账单、对账、预算、成本核算、合同款项、财务制度。', JSON_OBJECT('collection', 'finance', 'seed_queries', JSON_ARRAY('开票流程', '发票抬头', '税号填写', '报销流程', '付款对账', '税率查询', '增值税', '个税', '预算控制', '成本核算')), 'v1.0.0', 1, 5),
    ('travel', '旅行', '行程规划、机酒预订建议、目的地攻略、交通与预算安排，覆盖日程安排、路线优化与出行注意事项。关键词：行程安排、机票、酒店、攻略、路线、景点、交通、预算、签证、天气、当地禁忌。', JSON_OBJECT('collection', 'travel', 'seed_queries', JSON_ARRAY('行程规划', '机票推荐', '酒店预订', '景点攻略', '交通路线', '预算安排', '签证办理', '出行注意事项')), 'v1.0.0', 1, 5),
    ('weather', '天气', '天气与气象信息查询、未来预报、出行提醒与安全提示。关键词：实时天气、预报、温度、降水、风力、穿衣建议、空气质量、台风/暴雨、极端天气、预警。', JSON_OBJECT('collection', 'weather', 'seed_queries', JSON_ARRAY('实时天气', '未来预报', '降水概率', '风力风向', '空气质量', '穿衣建议', '台风预警', '暴雨预警')), 'v1.0.0', 1, 5),
    ('health', '健康', '健康咨询与常见症状科普，提供风险提示与就医建议，不替代专业诊疗。关键词：症状、用药、体检、就医建议、风险提示、饮食运动、慢病管理、禁忌、用药注意。', JSON_OBJECT('collection', 'health', 'seed_queries', JSON_ARRAY('症状咨询', '用药注意', '体检建议', '就医建议', '饮食运动', '慢病管理', '禁忌提示')), 'v1.0.0', 1, 5),
    ('tech', '技术', '开发、代码、系统与工具类问题诊断与解决，涵盖调试、部署、性能与安全。关键词：编程、报错、调试、架构、数据库、API、部署、运维、性能优化、安全加固、日志分析。', JSON_OBJECT('collection', 'tech', 'seed_queries', JSON_ARRAY('报错排查', '代码调试', '接口设计', '数据库优化', '部署运维', '性能优化', '日志分析', '安全加固')), 'v1.0.0', 1, 5),
    ('education', '教育', '学习规划、课程推荐、知识讲解与题目解析，支持阶段性目标与评估。关键词：学习计划、课程、作业、题目解析、知识点、备考、学习方法、错题整理、复习策略。', JSON_OBJECT('collection', 'education', 'seed_queries', JSON_ARRAY('学习计划', '课程推荐', '题目解析', '知识点讲解', '备考策略', '错题整理', '复习方法')), 'v1.0.0', 1, 5),
    ('productivity', '效率', '写作、总结、规划与任务管理类需求，强调结构化输出与效率提升。关键词：写作、文案、总结、计划、OKR、时间管理、流程优化、模板整理、会议纪要、复盘。', JSON_OBJECT('collection', 'productivity', 'seed_queries', JSON_ARRAY('写作润色', '总结复盘', '计划制定', '时间管理', '流程优化', '会议纪要', 'OKR制定', '模板整理')), 'v1.0.0', 1, 5)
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
