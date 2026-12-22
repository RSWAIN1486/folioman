from django.conf import settings
from django.db import models

from folioman_app.models.base import TimeStampedModel


class CashFlowPreference(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    gemini_model = models.CharField(max_length=64)
    highlight_threshold = models.PositiveIntegerField(default=10_000)
    tag_rules_encrypted = models.BinaryField(null=True)


class BankAccount(TimeStampedModel):
    investor = models.ForeignKey("Investor", on_delete=models.CASCADE, related_name="bank_accounts")
    fingerprint = models.CharField(max_length=64)
    last_four = models.CharField(max_length=4)
    category_rules_encrypted = models.BinaryField(null=True)
    import_notes_encrypted = models.BinaryField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["investor", "fingerprint"], name="unique_investor_bank_account"
            ),
        ]


class BankTransaction(TimeStampedModel):
    account = models.ForeignKey(BankAccount, on_delete=models.CASCADE, related_name="entries")
    date = models.DateField()
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    balance = models.DecimalField(max_digits=16, decimal_places=2)
    description_encrypted = models.BinaryField()
    category = models.CharField(max_length=24)
    category_confirmed = models.BooleanField(default=False)
    import_investment = models.BooleanField(null=True)
    cash_flow_bucket = models.CharField(max_length=8, blank=True, default="")
    cash_flow_excluded = models.BooleanField(default=False)
    cash_flow_tag_encrypted = models.BinaryField(null=True)
    salary_month = models.DateField(null=True)
    fingerprint = models.CharField(max_length=64)

    class Meta:
        indexes = [models.Index(fields=["account", "date"], name="cash_account_date_idx")]
        constraints = [
            models.UniqueConstraint(
                fields=["account", "fingerprint"], name="unique_bank_transaction"
            ),
        ]
