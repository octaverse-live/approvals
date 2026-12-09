import { Component, onWillStart, onWillUpdateProps, proxy, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

export class ApprovalBanner extends Component {
    static template = "octaverse_approval_workflows.ApprovalBanner";
    props = useProps(standardWidgetProps);

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.state = proxy({ status: null, busy: false, comment: "" });
        this.loadedKey = null;
        onWillStart(() => this.load(this.props.record));
        onWillUpdateProps((next) => {
            const key = this.keyOf(next.record);
            if (key !== this.loadedKey) {
                return this.load(next.record);
            }
        });
    }

    keyOf(record) {
        return `${record.resId}|${record.data.state || ""}|${record.data.write_date || ""}`;
    }

    async load(record) {
        this.loadedKey = this.keyOf(record);
        if (!record.resId) {
            this.state.status = null;
            return;
        }
        this.state.status = await this.orm.call("approval.workflow.request", "get_record_status", [
            record.resModel,
            record.resId,
        ]);
    }

    get status() {
        return this.state.status;
    }

    get alertClass() {
        return {
            preview: "alert-info",
            pending: "alert-warning",
            approved: "alert-success",
            rejected: "alert-danger",
            voided: "alert-warning",
        }[this.status.state];
    }

    stepIcon(step) {
        return {
            approved: ["check_circle", "text-success"],
            rejected: ["cancel", "text-danger"],
            pending: ["radio_button_checked", "text-warning"],
            waiting: ["radio_button_unchecked", "text-muted"],
            cancelled: ["remove_circle", "text-muted"],
        }[step.state] || ["circle", "text-muted"];
    }

    async refresh() {
        await this.props.record.model.root.load();
        await this.load(this.props.record);
    }

    async approve() {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            if (this.props.record.isDirty) {
                await this.props.record.save();
            }
            await this.orm.call("approval.workflow.request", "action_approve", [[this.status.id]]);
            this.notification.add(`${this.status.name}: approved`, { type: "success" });
            await this.refresh();
        } finally {
            this.state.busy = false;
        }
    }

    async reject() {
        await this.action.doAction("octaverse_approval_workflows.action_approval_reject_wizard", {
            additionalContext: { default_request_ids: [this.status.id] },
            onClose: () => this.refresh(),
        });
    }

    async openRequest() {
        await this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "approval.workflow.request",
            res_id: this.status.id,
            views: [[false, "form"]],
            target: "current",
        });
    }
}

registry.category("view_widgets").add("approval_banner", { component: ApprovalBanner });
