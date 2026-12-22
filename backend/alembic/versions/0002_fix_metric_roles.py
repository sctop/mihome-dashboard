"""Fix misclassified boolean energy/mode metrics, target-temperature role, and kWh casing.

Revision ID: 0002_fix_metric_roles
Revises: 0001_initial_schema
Create Date: 2026-12-22
"""
from __future__ import annotations

from alembic import op

revision = "0002_fix_metric_roles"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Reset non-numeric properties mistakenly assigned numeric semantic roles
    # (e.g. xiaomi.plug.04 11.3 power-consumption-accumulation-way boolean flag)
    op.execute(
        """
        UPDATE device_metrics
        SET semantic_role = 'generic',
            unit = NULL,
            poll_enabled = FALSE
        WHERE value_type != 'numeric'
          AND semantic_role IN (
              'energy', 'power', 'voltage', 'current',
              'temperature', 'humidity', 'pm25', 'co2', 'tvoc', 'battery', 'illuminance'
          );
        """
    )

    # 2. Separate AC target-temperature setpoint from ambient room temperature sensors
    op.execute(
        """
        UPDATE device_metrics
        SET semantic_role = 'target_temperature'
        WHERE prop_key = 'target-temperature'
          AND semantic_role = 'temperature';
        """
    )

    # 3. Stop auto-polling indicator-light boolean mode as a primary device mode
    op.execute(
        """
        UPDATE device_metrics
        SET semantic_role = 'generic',
            poll_enabled = FALSE
        WHERE prop_key = 'mode'
          AND value_type = 'boolean'
          AND lower(service_name) LIKE '%indicator%';
        """
    )

    # 4. Normalize 'kwh' unit casing -> 'kWh'
    op.execute(
        """
        UPDATE device_metrics
        SET unit = 'kWh'
        WHERE lower(unit) = 'kwh' AND unit != 'kWh';
        """
    )


def downgrade() -> None:
    pass
