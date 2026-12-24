from stores.permissions import HasPermission


class CanManageSms(HasPermission):
    required_permission = "manage_sms"
