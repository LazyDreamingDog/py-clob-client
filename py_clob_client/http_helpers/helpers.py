import requests
from urllib.parse import quote

from py_clob_client.clob_types import (
    DropNotificationParams,
    BalanceAllowanceParams,
    OrderScoringParams,
    OrdersScoringParams,
    TradeParams,
    OpenOrderParams,
)

from ..exceptions import PolyApiException
import os

# Module-level proxies configuration. When set, all requests will use it.
def parse_proxy_string(proxy: str) -> dict:
    """
    将代理字符串解析为 requests 兼容的 proxies 字典。
    支持两类输入：
    1) 完整 URL：socks5h://user:pass@host:port、socks5://...、http://...、https://...
       - 直接按给定 URL 透传到 {"http": url, "https": url}
    2) 简写：host:port[:username:password]
       - 回退按 socks5h 生成：socks5h://[user:pass@]host:port
    """
    if not proxy:
        return None
    p = proxy.strip()
    # 若已为完整 URL（含协议），直接透传
    if "://" in p:
        scheme = p.split("://", 1)[0].lower()
        if scheme in ("http", "https", "socks5", "socks5h"):
            return {"http": p, "https": p}
        # 未知协议直接返回 None，避免误用
        return None
    # 否则解析 host:port[:user:pass] 为 socks5h
    parts = p.split(":")
    if len(parts) < 2:
        return None
    host, port = parts[0], parts[1]
    if len(parts) >= 4:
        user, pwd = parts[2], parts[3]
        # URL 编码用户名和密码中的特殊字符（如 +, @, : 等）
        # safe='' 表示不保留任何字符，全部编码
        user_encoded = quote(user, safe='')
        pwd_encoded = quote(pwd, safe='')
        auth = f"{user_encoded}:{pwd_encoded}@"
        
    else:
        auth = ""
    # 通过环境变量切换 DNS 解析策略：
    # SOCKS_DNS=remote 使用 socks5h（远端解析）；否则默认 socks5（本地解析）
    dns_mode = os.getenv("SOCKS_DNS", "remote").lower()
    scheme = "socks5h" if dns_mode in ("remote", "proxy", "socks5h") else "socks5"
    base = f"{scheme}://{auth}{host}:{port}"
    
    
    return {"http": base, "https": base}

GET = "GET"
POST = "POST"
DELETE = "DELETE"
PUT = "PUT"


def _extract_chrome_version(user_agent: str) -> str:
    """从 User-Agent 中提取 Chrome 版本号"""
    import re
    match = re.search(r'Chrome/(\d+)', user_agent)
    return match.group(1) if match else "141"

def _extract_platform(user_agent: str) -> str:
    """从 User-Agent 中提取平台信息"""
    ua_lower = user_agent.lower()
    if 'macintosh' in ua_lower or 'mac os' in ua_lower:
        return '"macOS"'
    elif 'windows' in ua_lower:
        return '"Windows"'
    elif 'linux' in ua_lower:
        return '"Linux"'
    else:
        return '"Unknown"'

def _is_mobile(user_agent: str) -> str:
    """判断是否为移动设备"""
    ua_lower = user_agent.lower()
    if 'mobile' in ua_lower or 'android' in ua_lower or 'iphone' in ua_lower:
        return '?1'
    return '?0'

def overloadHeaders(method: str, headers: dict, user_agent: str = None) -> dict:
    if headers is None:
        headers = dict()
    
    # 使用传入的 User-Agent 或默认值
    if user_agent is None:
        user_agent = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"
    
    headers["User-Agent"] = user_agent
    
    # 根据 User-Agent 动态生成 sec-ch-ua 字段
    chrome_version = _extract_chrome_version(user_agent)
    headers["sec-ch-ua"] = f'"Chromium";v="{chrome_version}", "Not?A_Brand";v="8"'
    headers["sec-ch-ua-mobile"] = _is_mobile(user_agent)
    headers["sec-ch-ua-platform"] = _extract_platform(user_agent)
    
    # 添加真实的请求头字段
    headers["Accept"] = "application/json, text/plain, */*"
    headers["Accept-Encoding"] = "gzip, deflate, br, zstd"
    headers["Content-Type"] = "application/json"
    headers["DNT"] = "1"
    headers["Origin"] = "https://polymarket.com"
    headers["sec-fetch-dest"] = "empty"
    headers["sec-fetch-mode"] = "cors"
    headers["sec-fetch-site"] = "same-site"
    
    # GET 请求不需要 priority 头
    if method == POST:
        headers["priority"] = "u=1, i"

    return headers


def request(endpoint: str, method: str, headers=None, data=None, proxies: dict | None = None):
    try:
        # 从 proxies 字典中提取 user_agent（如果存在）
        # 注意：user_agent 存储在 proxies 字典中是为了避免修改所有调用 get/post 的地方
        user_agent = None
        if proxies and isinstance(proxies, dict):
            user_agent = proxies.get('user_agent')
        
        headers = overloadHeaders(method, headers, user_agent=user_agent)
        # 允许通过环境变量临时关闭 TLS 校验以定位代理/劫持问题：POLY_TLS_VERIFY=false
        verify_tls_env = os.getenv("POLY_TLS_VERIFY", "true").strip().lower()
        verify_tls = not (verify_tls_env in ("0", "false", "no", "off"))
        
        # SOCKS 代理需要更长的超时时间，通过环境变量可调
        timeout_seconds = int(os.getenv("POLY_REQUEST_TIMEOUT", "60"))
        
        # 调试输出
        if proxies and os.getenv("DEBUG_PROXY"):
            print(f"[DEBUG] 请求 {method} {endpoint}")
            print(f"[DEBUG] 代理配置: {proxies}")
            print(f"[DEBUG] 超时: {timeout_seconds}秒, TLS验证: {verify_tls}")
        
        # 简单重试逻辑：对于连接错误，最多重试 2 次
        max_retries = 3
        last_exception = None
        
        for attempt in range(max_retries):
            try:
                if proxies and os.getenv("DEBUG_PROXY"):
                    print(f"[DEBUG] 尝试 {attempt + 1}/{max_retries}...")
                    
                resp = requests.request(
                    method=method,
                    url=endpoint,
                    headers=headers,
                    json=data if data else None,
                    proxies=proxies,
                    timeout=timeout_seconds,
                    verify=verify_tls,
                )
                if resp.status_code != 200:
                    raise PolyApiException(resp)

                try:
                    return resp.json()
                except requests.JSONDecodeError:
                    return resp.text
                    
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
                last_exception = e
                if attempt < max_retries - 1:
                    # 短暂等待后重试
                    import time
                    time.sleep(1)
                    continue
                else:
                    # 最后一次尝试也失败了，抛出异常
                    raise
            except requests.RequestException as e:
                # 其他类型的错误直接抛出，不重试
                raise

    except requests.RequestException as e:
        # 显示更详细的底层网络错误，便于定位（例如代理/超时/SSL/DNS 等）
        raise PolyApiException(error_msg=f"{type(e).__name__}: {e if last_exception is None else last_exception}")


def post(endpoint, headers=None, data=None, proxies: dict | None = None):
    return request(endpoint, POST, headers, data, proxies=proxies)


def get(endpoint, headers=None, data=None, proxies: dict | None = None):
    return request(endpoint, GET, headers, data, proxies=proxies)


def delete(endpoint, headers=None, data=None, proxies: dict | None = None):
    return request(endpoint, DELETE, headers, data, proxies=proxies)


def build_query_params(url: str, param: str, val: str) -> str:
    url_with_params = url
    last = url_with_params[-1]
    # if last character in url string == "?", append the param directly: api.com?param=value
    if last == "?":
        url_with_params = "{}{}={}".format(url_with_params, param, val)
    else:
        # else add "&", then append the param
        url_with_params = "{}&{}={}".format(url_with_params, param, val)
    return url_with_params


def add_query_trade_params(
    base_url: str, params: TradeParams = None, next_cursor="MA=="
) -> str:
    """
    Adds query parameters to a url
    """
    url = base_url
    if params:
        url = url + "?"
        if params.market:
            url = build_query_params(url, "market", params.market)
        if params.asset_id:
            url = build_query_params(url, "asset_id", params.asset_id)
        if params.after:
            url = build_query_params(url, "after", params.after)
        if params.before:
            url = build_query_params(url, "before", params.before)
        if params.maker_address:
            url = build_query_params(url, "maker_address", params.maker_address)
        if params.id:
            url = build_query_params(url, "id", params.id)
        if next_cursor:
            url = build_query_params(url, "next_cursor", next_cursor)
    return url


def add_query_open_orders_params(
    base_url: str, params: OpenOrderParams = None, next_cursor="MA=="
) -> str:
    """
    Adds query parameters to a url
    """
    url = base_url
    if params:
        url = url + "?"
        if params.market:
            url = build_query_params(url, "market", params.market)
        if params.asset_id:
            url = build_query_params(url, "asset_id", params.asset_id)
        if params.id:
            url = build_query_params(url, "id", params.id)
        if next_cursor:
            url = build_query_params(url, "next_cursor", next_cursor)
    return url


def drop_notifications_query_params(
    base_url: str, params: DropNotificationParams = None
) -> str:
    """
    Adds query parameters to a url
    """
    url = base_url
    if params:
        url = url + "?"
        if params.ids:
            url = build_query_params(url, "ids", ",".join(params.ids))
    return url


def add_balance_allowance_params_to_url(
    base_url: str, params: BalanceAllowanceParams = None
) -> str:
    """
    Adds query parameters to a url
    """
    url = base_url
    if params:
        url = url + "?"
        if params.asset_type:
            url = build_query_params(url, "asset_type", params.asset_type.__str__())
        if params.token_id:
            url = build_query_params(url, "token_id", params.token_id)
        if params.signature_type is not None:
            url = build_query_params(url, "signature_type", params.signature_type)
    return url


def add_order_scoring_params_to_url(
    base_url: str, params: OrderScoringParams = None
) -> str:
    """
    Adds query parameters to a url
    """
    url = base_url
    if params:
        url = url + "?"
        if params.orderId:
            url = build_query_params(url, "order_id", params.orderId)
    return url


def add_orders_scoring_params_to_url(
    base_url: str, params: OrdersScoringParams = None
) -> str:
    """
    Adds query parameters to a url
    """
    url = base_url
    if params:
        url = url + "?"
        if params.orderIds:
            url = build_query_params(url, "order_ids", ",".join(params.orderIds))
    return url
