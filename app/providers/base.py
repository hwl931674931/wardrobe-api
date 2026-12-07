"""Provider 抽象接口。

换供应商 = 新增一个继承 BaseProvider 的类 + 在 registry 注册一行，业务层零改动。
所有 provider 统一遵循「输入衣物原图 bytes + meta，输出透明 PNG bytes」的契约。
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict


@dataclass
class TransparentResult:
    """供应商返回的透明图结果。"""
    png_bytes: bytes
    meta: Dict[str, Any] = field(default_factory=dict)


class ProviderError(Exception):
    """供应商调用失败，带稳定错误码。"""

    def __init__(self, code: str, message: str, status: int = 502):
        self.code = code
        self.message = message
        self.status = status
        super().__init__(message)


class BaseProvider(ABC):
    """所有上游供应商的抽象基类。"""

    name: str = "base"

    @abstractmethod
    async def generate_transparent(self, image_bytes: bytes, meta: Dict[str, Any]) -> TransparentResult:
        """把衣物白底/原图转成透明 PNG。

        参数:
            image_bytes: 衣物原图（jpg/png/webp）
            meta: 附加信息（可含正向提示词等，由具体 provider 决定）
        返回:
            TransparentResult，内含透明 PNG bytes
        异常:
            ProviderError，带稳定错误码（如 UPSTREAM_TIMEOUT / UPSTREAM_400 / UPSTREAM_502）
        """
        raise NotImplementedError
