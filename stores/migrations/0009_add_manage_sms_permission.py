from django.db import migrations


def add_manage_sms_permission(apps, schema_editor):
    Permission = apps.get_model('stores', 'Permission')
    StoreMembership = apps.get_model('stores', 'StoreMembership')
    MembershipPermission = apps.get_model(
        'stores',
        'MembershipPermission',
    )

    permission, _ = Permission.objects.update_or_create(
        code='manage_sms',
        defaults={'name': 'Manage SMS'},
    )

    for membership_id in (
        StoreMembership.objects
        .filter(role='manager')
        .values_list('id', flat=True)
        .iterator()
    ):
        MembershipPermission.objects.get_or_create(
            membership_id=membership_id,
            permission_id=permission.id,
        )


def remove_manage_sms_permission(apps, schema_editor):
    Permission = apps.get_model('stores', 'Permission')
    Permission.objects.filter(code='manage_sms').delete()


class Migration(migrations.Migration):

    dependencies = [
        ('stores', '0008_add_notification_email'),
    ]

    operations = [
        migrations.RunPython(
            add_manage_sms_permission,
            remove_manage_sms_permission,
        ),
    ]
