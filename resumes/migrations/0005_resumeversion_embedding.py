"""Add pgvector embedding column to ResumeVersion.

On PostgreSQL with pgvector installed: vector(768) column using pgvector's VectorField.
On SQLite (local dev without pgvector): plain JSONField fallback.
The migration enables the extension with CREATE EXTENSION IF NOT EXISTS so it is idempotent.
"""

from django.db import migrations, models


def enable_pgvector(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("CREATE EXTENSION IF NOT EXISTS vector")


def _embedding_field():
    try:
        from pgvector.django import VectorField
        return VectorField(dimensions=768, null=True, blank=True)
    except ImportError:
        return models.JSONField(null=True, blank=True)


class Migration(migrations.Migration):

    dependencies = [
        ("resumes", "0004_resume_category"),
    ]

    operations = [
        migrations.RunPython(enable_pgvector, migrations.RunPython.noop),
        migrations.AddField(
            model_name="resumeversion",
            name="embedding",
            field=_embedding_field(),
        ),
    ]
