"""
数据模型：快递公司、快递单、物流轨迹点
"""
from django.db import models
from django.utils import timezone
from django.conf import settings


class Company(models.Model):
    """快递公司"""
    code = models.CharField("编码", max_length=30, unique=True, help_text="快递100接口编码")
    name = models.CharField("名称", max_length=50)
    logo = models.CharField("图标/emoji", max_length=10, default="📦")
    website = models.URLField("官网", blank=True)
    phone = models.CharField("客服电话", max_length=20, blank=True)
    desc = models.TextField("简介", blank=True)
    is_active = models.BooleanField("启用", default=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "快递公司"
        verbose_name_plural = "快递公司"

    def __str__(self):
        return self.name


class Express(models.Model):
    """快递单"""

    STATUS_TRANSIT = "transit"
    STATUS_PICKUP = "pickup"
    STATUS_RECEIVED = "received"
    STATUS_CHOICES = [
        (STATUS_TRANSIT, "运送中"),
        (STATUS_PICKUP, "待取件"),
        (STATUS_RECEIVED, "已收货"),
    ]

    TYPE_RECEIVE = "receive"  # 我收到的
    TYPE_SEND = "send"        # 我发出的
    TYPE_CHOICES = [
        (TYPE_RECEIVE, "我收到的"),
        (TYPE_SEND, "我发出的"),
    ]

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="expresses", verbose_name="所属用户", null=True, blank=True,
    )
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="expresses", verbose_name="快递公司")
    tracking_no = models.CharField("运单号", max_length=50, db_index=True)
    express_type = models.CharField("类型", max_length=10, choices=TYPE_CHOICES, default=TYPE_RECEIVE)
    sender = models.CharField("寄件人", max_length=50, blank=True)
    sender_phone = models.CharField("寄件人电话", max_length=20, blank=True)
    receiver = models.CharField("收件人", max_length=50, blank=True)
    receiver_phone = models.CharField("收件人电话", max_length=20, blank=True)
    current_location = models.CharField("当前位置", max_length=100, blank=True)
    status = models.CharField("状态", max_length=20, choices=STATUS_CHOICES, default=STATUS_TRANSIT)
    remark = models.CharField("备注", max_length=200, blank=True)
    favorite = models.BooleanField("收藏", default=False)
    is_auto = models.BooleanField("自动识别", default=False)
    shipped_at = models.DateTimeField("发货时间", null=True, blank=True)
    received_at = models.DateTimeField("收货时间", null=True, blank=True)
    updated_at = models.DateTimeField("最后更新", auto_now=True)
    created_at = models.DateTimeField("创建时间", auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "快递单"
        verbose_name_plural = "快递单"
        unique_together = ["company", "tracking_no", "owner"]

    def __str__(self):
        return f"{self.company.name} - {self.tracking_no}"

    @property
    def status_label(self):
        return dict(self.STATUS_CHOICES).get(self.status, "未知")

    @property
    def type_label(self):
        return dict(self.TYPE_CHOICES).get(self.express_type, "")


class UserProfile(models.Model):
    """用户扩展信息"""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    nickname = models.CharField("昵称", max_length=30, blank=True)
    phone = models.CharField("手机号", max_length=20, blank=True)
    # 快递100 开发者 API 四元组（都在 https://api.kuaidi100.com/manager/v2/myinfo/enterprise 页面上）
    kuaidi100_key = models.CharField("授权 Key（subscriberId）", max_length=128, blank=True, help_text="快递100 订阅页面上的「授权码」或 subscriberId")
    kuaidi100_customer = models.CharField("Customer", max_length=128, blank=True, help_text="快递100 页面上显示的 customer 字段，通常和 subscriberId 相同")
    kuaidi100_secret = models.CharField("Secret", max_length=128, blank=True, help_text="快递100 页面上的 secret，用来算签名")
    kuaidi100_userid = models.CharField("UserId（可选）", max_length=128, blank=True, help_text="有些企业版会给 userid，没有就留空")

    def __str__(self):
        return self.nickname or self.user.username


class TrackPoint(models.Model):
    """物流轨迹点"""
    express = models.ForeignKey(Express, on_delete=models.CASCADE, related_name="tracks", verbose_name="快递")
    time = models.DateTimeField("时间")
    desc = models.CharField("描述", max_length=300)

    class Meta:
        ordering = ["-time"]
        verbose_name = "轨迹点"
        verbose_name_plural = "轨迹点"

    def __str__(self):
        return f"{self.time:%Y-%m-%d %H:%M} {self.desc[:30]}"
