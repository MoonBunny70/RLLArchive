from django.db import models
from django.db.models.functions import Greatest, Least


class Friendship(models.Model):
    sender = models.ForeignKey("accounts.Subject", on_delete=models.CASCADE, related_name="friend_out")
    recipient = models.ForeignKey("accounts.Subject", on_delete=models.CASCADE, related_name="friend_in")
    accepted = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=~models.Q(sender=models.F("recipient")), name="friend_not_self"),
            models.UniqueConstraint(Least("sender", "recipient"), Greatest("sender", "recipient"),
                                    name="one_friendship_per_pair"),
        ]
