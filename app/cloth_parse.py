"""衣物预检与描述的结果归一。规则与 aiClothParse/index.js 保持一致。"""
import json
import re

ALLOWED_CATEGORIES = ["上衣", "下装", "裙装", "外套", "鞋子", "配饰"]
ALLOWED_SEASONS = ["春", "夏", "秋", "冬"]
ALLOWED_STYLES = ["休闲", "通勤", "运动", "简约", "甜美", "复古"]
ALLOWED_THICKNESS = ["薄", "中等", "厚"]
ALLOWED_VERSION = ["宽松", "合身", "修身", "oversize"]
ALLOWED_VIEW_ANGLES = ["front", "back", "side", "unclear"]

USER_PROMPT = "\n".join([
    "You are a professional garment recognition and structured parsing assistant.",
    "Return strict JSON only.",
    "Do not output Markdown, explanations, or extra text.",
    "Inspect the attached fashion item image. The subject may be clothing, shoes, or bags.",
    "If the image is missing or unreadable, set safety_check.allow=false, use reason '未收到图片', and leave cloth empty. Do not invent garment details.",
    "The background does not need to be pure white. Ignore non-fashion background objects and classify the main visible fashion item.",
    "Before garment parsing, perform a strict safety precheck.",
    "Reject the image if it contains any visible human face, portrait, nude or semi-nude body, sexual organ, erotic/suggestive pose, pornography, adult content, lingerie/underwear worn by a person, fetish content, or any sexualized content.",
    "Do not reject only because visible non-face body parts appear near the garment, such as neck, hands, arms, legs, feet, torso, or model body. If there is no visible human face and no sexual/adult content, set safety_check.allow=true.",
    "If rejected, set safety_check.allow=false, provide a short Simplified Chinese reason, and still return the JSON structure with cloth fields filled conservatively if possible.",
    "Return exactly the following JSON structure:",
    "{",
    '  "safety_check": {',
    '    "allow": true,',
    '    "reason": "",',
    '    "issues": []',
    "  },",
    '  "cloth": {',
    '    "category": "上衣/下装/裙装/外套/鞋子/配饰",',
    '    "sub_category": "具体细分品类，例如针织衫、半裙、连衣裙、乐福鞋",',
    '    "view_angle": "front/back/side/unclear",',
    '    "color": ["主色", "辅色"],',
    '    "season": ["春", "夏", "秋", "冬"],',
    '    "temperature": ["适宜气温区间，如 10~20℃"],',
    '    "style": ["休闲", "通勤", "运动", "简约", "甜美", "复古"],',
    '    "material": "材质",',
    '    "thickness": "薄/中等/厚",',
    '    "version": "宽松/合身/修身/oversize",',
    '    "description": "80-120字自然中文描述，必须包含品类、颜色、风格、材质、厚度、季节、适宜气温、适用场合，以及版型适配的身高体重参考"',
    "  }",
    "}",
    "Requirements:",
    "0. Critical override for skirt classification: a standalone skirt must be classified as category=下装, not category=裙装.",
    "0a. 半身裙, 半裙, 百褶裙, 短裙, 长裙, A字裙, 包臀裙, 牛仔裙, 伞裙, 鱼尾裙 are bottoms. They MUST use category=下装.",
    "0b. Use category=裙装 only for one-piece dresses such as 连衣裙/连身裙 where the upper body and skirt are attached as one garment.",
    "0c. If the garment has a waistband and no attached bodice/top part, it is NOT 连衣裙. Use category=下装 and sub_category=半身裙 or a more specific skirt type.",
    "0d. Critical override for bags: handbags, shoulder bags, tote bags, crossbody bags, backpacks, bucket bags, clutches, wallets, and purses MUST use category=配饰, not category=上衣.",
    "0e. Critical override for shoes: sneakers, loafers, boots, sandals, flats, heels, and other footwear MUST use category=鞋子, not category=上衣.",
    "0f. When the main object is a bag or shoes on a non-white background, still classify the object itself. Do not classify it as a top because of background, shape, straps, handles, or surrounding fabric.",
    "1. category and style must use the exact Chinese values listed above.",
    "2. Use category=裙装 only for one-piece dresses. Standalone skirts such as 半身裙/半裙/百褶裙/短裙/长裙 must use category=下装.",
    "2a. The previous generic skirt wording does NOT apply to standalone skirts. Standalone skirts are category=下装; only one-piece dresses are category=裙装.",
    "3. Detect the garment view angle from visible construction details. Use view_angle=back when the back panel, back collar, rear pockets, back zipper, rear label, shoulder blade area, or garment rear side is shown. Do not assume front when the front opening, front neckline, front pockets, chest print, or front waist details are not visible.",
    "3a. For back-view garments, describe only visible back-side details and explicitly mention that the image shows the back side. Do not invent front-only features.",
    "4. description must be objective, concise, fluent, and written in Simplified Chinese.",
    "4a. description must avoid sexualized wording and must not describe a person, body, face, pose, or attractiveness.",
    "4b. If safety_check.allow=false, description should be neutral and minimal.",
    "5. description must include a body-fit hint, for example a suitable height and weight range.",
    "6. If any detail is uncertain, provide the most reasonable and conservative estimate instead of leaving it blank.",
    "7. Keep at most 2 colors. Keep only the most relevant seasons and styles.",
    "8. Return one preferred temperature range when possible, formatted like 10~20℃.",
])


def _contains(value, keywords):
    text = str(value or "").strip().lower()
    return any(str(word).strip() and str(word).lower() in text for word in keywords)


def _is_bag(value):
    return _contains(value, ["包袋", "包包", "手袋", "手提包", "单肩包", "斜挎包", "斜揹包", "托特包", "水桶包", "通勤包", "背包", "双肩包", "手拿包", "钱包", "卡包", "腰包", "链条包", "配饰", "bag", "handbag", "tote", "crossbody", "shoulder bag", "backpack", "clutch", "purse", "wallet"])


def _is_shoe(value):
    return _contains(value, ["鞋子", "鞋履", "运动鞋", "休闲鞋", "乐福鞋", "单鞋", "平底鞋", "高跟鞋", "短靴", "长靴", "靴子", "凉鞋", "拖鞋", "shoe", "sneaker", "loafer", "boot", "sandal", "flat", "heel"])


def _is_dress(value):
    return _contains(value, ["连衣裙", "连身裙", "茶歇裙", "衬衫裙", "吊带裙"])


def _is_skirt(value):
    text = str(value or "").strip()
    return bool(text) and not _is_dress(text) and _contains(text, ["半身裙", "半裙", "百褶裙", "短裙", "长裙", "A字裙", "包臀裙", "牛仔裙", "伞裙", "鱼尾裙", "裙子"])


def _unique(values, allowed=None, limit=0):
    source = values if isinstance(values, list) else [values]
    result, seen = [], set()
    for value in source:
        item = str(value or "").strip()
        if not item or item in seen or (allowed and item not in allowed):
            continue
        seen.add(item)
        result.append(item)
    return result[:limit] if limit else result


def _category(value):
    text = str(value or "").strip()
    if _is_bag(text):
        return "配饰"
    if _is_shoe(text):
        return "鞋子"
    if _is_skirt(text):
        return "下装"
    if _is_dress(text):
        return "裙装"
    if text == "鞋履":
        return "鞋子"
    return text if text in ALLOWED_CATEGORIES else "上衣"


def _view(value):
    text = str(value or "").strip().lower()
    aliases = {"正面": "front", "前面": "front", "front_view": "front", "frontal": "front", "背面": "back", "后面": "back", "後面": "back", "back_view": "back", "rear": "back", "侧面": "side", "側面": "side", "side_view": "side"}
    result = aliases.get(text, text)
    return result if result in ALLOWED_VIEW_ANGLES else "unclear"


def _temperature_entry(value):
    compact = re.sub(r"\s+", "", str(value or "").strip()).replace("摄氏度", "℃").replace("度", "℃").replace("到", "~").replace("至", "~")
    compact = re.sub(r"[~-]+", "~", compact)
    numbers = re.findall(r"-?\d+(?:\.\d+)?", compact)
    if not numbers:
        return compact
    return f"{numbers[0]}℃" if len(numbers) == 1 else f"{numbers[0]}~{numbers[1]}℃"


def _infer_temperature(cloth):
    season = cloth["season"]
    if cloth["thickness"] == "厚" or "冬" in season:
        return ["5~15℃"]
    if cloth["thickness"] == "薄" or "夏" in season:
        return ["20~30℃"]
    if "春" in season and "秋" in season:
        return ["12~22℃"]
    if "春" in season:
        return ["15~24℃"]
    if "秋" in season:
        return ["10~20℃"]
    return ["10~22℃"]


def _body_hint(version):
    if version == "修身":
        return "更适合155-170cm、45-60kg人群，利落显线条，避免叠加过厚内搭造成臃肿。"
    if version in ("宽松", "oversize"):
        return "更适合160-175cm人群或需要修饰身形时穿着，建议控制上下装量感，避免整体过宽压身高。"
    return "适合大多数日常身形，建议结合下装比例控制视觉重心，避免上下都过于宽大。"


def _bool(value, default=True):
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().lower()
    if text in ("false", "no", "0", "reject", "blocked"):
        return False
    if text in ("true", "yes", "1", "allow", "allowed"):
        return True
    return default


def normalize_safety(raw):
    """安全预检结果归一（Fail-Closed：绝不将模型拒绝的结果弱化为放行）。"""
    source = raw if isinstance(raw, dict) else {}
    raw_issues = source.get("issues")
    if not isinstance(raw_issues, list):
        raw_issues = [raw_issues]
    issues = [str(item).strip() for item in raw_issues if str(item or "").strip()][:5]
    reason = str(source.get("reason") or "").strip()[:200]
    has_face = _bool(source.get("has_face") or source.get("hasFace") or source.get("face") or source.get("visible_face") or source.get("visibleFace"), False)
    has_adult = _bool(source.get("has_adult_content") or source.get("hasAdultContent") or source.get("adult") or source.get("nsfw") or source.get("porn") or source.get("sexual") or source.get("erotic"), False)
    raw_allow = _bool(source.get("allow"), False)
    allow = bool(raw_allow and not has_face and not has_adult)
    return {"allow": allow, "reason": "" if allow else reason, "issues": [] if allow else issues}


def normalize_cloth(raw):
    source = raw or {}
    aliases = {"新中式雅": "复古", "新中式": "复古", "极简": "简约", "日常": "休闲"}
    styles = _unique([aliases.get(str(item or "").strip(), str(item or "").strip()) for item in (source.get("style") if isinstance(source.get("style"), list) else [source.get("style")])], ALLOWED_STYLES, 3)
    version = str(source.get("version") or "").strip().lower()
    version = "oversize" if version == "oversized" else (next(item for item in ALLOWED_VERSION if item.lower() == version) if any(item.lower() == version for item in ALLOWED_VERSION) else "合身")
    thickness = "中等" if str(source.get("thickness") or "").strip() == "适中" else str(source.get("thickness") or "").strip()
    cloth = {
        "category": _category(source.get("category")),
        "sub_category": str(source.get("sub_category") or "").strip() or "未识别细分类",
        "view_angle": _view(source.get("view_angle") or source.get("viewAngle") or source.get("angle") or source.get("orientation")),
        "color": _unique(source.get("color"), None, 2) or ["未知"],
        "season": _unique(source.get("season"), ALLOWED_SEASONS, 4) or ["春", "秋"],
        "style": styles or ["简约"],
        "material": str(source.get("material") or "").strip() or "常规面料",
        "thickness": thickness if thickness in ALLOWED_THICKNESS else "中等",
        "version": version,
    }
    sub = cloth["sub_category"]
    if _is_bag(sub):
        cloth["category"] = "配饰"
    elif _is_shoe(sub):
        cloth["category"] = "鞋子"
    elif _is_skirt(sub):
        cloth["category"] = "下装"
    elif _is_dress(sub):
        cloth["category"] = "裙装"
    source_temp = source.get("temperature")
    entries = source_temp if isinstance(source_temp, list) else re.split(r"[、，,;/；]+", str(source_temp or ""))
    cloth["temperature"] = _unique([_temperature_entry(item) for item in entries if str(item or "").strip()], None, 2) or _infer_temperature(cloth)
    description = str(source.get("description") or "").strip()
    if description and cloth["view_angle"] == "back" and "背" not in description:
        description = f"图片展示为衣物背面，{description}"
    if not description:
        prefix = "图片展示为衣物背面，" if cloth["view_angle"] == "back" else ""
        description = f"{prefix}{cloth['sub_category']}，以{'、'.join(cloth['color'])}为主，整体偏{'、'.join(cloth['style'])}风格，材质判断为{cloth['material']}，厚度{cloth['thickness']}，适合{'、'.join(cloth['season'])}穿着，适宜气温{'、'.join(cloth['temperature'])}，可用于通勤、日常等场合；{_body_hint(cloth['version'])}"
    cloth["description"] = description
    return cloth


def parse_model_json(text):
    raw = str(text or "").strip()
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, re.I)
    normalized = fenced.group(1).strip() if fenced else raw
    start, end = normalized.find("{"), normalized.rfind("}")
    if start < 0 or end < start:
        raise ValueError("NO_JSON_OBJECT")
    return json.loads(normalized[start:end + 1])
