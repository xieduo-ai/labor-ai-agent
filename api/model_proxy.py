"""端侧推理的模型同源代理。

为什么需要：浏览器里 Transformers.js 要从远端取模型文件（config.json / tokenizer.json /
onnx/*.onnx）。HuggingFace 在国内不可达，而 hf-mirror.com 返回的 CORS 头是
`Access-Control-Allow-Origin: https://hf-mirror.com` —— 只允许它自己，其他站点
跨域 fetch 会被浏览器拦掉（实测报 404 + CORS blocked）。

于是改成同源：浏览器请求本站 `/api/model-proxy/<模型路径>`，由后端去镜像取再流式回来。
好处是浏览器侧不跨域、不依赖访客网络能否直连镜像；镜像文件不进代码仓库和镜像，
避免 130MB 权重把构建体积撑爆。

安全边界：只允许白名单前缀 + 白名单上游 host，不做任意 URL 转发。
"""
from __future__ import annotations

import requests
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

router = APIRouter(prefix="/api/model-proxy", tags=["edge-ai"])

UPSTREAM = "https://hf-mirror.com"
# 只放行端侧演示用到的模型目录，防止被当成任意代理
ALLOWED_PREFIXES = (
    "Xenova/bge-small-zh-v1.5/",
    "Xenova/multilingual-e5-small/",
)
TIMEOUT = (10, 300)


@router.get("/{path:path}")
def proxy_model(path: str):
    if not any(path.startswith(p) for p in ALLOWED_PREFIXES):
        raise HTTPException(status_code=403, detail="该模型路径不在允许列表内")

    url = f"{UPSTREAM}/{path}"
    try:
        upstream = requests.get(url, stream=True, timeout=TIMEOUT)
    except requests.RequestException as e:  # 网络层失败也返回可读 detail
        raise HTTPException(status_code=502, detail=f"模型文件获取失败：{e}") from e

    if upstream.status_code != 200:
        upstream.close()
        raise HTTPException(status_code=502, detail=f"模型文件获取失败（上游 {upstream.status_code}）")

    headers = {
        # 让浏览器与 CDN 都能缓存，第二次打开页面不再回源
        "Cache-Control": "public, max-age=86400",
        "Content-Type": upstream.headers.get("Content-Type", "application/octet-stream"),
    }
    if upstream.headers.get("Content-Length"):
        headers["Content-Length"] = upstream.headers["Content-Length"]

    def _iter():
        try:
            for chunk in upstream.iter_content(chunk_size=256 * 1024):
                if chunk:
                    yield chunk
        finally:
            upstream.close()

    return StreamingResponse(_iter(), headers=headers)
