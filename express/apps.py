from django.apps import AppConfig


class ExpressConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "express"
    verbose_name = "快递管理"

    def ready(self):
        # 注册后自动填充默认快递公司
        from django.db.models.signals import post_migrate
        from django.dispatch import receiver

        @receiver(post_migrate)
        def seed_companies(sender, **kwargs):
            from .models import Company
            defaults = [
                ("顺丰速运", "shunfeng", "🚚", "https://www.sf-express.com", "95338", "国内领先的快递物流综合服务商"),
                ("圆通速递", "yuantong", "🟡", "https://www.yto.net.cn", "95554", "中国大型民营企业快递运营商"),
                ("中通快递", "zhongtong", "🔵", "https://www.zto.com", "95311", "中通快递股份有限公司"),
                ("申通快递", "shentong", "🟣", "https://www.sto.cn", "95543", "申通快递股份有限公司"),
                ("韵达快递", "yunda", "🟠", "https://www.yundaex.com", "95546", "韵达快递股份有限公司"),
                ("邮政EMS", "ems", "📮", "https://www.ems.com.cn", "11183", "中国邮政特快专递"),
                ("邮政包裹", "youzhengguonei", "📬", "https://www.chinapost.com.cn", "11185", "中国邮政国内包裹快递"),
                ("京东物流", "jd", "🛒", "https://www.jdl.com", "950618", "京东集团旗下综合物流服务"),
                ("德邦快递", "debangwuliu", "💪", "https://www.deppon.com", "95353", "大件快递发德邦"),
                ("百世快递", "huitongkuaidi", "🟢", "https://www.800best.com", "95320", "百世集团旗下快递业务"),
                ("极兔速递", "jitu", "🐰", "https://www.jtexpress.com", "400-820-1666", "全球互联网快递"),
                ("菜鸟裹裹", "cainiao", "📦", "https://www.cainiao.com", "400-901-0101", "菜鸟网络旗下一站式快递服务"),
                ("天天快递", "tiantian", "🟤", "", "400-188-8888", "苏宁物流旗下快递品牌"),
                ("如风达", "rufengda", "🍃", "", "400-010-6660", "专业快递配送服务"),
                ("宅急送", "zhaijisong", "⏱️", "https://www.zjs.com.cn", "400-6789-000", "中国领先的综合物流服务商"),
                ("国通快递", "guotongkuaidi", "🔴", "", "400-011-9999", "国通快递有限公司"),
                ("全峰快递", "quanfengkuaidi", "⭐", "", "400-100-1888", "全峰快递有限公司"),
                ("速尔快递", "sure", "🚀", "https://www.sure56.com", "400-158-1588", "高端商务件快递品牌"),
            ]
            for name, code, logo, website, phone, desc in defaults:
                Company.objects.get_or_create(
                    code=code,
                    defaults={"name": name, "logo": logo, "website": website, "phone": phone, "desc": desc},
                )
