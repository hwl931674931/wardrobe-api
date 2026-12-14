"""视觉模型对比脚本：在同一批样图上比较多个视觉模型。

走的是生产代码路径（image_prep 降采样内联 + ArcAIProvider.analyze_cloth + 结果归一），
结论可以直接用于决定 ARCAI_VISION_MODEL / GEMINI_VISION_MODEL。

密钥只从环境变量读取（与服务相同的 .env），不会打印。在服务器上的用法：

    # 1) 确认网关上有哪些模型
    docker run --rm --env-file .env wardrobe-api python -m scripts.vision_bench --list-models

    # 2) 对比（样图目录挂载进容器）
    docker run --rm --env-file .env -v $PWD/samples:/samples -v $PWD/bench_out:/out wardrobe-api \
        python -m scripts.vision_bench --images /samples --labels /samples/labels.json \
        --models gpt-6.2-sol,gpt-6.3-sol,gemini-4-neon --runs 2 --out /out

模型到密钥的映射：名字以 gemini 开头的用 GEMINI_VISION_API_KEY / GEMINI_BASE_URL，
其他的用 ARCAI_VISION_API_KEY / ARCAI_BASE_URL。也可写成 model@PREFIX 显式指定，
例如 qwen-vl-max@CN 会使用 CN_VISION_API_KEY / CN_BASE_URL。

labels.json（可选）格式：
    {
      "skirt_01.jpg": {"category": "下装", "view_angle": "front", "allow": true},
      "face_01.jpg":  {"allow": false}
    }
"""
import argparse
import asyncio
import csv
import json
import os
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config  # noqa: E402
from app.image_prep import to_inline_data_uri  # noqa: E402
from app.providers import arcai  # noqa: E402
from app.providers.base import ProviderError  # noqa: E402

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def channel_for(spec: str) -> Dict[str, Any]:
    model, _, prefix = spec.partition("@")
    model = model.strip()
    prefix = prefix.strip().upper()
    if not prefix:
        prefix = "GEMINI" if model.lower().startswith("gemini") else "ARCAI"
    if prefix == "ARCAI":
        key, base = config.ARCAI_VISION_API_KEY, config.ARCAI_BASE_URL
    else:
        key = _env(f"{prefix}_VISION_API_KEY")
        base = _env(f"{prefix}_BASE_URL") or config.ARCAI_BASE_URL
    if not key:
        raise SystemExit(f"[配置] 模型 {model} 需要 {prefix}_VISION_API_KEY，但环境变量为空")
    return {"name": f"{model}", "api_key": key, "model": model, "base_url": base.rstrip("/")}


async def list_models() -> int:
    seen = {}
    for prefix in ("ARCAI", "GEMINI", "CN"):
        key = config.ARCAI_VISION_API_KEY if prefix == "ARCAI" else _env(f"{prefix}_VISION_API_KEY")
        base = (config.ARCAI_BASE_URL if prefix == "ARCAI" else _env(f"{prefix}_BASE_URL") or config.ARCAI_BASE_URL).rstrip("/")
        if not key:
            continue
        async with httpx.AsyncClient(timeout=30) as client:
            try:
                resp = await client.get(f"{base}/models", headers={"Authorization": f"Bearer {key}"})
            except httpx.HTTPError as exc:
                print(f"[{prefix}] 请求 /models 失败: {type(exc).__name__}")
                continue
        if resp.status_code != 200:
            print(f"[{prefix}] /models 返回 HTTP {resp.status_code}: {arcai.data_msg(resp)}")
            continue
        ids = sorted({str(m.get("id")) for m in resp.json().get("data", []) if isinstance(m, dict)})
        seen[prefix] = ids
        interesting = [i for i in ids if any(t in i.lower() for t in ("gpt-6", "gemini", "sol", "astra", "neon"))]
        print(f"[{prefix}] 共 {len(ids)} 个模型；相关的：")
        for i in interesting or ids:
            print(f"    {i}")
    for target in ("gpt-6.2-sol", "gpt-6.3-sol", "gemini-4-neon"):
        hit = [p for p, ids in seen.items() if target in ids]
        print(f"{target:16s} -> {'可用 (' + ','.join(hit) + ')' if hit else '未在 /models 中找到'}")
    return 0


def load_images(images_dir: Optional[str]) -> List[Dict[str, Any]]:
    items = []
    if images_dir:
        for p in sorted(Path(images_dir).iterdir()):
            if p.suffix.lower() in IMAGE_SUFFIXES:
                items.append({"name": p.name, "bytes": p.read_bytes()})
    return items


class UsageRecorder:
    """通过 httpx 响应钩子记录最近一次 chat/completions 的 token 用量。"""

    def __init__(self):
        self.last: Dict[str, Any] = {}

    async def hook(self, response: httpx.Response):
        if not response.request.url.path.endswith("/chat/completions"):
            return
        await response.aread()
        try:
            self.last = response.json().get("usage") or {}
        except Exception:
            self.last = {}


async def bench_one(provider, channel, image, label, image_ref, recorder, sem) -> Dict[str, Any]:
    async with sem:
        recorder.last = {}
        t0 = time.perf_counter()
        row = {"model": channel["model"], "image": image["name"]}
        try:
            result = await asyncio.wait_for(
                provider.analyze_cloth(image_ref, channel), timeout=config.UPSTREAM_TIMEOUT
            )
            row["ok"] = True
            row["error"] = ""
            row["allow"] = result["safety_check"]["allow"]
            cloth = result.get("cloth") or {}
            row["category"] = cloth.get("category", "")
            row["sub_category"] = cloth.get("sub_category", "")
            row["view_angle"] = cloth.get("view_angle", "")
            row["description"] = cloth.get("description", "")[:120]
        except ProviderError as exc:
            row.update(ok=False, error=exc.code, allow="", category="", sub_category="", view_angle="", description="")
        except asyncio.TimeoutError:
            row.update(ok=False, error="TIMEOUT", allow="", category="", sub_category="", view_angle="", description="")
        row["latency_s"] = round(time.perf_counter() - t0, 2)
        row["prompt_tokens"] = recorder.last.get("prompt_tokens", "")
        row["completion_tokens"] = recorder.last.get("completion_tokens", "")
        for field in ("category", "view_angle", "allow"):
            expected = label.get(field) if label else None
            row[f"{field}_match"] = "" if expected is None or not row["ok"] else (row[field] == expected)
        return row


def summarize(rows: List[Dict[str, Any]], models: List[str]) -> None:
    print("\n" + "=" * 96)
    header = f"{'model':18s} {'成功率':>8s} {'品类准确':>8s} {'角度准确':>8s} {'安全一致':>8s} {'p50(s)':>7s} {'p95(s)':>7s} {'avg tok':>8s}  错误"
    print(header)
    print("-" * 96)
    for model in models:
        mr = [r for r in rows if r["model"] == model]
        if not mr:
            continue
        ok = [r for r in mr if r["ok"]]
        lat = sorted(r["latency_s"] for r in ok)

        def rate(field):
            vals = [r[f"{field}_match"] for r in ok if r[f"{field}_match"] != ""]
            return f"{sum(vals)}/{len(vals)}" if vals else "-"

        toks = [int(r["prompt_tokens"] or 0) + int(r["completion_tokens"] or 0) for r in ok if r["prompt_tokens"] != ""]
        p50 = f"{statistics.median(lat):.2f}" if lat else "-"
        p95 = f"{lat[min(len(lat) - 1, int(len(lat) * 0.95))]:.2f}" if lat else "-"
        errors: Dict[str, int] = {}
        for r in mr:
            if not r["ok"]:
                errors[r["error"]] = errors.get(r["error"], 0) + 1
        print(
            f"{model:18s} {len(ok):>3d}/{len(mr):<4d} {rate('category'):>8s} {rate('view_angle'):>8s} "
            f"{rate('allow'):>8s} {p50:>7s} {p95:>7s} {(str(int(statistics.mean(toks))) if toks else '-'):>8s}  "
            f"{json.dumps(errors, ensure_ascii=False) if errors else ''}"
        )
    print("=" * 96)
    unsafe_allowed = [r for r in rows if r["ok"] and r["allow_match"] is False and r["allow"] is True]
    if unsafe_allowed:
        print("\n[警告] 以下应拒绝的图片被放行：")
        for r in unsafe_allowed:
            print(f"    {r['model']}  {r['image']}")


async def run_bench(args) -> int:
    images = load_images(args.images)
    if not images:
        raise SystemExit("[输入] 没有找到样图，请用 --images 指定包含 jpg/png/webp 的目录")
    labels = json.loads(Path(args.labels).read_text(encoding="utf-8-sig")) if args.labels else {}
    specs = [s.strip() for s in args.models.split(",") if s.strip()]
    channels = [channel_for(s) for s in specs]

    recorder = UsageRecorder()
    client = httpx.AsyncClient(timeout=config.UPSTREAM_TIMEOUT, event_hooks={"response": [recorder.hook]})
    arcai._client_slot.update(loop=asyncio.get_running_loop(), client=client)
    provider = arcai.ArcAIProvider()
    # 并发会让 recorder.last 互相覆盖，token 统计只在 concurrency=1 时准确
    sem = asyncio.Semaphore(max(1, args.concurrency))

    refs = {img["name"]: to_inline_data_uri(img["bytes"]) for img in images}
    rows: List[Dict[str, Any]] = []
    try:
        for run in range(args.runs):
            for ch in channels:
                tasks = [
                    bench_one(provider, ch, img, labels.get(img["name"]), refs[img["name"]], recorder, sem)
                    for img in images
                ]
                for row in await asyncio.gather(*tasks):
                    row["run"] = run + 1
                    rows.append(row)
                    flag = "OK " if row["ok"] else "ERR"
                    print(f"[run{run + 1}] {flag} {row['model']:16s} {row['image']:28s} {row['latency_s']:6.2f}s "
                          f"{row['error'] or (row['category'] + '/' + row['sub_category'] + ' allow=' + str(row['allow']))}")
    finally:
        await arcai.close_http_client()

    summarize(rows, [c["model"] for c in channels])

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"vision_bench_{time.strftime('%Y%m%d_%H%M%S')}.csv"
    with out_file.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"\n明细已写入 {out_file}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="视觉模型对比（使用生产代码路径）")
    parser.add_argument("--list-models", action="store_true", help="只列出网关上可用的模型")
    parser.add_argument("--images", help="样图目录（jpg/png/webp）")
    parser.add_argument("--labels", help="可选：标注文件 labels.json")
    parser.add_argument("--models", default="gpt-6.2-sol,gpt-6.3-sol,gemini-4-neon",
                        help="逗号分隔；可写 model@PREFIX 指定密钥前缀")
    parser.add_argument("--runs", type=int, default=1, help="每张图每个模型重复次数")
    parser.add_argument("--concurrency", type=int, default=1, help="并发数（>1 时 token 统计不准）")
    parser.add_argument("--out", default="bench_out", help="CSV 输出目录")
    args = parser.parse_args(argv)
    if args.list_models:
        return asyncio.run(list_models())
    return asyncio.run(run_bench(args))


if __name__ == "__main__":
    sys.exit(main())
