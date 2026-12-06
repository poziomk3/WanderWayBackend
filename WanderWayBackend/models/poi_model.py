from django.db import models


class POI(models.Model):
    class Sightseeing(models.TextChoices):
        HISTORICAL = 'historical', 'Historical'
        NATURE = 'nature', 'Nature'
        MODERN = 'modern_attractions', 'Modern attractions'

    id = models.AutoField(primary_key=True)
    name = models.CharField(max_length=100)
    description = models.TextField()
    latitude = models.FloatField()
    longitude = models.FloatField()
    sightseeing = models.CharField(max_length=18, choices=Sightseeing.choices, blank=True)

    def __str__(self):
        return self.id
