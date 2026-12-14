"""透明 PNG 校验与输入图片安全解析。

安全加固要点：
- 限制 Pillow 最大像素数（防止解压炸弹 / Decompression Bomb）。
- 仅允许 JPEG / PNG / WEBP 格式。
- 先惰性读取图片头尺寸，超过 MAX_DIMENSION 时不调用 load() 解码像素。
"""
import io

from PIL import Image

from . import config

ALLOWED_IMAGE_FORMATS = {"JPEG", "PNG", "WEBP"}
# 与 aiGateway 保持同一像素上限，避免 API 判成功后在网关端被拒并陷入死循环。
MAX_RESULT_PIXELS = 6 * 1024 * 1024


def _apply_pixel_limit():
    # 防解压炸弹：上限不超过 MAX_DIMENSION^2
    Image.MAX_IMAGE_PIXELS = max(1, config.MAX_DIMENSION * config.MAX_DIMENSION)


_apply_pixel_limit()


def is_valid_transparent_png(data: bytes, min_dimension: int = 16) -> bool:
    """校验是否为可解析的、带真实透明背景与清晰主体的 PNG。

    与云函数 aiGateway 的 validateTransparentImage 保持同一标准：
    - 像素总数不超过 MAX_RESULT_PIXELS（6M）
    - 透明像素（alpha <= 8）>= 2%，不透明主体像素（alpha >= 224）>= 3%
    - 四角各 8%×8% 区域内至少 50% 为透明背景，拦截仅有边缘羽化的白底成图
    """
    _apply_pixel_limit()
    if len(data) < 24 or len(data) > config.MAX_RESULT_PNG_BYTES:
        return False
    # PNG 魔数
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return False
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.format != "PNG":
                return False
            w, h = img.size
            if w < min_dimension or h < min_dimension or max(w, h) > config.MAX_DIMENSION or w * h > MAX_RESULT_PIXELS:
                return False
            img.verify()
    except Exception:
        return False

    # 重新打开读取像素（verify 后需重新 load）
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            if img.mode not in ("RGBA", "LA", "P"):
                return False
            rgba = img.convert("RGBA")
            w, h = rgba.size
            if w < min_dimension or h < min_dimension or max(w, h) > config.MAX_DIMENSION or w * h > MAX_RESULT_PIXELS:
                return False
            alpha_band = rgba.getchannel("A")
            histogram = alpha_band.histogram()
            pixels = w * h
            transparent = sum(histogram[:9])
            visible = sum(histogram[224:])
            if transparent < pixels * 0.02 or visible < pixels * 0.03:
                return False
            cw = max(1, int(w * 0.08))
            ch = max(1, int(h * 0.08))
            corner_threshold = cw * ch * 0.5
            for top in (0, h - ch):
                for left in (0, w - cw):
                    corner_hist = alpha_band.crop((left, top, left + cw, top + ch)).histogram()
                    if sum(corner_hist[:9]) < corner_threshold:
                        return False
            return True
    except Exception:
        return False


def image_info(data: bytes):
    """返回 (width, height, mode, has_alpha)。格式非法或损坏返回 None。

    注意：超过 MAX_DIMENSION 时直接返回尺寸而不触发全量像素解码，避免解压炸弹。
    """
    _apply_pixel_limit()
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.format not in ALLOWED_IMAGE_FORMATS:
                return None
            w, h = img.size
            mode = img.mode
            has_alpha = mode in ("RGBA", "LA")
            if w <= 0 or h <= 0:
                return None
            if max(w, h) > config.MAX_DIMENSION:
                return (w, h, mode, has_alpha)
            img.load()
            return (w, h, mode, has_alpha)
    except Image.DecompressionBombError:
        # 触发 Pillow 解压炸弹阈值时直接上报超尺寸，避免全量解码像素
        over = config.MAX_DIMENSION + 1
        return (over, over, "RGB", False)
    except Exception:
        return None
