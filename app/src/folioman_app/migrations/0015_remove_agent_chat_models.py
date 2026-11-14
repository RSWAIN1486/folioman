from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("folioman_app", "0014_agentchatsession_agentchatmessage_and_more"),
    ]

    operations = [
        migrations.DeleteModel(name="AgentChatMessage"),
        migrations.DeleteModel(name="AgentChatSession"),
    ]
