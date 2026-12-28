"""usuarios, roles, permisos y auditoría

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-28

RBAC mínimo (docs/empresas.md 3.7), en su PROPIO schema de Postgres (`auth` por defecto; no el de la aplicación): el código pregunta por el permiso, nunca por el rol. El catálogo de permisos y el rol `owner`
no se siembran acá sino desde el código (`permisos.sincronizar_catalogo`), para que agregar un permiso no exija una migración.
El usuario se crea en el primer login por CAS, sin permisos.
"""
from alembic import context, op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    schema = context.config.attributes["auth_schema"]

    op.create_table(
        "usuario",
        sa.Column("usuario_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("login", sa.Text, nullable=False),                  # el usuario que devuelve el CAS
        sa.Column("nombre", sa.Text, nullable=True),
        sa.Column("activo", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("ultimo_ingreso", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("login", name="uq_usuario_login"),
        schema=schema,
    )
    op.create_table(
        "rol",
        sa.Column("rol_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("nombre", sa.Text, nullable=False),
        sa.UniqueConstraint("nombre", name="uq_rol_nombre"),
        schema=schema,
    )
    op.create_table(
        "permiso",
        sa.Column("permiso", sa.Text, primary_key=True),
        sa.Column("descripcion", sa.Text, nullable=False),
        schema=schema,
    )
    op.create_table(
        "rol_permiso",
        sa.Column("rol_id", sa.BigInteger, nullable=False),
        sa.Column("permiso", sa.Text, nullable=False),
        sa.PrimaryKeyConstraint("rol_id", "permiso", name="pk_rol_permiso"),
        sa.ForeignKeyConstraint(["rol_id"], [f"{schema}.rol.rol_id"], name="fk_rol_permiso_rol", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["permiso"], [f"{schema}.permiso.permiso"], name="fk_rol_permiso_permiso", ondelete="CASCADE"),
        schema=schema,
    )
    op.create_table(
        "usuario_rol",
        sa.Column("usuario_id", sa.BigInteger, nullable=False),
        sa.Column("rol_id", sa.BigInteger, nullable=False),
        sa.PrimaryKeyConstraint("usuario_id", "rol_id", name="pk_usuario_rol"),
        sa.ForeignKeyConstraint(["usuario_id"], [f"{schema}.usuario.usuario_id"], name="fk_usuario_rol_usuario", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["rol_id"], [f"{schema}.rol.rol_id"], name="fk_usuario_rol_rol", ondelete="CASCADE"),
        schema=schema,
    )
    op.create_table(
        "auditoria",
        sa.Column("auditoria_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("login", sa.Text, nullable=False),                  # texto, no FK: la auditoría sobrevive a cualquier cambio de usuarios
        sa.Column("accion", sa.Text, nullable=False),
        sa.Column("empresa_id", sa.BigInteger, nullable=True),
        sa.Column("detalle", postgresql.JSONB, nullable=True),
        sa.Column("en", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema=schema,
    )
    op.create_index("ix_auditoria_empresa", "auditoria", ["empresa_id", "en"], schema=schema)


def downgrade() -> None:
    schema = context.config.attributes["auth_schema"]
    for tabla in ("auditoria", "usuario_rol", "rol_permiso", "permiso", "rol", "usuario"):
        op.drop_table(tabla, schema=schema)
