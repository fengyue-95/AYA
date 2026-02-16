# 智能路由分发层

这一层设计为 “语义路由 + 动态编排” 的模式。

## 1. 架构逻辑分层

为了兼顾性能和灵活性，我们将路由层拆解为三个子阶段：

1. 感知层 (Perception): 对输入进行归一化、脱敏、特征提取。
2. 决策层 (Decision): 决定去往哪个业务领域（Domain）。
3. 适配层 (Adapter): 动态拉取对应业务的 Prompt 模版、召回 RAG 上下文，完成组装。



## 2. 关键技术方案实现

### A. 混合路由策略（解决性能与成本）

不要所有的请求都直接丢给 GPT-4 这种大模型做意图识别，这在高并发下会拖死性能。

1. 一级缓存路由： 使用 Redis 存储高频显式指令。如果用户输入完全命中，直接返回。
2. 二级向量路由 (Vector Router)： 将业务意图预先 Embedding 存入向量数据库（如 Milvus/Pinecone）。用户输入后进行相似度检索。这种方式毫秒级响应，能处理 80% 的模糊匹配。
3. 三级模型路由 (LLM Router)： 只有当前两级无法确认意图时，才调用轻量级模型（如 GPT-3.5/GLM-4-Air）进行逻辑推理分类。

### B. 动态 Prompt 管理系统 (D-PMS)

业务 Prompt 不应该硬编码在代码里，必须 解耦：

1. 配置化： 建立版本化的 Prompt 仓库。
2. 变量注入： 使用类似 Jinja2 的模板引擎。
3. 上下文增强： 路由确认业务后，自动触发相关 RAG（检索增强生成）流程，将业务知识库内容注入 Prompt。



## 3. 高并发场景下的工程化考量

作为架构师，我必须提醒你注意以下“坑”：
![img_6.png](img_6.png)



## 4. 推荐的实现链路（伪代码逻辑）

```angular2html

class SmartRouter:
    def route(self, user_input):
        # 1. 预处理 (清理、敏感词过滤)  归一化 InputNormalizer
        cleaned_input = preprocess(user_input)
        
        # 2. 尝试向量路由 (Fast Path)
        domain = vector_db.similarity_search(cleaned_input, threshold=0.9)
        
        if not domain:
            # 3. 兜底逻辑：调用小模型进行意图提取 (Slow Path)
            domain = llm_classify(cleaned_input)
            
        # 4. 获取业务配置与 Prompt 模版
        config = config_center.get_domain_config(domain)
        
        # 5. 组装最终 Prompt (注入上下文、时间、用户画像)
        final_prompt = prompt_engine.render(config.template, {
            "input": cleaned_input,
            "context": rag_service.fetch(cleaned_input, domain),
            "user_info": user_session.get_info()
        })
        
        return {"domain": domain, "prompt": final_prompt, "stream": config.is_stream}
```







