import re
import unicodedata
import hashlib
from typing import Dict, Set

# 模拟纠错库（生产环境建议使用 pycorrector 或自建的轻量级纠错映射） todo-fengyue
# pip install pycorrector
try:
    import pycorrector
except ImportError:
    pycorrector = None


class SmartInputNormalizer:
    def __init__(self):
        self.punctuation_pattern = re.compile(r'[^\w\s]')

        # 领域特定的停用词配置 (可以从配置中心/Redis 动态加载)
        self.domain_stop_words: Dict[str, Set[str]] = {
            "default": {"的", "了", "呢", "吗", "吧", "请问", "我想"},
            "finance": {"的", "了", "请问", "帮我查", "我想看", "是多少", "查询"},
            "medical": {"的", "了", "医生", "请问", "帮我看看", "感觉", "好像"}
        }

        # 业务高频错别字强制纠正映射 (针对特定业务名词，纠错库不一定覆盖)
        self.business_corrections = {
            "发漂": "发票",
            "个税": "个人所得税",
            "社爆": "社保"
        }

    def _correct_text(self, text: str) -> str:
        """纠错逻辑层"""
        # 1. 强制业务映射 (速度最快)
        for wrong, right in self.business_corrections.items():
            text = text.replace(wrong, right)

        # 2. 通用语义纠错 (如 pycorrector)
        if pycorrector:
            # corrected_text, details = pycorrector.correct(text)
            # return corrected_text
            pass
        return text

    def normalize(self, raw_input: str, domain: str = "default") -> str:
        """
        带领域感知的归一化处理
        """
        if not raw_input:
            return ""

        # 1. 基础清理 (全角转半角)
        text = unicodedata.normalize('NFKC', raw_input)
        text = text.lower()

        # 2. 语义纠错 (在分词前处理，效果更好)
        text = self._correct_text(text)

        # 3. 移除标点
        text = self.punctuation_pattern.sub('', text)

        # 4. 领域感知分词与停用词过滤
        stop_words = self.domain_stop_words.get(domain, self.domain_stop_words["default"])

        # 简单的空格切分 (中文建议集成 jieba.cut)
        words = text.split()
        filtered_words = [w for w in words if w not in stop_words]

        return " ".join(filtered_words).strip()

    def get_cache_key(self, normalized_text: str, domain: str) -> str:
        # Key 包含 domain，防止不同领域下相同的 norm_input 发生碰撞
        seed = f"{domain}:{normalized_text}"
        return hashlib.md5(seed.encode('utf-8')).hexdigest()


# --- 测试 ---
# normalizer = SmartInputNormalizer()
#
# # 场景：财务领域，用户输入了错别字
# raw_input = "请问 帮我开一张发漂 嘛？"
# norm_result = normalizer.normalize(raw_input, domain="finance")
#
# print(f"原始: {raw_input}")
# print(f"归一化 (Finance): {norm_result}")  # 预期输出: "开 一张 发票"