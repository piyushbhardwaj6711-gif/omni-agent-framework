"""WhatsApp connector tables, web chat sessions, kill switch, and scheduled tasks.

Revision ID: d4e5f6a7b8c9
Revises: 9c41e6b2f7a3
Create Date: 2026-12-17 03:10:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, None] = "9c41e6b2f7a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _existing_columns(table_name: str) -> set[str]:
    return {col["name"] for col in sa.inspect(op.get_bind()).get_columns(table_name)}


def upgrade() -> None:
    tables = _existing_tables()

    if "workspaces" in tables:
        ws_cols = _existing_columns("workspaces")
        if "ai_kill_switch" not in ws_cols:
            op.add_column(
                "workspaces",
                sa.Column(
                    "ai_kill_switch",
                    sa.Boolean(),
                    server_default=sa.text("0"),
                    nullable=False,
                ),
            )
        if "ai_kill_switch_at" not in ws_cols:
            op.add_column(
                "workspaces",
                sa.Column("ai_kill_switch_at", sa.DateTime(), nullable=True),
            )
        if "ai_kill_switch_by" not in ws_cols:
            op.add_column(
                "workspaces",
                sa.Column("ai_kill_switch_by", sa.String(length=64), nullable=True),
            )
        if "ai_kill_switch_reason" not in ws_cols:
            op.add_column(
                "workspaces",
                sa.Column(
                    "ai_kill_switch_reason",
                    sa.Unicode(length=300),
                    server_default="",
                    nullable=False,
                ),
            )

    if "whatsapp_connections" not in tables:
        op.create_table(
            "whatsapp_connections",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("workspace_id", sa.String(length=64), nullable=False),
            sa.Column("waba_id", sa.String(length=64), nullable=False),
            sa.Column("phone_number_id", sa.String(length=64), nullable=False),
            sa.Column("display_phone_number", sa.String(length=32), nullable=True),
            sa.Column("verified_name", sa.Unicode(length=160), nullable=True),
            sa.Column("access_token_encrypted", sa.Text(), nullable=False),
            sa.Column("verify_token", sa.String(length=128), nullable=False),
            sa.Column("app_secret_encrypted", sa.Text(), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("status_details", sa.Unicode(length=255), nullable=True),
            sa.Column("business_account_status", sa.String(length=64), nullable=True),
            sa.Column("messaging_capability_status", sa.String(length=64), nullable=True),
            sa.Column("automation_paused", sa.Boolean(), nullable=False),
            sa.Column("handoff_enabled", sa.Boolean(), nullable=False),
            sa.Column("agent_id", sa.String(length=64), nullable=True),
            sa.Column("connected_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.Column("last_webhook_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["agent_id"], ["agents.id"]),
            sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("phone_number_id"),
            sa.UniqueConstraint("workspace_id"),
        )
        op.create_index("ix_wconn_phone_number_id", "whatsapp_connections", ["phone_number_id"], unique=False)
        op.create_index("ix_wconn_workspace", "whatsapp_connections", ["workspace_id"], unique=False)

    if "whatsapp_messages" not in tables:
        op.create_table(
            "whatsapp_messages",
            sa.Column("id", sa.String(length=128), nullable=False),
            sa.Column("workspace_id", sa.String(length=64), nullable=False),
            sa.Column("connection_id", sa.String(length=64), nullable=False),
            sa.Column("conversation_id", sa.String(length=64), nullable=True),
            sa.Column("direction", sa.String(length=16), nullable=False),
            sa.Column("from_phone", sa.String(length=32), nullable=False),
            sa.Column("to_phone", sa.String(length=32), nullable=False),
            sa.Column("message_type", sa.String(length=32), nullable=False),
            sa.Column("body", sa.UnicodeText(), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("error_code", sa.String(length=32), nullable=True),
            sa.Column("error_message", sa.Unicode(length=255), nullable=True),
            sa.Column("extra_data", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["connection_id"], ["whatsapp_connections.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_wmsg_conversation", "whatsapp_messages", ["conversation_id"], unique=False)
        op.create_index("ix_wmsg_from_phone", "whatsapp_messages", ["from_phone"], unique=False)
        op.create_index("ix_wmsg_workspace_created", "whatsapp_messages", ["workspace_id", "created_at"], unique=False)

    if "whatsapp_customers" not in tables:
        op.create_table(
            "whatsapp_customers",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("workspace_id", sa.String(length=64), nullable=False),
            sa.Column("phone", sa.String(length=32), nullable=False),
            sa.Column("name", sa.Unicode(length=200), nullable=False),
            sa.Column("wa_id", sa.String(length=32), nullable=True),
            sa.Column("profile_name", sa.Unicode(length=200), nullable=True),
            sa.Column("email", sa.String(length=320), nullable=True),
            sa.Column("notes", sa.UnicodeText(), nullable=False),
            sa.Column("tags", sa.JSON(), nullable=False),
            sa.Column("extra_data", sa.JSON(), nullable=False),
            sa.Column("first_seen_at", sa.DateTime(), nullable=False),
            sa.Column("last_seen_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("workspace_id", "phone", name="uq_wa_customer_workspace_phone"),
        )
        op.create_index("ix_wa_customer_workspace", "whatsapp_customers", ["workspace_id"], unique=False)

    if "whatsapp_conversations" not in tables:
        op.create_table(
            "whatsapp_conversations",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("workspace_id", sa.String(length=64), nullable=False),
            sa.Column("connection_id", sa.String(length=64), nullable=False),
            sa.Column("customer_id", sa.String(length=64), nullable=False),
            sa.Column("agent_id", sa.String(length=64), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("handler_type", sa.String(length=16), nullable=False),
            sa.Column("handled_by_user_id", sa.String(length=64), nullable=True),
            sa.Column("subject", sa.Unicode(length=255), nullable=False),
            sa.Column("unread_count", sa.Integer(), nullable=False),
            sa.Column("message_count", sa.Integer(), nullable=False),
            sa.Column("last_message_preview", sa.Unicode(length=255), nullable=False),
            sa.Column("last_message_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["agent_id"], ["agents.id"]),
            sa.ForeignKeyConstraint(["connection_id"], ["whatsapp_connections.id"]),
            sa.ForeignKeyConstraint(["customer_id"], ["whatsapp_customers.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["handled_by_user_id"], ["users.id"]),
            sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_wa_conv_customer", "whatsapp_conversations", ["customer_id"], unique=False)
        op.create_index("ix_wa_conv_last_msg", "whatsapp_conversations", ["workspace_id", "last_message_at"], unique=False)
        op.create_index("ix_wa_conv_workspace_status", "whatsapp_conversations", ["workspace_id", "status"], unique=False)

    if "agent_executions" not in tables:
        op.create_table(
            "agent_executions",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("workspace_id", sa.String(length=64), nullable=False),
            sa.Column("conversation_id", sa.String(length=64), nullable=False),
            sa.Column("agent_id", sa.String(length=64), nullable=True),
            sa.Column("trigger_message_id", sa.String(length=128), nullable=False),
            sa.Column("tool_name", sa.String(length=80), nullable=True),
            sa.Column("intent", sa.String(length=80), nullable=False),
            sa.Column("input_data", sa.JSON(), nullable=False),
            sa.Column("output_data", sa.JSON(), nullable=False),
            sa.Column("success", sa.Boolean(), nullable=False),
            sa.Column("error_message", sa.Unicode(length=500), nullable=True),
            sa.Column("duration_ms", sa.Integer(), nullable=True),
            sa.Column("response_text", sa.UnicodeText(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["agent_id"], ["agents.id"]),
            sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_agent_exec_conversation", "agent_executions", ["conversation_id"], unique=False)
        op.create_index("ix_agent_exec_workspace", "agent_executions", ["workspace_id", "created_at"], unique=False)

    if "whatsapp_deals" not in tables:
        op.create_table(
            "whatsapp_deals",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("workspace_id", sa.String(length=64), nullable=False),
            sa.Column("connection_id", sa.String(length=64), nullable=True),
            sa.Column("customer_id", sa.String(length=64), nullable=True),
            sa.Column("conversation_id", sa.String(length=64), nullable=True),
            sa.Column("agent_id", sa.String(length=64), nullable=True),
            sa.Column("title", sa.Unicode(length=200), nullable=False),
            sa.Column("customer_name", sa.Unicode(length=200), nullable=False),
            sa.Column("customer_phone", sa.String(length=32), nullable=False),
            sa.Column("currency", sa.String(length=12), nullable=False),
            sa.Column("asking_price", sa.Integer(), nullable=False),
            sa.Column("target_price", sa.Integer(), nullable=False),
            sa.Column("floor_price", sa.Integer(), nullable=False),
            sa.Column("current_offer", sa.Integer(), nullable=True),
            sa.Column("counter_offer", sa.Integer(), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("terms", sa.UnicodeText(), nullable=False),
            sa.Column("last_note", sa.UnicodeText(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["agent_id"], ["agents.id"]),
            sa.ForeignKeyConstraint(["connection_id"], ["whatsapp_connections.id"]),
            sa.ForeignKeyConstraint(["customer_id"], ["whatsapp_customers.id"]),
            sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_wdeal_conversation", "whatsapp_deals", ["conversation_id"], unique=False)
        op.create_index("ix_wdeal_workspace_status", "whatsapp_deals", ["workspace_id", "status"], unique=False)

    if "chat_sessions" not in tables:
        op.create_table(
            "chat_sessions",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("workspace_id", sa.String(length=64), nullable=False),
            sa.Column("lead_id", sa.String(length=64), nullable=True),
            sa.Column("title", sa.Unicode(length=200), nullable=False),
            sa.Column("preview", sa.Unicode(length=300), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("message_count", sa.Integer(), nullable=False),
            sa.Column("messages_json", sa.JSON(), nullable=False),
            sa.Column("context_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(op.f("ix_chat_sessions_workspace_id"), "chat_sessions", ["workspace_id"], unique=False)
        op.create_index("ix_chat_sess_workspace_updated", "chat_sessions", ["workspace_id", "updated_at"], unique=False)

    if "whatsapp_scheduled_tasks" not in tables:
        op.create_table(
            "whatsapp_scheduled_tasks",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("workspace_id", sa.String(length=64), nullable=False),
            sa.Column("connection_id", sa.String(length=64), nullable=True),
            sa.Column("customer_id", sa.String(length=64), nullable=True),
            sa.Column("conversation_id", sa.String(length=64), nullable=True),
            sa.Column("deal_id", sa.String(length=64), nullable=True),
            sa.Column("agent_id", sa.String(length=64), nullable=True),
            sa.Column("task_type", sa.String(length=32), nullable=False),
            sa.Column("created_by", sa.String(length=32), nullable=False),
            sa.Column("title", sa.Unicode(length=200), nullable=False),
            sa.Column("instructions", sa.UnicodeText(), nullable=False),
            sa.Column("customer_phone", sa.String(length=32), nullable=False),
            sa.Column("customer_name", sa.Unicode(length=200), nullable=False),
            sa.Column("schedule_mode", sa.String(length=24), nullable=False),
            sa.Column("interval_minutes", sa.Integer(), nullable=True),
            sa.Column("timezone", sa.String(length=64), nullable=False),
            sa.Column("run_at_time_str", sa.String(length=16), nullable=True),
            sa.Column("next_run_at", sa.DateTime(), nullable=False),
            sa.Column("run_count", sa.Integer(), nullable=False),
            sa.Column("max_runs", sa.Integer(), nullable=True),
            sa.Column("stop_on_customer_reply", sa.Boolean(), nullable=False),
            sa.Column("deal_payload", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("last_run_at", sa.DateTime(), nullable=True),
            sa.Column("last_message_id", sa.String(length=128), nullable=True),
            sa.Column("last_result", sa.UnicodeText(), nullable=False),
            sa.Column("last_error", sa.Unicode(length=500), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["agent_id"], ["agents.id"]),
            sa.ForeignKeyConstraint(["connection_id"], ["whatsapp_connections.id"]),
            sa.ForeignKeyConstraint(["customer_id"], ["whatsapp_customers.id"]),
            sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_wsched_customer", "whatsapp_scheduled_tasks", ["customer_id"], unique=False)
        op.create_index("ix_wsched_due", "whatsapp_scheduled_tasks", ["status", "next_run_at"], unique=False)
        op.create_index("ix_wsched_workspace_status", "whatsapp_scheduled_tasks", ["workspace_id", "status"], unique=False)


def downgrade() -> None:
    tables = _existing_tables()
    for tbl in (
        "whatsapp_scheduled_tasks",
        "chat_sessions",
        "whatsapp_deals",
        "agent_executions",
        "whatsapp_conversations",
        "whatsapp_customers",
        "whatsapp_messages",
        "whatsapp_connections",
    ):
        if tbl in tables:
            op.drop_table(tbl)

    if "workspaces" in tables:
        ws_cols = _existing_columns("workspaces")
        for col in (
            "ai_kill_switch_reason",
            "ai_kill_switch_by",
            "ai_kill_switch_at",
            "ai_kill_switch",
        ):
            if col in ws_cols:
                op.drop_column("workspaces", col)
