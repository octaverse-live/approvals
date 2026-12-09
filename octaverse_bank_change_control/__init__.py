from . import models
from . import report
from . import wizard


def _post_init_baseline(env):
    """Accounts already trusted at install stay trusted, each with an approved baseline request as a migration note."""
    env["bank.change.request"]._create_baseline()
    env["bank.change.request"]._ensure_audit_rules()
