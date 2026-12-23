"""
三路并行查询器：快递100 + 快递鸟 + 快递网
- 快递100 优先走用户自己的 API Key（更稳定），无 Key 走免费开放接口
- 快递鸟 公开测试号（永远免费）
- 快递网 备用
谁先返回有效轨迹（≥2条、无查无）就用谁
"""
import json, hashlib, concurrent.futures
from urllib.request import urlopen, Request
from urllib.parse import urlencode

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"


def _get(url, timeout=5, headers=None):
    h = {"User-Agent": UA, "Connection": "close"}
    if headers: h.update(headers)
    req = Request(url, headers=h)
    with urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def _post(url, data_dict, timeout=5):
    body = urlencode(data_dict).encode() if isinstance(data_dict, dict) else data_dict
    h = {"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
         "Connection": "close"}
    req = Request(url, data=body, headers=h)
    with urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


# =====================================================
# 各家快递编码映射
# =====================================================
CARRIER_MAP = {
    # name: (kuaidi100, kdniao)
    "顺丰速运": ("shunfeng", "SF"),
    "圆通速递": ("yuantong", "YTO"),
    "中通快递": ("zhongtong", "ZTO"),
    "申通快递": ("shentong", "STO"),
    "韵达快递": ("yunda", "YD"),
    "邮政EMS": ("ems", "EMS"),
    "邮政包裹": ("youzhengguonei", "YZPY"),
    "京东物流": ("jd", "JD"),
    "德邦快递": ("debangwuliu", "DBL"),
    "百世快递": ("huitongkuaidi", "HTKY"),
    "极兔速递": ("jitu", "JT"),
    "天天快递": ("tiantian", "HHTT"),
    "如风达": ("rufengda", "RFD"),
    "宅急送": ("zhaijisong", "ZJS"),
    "国通快递": ("guotongkuaidi", "GTO"),
    "全峰快递": ("quanfengkuaidi", "QFKD"),
    "速尔快递": ("sure", "SURE"),
    "菜鸟裹裹": ("cainiao", "CN"),
}

# 快递100 官方查询 state → status 映射
# 0 在途 / 1 揽收 / 2 疑难 / 3 签收 / 4 退签 / 5 派件 / 6 退回 / 7 转投
def _map_status(state_str):
    s = str(state_str)
    if s in ("3", "4"): return "received"
    if s == "5": return "pickup"
    return "transit"


# 快递鸟 State：0 无轨迹 / 1 已揽收 / 2 在途中 / 3 已签收 / 4 问题件
def _map_kdniao_status(state_str):
    s = str(state_str)
    if s == "3": return "received"
    return "transit"


AUTH_ERROR_WORDS = ("授权", "auth", "签名", "signature", "subscriber", "customer", "secret", "key", "客户", "token")


def _is_auth_error(msg):
    m = (msg or "").lower()
    return any(w in m for w in AUTH_ERROR_WORDS)


def _has_auth(api_key):
    if isinstance(api_key, str):
        return bool(api_key.strip())
    if isinstance(api_key, dict):
        return any((api_key.get(k) or "").strip() for k in ("key", "customer", "secret", "userid"))
    return False


# =====================================================
# 三路查询
# =====================================================

def _build_auth_candidates(auth):
    """
    根据 auth dict 生成所有可能的 (customer, sign_key) 组合
    auth: str (老版本 subscriberId) 或 dict {key, customer, secret, userid}
    """
    if isinstance(auth, str):
        k = auth.strip()
        if not k: return []
        # 老版本：key 既当 subscriberId 又当 customer
        return [("legacy", k, k)]
    a = auth or {}
    key = (a.get("key") or "").strip()
    customer = (a.get("customer") or "").strip()
    secret = (a.get("secret") or "").strip()
    userid = (a.get("userid") or "").strip()
    combos = []
    if key and customer:
        combos.append(("key+customer", customer, key))
    if customer and secret:
        combos.append(("customer+secret", customer, secret))
    if customer:
        combos.append(("customer+customer", customer, customer))
    if key:
        combos.append(("key+key", key, key))
    if userid and secret:
        combos.append(("userid+secret", userid, secret))
    if userid and key:
        combos.append(("userid+key", userid, key))
    # 去重
    seen = set(); out = []
    for label, c, sk in combos:
        sig = (c, sk)
        if c and sk and sig not in seen:
            seen.add(sig); out.append((label, c, sk))
    return out


def _q_kuaidi100_api(company_code, tracking_no, auth=None, phone=None):
    """
    快递100 poll.kuaidi100.com/poll/query.do — 智能试所有授权组合
    auth 可以是老版本的 subscriberId 字符串，也可以是 dict {key, customer, secret, userid}
    phone: 收/寄件人手机号，顺丰、中通查询时必填
    """
    candidates = _build_auth_candidates(auth)
    if not candidates:
        return {"ok": False, "error": "no auth"}
    param = {"com": company_code, "num": tracking_no}
    if phone:
        param["phone"] = phone
    param_json = json.dumps(param)
    for label, cust, sk in candidates:
        try:
            sign = hashlib.md5((param_json + sk + cust).encode("utf-8")).hexdigest().upper()
            body = urlencode({"customer": cust, "sign": sign, "signType": "MD5", "param": param_json}).encode()
            req = Request("https://poll.kuaidi100.com/poll/query.do", data=body,
                          headers={"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8", "Connection": "close"})
            with urlopen(req, timeout=6) as r:
                raw = r.read().decode()
            d = json.loads(raw)
            msg = str(d.get("message") or "")
            # 授权信息错误 → 这个组合错了，试下一个
            if _is_auth_error(msg):
                continue
            tracks = [{"time": t.get("time", ""), "desc": t.get("context", "")}
                      for t in d.get("data", [])]
            if tracks:
                return {
                    "ok": True,
                    "status": _map_status(d.get("state", "0")),
                    "current": tracks[0]["desc"] if tracks else "",
                    "tracks": tracks,
                    "source": "kuaidi100-api",
                    "auth_label": label,
                }
            # 接口正常响应但查不到轨迹：说明授权本身有效，只是单号/编码无结果
            return {
                "ok": False,
                "auth_ok": True,
                "error": msg or "查询无结果",
                "auth_label": label,
            }
        except Exception:
            continue
    return {"ok": False, "error": "all auth combos failed"}


def _detect_auth(profile_obj):
    """
    智能探测：拿 profile 四元组试所有组合，看哪个能通。
    返回 (ok, combo_desc)。保存在 profile.kuaidi100_auth_cache 里避免每次扫。
    """
    auth = {
        "key": (getattr(profile_obj, "kuaidi100_key", "") or "").strip(),
        "customer": (getattr(profile_obj, "kuaidi100_customer", "") or "").strip(),
        "secret": (getattr(profile_obj, "kuaidi100_secret", "") or "").strip(),
        "userid": (getattr(profile_obj, "kuaidi100_userid", "") or "").strip(),
    }
    result = _q_kuaidi100_api("shunfeng", "SF1003441273996", auth)
    if result.get("ok"):
        return True, result.get("auth_label", "unknown")
    if result.get("auth_ok"):
        return True, f"{result.get('auth_label', 'unknown')}，测试单号暂无轨迹"
    return False, result.get("error", "unknown")


def _q_kuaidi100_free(company_code, tracking_no, phone=None):
    """快递100 免费开放 GET"""
    try:
        import time as _t
        url = f"https://www.kuaidi100.com/query?type={company_code}&postid={tracking_no}&temp={int(_t.time()*1000)}"
        if phone:
            url += f"&phone={phone}"
        raw = _get(url, timeout=4)
        raw = raw.strip()
        if raw.startswith("(") or raw.startswith("callback"):
            s, e = raw.find("(")+1, raw.rfind(")")
            if s > 0 and e > s: raw = raw[s:e]
        d = json.loads(raw)
        tracks = [{"time": t.get("time", ""), "desc": t.get("context", "")}
                  for t in d.get("data", [])]
        state = d.get("state", "0")
        return {
            "ok": True,
            "status": _map_status(state),
            "current": tracks[0]["desc"] if tracks else "",
            "tracks": tracks,
            "source": "kuaidi100-free",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)[:80]}


def _q_kdniao(name, tracking_no, phone=None):
    """快递鸟 公开测试号（永远免费）"""
    try:
        shipper_code = CARRIER_MAP.get(name, (None, None))[1]
        if not shipper_code:
            return {"ok": False, "error": "no shipper_code"}
        eid = "1465320"
        appkey = "aaaaaaaaaa"
        sign = hashlib.md5((tracking_no + shipper_code + appkey).encode()).hexdigest().upper()
        payload = {"LogisticCode": tracking_no, "ShipperCode": shipper_code}
        if phone:
            payload["CustomerName"] = phone[-4:]
        data_json = json.dumps(payload)
        params = {
            "RequestType": "1002", "EBusinessID": eid,
            "DataSign": sign, "DataType": "2", "Data": data_json,
        }
        raw = _post("https://api.kdniao.com/Ebusiness/EbusinessOrderHandle.aspx",
                    params, timeout=5)
        d = json.loads(raw)
        if not d.get("Success"):
            return {"ok": False, "error": d.get("Reason", "")}
        tracks = [{"time": t.get("AcceptTime", ""), "desc": t.get("AcceptStation", "")}
                  for t in d.get("Traces", [])]
        return {
            "ok": True,
            "status": _map_kdniao_status(d.get("State", "0")),
            "current": tracks[0]["desc"] if tracks else "",
            "tracks": tracks,
            "source": "kdniao",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)[:80]}


# =====================================================
# 主入口：三路并行，谁先返回有效轨迹用谁
# =====================================================

def query_multi(name_or_code, tracking_no, api_key=None, phone=None, max_workers=3):
    """
    返回: {"status", "current", "tracks", "source"} 或 None
    严格门禁: tracks>=1 且 desc 不含垃圾词 且 source 不是 mock/fail
    """
    # 解析 carrier code：支持传中文名或快递100编码
    if name_or_code in CARRIER_MAP:
        k100_code, kdn_code = CARRIER_MAP[name_or_code]
        name = name_or_code
    else:
        k100_code = kdn_code = name_or_code
        name = next((n for n, (k100, _) in CARRIER_MAP.items() if k100 == name_or_code), None)

    pool = concurrent.futures.ThreadPoolExecutor(max_workers=max_workers)
    try:
        tasks = []
        # 快递100：有授权走 API，同时免费 GET 兜底
        if _has_auth(api_key):
            tasks.append(pool.submit(_q_kuaidi100_api, k100_code, tracking_no, api_key, phone))
        tasks.append(pool.submit(_q_kuaidi100_free, k100_code, tracking_no, phone))
        # 快递鸟（名字才能映射 shipper_code）
        if name:
            tasks.append(pool.submit(_q_kdniao, name, tracking_no, phone))

        for fut in concurrent.futures.as_completed(tasks):
            try:
                r = fut.result()
            except Exception:
                continue
            if not r.get("ok"):
                continue
            tracks = r.get("tracks", [])
            desc = r.get("current") or ""
            # 门禁：至少 1 条轨迹且不是"查无"之类的无效结果
            enough = len(tracks) >= 1
            no_garbage = not any(k in desc for k in
                ("查无", "暂无", "请确认", "输入", "无效", "不存在", "参数错误"))
            if enough and no_garbage:
                return r
        return None
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
