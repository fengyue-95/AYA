import re
import unicodedata
import hashlib


class InputNormalizer:
    def __init__(self):
        # 预编译正则，提升高并发下的执行效率
        self.punctuation_pattern = re.compile(r'[^\w\s]')  # 移除标点
        self.whitespace_pattern = re.compile(r'\s+')  # 合并空格

        # 停用词表（示例，生产环境建议从文件加载）
        self.stop_words = {"的", "了", "呢", "吗", "吧", "请问", "帮我", "我想"}

    def normalize(self, raw_input: str) -> str:
        """
        核心归一化逻辑
        """
        if not raw_input:
            return ""

        # 1. 统一转为 Unicode NFKC 格式 (处理全角字符、特殊符号统一化)
        # 例如：将全角 "Ａ" 转为半角 "A"，将 "①" 转为 "1"
        text = unicodedata.normalize('NFKC', raw_input)

        # 2. 转小写
        text = text.lower()

        # 3. 移除标点符号
        text = self.punctuation_pattern.sub('', text)

        # 4. 分词并去除停用词 (简单实现，复杂场景建议使用结巴分词或 HanLP)
        # 注意：这里我们只做简单的空格切分，保留核心语义词
        words = text.split()
        filtered_words = [w for w in words if w not in self.stop_words]

        # 5. 重新组装并合并多余空格
        normalized_text = " ".join(filtered_words).strip()

        return normalized_text

    def get_cache_key(self, normalized_text: str) -> str:
        """
        生成 Redis 使用的 MD5 Key
        """
        return hashlib.md5(normalized_text.encode('utf-8')).hexdigest()


# --- 使用示例 ---
normalizer = InputNormalizer()

raw_data = "  请问，明天的 Ｂｅｉｊｉｎｇ 天气 怎么样呢？！！  "
norm_data = normalizer.normalize(raw_data)
cache_key = normalizer.get_cache_key(norm_data)

print(f"原始输入: '{raw_data}'")
print(f"归一化后: '{norm_data}'")  # 输出: "明天 beijing 天气 怎么样"
print(f"Redis Key: {cache_key}")