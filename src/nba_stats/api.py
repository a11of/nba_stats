"""nba_api 请求封装：限速、重试、结果集提取。"""

from __future__ import annotations

import json
import time
from typing import Any, Callable, Sequence

import requests

from nba_stats import config

_RETRYABLE = (requests.exceptions.RequestException,)
# 以下错误通常表示「该接口/该 ID 没有数据」（返回 HTML、空 JSON、结果集缺失），
# 重试没有意义，直接抛出，避免历史球队等场景空转。
_FATAL = (json.JSONDecodeError, KeyError, IndexError, ValueError, AttributeError)


def fetch(
    build: Callable[[], Any],
    *,
    label: str = "",
    retries: int | None = None,
    interval: float | None = None,
) -> Any:
    """调用 nba_api 构造器，遇网络类错误时指数退避重试。

    ``build`` 必须是「无参、返回 endpoint 对象」的可调用对象，保证每次重试都重新请求。
    """
    retries = retries or config.RETRIES
    interval = config.REQUEST_INTERVAL if interval is None else interval
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            endpoint = build()
            time.sleep(interval)
            return endpoint
        except _RETRYABLE as exc:
            last_error = exc
            if attempt == retries - 1:
                break
            wait = min(30.0, 1.5 * (2 ** attempt))
            print(
                f"[retry] {label or 'request'} {type(exc).__name__}，"
                f"{wait:.1f}s 后重试（{attempt + 1}/{retries - 1}）"
            )
            time.sleep(wait)
        except _FATAL as exc:
            raise RuntimeError(
                f"{label or 'request'} 无有效数据: {type(exc).__name__}: {exc}"
            ) from exc
    raise RuntimeError(f"{label or 'request'} 重试 {retries} 次后仍失败: {last_error}")


def dataset(endpoint: Any, attribute: str) -> dict[str, list]:
    """返回 ``{"headers": [...], "data": [...]}``。"""
    return getattr(endpoint, attribute).get_dict()


def fetch_dataset(
    build: Callable[[], Any],
    attribute: str,
    *,
    label: str = "",
    retries: int | None = None,
) -> tuple[list[str], list[list]]:
    endpoint = fetch(build, label=label, retries=retries)
    payload = dataset(endpoint, attribute)
    return payload.get("headers") or [], payload.get("data") or []


def fetch_datasets(
    build: Callable[[], Any],
    attributes: Sequence[str],
    *,
    label: str = "",
) -> dict[str, dict[str, list]]:
    endpoint = fetch(build, label=label)
    return {name: dataset(endpoint, name) for name in attributes}
