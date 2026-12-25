"""供应商注册表：根据名字查找 provider 实现。

新增供应商步骤：
1. 在 providers/ 下新建 xxx.py，实现 BaseProvider
2. 在下方 PROVIDERS 字典里登记一行 name -> 类
3. .env 里把 PROVIDER=xxx
业务代码统一通过 get_provider() 获取，不直接 import 具体类。
"""
from .aliyun_dashscope import AliyunDashScopeProvider
from .arcai import ArcAIProvider
from .base import BaseProvider
from .openai_compat import OpenAICompatProvider

PROVIDERS: "dict[str, type[BaseProvider]]" = {
    ArcAIProvider.name: ArcAIProvider,
    OpenAICompatProvider.name: OpenAICompatProvider,
    AliyunDashScopeProvider.name: AliyunDashScopeProvider,
}


def get_provider(name: str) -> BaseProvider:
    cls = PROVIDERS.get(name)
    if cls is None:
        raise ValueError(f"未知供应商: {name}，可用: {list(PROVIDERS)}")
    return cls()
