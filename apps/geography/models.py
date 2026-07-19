from django.db import models


class State(models.Model):
    """A state or administrative area of South Sudan.

    The country has ten states plus three administrative areas (Abyei, Greater
    Pibor, Ruweng). Both are modelled here and distinguished by `kind`, because
    every ministry report slices along the same axis regardless of the label.
    """

    class Kind(models.TextChoices):
        STATE = "state", "State"
        ADMINISTRATIVE_AREA = "admin_area", "Administrative Area"

    name = models.CharField(max_length=80, unique=True)
    code = models.CharField(max_length=6, unique=True)
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.STATE)
    region = models.CharField(
        max_length=60,
        blank=True,
        help_text="Historical greater region, e.g. Equatoria, Bahr el Ghazal, Upper Nile.",
    )

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class County(models.Model):
    state = models.ForeignKey(State, on_delete=models.PROTECT, related_name="counties")
    name = models.CharField(max_length=80)
    code = models.CharField(max_length=10, unique=True)

    class Meta:
        ordering = ["state__name", "name"]
        unique_together = [("state", "name")]
        verbose_name_plural = "counties"

    def __str__(self):
        return f"{self.name} ({self.state.name})"


class Payam(models.Model):
    county = models.ForeignKey(County, on_delete=models.PROTECT, related_name="payams")
    name = models.CharField(max_length=80)

    class Meta:
        ordering = ["county__name", "name"]
        unique_together = [("county", "name")]

    def __str__(self):
        return f"{self.name}, {self.county.name}"
