from . import models
from . import wizard


def _post_init_templates(env):
    env["approval.workflow"]._install_templates()
