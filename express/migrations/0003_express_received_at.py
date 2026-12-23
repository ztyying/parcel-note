from django.db import migrations, models
from django.db.models import F


def fill_received_at(apps, schema_editor):
    Express = apps.get_model("express", "Express")
    Express.objects.filter(status="received", received_at__isnull=True).update(
        received_at=F("updated_at")
    )


class Migration(migrations.Migration):

    dependencies = [
        ("express", "0002_userprofile_kuaidi100_customer_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="express",
            name="received_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="收货时间"),
        ),
        migrations.RunPython(fill_received_at, migrations.RunPython.noop),
    ]
