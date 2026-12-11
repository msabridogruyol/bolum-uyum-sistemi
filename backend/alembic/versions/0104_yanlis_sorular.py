"""Öğrenci yanlış soru defteri (tekrar listesi)

Revision ID: 0104_yanlis_sorular
Revises: 0103_ogrenci_cevrimici_ayari
Create Date: 2026-12-11

[2026-12-11] Öğrenci, yanlış yaptığı soruları ders/konu ile kaydeder; konu bazlı gruplanır,
çözülünce işaretlenir. İdempotent; app/core/sema_guncelleme.py OTOMATIK listesinde.
"""
from alembic import op

revision = "0104_yanlis_sorular"
down_revision = "0103_ogrenci_cevrimici_ayari"
branch_labels = None
depends_on = None

SQL = """
CREATE TABLE IF NOT EXISTS ogrenci_yanlis_sorular (
    id BIGSERIAL PRIMARY KEY,
    ogrenci_id UUID NOT NULL REFERENCES ogrenciler(id) ON DELETE CASCADE,
    ders VARCHAR(20) NOT NULL,
    konu VARCHAR(200),
    not_metni VARCHAR(1000),
    kaynak VARCHAR(200),
    cozuldu BOOLEAN NOT NULL DEFAULT false,
    olusturulma TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_yanlis_ogrenci ON ogrenci_yanlis_sorular (ogrenci_id, cozuldu, ders);
"""


def upgrade():
    op.execute(SQL)


def downgrade():
    op.execute("DROP TABLE IF EXISTS ogrenci_yanlis_sorular")
