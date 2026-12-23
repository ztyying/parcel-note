from django.urls import path
from django.contrib.auth import views as auth_views
from . import views

app_name = "express"

urlpatterns = [
    # 认证
    path("login/", views.user_login, name="login"),
    path("register/", views.user_register, name="register"),
    path("logout/", views.user_logout, name="logout"),

    # 首页 / 公司
    path("", views.index, name="index"),
    path("company/<str:code>/", views.company_detail, name="company_detail"),

    # 快递管理
    path("express/", views.express_list, name="list"),
    path("express/add/", views.express_add, name="add"),
    path("express/<int:pk>/", views.express_detail, name="detail"),
    path("express/<int:pk>/refresh/", views.express_refresh, name="refresh"),
    path("express/<int:pk>/favorite/", views.express_favorite, name="favorite"),
    path("express/<int:pk>/delete/", views.express_delete, name="delete"),
    path("express/<int:pk>/pickup/", views.express_pickup, name="pickup"),
    path("express/<int:pk>/receive/", views.express_receive, name="receive"),

    # 工具
    path("auto-detect/", views.auto_detect, name="auto_detect"),
    path("profile/", views.profile, name="profile"),
]
