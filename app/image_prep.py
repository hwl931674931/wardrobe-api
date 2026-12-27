"""视觉调用前的图片本地预处理：降采样 + base64 内联。

为什么必须内联：
- ArcAI 网关只把 OpenAI 的 image_url 字段透传给上游，且不会替非 OpenAI 系模型
  （Claude / Gemini）去拉取远程图片。image_url 里放 https 链接时，图片字段会被
  静默丢弃，模型只收到文字提示，返回 HTTP 200 + 「没有图片」。
- Anthropic 原生格式（type=image + source）同样不被该网关透传，实测 0/2。

为什么必须先降采样：
- 直接内联原图（最大 8 MB）会让请求体膨胀并显著拖慢上游，实测成功率反而下降。
- 先在本地把最长边缩到 1024（实测约 94 KB base64），四个候选模型全部可读，
  耗时与 URL 模式基本持平。
"""
import base64
import io
import logging

from PIL import Image

from . import config

logger = logging.getLogger("wardrobe.image_prep")

# 与 png_check 保持一致：防解压炸弹
Image.MAX_IMAGE_PIXELS = max(1, config.MAX_DIMENSION * config.MAX_DIMENSION)


class ImagePrepError(ValueError):
    """图片无法预处理（例如无法解码或像素数超限）。"""


def to_inline_data_uri(image_bytes: bytes, max_edge: int | None = None, quality: int | None = None) -> str:
    """把原图降采样并转成 JPEG base64 data URI。

    统一转成 JPEG：不透明图直接转 RGB；带 alpha 的图先合成到白底再转，避免
    透明区域在转码后变成纯黑。已在 MAX_DIMENSION 内的图片不做放大。
    """
    if not image_bytes:
        raise ImagePrepError("empty image bytes")

    max_edge = max_edge or config.VISION_INLINE_MAX_EDGE
    quality = quality or config.VISION_INLINE_JPEG_QUALITY

    try:
        with Image.open(io.BytesIO(image_bytes)) as src:
            src.load()
            width, height = src.size
            if src.mode in ("RGBA", "LA", "P"):
                rgba = src.convert("RGBA")
                canvas = Image.new("RGB", rgba.size, (255, 255, 255))
                canvas.paste(rgba, mask=rgba.split()[-1])
                work = canvas
            elif src.mode != "RGB":
                work = src.convert("RGB")
            else:
                work = src.copy()
    except Image.DecompressionBombError as exc:
        raise ImagePrepError("image exceeds pixel limit") from exc
    except (OSError, ValueError) as exc:
        raise ImagePrepError("image cannot be decoded") from exc

    scale = min(1.0, max_edge / max(width, height))
    if scale < 1.0:
        resampling = getattr(Image, "Resampling", Image).LANCZOS
        work = work.resize(
            (max(1, round(width * scale)), max(1, round(height * scale))),
            resampling,
        )

    buf = io.BytesIO()
    work.save(buf, format="JPEG", quality=quality, optimize=True)
    out = buf.getvalue()

    if len(out) > config.MAX_UPLOAD_BYTES:
        raise ImagePrepError("inline image exceeds size limit")

    logger.debug(
        "vision inline prepared src=%dx%d %dKB -> %dx%d %dKB",
        width, height, len(image_bytes) // 1024,
        work.size[0], work.size[1], len(out) // 1024,
    )
    return "data:image/jpeg;base64," + base64.b64encode(out).decode("ascii")
