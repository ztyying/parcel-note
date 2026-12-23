from django.contrib import admin
from .models import Company, Express, TrackPoint


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "phone", "is_active")
    search_fields = ("name", "code")


class TrackPointInline(admin.TabularInline):
    model = TrackPoint
    extra = 0


@admin.register(Express)
class ExpressAdmin(admin.ModelAdmin):
    list_display = ("tracking_no", "company", "status", "receiver_phone", "favorite", "updated_at")
    list_filter = ("status", "favorite", "company")
    search_fields = ("tracking_no", "receiver", "receiver_phone")
    inlines = [TrackPointInline]


@admin.register(TrackPoint)
class TrackPointAdmin(admin.ModelAdmin):
    list_display = ("express", "time", "desc")
    list_filter = ("express",)
