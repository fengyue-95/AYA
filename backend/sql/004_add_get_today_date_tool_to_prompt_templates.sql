-- 将本地工具 get_today_date 注册到默认提示词模板工具集
-- 幂等：已存在则不重复追加

UPDATE `prompt_templates`
SET `tools` = CASE
    WHEN `tools` IS NULL THEN JSON_ARRAY('get_today_date')
    WHEN JSON_SEARCH(`tools`, 'one', 'get_today_date') IS NOT NULL THEN `tools`
    ELSE JSON_ARRAY_APPEND(`tools`, '$', 'get_today_date')
END
WHERE `status` = 'active'
  AND `is_default` = 1;
