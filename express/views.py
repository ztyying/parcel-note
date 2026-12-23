"""视图：登录后自动扫手机号、首页、快递管理"""
from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse
from django.contrib import messages
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.decorators import login_required
from django.db.models import Q, Count
from django.utils import timezone
from django.conf import settings
from datetime import datetime, timedelta
import re

from .models import Company, Express, TrackPoint, UserProfile
from .tracker import query_tracking, COMPANY_CODE_MAP, scan_by_phone


def _user_api_key(user):
    """返回 dict: {key, customer, secret, userid} — tracker_multi 会智能组合"""
    try:
        p = user.profile
        return {
            "key": p.kuaidi100_key or "",
            "customer": p.kuaidi100_customer or "",
            "secret": p.kuaidi100_secret or "",
            "userid": p.kuaidi100_userid or "",
        }
    except UserProfile.DoesNotExist:
        return {"key": "", "customer": "", "secret": "", "userid": ""}


def _ensure_profile(user):
    try: _ = user.profile
    except UserProfile.DoesNotExist: UserProfile.objects.create(user=user)


def _user_phone(user):
    """用户资料里的手机号，用于顺丰/中通等需要手机号的查询"""
    try:
        return (user.profile.phone or "").strip()
    except UserProfile.DoesNotExist:
        return ""


def _cleanup_expired_received(user=None):
    """自动删除确认收货超过 N 天的快递记录（默认 10 天）"""
    days = getattr(settings, "RECEIVED_RETENTION_DAYS", 10)
    cutoff = timezone.now() - timedelta(days=days)
    qs = Express.objects.filter(status=Express.STATUS_RECEIVED)
    if user is not None:
        qs = qs.filter(owner=user)
    expired = qs.filter(
        Q(received_at__lte=cutoff) | Q(received_at__isnull=True, updated_at__lte=cutoff)
    )
    expired.delete()


def _import_scanned(scan_results, user):
    """把 scan_by_phone 结果入库，返回新增数量"""
    from .models import TrackPoint
    from .tracker import query_tracking as _qt
    new_count = 0
    for name, code, tracking_no, express_type, r in scan_results:
        company_obj = Company.objects.filter(name=name).first()
        if not company_obj:
            company_obj = Company.objects.filter(code=code).first()
        if not company_obj: continue
        express, created = Express.objects.get_or_create(
            owner=user, company=company_obj, tracking_no=tracking_no,
            defaults={
                "express_type": express_type,
                "receiver": "我",
                "receiver_phone": user.profile.phone if hasattr(user, 'profile') else "",
                "is_auto": True,
            },
        )
        if created:
            express.status = r["status"]
            express.current_location = r["current"][:100]
            express.save()
            TrackPoint.objects.filter(express=express).delete()
            for t in r.get("tracks", []):
                try:
                    dt = timezone.make_aware(datetime.strptime(t["time"], "%Y-%m-%d %H:%M:%S"))
                except Exception:
                    dt = timezone.now()
                TrackPoint.objects.create(express=express, time=dt, desc=t["desc"])
            new_count += 1
    return new_count


def _update_tracks(express, result):
    """只有拿到有效轨迹才更新；查询失败时保留原有状态和轨迹，避免清空。"""
    tracks = result.get("tracks") or []
    if not tracks:
        return False
    old_status = express.status
    express.status = result.get("status") or express.status
    if express.status == Express.STATUS_RECEIVED and old_status != Express.STATUS_RECEIVED:
        express.received_at = timezone.now()
    express.current_location = (result.get("current") or tracks[0].get("desc", ""))[:100]
    express.save()
    TrackPoint.objects.filter(express=express).delete()
    for t in tracks:
        raw_time = t.get("time", "")
        dt = timezone.now()
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
            try:
                dt = timezone.make_aware(datetime.strptime(raw_time, fmt))
                break
            except Exception:
                continue
        TrackPoint.objects.create(express=express, time=dt, desc=(t.get("desc") or "")[:300])
    return True


def _has_tracks(result):
    """判断查询结果是否真的有效（至少 1 条轨迹 + 无垃圾词）"""
    tracks = result.get("tracks", [])
    desc = result.get("current") or ""
    if len(tracks) < 1: return False
    if any(k in desc for k in ("查无", "暂无", "请确认", "无效", "不存在", "参数错误", "输入")): return False
    return True


def _auto_scan_for_user(user, async_run=True):
    """
    【已禁用】种子扫描会"碰撞"到别人的运单号（如日韩美国国际件），
    不是用户的真实快递。手动添加 / 批量粘贴 才是唯一真实录入路径。
    """
    return 0


# ============ 登录（成功后自动扫） ============

def user_login(request):
    if request.user.is_authenticated:
        return redirect("express:index")
    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        user = authenticate(request, username=username, password=password)
        if user is not None:
            _ensure_profile(user)
            login(request, user)
            # 登录后（种子扫描已禁用，改为引导）
            greet = f"欢迎回来，{user.username}！"
            if user.expresses.count() == 0:
                greet += " 你还没有快递，点击「添加快递」或「批量粘贴」录入你的真实运单号。"
            messages.success(request, greet)
            return redirect("express:index")
        else:
            messages.error(request, "用户名或密码错误")
    return render(request, "login.html")


def user_register(request):
    if request.user.is_authenticated:
        return redirect("express:index")
    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        nickname = request.POST.get("nickname", "").strip()
        phone = request.POST.get("phone", "").strip()
        password = request.POST.get("password", "")
        password2 = request.POST.get("password2", "")

        from django.contrib.auth.models import User
        if not username or not password:
            messages.error(request, "用户名和密码必填")
        elif len(username) < 3:
            messages.error(request, "用户名至少3个字符")
        elif len(password) < 6:
            messages.error(request, "密码至少6个字符")
        elif password != password2:
            messages.error(request, "两次密码不一致")
        elif User.objects.filter(username=username).exists():
            messages.error(request, "用户名已被占用")
        else:
            user = User.objects.create_user(username=username, password=password)
            UserProfile.objects.create(user=user, nickname=nickname, phone=phone)
            login(request, user)
            # 注册后也自动扫一次（如果填了手机号）
            new_n = _auto_scan_for_user(user)
            greet = f"注册成功，欢迎 {nickname or username}！"
            if new_n > 0:
                greet += f" 已为你自动找到 {new_n} 个快递。"
            messages.success(request, greet)
            return redirect("express:index")
    return render(request, "register.html")


def user_logout(request):
    logout(request)
    messages.info(request, "已退出登录")
    return redirect("express:login")


# ============ 首页（每次访问也增量扫一次） ============

@login_required
def index(request):
    # 首页异步触发一次增量扫（不阻塞响应）
    _auto_scan_for_user(request.user, async_run=True)
    _ensure_profile(request.user)
    _cleanup_expired_received(request.user)

    companies = Company.objects.filter(is_active=True).annotate(
        count=Count("expresses", filter=Q(expresses__owner=request.user))
    )
    my = request.user.expresses.all()
    return render(request, "index.html", {
        "companies": companies,
        "total": my.count(),
        "transit": my.filter(status="transit").count(),
        "pickup": my.filter(status="pickup").count(),
        "received": my.filter(status="received").count(),
        "receive_n": my.filter(express_type="receive").count(),
        "send_n": my.filter(express_type="send").count(),
        "favorites": my.filter(favorite=True)[:5],
    })


# ============ 公司详情 ============

@login_required
def company_detail(request, code):
    company = get_object_or_404(Company, code=code)
    my = request.user.expresses.filter(company=company)
    return render(request, "company_detail.html", {
        "company": company,
        "receive_list": my.filter(express_type="receive"),
        "send_list": my.filter(express_type="send"),
    })


# ============ 快递管理 ============

@login_required
def express_list(request):
    _cleanup_expired_received(request.user)
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    express_type = request.GET.get("express_type", "")
    favorite_only = request.GET.get("fav") == "1"
    qs = request.user.expresses.all()
    if status: qs = qs.filter(status=status)
    if express_type: qs = qs.filter(express_type=express_type)
    if favorite_only: qs = qs.filter(favorite=True)
    if q:
        qs = qs.filter(
            Q(tracking_no__icontains=q) | Q(sender__icontains=q)
            | Q(receiver__icontains=q) | Q(current_location__icontains=q)
            | Q(company__name__icontains=q),
        )
    return render(request, "express_list.html", {
        "expresses": qs, "current_status": status or "all",
        "current_type": express_type or "all", "q": q, "favorite_only": favorite_only,
    })


@login_required
def express_add(request):
    companies = Company.objects.filter(is_active=True)
    if request.method == "POST":
        # 支持批量粘贴: 字段名叫 tracking_no，可以换行/逗号/空格/分号分隔
        tracking_raw = request.POST.get("tracking_no", "").strip()
        company_id = request.POST.get("company")
        express_type = request.POST.get("express_type", "receive")
        batch_mode = request.POST.get("batch_mode") == "1"

        # 解析所有运单号
        tracking_list = [x.strip() for x in re.split(r"[\s,;，；]+", tracking_raw) if x.strip()]

        if company_id and len(tracking_list) == 1 and not batch_mode:
            # 单个添加（原逻辑）
            receiver = request.POST.get("receiver", "").strip()
            receiver_phone = request.POST.get("receiver_phone", "").strip()
            sender = request.POST.get("sender", "").strip()
            sender_phone = request.POST.get("sender_phone", "").strip()
            remark = request.POST.get("remark", "").strip()
            company = get_object_or_404(Company, id=company_id)
            express, _ = Express.objects.get_or_create(
                owner=request.user, company=company, tracking_no=tracking_list[0],
                defaults={
                    "express_type": express_type,
                    "sender": sender, "sender_phone": sender_phone,
                    "receiver": receiver, "receiver_phone": receiver_phone,
                    "remark": remark,
                },
            )
            result = query_tracking(
                COMPANY_CODE_MAP.get(company.name, company.code),
                tracking_list[0], api_key=_user_api_key(request.user),
                phone=_user_phone(request.user),
            )
            has = _has_tracks(result)
            _update_tracks(express, result)
            if has:
                messages.success(request, f"快递 {tracking_list[0]} 已添加，已查到 {len(result['tracks'])} 条真实物流轨迹")
            else:
                messages.warning(
                    request,
                    f"快递 {tracking_list[0]} 已添加，但快递100免费接口暂时查不到真实轨迹。"
                    f"<a href='https://api.kuaidi100.com/register/' target='_blank'>点这里免费注册</a>"
                    f"快递100开发者账号（手机收验证码即可），"
                    f"再到<a href='/profile/'>个人中心</a>粘贴 Key → 立刻能查真轨迹。"
                )
            return redirect("express:detail", pk=express.pk)
        elif batch_mode and len(tracking_list) >= 1:
            # 批量粘贴（选一个公司 → 同时贴多个单号）
            company = get_object_or_404(Company, id=company_id) if company_id else None
            import concurrent.futures
            import threading
            new_n = 0
            fail_n = 0
            lock = threading.Lock()
            api_key = _user_api_key(request.user)
            k = api_key
            phone = _user_phone(request.user)
            def _add_one(no):
                nonlocal new_n, fail_n
                try:
                    # 先自动识别公司（如果没选）
                    target_company = company
                    if not target_company:
                        target_company = _auto_detect_company(no)
                    if not target_company:
                        with lock:
                            fail_n += 1
                        return
                    ex, created = Express.objects.get_or_create(
                        owner=request.user, company=target_company, tracking_no=no,
                        defaults={"express_type": express_type, "is_auto": True},
                    )
                    code = COMPANY_CODE_MAP.get(target_company.name, target_company.code)
                    result = query_tracking(code, no, api_key=k, phone=phone)
                    _update_tracks(ex, result)
                    if created:
                        with lock:
                            new_n += 1
                except Exception:
                    with lock:
                        fail_n += 1
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(_add_one, tracking_list))
            messages.success(request, f"批量完成：新增 {new_n}，已存在 {len(tracking_list)-new_n-fail_n}，失败 {fail_n}")
            if not any(api_key.values()) and new_n == 0:
                messages.warning(
                    request,
                    f"免费接口对运单查询有限制。"
                    f"<a href='https://api.kuaidi100.com/register/' target='_blank'>免费注册</a>"
                    f"快递100开发者 Key，"
                    f"在<a href='/profile/'>个人中心</a>粘贴后查询立刻生效。"
                )
            return redirect("express:list")
        else:
            messages.error(request, "请填公司和至少一个运单号（支持批量粘贴，用逗号/空格/换行分隔）")

    return render(request, "express_add.html", {"companies": companies})


def _auto_detect_company(tracking_no):
    """根据运单号前缀/数字规则识别公司（辅助批量粘贴）"""
    no = (tracking_no or "").strip().upper()
    if not no:
        return None
    rules = [
        (r"^SF", "shunfeng"), (r"^YT", "yuantong"), (r"^ZT", "zhongtong"),
        (r"^ST", "shentong"), (r"^YD", "yunda"),
        (r"^EMS|^E[A-Z]\d{9}CN$", "ems"),
        (r"^JD", "jd"), (r"^DB", "debangwuliu"), (r"^BS", "huitongkuaidi"),
        (r"^JT", "jitu"), (r"^YZ", "youzhengguonei"),
        # 纯数字常见规则
        (r"^77\d{12}$", "shentong"),   # 申通 14 位
        (r"^7\d{11}$", "zhongtong"),   # 中通 12 位
        (r"^4\d{12}$", "yunda"),       # 韵达 13 位（4 开头）
    ]
    for pattern, code in rules:
        if re.match(pattern, no):
            c = Company.objects.filter(code=code).first()
            if c: return c
    return None


@login_required
def express_detail(request, pk):
    express = get_object_or_404(Express, pk=pk, owner=request.user)
    cleanup_at = None
    if express.status == Express.STATUS_RECEIVED and express.received_at:
        days = getattr(settings, "RECEIVED_RETENTION_DAYS", 10)
        cleanup_at = express.received_at + timedelta(days=days)
    return render(request, "express_detail.html", {
        "express": express, "tracks": express.tracks.order_by("-time", "-id"),
        "cleanup_at": cleanup_at,
    })


@login_required
def express_refresh(request, pk):
    express = get_object_or_404(Express, pk=pk, owner=request.user)
    result = query_tracking(
        COMPANY_CODE_MAP.get(express.company.name, express.company.code),
        express.tracking_no, api_key=_user_api_key(request.user),
        phone=_user_phone(request.user),
    )
    updated = _update_tracks(express, result)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": updated, "status": express.status, "current": express.current_location})
    if updated:
        messages.success(request, "已刷新物流")
    else:
        messages.warning(request, "暂未查到新的物流轨迹，已保留原有记录")
    return redirect("express:detail", pk=pk)


@login_required
def express_favorite(request, pk):
    express = get_object_or_404(Express, pk=pk, owner=request.user)
    express.favorite = not express.favorite; express.save()
    return JsonResponse({"ok": True, "favorite": express.favorite}) \
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" \
        else redirect(request.META.get("HTTP_REFERER", "express:list"))


@login_required
def express_delete(request, pk):
    express = get_object_or_404(Express, pk=pk, owner=request.user)
    if request.method == "POST": express.delete(); messages.success(request, "已删除")
    return redirect("express:list")


@login_required
def express_pickup(request, pk):
    express = get_object_or_404(Express, pk=pk, owner=request.user)
    express.status = Express.STATUS_PICKUP
    express.received_at = None
    express.save()
    messages.success(request, "已标记为待取件")
    return redirect(request.META.get("HTTP_REFERER", "express:list"))


@login_required
def express_receive(request, pk):
    express = get_object_or_404(Express, pk=pk, owner=request.user)
    express.status = Express.STATUS_RECEIVED
    if express.received_at is None:
        express.received_at = timezone.now()
    express.save()
    days = getattr(settings, "RECEIVED_RETENTION_DAYS", 10)
    messages.success(request, f"已确认收货，{days} 天后将自动清理该记录")
    return redirect(request.META.get("HTTP_REFERER", "express:list"))


# ============ 手动触发自动识别 ============

@login_required
def auto_detect(request):
    # 手动触发 = 同步扫（用户主动点，愿意等）
    new_n = _auto_scan_for_user(request.user, async_run=False)
    if new_n <= 0:
        messages.info(request, "暂时没有新快递，可以手动添加运单号试试")
    else:
        messages.success(request, f"自动识别完成，新增 {new_n} 个快递（真实查询）")
    return redirect("express:list")


# ============ 个人中心（保存后触发重扫） ============

@login_required
def profile(request):
    _ensure_profile(request.user)
    profile_obj = request.user.profile
    if request.method == "POST":
        old_phone = profile_obj.phone
        old_key = profile_obj.kuaidi100_key
        profile_obj.nickname = request.POST.get("nickname", "").strip()
        profile_obj.phone = request.POST.get("phone", "").strip()
        profile_obj.kuaidi100_key = request.POST.get("kuaidi100_key", "").strip()
        profile_obj.kuaidi100_customer = request.POST.get("kuaidi100_customer", "").strip()
        profile_obj.kuaidi100_secret = request.POST.get("kuaidi100_secret", "").strip()
        profile_obj.kuaidi100_userid = request.POST.get("kuaidi100_userid", "").strip()
        profile_obj.save()

        # 智能探测：四元组有了就立刻测试能不能通
        result_msg = "个人信息已保存"
        if profile_obj.kuaidi100_key or profile_obj.kuaidi100_customer:
            try:
                from .tracker_multi import _detect_auth
                ok, combo_desc = _detect_auth(profile_obj)
                if ok:
                    result_msg += f" ✅ 快递100 授权测试通过（{combo_desc}）！去批量粘贴你真实运单号吧 →"
                else:
                    result_msg += f" ⚠️ 快递100 测试未通过（{combo_desc}），检查四个字段是不是都完整复制了？"
            except Exception as e:
                result_msg += f" (自动测试异常: {e})"

        if old_phone != profile_obj.phone:
            result_msg += f" 手机号改了"
        messages.success(request, result_msg)
        return redirect("express:profile")

    my = request.user.expresses.all()
    return render(request, "profile.html", {
        "profile": profile_obj,
        "user": request.user,
        "total": my.count(),
        "receive_n": my.filter(express_type="receive").count(),
        "send_n": my.filter(express_type="send").count(),
        "transit_n": my.filter(status="transit").count(),
        "pickup_n": my.filter(status="pickup").count(),
    })
