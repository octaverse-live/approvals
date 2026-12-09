{
    "name": "Octaverse Approval Workflows",
    "summary": "Put any button behind approval: steps by amount, separation of duties, delegation, "
    "reminders and escalation, with every decision in the chatter",
    "version": "20.0.1.0.0",
    "category": "Productivity",
    "license": "LGPL-3",
    "author": "Octaverse",
    "maintainer": "Octaverse",
    "website": "https://octaverse.live/knowledge-hub/odoo-approval-workflows",
    "support": "support@octaverse.live",
    "depends": ["mail", "web"],
    "data": [
        "security/approval_security.xml",
        "security/ir.access.csv",
        "data/approval_data.xml",
        "wizard/approval_reject_views.xml",
        "views/approval_workflow_views.xml",
        "views/approval_request_views.xml",
        "views/approval_delegation_views.xml",
        "views/menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "octaverse_approval_workflows/static/src/banner/*",
        ],
    },
    "post_init_hook": "_post_init_templates",
    "images": ["static/description/banner.png"],
    "installable": True,
    "application": True,
}
