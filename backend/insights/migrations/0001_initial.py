# Generated manually for insights initial schema

from django.db import migrations, models
import django.utils.timezone


class Migration(migrations.Migration):

    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="InsightsSnapshot",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("source", models.CharField(choices=[("ranked", "Ranked Ladder"), ("events", "Tournaments")], max_length=16)),
                ("season", models.CharField(blank=True, default="", max_length=64)),
                ("fetched_at", models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ("payload", models.JSONField(default=dict)),
            ],
            options={
                "ordering": ["-fetched_at"],
            },
        ),
        migrations.CreateModel(
            name="InsightsSyncRun",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("started_at", models.DateTimeField(auto_now_add=True)),
                ("finished_at", models.DateTimeField(blank=True, null=True)),
                (
                    "status",
                    models.CharField(
                        choices=[("running", "Running"), ("success", "Success"), ("partial", "Partial"), ("failed", "Failed")],
                        default="running",
                        max_length=16,
                    ),
                ),
                ("ranked_leaders", models.PositiveIntegerField(default=0)),
                ("event_archetypes", models.PositiveIntegerField(default=0)),
                ("error", models.TextField(blank=True)),
            ],
            options={
                "ordering": ["-started_at"],
            },
        ),
        migrations.CreateModel(
            name="LeaderDeckCache",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("leader_number", models.CharField(db_index=True, max_length=40)),
                ("season", models.CharField(blank=True, default="", max_length=64)),
                ("fetched_at", models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ("payload", models.JSONField(default=dict)),
            ],
            options={
                "ordering": ["-fetched_at"],
            },
        ),
        migrations.AddConstraint(
            model_name="insightssnapshot",
            constraint=models.UniqueConstraint(fields=("source", "season"), name="unique_insights_snapshot"),
        ),
        migrations.AddConstraint(
            model_name="leaderdeckcache",
            constraint=models.UniqueConstraint(fields=("leader_number", "season"), name="unique_leader_deck_cache"),
        ),
    ]
