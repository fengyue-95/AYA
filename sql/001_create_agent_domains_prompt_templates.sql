-- Agent domains table
CREATE TABLE IF NOT EXISTS agent_domains (
    id BIGINT NOT NULL AUTO_INCREMENT,
    domain_id VARCHAR(64) NOT NULL,
    domain_name VARCHAR(255) NOT NULL,
    is_active TINYINT(1) NOT NULL DEFAULT 1,
    priority INT NOT NULL DEFAULT 0,
    PRIMARY KEY (id),
    UNIQUE KEY uq_agent_domains_domain_id (domain_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Prompt templates table
CREATE TABLE IF NOT EXISTS prompt_templates (
    id BIGINT NOT NULL AUTO_INCREMENT,
    domain_id VARCHAR(64) NOT NULL,
    version VARCHAR(32) NOT NULL,
    system_prompt TEXT NOT NULL,
    user_template TEXT NOT NULL,
    config_json JSON NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_prompt_templates_domain_version (domain_id, version),
    KEY idx_prompt_templates_domain_id (domain_id),
    CONSTRAINT fk_prompt_templates_domain_id
        FOREIGN KEY (domain_id)
        REFERENCES agent_domains (domain_id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
