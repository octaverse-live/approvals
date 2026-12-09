from lxml import etree

from odoo import api, models


class Base(models.AbstractModel):
    _inherit = "base"

    def write(self, vals):
        watch = getattr(self.env.registry, "_approval_watch", None)
        if not watch or self._name not in watch or not self.ids or self.env.context.get("approval_no_void"):
            return super().write(vals)
        res = super().write(vals)
        self.env["approval.workflow.request"]._check_void_records(self)
        return res

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        watch = getattr(self.env.registry, "_approval_watch", None)
        if view_type == "form" and watch and self._name in watch and arch.tag == "form":
            children = list(arch)
            sheet = arch.find("sheet")
            header = arch.find("header")
            if sheet is not None:
                index = children.index(sheet)
            elif header is not None:
                index = children.index(header) + 1
            else:
                index = 0
            arch.insert(index, etree.Element("widget", {"name": "approval_banner"}))
        return arch, view
